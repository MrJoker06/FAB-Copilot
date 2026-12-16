from __future__ import annotations

import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from functools import partial
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError

from .api.application import (
    ApplicationDependencies,
    create_application,
    frontend_static_directory,
    lifespan_for,
)
from .api.capability_directory import (
    create_router as create_capability_directory_router,
)
from .api.chat_images import create_router as create_chat_images_router
from .api.dependencies import (
    AuthenticationDependencies,
)
from .api.dependencies import (
    current_admin as _current_admin,
)
from .api.dependencies import (
    current_document_user as _current_document_user,
)
from .api.employee_login import create_router as create_employee_login_router
from .api.employee_login import employee_access, handle_access_problem
from .api.employee_permissions import (
    create_router as create_employee_permissions_router,
)
from .api.errors import (
    ErrorDependencies,
    http_problem,
)
from .api.errors import (
    document_problem as _document_problem,
)
from .api.errors import (
    error_payload as _error_payload,
)
from .api.errors import (
    handlers as _error_handlers,
)
from .api.knowledge_portal import create_router as create_knowledge_portal_router
from .api.report_directory import create_router as create_report_directory_router
from .api.routers.shared_documents import (
    create_router as create_shared_documents_router,
)
from .api.routers.shared_documents import resume_shared_documents
from .api.runtime_dependencies import (
    PROJECT_DIR,
    RUNTIME_DEPENDENCIES,
    ChatService,
    ChatStreamService,
    DocumentError,
    PrincipalContextMiddleware,
    RequestAuditMiddleware,
    admin_router,
    chat_router,
    current_principal,
    current_request_id,
    emit,
    ensure_model_catalog,
    enterprise_router,
    get_settings,
    initialize_result_storage,
    knowledge_router,
    lot_commonality_router,
    models_router,
    monitor_router,
    recover_interrupted_executions,
    reports_router,
    sessions_router,
    system_router,
)
from .api.services.history import LiveHistoryReader
from .api.shift_board import create_router as create_board_router
from .core.employee_directory import LoginProblem
from .demo_data.database import initialize as initialize_demo_storage
from .demo_data.employee_directory import mock_employee_sources
from .persistence.database import initialize as initialize_application_storage

# Route and service factories obtain this module namespace on every call. Publish
# the original objects once so existing patch("app.main.<name>") call sites retain
# object identity and remain live for extracted implementations.
globals().update(RUNTIME_DEPENDENCIES)


def _application_dependencies() -> ApplicationDependencies:
    return ApplicationDependencies(
        initialize_databases=(
            initialize_demo_storage
            if get_settings().enterprise_data_provider == "synthetic"
            else initialize_application_storage
        ),
        recover_interrupted_executions=recover_interrupted_executions,
        ensure_model_catalog=ensure_model_catalog,
        to_thread=asyncio.to_thread,
        initialize_result_storage=initialize_result_storage,
        resume_shared_documents=resume_shared_documents,
    )


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    async with lifespan_for(_application_dependencies())(app_instance):
        yield


_FRONTEND_STATIC_DIR = frontend_static_directory(PROJECT_DIR)
app = create_application(
    lifespan=lifespan,
    project_dir=PROJECT_DIR,
    frontend_static_dir=_FRONTEND_STATIC_DIR,
    principal_context_middleware=partial(
        PrincipalContextMiddleware, employee_access=partial(employee_access, sources_factory=mock_employee_sources)
    ),
    request_audit_middleware=RequestAuditMiddleware,
)
if os.environ.get("FAB_ISOLATED_MODE") in {"preview", "ldap-test"}:
    from .demo_data.isolated_network import restrict_outbound

    restrict_outbound()
if (os.environ.get("FAB_PREVIEW_MODE") == "1" and os.environ.get("FAB_ISOLATED_MODE") == "preview"
        and get_settings().employee_login_mode == "local_mock"):
    # The isolated launcher provides a one-time ticket through its child
    # environment only.  Regular instances never create preview sources.
    from .demo_data.preview import preview_employee_sources

    app.state.preview_sources = preview_employee_sources()
app.add_exception_handler(LoginProblem, handle_access_problem)


