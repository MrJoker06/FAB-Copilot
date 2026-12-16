from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Annotated, Callable

from fastapi import Header, HTTPException


@dataclass(frozen=True)
class AuthenticationDependencies:
    get_settings: Callable
    current_principal: Callable
    http_problem: Callable
    compare_digest: Callable[[str, str], bool] = secrets.compare_digest


def current_document_user(authorization: Annotated[str | None, Header()] = None, *, deps: AuthenticationDependencies) -> str:
    configured_token = deps.get_settings().personal_knowledge_api_token
    if configured_token:
        scheme, _, provided_token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not deps.compare_digest(provided_token, configured_token):
            raise HTTPException(status_code=401, detail={"error_code": "AUTHENTICATION_REQUIRED", "message": "资料访问令牌无效", "retryable": False}, headers={"WWW-Authenticate": "Bearer"})
    return deps.current_principal().knowledge_owner_id


def current_admin(*, deps: AuthenticationDependencies) -> str:
    principal = deps.current_principal()
    management = getattr(principal, "management", None)
    if principal.authentication_scheme != "verified" or management is None:
        raise deps.http_problem(401, "ADMIN_AUTHENTICATION_REQUIRED", "请使用员工账号登录")
    if management.role not in {"admin", "super_admin"}:
        raise deps.http_problem(403, "ADMIN_ACCESS_DENIED", "当前工号没有平台管理权限")
    return principal.user_id
