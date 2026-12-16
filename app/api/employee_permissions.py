"""Personal permission summaries and scoped employee administration."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ..core.employee_directory import LoginProblem, require_department_access
from ..core.shift_schedule import allowed_roles
from ..core.identity import current_principal
from ..core.identity_contracts import IDENTITY_PATTERN
from ..persistence.employee_access import ResourceAdministration


EmployeeID = Annotated[str, Path(pattern=IDENTITY_PATTERN.pattern, max_length=64)]


def resource_admin(user=None):
    if user is None:
        user = current_principal()
    if user.management is None:
        return None  # Only isolated route fixtures may lack an employee management scope.
    user.management.require(())
    return ResourceAdministration(user.user_id, user.tenant_id, user.management)


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["engineer", "admin", "super_admin"]
    departments: list[str] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def scoped_admin_only(self):
        if self.role != "admin" and self.departments is not None:
            raise ValueError("仅普通管理员可指定管辖部门")
        return self


class SupportPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department: str = Field(min_length=1, max_length=64)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None


def create_router(current_admin):
    def personal_mode(request: Request):
        if not hasattr(request.state, "employee_access"):
            raise HTTPException(404)
        return request.state.employee_access

    router = APIRouter(dependencies=[Depends(personal_mode)])

    @router.get("/api/auth/permissions")
    def mine(request: Request):
        user = current_principal()
        profile = request.state.employee_access.profile(user.user_id, user.main_department)
        profile["display_name"] = request.state.employee_sources.display_name(user.user_id)
        profile["duty_roles"] = None if user.duty_lookup_failed else list(allowed_roles(user))
        return JSONResponse(
            profile,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/admin/employees/{id_no}")
    def lookup(
        id_no: EmployeeID,
        request: Request,
        actor: Annotated[str, Depends(current_admin)],
    ):
        current_principal().management.require(())
        department = request.state.employee_sources.department(id_no)
        return JSONResponse(
            request.state.employee_access.profile(id_no, department, manager=actor),
            headers={"Cache-Control": "no-store"},
        )

    @router.put("/api/admin/employees/{id_no}/role")
    def role(
        id_no: EmployeeID,
        body: RoleChange,
        request: Request,
        actor: Annotated[str, Depends(current_admin)],
    ):
        current_principal().management.require_super()
        if body.role != "engineer":
            department = request.state.employee_sources.department(id_no)
            require_department_access(department, body.role)
        return request.state.employee_access.set_role(
            actor, id_no, body.role, body.departments
        )

    @router.post("/api/admin/employees/{id_no}/support")
    def grant(
        id_no: EmployeeID,
        body: SupportPeriod,
        request: Request,
        actor: Annotated[str, Depends(current_admin)],
    ):
        current_principal().management.require({body.department})
        home = request.state.employee_sources.department(id_no)
        require_department_access(home)
        if home == body.department:
            raise LoginProblem(
                422, "SUPPORT_IS_HOME", "主部门由人员来源提供，无需支援授权"
            )
        return request.state.employee_access.grant(
            actor,
            id_no,
            body.department,
            body.starts_at.timestamp() if body.starts_at else None,
            body.ends_at.timestamp() if body.ends_at else None,
        )

    @router.delete("/api/admin/employees/{id_no}/support/{grant_id}")
    def revoke(
        id_no: EmployeeID,
        grant_id: int,
        request: Request,
        actor: Annotated[str, Depends(current_admin)],
    ):
        return request.state.employee_access.revoke(actor, id_no, grant_id)

    return router
