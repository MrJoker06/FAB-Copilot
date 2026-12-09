"""Platform-managed registration of installed tools and standard Skill packages."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.bootstrap import capability_catalog as catalog
from app.bootstrap import skill_imports
from app.core.employee_directory import OPEN_DEPARTMENTS, LoginProblem
from app.core.identity import current_principal, refresh_principal
from app.skills.contracts import SkillPackageError
from app.skills.import_package import UPLOAD_LIMIT, read_upload
from app.skills.resources import read_resource_text

from .employee_permissions import resource_admin
from .routers.runtime import RouterBundle
from .schemas import FolderAccess


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access: FolderAccess | None
    groups: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=50
    )
    enabled: bool


def create_router(current_admin):
    router = APIRouter()

    @router.get("/api/admin/capabilities")
    def manage(_: Annotated[str, Depends(current_admin)]):
        manager = resource_admin()
        allowed = sorted(
            d for d in OPEN_DEPARTMENTS if manager is None or manager.scope.covers([d])
        )
        return {
            "items": catalog.directory(
                current_principal(), admin=True, manager=manager
            ),
            "departments": allowed,
        }

    @router.get("/api/admin/capabilities/preview")
    def preview(department: str, _: Annotated[str, Depends(current_admin)]):
        manager = resource_admin()
        if manager:
            manager.scope.require([department])
        if department not in OPEN_DEPARTMENTS:
            raise LoginProblem(422, "DEPARTMENT_NOT_OPEN", "请选择已开放的部门")
        return {
            "department": department,
            "items": catalog.directory(
                current_principal(), departments=[department], preview=True
            ),
        }

    @router.put("/api/admin/capabilities/{kind}/{name}")
    def register(
        kind: Literal["tool", "skill"],
        name: str,
        body: Registration,
        _: Annotated[str, Depends(current_admin)],
    ):
        installed = catalog.inventory().get((kind, name))
        if installed is None:
            raise HTTPException(404, "找不到已部署的工具或技能")
        if body.enabled and installed.get("availability_issue"):
            raise HTTPException(409, "技能包校验失败或当前版本未发布，无法启用")
        catalog.save(kind, name, body.model_dump(), manager=resource_admin())
        return {"registered": True}

    @router.post("/api/admin/skill-imports")
    async def stage(
        request: Request,
        filename: Annotated[str, Query(max_length=180)],
        _: Annotated[str, Depends(current_admin)],
    ):
        resource_admin()
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > UPLOAD_LIMIT:
                raise LoginProblem(
                    413, "SKILL_IMPORT_TOO_LARGE", "文件超过技能导入大小上限。"
                )
            data.extend(chunk)
        try:
            package = await run_in_threadpool(read_upload, filename, bytes(data))
        except SkillPackageError as exc:
            raise LoginProblem(
                422, "SKILL_IMPORT_INVALID", f"技能文件校验失败（{exc.code}）。{exc}"
            ) from None
        principal = refresh_principal()
        return await run_in_threadpool(
            skill_imports.stage, package, principal, resource_admin(principal)
        )

    @router.delete("/api/admin/skill-imports/{key}")
    def discard(key: str, _: Annotated[str, Depends(current_admin)]):
        resource_admin()
        skill_imports.discard(key, current_principal())
        return {"discarded": True}

    @router.post("/api/admin/skill-imports/{key}/publish")
    def publish(
        key: str, body: Registration, _: Annotated[str, Depends(current_admin)]
    ):
        return skill_imports.publish(
            key, current_principal(), body.model_dump(), resource_admin()
        )

    def scope(user, department):
        available = list(dict.fromkeys(catalog.capability_departments(user)))
        if department == "all":
            return available
        if department == "home":
            if user.main_department is not None:
                return [user.main_department] if user.main_department in user.modules else []
            return list(user.modules[:1])
        if department not in available:
            raise LoginProblem(403, "QUERY_SCOPE_DENIED", "该部门不在当前业务权限内。")
        return [department]

    @router.get("/api/capabilities")
    def visible(request: Request, department: str = "all"):
        user = current_principal()
        profile = None
        if hasattr(request.state, "employee_access"):
            profile = request.state.employee_access.profile(
                user.user_id, user.main_department
            )
        return {
            "items": catalog.directory(user, departments=scope(user, department)),
            "departments": list(dict.fromkeys(catalog.capability_departments(user))),
            "home": next(iter(scope(user, "home")), None),
            "as_of": profile["as_of"] if profile else None,
            "support": [
                {k: g[k] for k in ("department", "status", "starts_at", "ends_at")}
                for g in profile["support"]
            ]
            if profile
            else [],
        }

    @router.get("/api/capabilities/skill/{name}/resource")
    def read_resource(name: str, path: str, department: str = "all"):
        user = current_principal()
        rules = catalog.policies()
        visible = catalog.directory(
            user, departments=scope(user, department), rules=rules
        )
        entry = next(
            (i for i in visible if i["kind"] == "skill" and i["name"] == name), None
        )
        if (
            not entry
            or not entry["dependencies_ready"]
            or path not in entry.get("resources", ())
        ):
            raise HTTPException(404, "技能参考资料不可用")
        try:
            return {
                "path": path,
                "text": read_resource_text(catalog.skill_path(name, rules), path),
            }
        except (OSError, SkillPackageError):
            raise HTTPException(404, "技能参考资料不可用") from None

    return RouterBundle(router, {})
