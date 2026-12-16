"""Employee sign-in and the HTTP boundary for full and isolated preview sessions."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.concurrency import run_in_threadpool

from ..core.employee_directory import (
    OPEN_DEPARTMENTS,
    LoginProblem,
    configured_sources,
    require_department_access,
)
from ..core.identity import (
    Principal,
    current_principal,
    live_identity,
    reset_principal,
    set_principal,
)
from ..core.identity_contracts import IdentityClaims
from ..persistence.employee_access import EmployeeAccess
from ..persistence.employee_sessions import SESSION_SECONDS, EmployeeSessions
from ..telemetry.audit import current_request_id

COOKIE = "fab_employee_session"
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_IDENTITY_HEADERS = {
    "x-user-id",
    "x-id-no",
    "x-tenant-id",
    "x-role",
    "x-roles",
    "x-department",
    "x-departments",
    "x-module",
    "x-modules",
}
_PUBLIC = {"/login", "/api/auth/login", "/api/auth/logout"}


def _problem(error: LoginProblem) -> JSONResponse:
    return JSONResponse(
        {
            "error_code": error.code,
            "detail": error.detail,
            "retryable": error.status == 503,
            "request_id": current_request_id() or "",
        },
        status_code=error.status,
        headers={"Cache-Control": "no-store"},
    )


async def handle_access_problem(request: Request, error: LoginProblem):
    return _problem(error)


def _check_request(request: Request, settings) -> None:
    mock = settings.employee_login_mode == "local_mock"
    if (not mock and settings.employee_login_mode != "verified") or (mock and settings.require_verified_identity):
        raise LoginProblem(503, "EMPLOYEE_LOGIN_CONFIGURATION", "工号登录配置不可用，请联系管理员")
    if (mock or os.getenv("FAB_ISOLATED_MODE") == "ldap-test") and (
        not request.client
        or request.client.host not in _LOOPBACK
        or request.url.hostname not in _LOOPBACK
        or any(key == "forwarded" or key.startswith("x-forwarded-") for key in request.headers)
    ):
        raise LoginProblem(403, "EMPLOYEE_MOCK_LOCAL_ONLY", "模拟登录仅供本机访问")
    if _IDENTITY_HEADERS.intersection(request.headers):
        raise LoginProblem(
            403, "CLIENT_IDENTITY_REJECTED", "不能通过请求头声明工号、角色或部门"
        )
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = f"{request.url.scheme}://{request.url.netloc}"
        if request.headers.getlist("origin") != [origin]:
            raise LoginProblem(403, "REQUEST_ORIGIN_REJECTED", "请求来源校验失败")


async def employee_access(app, scope, receive, send, settings, *, sources_factory):
    request = Request(scope)
    path = scope["path"]
    try:
        _check_request(request, settings)
    except LoginProblem as error:
        await _problem(error)(scope, receive, send)
        return
    if path in {"/static/index.html", "/static/admin.html"}:
        await RedirectResponse("/" if path.endswith("/index.html") else "/admin", 303)(
            scope, receive, send
        )
        return
    if path.startswith("/static/") or path == "/favicon.ico":
        await app(scope, receive, send)
        return
    preview = getattr(request.app.state, "preview_sources", None)
    verified = settings.employee_login_mode == "verified"
    try:
        sources = await run_in_threadpool(configured_sources) if verified else preview or sources_factory()
    except LoginProblem as error:
        await _problem(error)(scope, receive, send)
        return
    request.state.employee_sources = sources
    request.state.preview = preview is not None and not verified
    request.state.employee_mode = settings.employee_login_mode
    realm = "verified:" if verified else ""
    cookie_name = "fab_verified_session" if verified else COOKIE
    if request.state.preview:
        # A retained preview database may keep old rows, but a new launcher
        # nonce gives every process its own session-hash realm.
        realm = "preview:" + os.environ["FAB_PREVIEW_READY_NONCE"] + ":"
        cookie_name = "fab_preview_" + settings.enterprise_default_tenant_id
    request.state.cookie_name = cookie_name
    sessions = EmployeeSessions(
        settings.agent_database_path, settings.enterprise_default_tenant_id, realm=realm
    )
    request.state.employee_sessions = sessions
    access = EmployeeAccess(sessions.path, sessions.tenant)
    request.state.employee_access = access
    request.state.initial_super_admin_id = settings.initial_super_admin_id
    if path in _PUBLIC:
        await app(scope, receive, send)
        return
    cookie = request.cookies.get(request.state.cookie_name, "")

    def resolve():
        employee_id, department = sessions.resolve(cookie, request.state.employee_sources.department)
        management, support = access.rights(employee_id)
        try:
            require_department_access(department, management.role)
        except LoginProblem:
            sessions.revoke(cookie)
            raise
        if management.role == "super_admin":
            modules = tuple(sorted(OPEN_DEPARTMENTS, key=lambda d: (d != department, d)))
        else:
            modules = (department,)
        # Re-read the duty assignment even when the session's directory cache is fresh.
        jobs = sources.duty_roles(employee_id, department)
        claims = IdentityClaims(
            sessions.tenant, employee_id, roles=("analyst", *(jobs or ())),
            authentication_scheme="verified", modules=modules,
        )
        return replace(
            Principal.from_claims(claims),
            support_departments=support,
            management=management,
            main_department=department,
            duty_department=("PH" if request.state.preview else department) if jobs else None,
            isolated_preview=request.state.preview,
            duty_lookup_failed=jobs is None,
        )

    try:
        principal = await run_in_threadpool(resolve)
        request.state.employee_id = principal.user_id
        if (path == "/admin" or path.startswith("/api/admin/")) and principal.management.role == "engineer":
            raise LoginProblem(403, "ADMIN_ACCESS_DENIED", "当前工号没有平台管理权限")
    except LoginProblem as error:
        if error.code == "EMPLOYEE_LOGIN_REQUIRED" and path in {"/", "/admin"}:
            response = RedirectResponse(
                "/login", 303, headers={"Cache-Control": "no-store"}
            )
        else:
            response = _problem(error)
        await response(scope, receive, send)
        return
    token = set_principal(principal)
    try:
        from ..bootstrap.conversation_access import employee_request

        with live_identity(resolve), employee_request():
            await app(scope, receive, send)
    finally:
        reset_principal(token)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_no: str = Field(max_length=64)
    password: SecretStr = Field(max_length=1024)


def create_router(frontend: Path | None) -> APIRouter:
    router = APIRouter()

    def require_mode(request: Request) -> None:
        if not hasattr(request.state, "employee_sessions"):
            raise HTTPException(404)

    @router.get("/login", include_in_schema=False)
    def login_page(request: Request):
        require_mode(request)
        if frontend is None or not (frontend / "login.html").is_file():
            raise HTTPException(404, "Frontend is not installed")
        mode = "preview" if request.state.preview else request.state.employee_mode
        label = {
            "preview": "本机演示 · 请使用启动器打开的一次性入口，失效后重新启动快速体验。",
            "local_mock": "本机模拟环境，请使用模拟工号和测试密码。",
            "verified": ("本机 LDAPS 验证 · 仅使用本次生成的模拟账号和密码。"
                         if os.getenv("FAB_ISOLATED_MODE") == "ldap-test" else "请使用本人的公司账号和密码。"),
        }[mode]
        page = (frontend / "login.html").read_text(encoding="utf-8")
        headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        if request.state.preview:
            headers["X-FAB-Preview-Nonce"] = os.environ.get("FAB_PREVIEW_READY_NONCE", "")
        return HTMLResponse(
            page.replace("__LOGIN_MODE__", mode).replace("__LOGIN_HINT__", label),
            headers=headers,
        )

    @router.post("/api/auth/login")
    def login(credentials: Credentials, request: Request):
        require_mode(request)
        sources = request.state.employee_sources
        sessions = request.state.employee_sessions
        try:
            employee_id = sources.authenticate(
                credentials.id_no, credentials.password.get_secret_value()
            )
            checked_at = sessions.clock()
            department = sources.department(employee_id)
            request.state.employee_access.admit_login(
                employee_id, department, request.state.initial_super_admin_id
            )
            cookie = sessions.issue(
                employee_id, department, checked_at, request.cookies.get(request.state.cookie_name, "")
            )
        except LoginProblem as error:
            return _problem(error)
        request.state.employee_id = employee_id
        profile = {"id_no": employee_id, "main_department": department}
        if sources.lookup_name:
            profile["display_name"] = sources.display_name(employee_id)
        response = JSONResponse(
            profile,
            headers={"Cache-Control": "no-store"},
        )
        response.set_cookie(
            request.state.cookie_name,
            cookie,
            max_age=SESSION_SECONDS,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            path="/",
        )
        return response

    @router.get("/api/auth/me")
    def me(request: Request):
        require_mode(request)
        principal = current_principal()
        return JSONResponse(
            {"id_no": principal.user_id, "main_department": principal.main_department},
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/auth/logout", status_code=204)
    def logout(request: Request):
        require_mode(request)
        request.state.employee_sessions.revoke(request.cookies.get(request.state.cookie_name, ""))
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.delete_cookie(
            request.state.cookie_name,
            path="/",
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
        )
        return response

    return router
