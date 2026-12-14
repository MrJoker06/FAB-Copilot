"""Server-side employee admission. The personnel table supplies no credentials."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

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

    def display_name(self, employee_id: str) -> str | None:
        """Optional presentation data, resolved only for the signed-in employee."""
        if self.lookup_name is None:
            return None
        try:
            name = self.lookup_name(employee_id)
        except Exception:
            logging.getLogger(__name__).warning("Employee display name lookup unavailable")
            return None
        if isinstance(name, str) and name.strip():
            return name.strip()
        return None

    def authenticate(self, submitted_id: str, password: str) -> str:
        mismatch = LoginProblem(401, "EMPLOYEE_CREDENTIALS_INVALID", "工号或密码不正确")
        if not valid_identifier(submitted_id) or not password:
            raise mismatch
        try:
            verified_id = self.verify(submitted_id, password)
        except Exception:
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
