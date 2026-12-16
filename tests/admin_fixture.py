"""Only for isolated pre-employee HTTP fixture contracts, never production authentication."""

import os
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from fastapi import Header, HTTPException
from fastapi.routing import APIRoute, request_response


@contextmanager
def isolated_legacy_admin():
    from app.main import app, current_admin, platform_admin

    def fixture(authorization: str | None = Header(default=None)):
        expected = os.getenv("FAB_ADMIN_API_TOKEN")
        if not expected:
            raise HTTPException(503)
        if authorization != f"Bearer {expected}":
            raise HTTPException(401)
        return "administrator"

    with ExitStack() as stack, patch.dict(
        app.dependency_overrides, {current_admin: fixture, platform_admin: fixture}
    ):
        # Concrete routes exposed by the compatibility router may lack the app's
        # override provider. Rebind only in this isolated fixture, then restore.
        for route in app.routes:
            if not isinstance(route, APIRoute) or route.dependency_overrides_provider is app:
                continue
            if not any(d.call in (current_admin, platform_admin) for d in route.dependant.dependencies):
                continue
            stack.enter_context(patch.object(route, "dependency_overrides_provider", app))
            stack.enter_context(patch.object(route, "app", request_response(route.get_route_handler())))
        yield
