"""Editable report links for the duty workspace, independent of model state."""
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from ..core.identity import current_principal
from ..core.settings import PROJECT_DIR
from ..core.employee_directory import LoginProblem
from .employee_permissions import resource_admin
from .routers.runtime import RouterBundle
from .schemas import FolderAccess, ModulePreview

_LOCK = threading.RLock()


class ReportLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    title: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=2000)
    description: str = Field(default="", max_length=500)
    object: str = Field(default="", max_length=200)
    folder_id: str | None = Field(default=None, max_length=64)
    sort_order: int = Field(default=0, ge=0, le=100000)
    enabled: bool = True
    updated_at: str = Field(default="", max_length=40)

    @field_validator("title", "description", "object")
    @classmethod
    def clean_text(cls, value):
        cleaned = " ".join(value.split())
        if not cleaned and value and value.isspace():
            return ""
        return cleaned

    @field_validator("title")
    @classmethod
    def nonempty_title(cls, value):
        if not value:
            raise ValueError("报表名称不能为空")
        return value

    @field_validator("url")
    @classmethod
    def safe_url(cls, value):
        value = value.strip()
        if re.search(r"[\s\\]", value):
            raise ValueError("报表链接不能包含空白或反斜杠")
        if value.startswith("/") and not value.startswith("//"):
            return value
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError("请填写相对根路径或不含凭据的 HTTP(S) 链接")
        _ = parsed.port
        return value


class ReportFolder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=60)
    parent_id: str | None = Field(default=None, max_length=64)
    access: FolderAccess | None = None

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value):
        value = " ".join(value.split())
        if not value:
            raise ValueError("文件夹名称不能为空")
        return value


class ReportDirectory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(default=0, ge=0)
    folders: list[ReportFolder] = Field(default_factory=list, max_length=100)
    reports: list[ReportLink] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def valid_references(self):
        if len({item.id for item in self.reports}) != len(self.reports):
            raise ValueError("报表编号不能重复")
        folders = {folder.id: folder for folder in self.folders}
        if len(folders) != len(self.folders):
            raise ValueError("文件夹编号不能重复")
        siblings = set()
        for folder in self.folders:
            key = (folder.parent_id, folder.name)
            if key in siblings:
                raise ValueError("同级文件夹名称不能重复")
            siblings.add(key)
            visited = {folder.id}
            parent_id = folder.parent_id
            while parent_id is not None:
                if parent_id not in folders or parent_id in visited:
                    raise ValueError("文件夹上级不存在或形成循环")
                visited.add(parent_id)
                parent_id = folders[parent_id].parent_id
        if any(item.folder_id is not None and item.folder_id not in folders for item in self.reports):
            raise ValueError("报表所属文件夹不存在")
        return self


def directory_path() -> Path:
    configured = os.getenv("FAB_REPORT_DIRECTORY_PATH", "").strip()
    path = Path(configured) if configured else PROJECT_DIR / "runtime/local/report_directory.json"
    return path if path.is_absolute() else PROJECT_DIR / path


def _read_saved_directory():
    path = directory_path()
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
        history = payload.pop("access_audit", []) if isinstance(payload, dict) else []
        if not isinstance(history, list):
            raise ValueError("Invalid report access history")
        return ReportDirectory.model_validate(payload), history
    seed = PROJECT_DIR / "display_mock_data/catalog.json"
    items = json.loads(seed.read_text(encoding="utf-8")).get("reports", []) if seed.is_file() else []
    return ReportDirectory(reports=[ReportLink(**{key: item[key] for key in ("id", "title", "url", "description", "object", "updated_at") if key in item}, sort_order=index) for index, item in enumerate(items)]), []


def read_directory() -> ReportDirectory:
    directory, _ = _read_saved_directory()
    return directory


def _folder_paths(directory):
    folders = {f.id: f for f in directory.folders}
    paths = {None: ()}
    for folder in directory.folders:
        chain = []
        current = folder
        while current:
            chain.append(current)
            current = folders.get(current.parent_id)
        paths[folder.id] = tuple(reversed(chain))
    return paths


def _folder_rules(chain):
    rules = [f.access.model_dump() for f in chain if f.access is not None]
    return rules or [None]


def _managed_directory(directory, manager):
    if manager is None or manager.scope.role == "super_admin":
        return directory
    paths = _folder_paths(directory)
    manageable = {key for key, chain in paths.items() if all(manager.allows(rule) for rule in _folder_rules(chain))}
    # Include ancestors needed to display and round-trip an editable folder.
    ancestors = {f.id for key in manageable for f in paths[key]}
    return directory.model_copy(update={
        "folders": [f for f in directory.folders if f.id in ancestors],
        "reports": [r for r in directory.reports if r.folder_id in manageable],
    })


def _merge_managed_directory(previous, proposed, manager):
    view = _managed_directory(previous, manager)
    merged = proposed.model_dump()
    for field in ("folders", "reports"):
        visible = {item.id for item in getattr(view, field)}
        hidden = [item for item in getattr(previous, field) if item.id not in visible]
        supplied = {item.id for item in getattr(proposed, field)}
        if any(item.id in supplied for item in hidden):
            raise LoginProblem(403, "ADMIN_SCOPE_DENIED", "目录包含管辖范围以外的项目，请刷新")
        merged[field].extend(item.model_dump() for item in hidden)
    try:
        return ReportDirectory.model_validate(merged)
    except ValidationError:
        raise LoginProblem(409, "REPORT_DIRECTORY_CONFLICT", "变更与已保存的目录层级冲突，请刷新") from None


