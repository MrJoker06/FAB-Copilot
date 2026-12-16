"""One governed browser entry. Service credentials and Tool permissions are separate."""
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..core.employee_directory import OPEN_DEPARTMENTS
from ..core.identity import current_principal
from ..core.settings import get_settings

_LOCK = threading.Lock()


class Portal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    revision: int = Field(default=0, ge=0)
    title: str = Field(default="公司知识库", min_length=1, max_length=60)
    url: str = Field(default="", max_length=2048)
    open_url: str = Field(default="", max_length=2048)
    mode: Literal["iframe", "link"] = "iframe"
    enabled: bool = False
    departments: list[str] = Field(default_factory=list, max_length=len(OPEN_DEPARTMENTS))


def _origin(value):
    parts = urlsplit(value)
    if (not parts.hostname or not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]+)?", parts.netloc)
            or re.search(r"[\s\\\x00-\x1f]", value) or parts.query or parts.fragment
            or parts.scheme not in ("http", "https") or parts.port == 0):
        raise ValueError("Invalid portal URL")
    return f"{parts.scheme}://{parts.netloc.lower()}"


def _check(config):
    allowed = {entry.strip().lower().rstrip("/") for entry in
               os.getenv("FAB_KNOWLEDGE_PORTAL_ORIGINS", "").split(",") if entry.strip()}
    if config.enabled and (not config.url or not config.departments):
        raise ValueError("Missing destination")
    if len(config.departments) != len(set(config.departments)) or set(config.departments) - OPEN_DEPARTMENTS:
        raise ValueError("Invalid department")
    for value in (config.url, config.open_url):
        if value and _origin(value) not in allowed:
            raise ValueError("Untrusted destination")


def _path():
    return Path(get_settings().agent_database_path).parent / "knowledge-portal.json"


def _read():
    try:
        return Portal.model_validate_json(_path().read_bytes())
    except FileNotFoundError:
        return Portal()
    except (OSError, ValidationError):
        raise HTTPException(503, "知识系统入口配置不可读") from None


def _save(value):
    target = _path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False,
                                     encoding="utf-8", newline="\n") as tmp:
        temp = Path(tmp.name)
        tmp.write(value.model_dump_json(indent=2) + "\n")
    try:
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _employee():
    principal = current_principal()
    if (principal.authentication_scheme != "verified"
            or principal.tenant_id != get_settings().enterprise_default_tenant_id):
        return None
    return principal


def _manager():
    principal = _employee()
    if not principal or not principal.management:
        raise HTTPException(403, "须以实名管理员登录")
    principal.management.require(())
    return principal.management


def _management_view(value, scope):
    can_edit = scope.role == "super_admin"
    allowed = OPEN_DEPARTMENTS if can_edit else set(scope.departments) & OPEN_DEPARTMENTS
    data = value.model_dump()
    data["departments"] = sorted(allowed.intersection(value.departments))
    if not can_edit:
        data.pop("url")
        data.pop("open_url")
    return {"config": data, "can_edit_address": can_edit, "options": sorted(allowed)}


def create_router(current_admin):
    router = APIRouter()

    @router.get("/api/knowledge/portal")
    def portal():
        principal = _employee()
        if not principal:
            return {"enabled": False}
        config = _read()
        if not config.enabled or not set(config.departments).intersection(principal.modules):
            return {"enabled": False}
        try:
            _check(config)
        except ValueError:
            raise HTTPException(503, "知识系统地址未获部署授权") from None
        return config.model_dump(exclude={"departments", "revision"})

    @router.get("/api/admin/knowledge-portal", dependencies=[Depends(current_admin)])
    def read():
        return _management_view(_read(), _manager())

    @router.put("/api/admin/knowledge-portal", dependencies=[Depends(current_admin)])
    def update(body: Portal):
        scope = _manager()
        with _LOCK:
            old = _read()
            if body.revision != old.revision:
                raise HTTPException(409, "设置已更新，请刷新后再保存")
            if scope.role != "super_admin":
                if (body.model_fields_set - {"revision", "departments"} or not old.url
                        or "departments" not in body.model_fields_set):
                    raise HTTPException(403, "仅可调整已有入口的管辖部门")
                scope.require(body.departments)
                retained = set(old.departments) - set(scope.departments)
                body = old.model_copy(update={"departments": sorted(retained.union(body.departments))})
            try:
                _check(body)
            except ValueError:
                raise HTTPException(422, "请核对可见部门与已登记的网页地址，地址不可包含查询参数或凭据") from None
            body.revision += 1
            _save(body)
            return _management_view(body, scope)

    return router
