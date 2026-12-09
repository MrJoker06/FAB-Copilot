"""Employee sign-in and the HTTP boundary for the explicitly local employee mode."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.concurrency import run_in_threadpool

from ..core.employee_directory import OPEN_DEPARTMENTS, LoginProblem, require_department_access
from ..core.identity import Principal, current_principal, live_identity, reset_principal, set_principal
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
    if (
        settings.employee_login_mode != "local_mock"
        or settings.require_verified_identity
    ):
        raise LoginProblem(
            503, "EMPLOYEE_LOGIN_CONFIGURATION", "工号登录配置不可用，请联系管理员"
        )
    if (
        not request.client
        or request.client.host not in _LOOPBACK
        or request.url.hostname not in _LOOPBACK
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
    request.state.employee_sources = sources_factory()
    sessions = EmployeeSessions(
        settings.agent_database_path, settings.enterprise_default_tenant_id
    )
    request.state.employee_sessions = sessions
    access = EmployeeAccess(sessions.path, sessions.tenant)
    request.state.employee_access = access
    request.state.initial_super_admin_id = settings.initial_super_admin_id
    if path in _PUBLIC:
        await app(scope, receive, send)
        return
    cookie = request.cookies.get(COOKIE, "")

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
        claims = IdentityClaims(sessions.tenant, employee_id, authentication_scheme="verified", modules=modules)
        return replace(
            Principal.from_claims(claims),
            support_departments=support,
            management=management,
            main_department=department,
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
        return FileResponse(
            frontend / "login.html", headers={"Cache-Control": "no-store"}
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
                employee_id, department, checked_at, request.cookies.get(COOKIE, "")
            )
        except LoginProblem as error:
            return _problem(error)
        request.state.employee_id = employee_id
        response = JSONResponse(
            {"id_no": employee_id, "main_department": department},
            headers={"Cache-Control": "no-store"},
        )
        response.set_cookie(
            COOKIE,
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
        request.state.employee_sessions.revoke(request.cookies.get(COOKIE, ""))
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.delete_cookie(
            COOKIE,
            path="/",
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
        )
        return response

    return router