def error_payload(
    error_code: str, detail: str, retryable: bool = False, **extra
) -> dict:
    return _error_payload(
        error_code,
        detail,
        retryable,
        deps=ErrorDependencies(current_request_id=current_request_id, emit=emit),
        **extra,
    )


handle_http_error, handle_validation_error, handle_unexpected_error = _error_handlers(
    ErrorDependencies(current_request_id=lambda: current_request_id(), emit=lambda *a, **kw: emit(*a, **kw))
)
app.add_exception_handler(HTTPException, handle_http_error)
app.add_exception_handler(RequestValidationError, handle_validation_error)
app.add_exception_handler(Exception, handle_unexpected_error)


def _authentication_dependencies():
    return AuthenticationDependencies(get_settings, current_principal, http_problem, secrets.compare_digest)


def current_document_user(authorization: Annotated[str | None, Header()] = None) -> str:
    return _current_document_user(authorization, deps=_authentication_dependencies())


def current_admin() -> str:
    return _current_admin(deps=_authentication_dependencies())


def document_problem(exc: DocumentError) -> HTTPException:
    return _document_problem(exc)


def platform_admin(actor: Annotated[str, Depends(current_admin)]) -> str:
    current_principal().management.require_super()
    return actor


_VERSIONED_PAGE_TEMPLATES = {
    page: _FRONTEND_STATIC_DIR / f"{page}.html" for page in ("index", "admin")
} if _FRONTEND_STATIC_DIR is not None else {}


def _router_namespace():
    """Expose the live main namespace to extracted routes for patch compatibility."""
    return globals()


def _include_domain_router(router) -> None:
    """Include a router while retaining legacy concrete ``app.routes`` inspection."""
    before_count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[before_count:]
    if len(added) == 1 and not hasattr(added[0], "path"):
        app.router.routes[before_count:] = router.routes


def _publish_bundle(bundle) -> None:
    """Publish exact RouterBundle exports as ``app.main`` compatibility aliases."""
    globals().update(bundle.exports)


def _register_bundles(*bundles) -> None:
    for bundle in bundles:
        _include_domain_router(bundle.router)
        _publish_bundle(bundle)


_system_routes = system_router.create_router(_router_namespace)
_enterprise_routes = enterprise_router.create_router(_router_namespace)
_model_routes = models_router.create_router(_router_namespace)
_admin_routes = admin_router.create_router(_router_namespace, platform_admin)
_report_routes = reports_router.create_router(_router_namespace)
_report_directory_routes = create_report_directory_router(current_admin)
_shared_document_routes = create_shared_documents_router(_router_namespace, current_document_user, current_admin)
_knowledge_routes = knowledge_router.create_router(
    _router_namespace, current_document_user
)
_lot_commonality_routes = lot_commonality_router.create_router(_router_namespace)

_include_domain_router(create_employee_login_router(_FRONTEND_STATIC_DIR))
_include_domain_router(create_employee_permissions_router(current_admin))
_include_domain_router(create_knowledge_portal_router(current_admin))
_include_domain_router(create_chat_images_router())
_include_domain_router(create_board_router())
_register_bundles(
    _system_routes,
    _enterprise_routes,
    _model_routes,
    _admin_routes,
    _report_routes,
    _report_directory_routes,
    create_capability_directory_router(current_admin),
    _shared_document_routes,
    _knowledge_routes,
    _lot_commonality_routes,
)


_chat_service = ChatService(_router_namespace, LiveHistoryReader(_router_namespace))
_chat_stream_service = ChatStreamService(_router_namespace)
_chat_routes = chat_router.create_router(_router_namespace)
_include_domain_router(_chat_routes.router)
_publish_bundle(_chat_routes)
_prepare_chat = _chat_service.prepare_chat
_validate_chat_model_capabilities = _chat_service.validate_chat_model_capabilities
_model_status_error = _chat_service.model_status_error
_stream_line = _chat_stream_service.stream_line


_session_routes = sessions_router.create_router(_router_namespace)
_include_domain_router(_session_routes.router)
_publish_bundle(_session_routes)


_monitor_routes = monitor_router.create_router(_router_namespace, platform_admin)
_include_domain_router(_monitor_routes.router)
_publish_bundle(_monitor_routes)
