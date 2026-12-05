"""Server-side employee admission. The personnel table supplies no credentials."""

from __future__ import annotations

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


def login_required() -> LoginProblem:
    return LoginProblem(401, "EMPLOYEE_LOGIN_REQUIRED", "请重新登录值班工作台")


def admitted_department(rows) -> str:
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
    if department not in OPEN_DEPARTMENTS:
        raise LoginProblem(
            403, "EMPLOYEE_DEPARTMENT_CLOSED", "该主部门尚未开放值班工作台"
        )
    return department


@dataclass(frozen=True)
class EmployeeSources:
    # Password verifier returns its authenticated ID_NO, or None on mismatch.
    verify: Callable[[str, str], str | None]
    department: Callable[[str], str]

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
