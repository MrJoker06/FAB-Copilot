"""Server-side employee admission. The personnel table supplies no credentials."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from importlib.metadata import entry_points

from .identity_contracts import valid_identifier

OPEN_DEPARTMENTS = frozenset({"EPI", "PH", "ET", "TF", "DF", "WET", "CP"})


class LoginProblem(Exception):
    def __init__(self, status: int, code: str, detail: str):
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ManagementScope:
    role: str = "engineer"
    departments: tuple[str, ...] = ()

    def covers(self, departments) -> bool:
        return self.role == "super_admin" or (
            self.role == "admin" and bool(self.departments)
            and set(departments).issubset(self.departments)
        )

    def require(self, departments) -> None:
        if not self.covers(departments):
            raise LoginProblem(403, "ADMIN_SCOPE_DENIED", "操作涉及管辖范围以外的部门")

    def require_super(self) -> None:
        if self.role != "super_admin":
            raise LoginProblem(403, "SUPER_ADMIN_REQUIRED", "此操作需要超级管理员权限")


def access_departments(access):
    """The common area affects every open department, including on removal."""
    if access is None:
        return OPEN_DEPARTMENTS
    return frozenset((access["owner"], *access["readers"]))


def login_required() -> LoginProblem:
    return LoginProblem(401, "EMPLOYEE_LOGIN_REQUIRED", "请重新登录值班工作台")


def personnel_department(rows) -> str:
    if not rows:
        raise LoginProblem(
            403, "EMPLOYEE_NOT_LISTED", "人员表未匹配到该工号，请联系管理员核对"
        )
    if len(rows) != 1:
        raise LoginProblem(
            403, "EMPLOYEE_DIRECTORY_CONFLICT", "工号对应多条人员记录，请联系管理员核对"
        )
    value = rows[0][0]
    department = value.strip().upper() if isinstance(value, str) else ""
    if not department:
        raise LoginProblem(
            403, "EMPLOYEE_DEPARTMENT_MISSING", "人员表缺少主部门，请联系管理员核对"
        )
    return department


def require_department_access(department: str, role: str = "engineer") -> None:
    if department not in OPEN_DEPARTMENTS and role != "super_admin":
        raise LoginProblem(
            403, "EMPLOYEE_DEPARTMENT_CLOSED", "该主部门尚未开放值班工作台"
        )


@dataclass(frozen=True)
class EmployeeSources:
    # Password verifier returns its authenticated ID_NO, or None on mismatch.
    verify: Callable[[str, str], str | None]
    department: Callable[[str], str]
    lookup_name: Callable[[str], str | None] | None = None

    # The duty view can restrict the employee, never extend directory membership.
    shift_roles: Callable[[str, str], tuple[str, ...]] | None = None
    check_ready: Callable[[], bool] | None = None

    def duty_roles(self, employee_id: str, department: str) -> tuple[str, ...] | None:
        """An empty assignment differs from a failed lookup. Neither grants access."""
        try:
            jobs = self.shift_roles(employee_id, department) if self.shift_roles else ()
            if not isinstance(jobs, tuple) or not set(jobs) <= {"PE", "EE"}:
                raise ValueError
            return tuple(dict.fromkeys(jobs))
        except Exception:  # noqa: BLE001 - third-party duty providers must fail closed without logging their payloads
            logging.getLogger(__name__).warning("Employee duty assignment unavailable")
            return None

    def display_name(self, employee_id: str) -> str | None:
        """Optional presentation data, resolved only for the signed-in employee."""
        if self.lookup_name is None:
            return None
        try:
            name = self.lookup_name(employee_id)
        except Exception:  # noqa: BLE001 - optional provider output must not expose personnel data in logs
            logging.getLogger(__name__).warning("Employee display name lookup unavailable")
            return None
        if isinstance(name, str) and name.strip():
            return name.strip()
        return None

    def authenticate(self, submitted_id: str, password: str) -> str:
        mismatch = LoginProblem(401, "EMPLOYEE_CREDENTIALS_INVALID", "工号或密码不正确")
        if not valid_identifier(submitted_id) or not password.strip():
            raise mismatch
        try:
            verified_id = self.verify(submitted_id, password)
        except Exception:  # noqa: BLE001 - never propagate a verifier's credential-bearing exception
            raise LoginProblem(
                503, "EMPLOYEE_AUTH_UNAVAILABLE", "账号认证暂不可用，请稍后重试"
            ) from None
        if verified_id is None:
            raise mismatch
        if not valid_identifier(verified_id):
            raise LoginProblem(
                503, "EMPLOYEE_AUTH_UNAVAILABLE", "认证服务返回的工号无效，请联系管理员"
            )
        return verified_id


@lru_cache(maxsize=1)
def verified_sources(name: str) -> EmployeeSources:
    """Resolve one operator-installed verifier and personnel reader. Never use demo as fallback."""
    try:
        if not valid_identifier(name) or name.lower() in {"off", "demo", "local_mock"}:
            raise ValueError
        if name == "ldap":
            from .ldap_directory import Directory

            directory = Directory()
            sources = EmployeeSources(
                directory.verify, directory.department, directory.display_name,
                directory.duties if directory.job else None, directory.ready,
            )
        else:
            (provider,) = entry_points(group="fab_agent.employee_sources", name=name)
            if provider.module.startswith("app.demo_data"):
                raise ValueError
            sources = provider.load()()
        if not isinstance(sources, EmployeeSources) or not all(
            callable(item) for item in (sources.verify, sources.department, sources.check_ready)
        ) or any(item is not None and not callable(item) for item in (sources.lookup_name, sources.shift_roles)):
            raise ValueError
        if getattr(sources.verify, "__module__", "").startswith("app.demo_data") or sources.check_ready() is not True:
            raise ValueError
        return sources
    except Exception:  # noqa: BLE001 - installed providers can raise vendor-specific configuration errors
        raise LoginProblem(503, "EMPLOYEE_AUTH_UNAVAILABLE", "正式认证或人员源未就绪，请检查 FAB_EMPLOYEE_PROVIDER") from None


def configured_sources() -> EmployeeSources:
    return verified_sources(os.getenv("FAB_EMPLOYEE_PROVIDER", "").strip())