def _authorize_changes(previous, proposed, manager):
    def lineage(item, paths):
        if item is None:
            return ()
        return paths[item.id if isinstance(item, ReportFolder) else item.folder_id]

    def access_state(item, rules):
        if item is None:
            return None
        return {"rules": rules, "enabled": getattr(item, "enabled", True)}

    old_paths, new_paths = _folder_paths(previous), _folder_paths(proposed)
    events = []
    for field in ("folders", "reports"):
        old = {i.id: i for i in getattr(previous, field)}
        new = {i.id: i for i in getattr(proposed, field)}
        for key in sorted(old.keys() | new.keys()):
            before, after = old.get(key), new.get(key)
            old_chain, new_chain = lineage(before, old_paths), lineage(after, new_paths)
            if before == after and old_chain == new_chain:
                continue
            old_rules = _folder_rules(old_chain) if before else []
            new_rules = _folder_rules(new_chain) if after else []
            for rule in old_rules:
                manager.require(rule)
            for rule in new_rules:
                manager.validate_new(rule)
            old_state, new_state = access_state(before, old_rules), access_state(after, new_rules)
            if old_state != new_state:
                events.append(manager.event(f"{field}/{key}", old_state, new_state))
    return events


def save_directory(request: ReportDirectory, *, manager=None) -> ReportDirectory:
    with _LOCK:
        previous, history = _read_saved_directory()
        if previous.revision != request.revision:
            raise HTTPException(409, detail={"error_code": "REPORT_DIRECTORY_CONFLICT", "message": "目录已被更新，请刷新后重新编辑。", "retryable": False})
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # An older admin client may edit folder names without sending the policy.
        old_folders = {folder.id: folder for folder in previous.folders}
        for folder in request.folders:
            if folder.id in old_folders and "access" not in folder.model_fields_set:
                folder.access = old_folders[folder.id].access
        if manager:
            request = _merge_managed_directory(previous, request, manager)
            events = _authorize_changes(previous, request, manager)
        old = {item.id: item for item in previous.reports}
        for item in request.reports:
            before = old.get(item.id)
            item.updated_at = before.updated_at if before and before.model_dump(exclude={"updated_at"}) == item.model_dump(exclude={"updated_at"}) else now
        saved = request.model_copy(update={"revision": previous.revision + 1})
        path = directory_path()
        stored = saved.model_dump()
        if manager:
            history.extend(events)
        if history:
            stored["access_audit"] = history
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, raw = tempfile.mkstemp(prefix=".report-directory-", suffix=".tmp", dir=path.parent)
        temporary = Path(raw)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as target:
                target.write(json.dumps(stored, ensure_ascii=False, indent=2) + "\n")
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        return _managed_directory(saved, manager)


def visible_reports(directory: ReportDirectory, modules: set[str]) -> dict:
    folders = {folder.id: folder for folder in directory.folders}

    def visible(item: ReportLink) -> bool:
        folder_id = item.folder_id
        while folder_id is not None:
            folder = folders[folder_id]
            policy = folder.access
            if policy and policy.owner not in modules and modules.isdisjoint(policy.readers):
                return False
            folder_id = folder.parent_id
        return item.enabled

    items = sorted(filter(visible, directory.reports), key=lambda item: (item.sort_order, item.id))
    return {"revision": directory.revision, "reports": [item.model_dump(exclude={"folder_id", "sort_order", "enabled"}) for item in items]}


def create_router(current_admin) -> RouterBundle:
    router = APIRouter()

    def unavailable():
        return HTTPException(503, detail={"error_code": "REPORT_DIRECTORY_UNAVAILABLE", "message": "报表目录暂不可用，请联系管理员检查配置。", "retryable": True})

    def load_directory():
        try:
            return read_directory()
        except (OSError, ValueError):
            raise unavailable() from None

    @router.get("/api/reports/directory")
    def public_directory():
        # Demo identity headers cannot establish trusted module memberships.
        return visible_reports(load_directory(), set(current_principal().modules))

    @router.post("/api/admin/report-directory/preview")
    def preview_directory(request: ModulePreview, _: Annotated[str, Depends(current_admin)]):
        manager = resource_admin()
        if manager:
            manager.scope.require(request.modules)
        return visible_reports(load_directory(), set(request.modules))

    @router.get("/api/admin/report-directory")
    def admin_directory(_: Annotated[str, Depends(current_admin)]):
        return _managed_directory(load_directory(), resource_admin()).model_dump()

    @router.put("/api/admin/report-directory")
    def update_directory(request: ReportDirectory, _: Annotated[str, Depends(current_admin)]):
        try:
            return save_directory(request, manager=resource_admin()).model_dump()
        except (OSError, ValueError):
            raise unavailable() from None

    return RouterBundle(router, {})
