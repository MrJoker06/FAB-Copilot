"""Installed capabilities and instance-local registration for the duty assistant."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from importlib.metadata import entry_points
from pathlib import Path

from app.agent_runtime.tools.definition import ToolBinding, ToolDefinition
from app.agent_runtime.tools.projection import mcp_tool_view
from app.core.settings import PROJECT_DIR, get_settings
from app.skills.contracts import SkillPackageError
from app.skills.standard import inspect_skill
from app.skills.versions import parse_version_requirement
from app.tools.lot_commonality.binding import LOT_COMMONALITY_DEFINITIONS

from .tool_definitions import BUSINESS_TOOL_DEFINITIONS

_BUILTIN_DEFINITIONS = (*BUSINESS_TOOL_DEFINITIONS, *LOT_COMMONALITY_DEFINITIONS.values())
_BUILTIN_NAMES = frozenset(definition.name for definition in _BUILTIN_DEFINITIONS)


@dataclass(frozen=True)
class InstalledTool:
    definition: ToolDefinition
    routes: frozenset[str]
    bind: Callable[[object, object], ToolBinding]


def bind_trend(settings, principal):
    from app.tools.capability_trend.sqlite_source import SQLiteCapabilityTrendSource
    from app.tools.capability_trend.tool import create_capability_trend_binding

    port = SQLiteCapabilityTrendSource(
        settings.manufacturing_database_path,
        demo_tenant_id=settings.enterprise_default_tenant_id,
    )
    return create_capability_trend_binding(
        port, today=lambda: datetime.now(timezone.utc).date()
    )


@lru_cache(maxsize=1)
def plugin_tools():
    from app.tools.capability_trend.tool import CAPABILITY_TREND_DEFINITION as trend

    tools = {
        trend.name: InstalledTool(
            trend, frozenset({"capability_excursion"}), bind_trend
        )
    }
    reserved = _BUILTIN_NAMES | {
        "submit_analysis",
        "read_tool_result",
        "query_manufacturing_data",
        "safe_select",
    }
    for entry in entry_points(group="fab_agent.tools"):
        for tool in entry.load()():
            if (
                not isinstance(tool, InstalledTool)
                or not tool.routes
                or not callable(tool.bind)
            ):
                raise ValueError("invalid installed tool provider")
            name = tool.definition.name
            if name in reserved or name in tools:
                raise ValueError("duplicate installed tool")
            tools[name] = tool
    return tools


def db_path():
    return get_settings().agent_database_path.parent / "capability_directory.db"


def policies():
    path = db_path()
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as conn:
        # A concurrent first registration can have opened the file but not yet committed.
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='registrations'"
        ).fetchone():
            return {}
        return {
            (kind, name): json.loads(body)
            for kind, name, body in conn.execute(
                "SELECT kind,name,body FROM registrations"
            )
        }


def registration_in(conn, kind, name):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS registrations(kind TEXT,name TEXT,body TEXT NOT NULL,PRIMARY KEY(kind,name))"
    )
    row = conn.execute(
        "SELECT body FROM registrations WHERE kind=? AND name=?", (kind, name)
    ).fetchone()
    return json.loads(row[0]) if row else None


def write_registration(conn, kind, name, registration, manager, *, release=None):
    previous = registration_in(conn, kind, name)
    if previous is None and kind == "tool" and name in _BUILTIN_NAMES:
        previous = {"access": None, "enabled": True, "groups": []}
    updated = dict(registration)
    package = release or (previous or {}).get("release")
    if package:
        updated["release"] = package
    if manager:
        if previous is not None:
            manager.require(previous["access"])
        manager.validate_new(updated["access"])
        manager.record(conn, f"{kind}/{name}", previous, updated)
    conn.execute(
        "INSERT OR REPLACE INTO registrations VALUES (?,?,?)",
        (kind, name, json.dumps(updated, ensure_ascii=False)),
    )


def save(kind, name, registration, *, manager=None):
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        write_registration(conn, kind, name, registration, manager)


def permitted(rule, modules):
    access = rule["access"]
    return rule["enabled"] and (
        access is None
        or access["owner"] in modules
        or not set(modules).isdisjoint(access["readers"])
    )


def capability_departments(principal):
    return (*getattr(principal, "modules", ()), *getattr(principal, "support_departments", ()))


def skill_allowed(name, principal, rules=None):
    rules = policies() if rules is None else rules
    rule = rules.get(("skill", name))
    return rule is not None and permitted(rule, capability_departments(principal))


def skills_root():
    return Path(os.getenv("FAB_SKILLS_ROOT") or PROJECT_DIR / "app/skills")


@lru_cache(maxsize=1)
def installed_workflows():
    from .litho_cpk_workflow import LithoCpkWorkflow
    from .skill_assembly import ControlledWorkflow

    lithography = LithoCpkWorkflow()
    workflows = {(lithography.workflow_id, lithography.version): lithography}
    for entry in entry_points(group="fab_agent.workflows"):
        for workflow in entry.load()():
            if not isinstance(workflow, ControlledWorkflow):
                raise ValueError("invalid installed workflow provider")
            key = (workflow.workflow_id, workflow.version)
            if key in workflows:
                raise ValueError("duplicate installed workflow")
            workflows[key] = workflow
    return workflows


def workflow_for(manifest):
    if manifest is None or manifest.workflow is None:
        return None
    ref = manifest.workflow
    if ref.component_id == "department-alarm-review":
        from .department_chat import DepartmentAlarmWorkflow

        if (getattr(get_settings(), "employee_login_mode", "off") == "local_mock" and ref.version == DepartmentAlarmWorkflow.version
                and manifest.evidence_policy is None):
            return DepartmentAlarmWorkflow()
        return None
    workflow = installed_workflows().get((ref.component_id, ref.version))
    if workflow is not None and manifest.evidence_policy == workflow.required_evidence_policy:
        return workflow
    return None


def tool_allowed(name, principal, rules=None):
    rules = policies() if rules is None else rules
    rule = rules.get(("tool", name))
    if rule is None:
        return name in _BUILTIN_NAMES
    return permitted(rule, capability_departments(principal))


def tool_version(name):
    for definition in _BUILTIN_DEFINITIONS:
        if definition.name == name:
            return definition.version
    provider = plugin_tools().get(name)
    return provider.definition.version if provider else None


def skill_path(name, rules):
    release = rules.get(("skill", name), {}).get("release")
    if release:
        from uuid import UUID

        return db_path().parent / "skill-packages" / UUID(hex=release).hex / name
    return (skills_root() / name).absolute()


def skill_details(skill):
    manifest = skill.manifest
    return {
        "name": skill.document.name,
        "description": skill.document.description,
        "title": manifest.title if manifest else skill.document.name,
        "version": manifest.version if manifest else None,
        "instructions": skill.document.body,
        "workflow": bool(manifest and manifest.workflow),
        "chat_executable": bool(
            manifest
            and manifest.status == "published"
            and "ready" in manifest.execution_modes
            and workflow_for(manifest)
        ),
        "availability_issue": manifest.status
        if manifest and manifest.status != "published"
        else None,
        "requires": {t.name: t.version for t in manifest.tools} if manifest else {},
        "required_inputs": list(manifest.required_inputs) if manifest else [],
        "builtin": False,
    }


def inventory(rules=None):
    rules = policies() if rules is None else rules
    entries = {}
    for definition in [
        *_BUILTIN_DEFINITIONS,
        *(p.definition for p in plugin_tools().values()),
    ]:
        entries["tool", definition.name] = dict(
            mcp_tool_view(definition),
            version=definition.version,
            builtin=definition.name in _BUILTIN_NAMES,
        )
    names = {p.parent.name for p in skills_root().glob("*/SKILL.md")}
    names.update(
        name
        for (kind, name), rule in rules.items()
        if kind == "skill" and rule.get("release")
    )
    for name in sorted(names):
        path = skill_path(name, rules)
        if path.is_symlink() or (path / "SKILL.md").is_symlink():
            continue
        try:
            skill = inspect_skill(path)
            data = skill_details(skill)
            if rules.get(("skill", name), {}).get("release"):
                data["resources"] = sorted(
                    p.relative_to(path).as_posix()
                    for p in path.rglob("*")
                    if p.is_file()
                    and not p.is_symlink()
                    and p.name not in {"manifest.json", "SKILL.md"}
                )
            else:
                data["resources"] = (
                    [
                        r.path
                        for r in skill.manifest.resources
                        if r.kind != "instructions"
                    ]
                    if skill.manifest
                    else []
                )
            entries["skill", name] = data
        except (OSError, SkillPackageError) as exc:
            entries["skill", name] = {
                "name": name,
                "description": "技能包校验失败",
                "builtin": False,
                "availability_issue": getattr(exc, "code", "package_unavailable"),
            }
    return entries


def missing_dependencies(data, entries, rules, departments=None):
    missing = []
    for name, version in data.get("requires", {}).items():
        definition = entries.get(("tool", name))
        rule = rules.get(("tool", name))
        enabled = (
            bool(definition and definition["builtin"])
            if rule is None
            else (
                rule["enabled"] if departments is None else permitted(rule, departments)
            )
        )
        if (
            not definition
            or not enabled
            or not parse_version_requirement(version).matches(definition["version"])
        ):
            missing.append(name)
    return missing


def directory(
    principal, *, admin=False, manager=None, departments=None, preview=False, rules=None
):
    rules = policies() if rules is None else rules
    entries = inventory(rules)
    scope = list(
        dict.fromkeys(
            capability_departments(principal) if departments is None else departments
        )
    )
    result = []
    for (kind, name), data in entries.items():
        rule = rules.get((kind, name))
        registered = rule is not None or data["builtin"]
        if rule is None:
            rule = {"access": None, "enabled": data["builtin"], "groups": []}
        if manager and registered and not manager.allows(rule["access"]):
            continue
        if not admin and (
            data.get("availability_issue")
            or not registered
            or not permitted(rule, scope)
        ):
            continue
        item = dict(data, kind=kind, registered=registered, groups=rule["groups"])
        if admin:
            item.update(
                access=rule["access"],
                enabled=rule["enabled"],
                missing=missing_dependencies(data, entries, rules),
            )
        else:
            visible = [d for d in scope if permitted(rule, [d])]
            gaps = {d: missing_dependencies(data, entries, rules, [d]) for d in visible}
            ready = [d for d, missing in gaps.items() if not missing]
            missing = missing_dependencies(data, entries, rules, scope)
            item.update(
                owner=rule["access"]["owner"] if rule["access"] else None,
                visible_departments=visible,
                ready_departments=ready,
                dependencies_ready=bool(ready) if visible else not missing,
            )
            if kind == "skill" and not item["dependencies_ready"]:
                item.pop("instructions", None)
                item.pop("resources", None)
            if preview:
                item["missing"] = missing
            else:
                item.pop("requires", None)
        result.append(item)
    return result
