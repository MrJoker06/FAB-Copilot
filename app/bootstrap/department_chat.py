"""Resolve an employee's query scope before giving a source or model any business context."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, time, timedelta
from uuid import uuid4

from ..agent_runtime.tools.contracts import ToolExecutionContext, ToolExecutionLimits
from ..core.employee_directory import OPEN_DEPARTMENTS, LoginProblem
from ..core.manufacturing_directory import directory_mode, manufacturing_directory
from ..core.shift_schedule import SHIFT_TZ
from ..intent_runtime.routing import route_question
from ..intent_runtime.rules import _active_request_text
from ..tools.named_queries.binding import create_named_query_binding
from . import capability_catalog as catalog
from .conversation_access import scoped_principal
from .duty_chat_skill import _installed, require_skill

ALARM_TOOL = "get_equipment_event_timeline"
_DEPT = re.compile(
    r"(?<![A-Z0-9_-])("
    + "|".join(sorted(OPEN_DEPARTMENTS | {"MFG"}))
    + r")(?![A-Z0-9_-])",
    re.IGNORECASE,
)
_FOLLOW = re.compile(r"哪台|重复最多|同批|这些|这批|明细|继续|上一条|刚才")
_ALARM = re.compile(r"报警|告警|设备异常排查")
_PROCESS_TOOLS = frozenset(
    {
        "get_process_capability",
        "get_sensor_summary",
        "get_capability_trend",
        "get_recent_excursions",
        "get_equipment_excursion_history",
    }
)


class DepartmentAlarmWorkflow:
    workflow_id = "department-alarm-review"
    version = "1.0.0"
    required_evidence_policy = None
    evidence_requirements = ()
    evidence_validator = None

    def matches(self, question, route):
        return bool(_ALARM.search(question)) and route.request_type != "explanation"

    def build(self, question, route):
        from ..planning_runtime.duty_planner import create_duty_plan

        return create_duty_plan(question, route)

    def query(self, guard, principal, department, window, machine, run_id):
        from ..demo_data.department_alarms import DepartmentAlarms

        if not manufacturing_directory().demo:
            raise _scope_problem()
        # The provider is bound to one authorized department; no all-department fetch exists.
        guard.check()
        subject = scoped_principal(principal, (department,))
        binding = create_named_query_binding(
            ALARM_TOOL, DepartmentAlarms(department, window), as_of=window[1].date()
        )
        args = {
            "start": window[0].date().isoformat(),
            "end": window[1].date().isoformat(),
        }
        if machine:
            args["equipment_id"] = machine
        value = binding.definition.parse(args)
        context = ToolExecutionContext(
            subject,
            run_id,
            uuid4().hex,
            binding.dependencies,
            limits=ToolExecutionLimits(1, 100),
        )
        prepared = binding.prepare(value, context)
        result = binding.handler(prepared.input_value, context)
        binding.definition.output_validator(result.data)
        if result.row_count > 100 or any(
            source.scope != prepared.scope for source in result.sources
        ):
            raise LoginProblem(503, "SOURCE_UNAVAILABLE", "报警来源无法核实查询范围。")
        return result


def _decision(text, departments=(), **detail):
    return {
        "answer": text,
        "run_id": str(uuid4()),
        "mode": "department_query",
        "model": "local-rules",
        "tool_trace": [],
        "sources": [],
        "department_query": {"departments": list(departments), **detail},
    }


def _window(question, previous):
    if (
        previous
        and "window" in previous
        and not re.search(r"昨晚|今天|昨天|\d{4}-", question)
    ):
        return tuple(datetime.fromisoformat(t) for t in previous["window"])
    if "昨晚" in question or "昨夜" in question:
        from ..demo_data.department_alarms import last_night

        return last_night()
    route = route_question(question)
    start = datetime.combine(
        datetime.fromisoformat(route.time_range.start).date(), time(), SHIFT_TZ
    )
    end = datetime.combine(
        datetime.fromisoformat(route.time_range.end).date() + timedelta(days=1),
        time(),
        SHIFT_TZ,
    )
    return start, end


def _scope_problem():
    return LoginProblem(
        409,
        "QUERY_SCOPE_UNAVAILABLE",
        "请确认查询对象及部门，当前目录无法核实这个范围。",
    )


def _denied():
    return LoginProblem(403, "QUERY_SCOPE_DENIED", "当前身份无权查询所选范围。")


def _mentioned_departments(question, directory):
    found = []
    for match in _DEPT.finditer(question):
        code = match[0].upper()
        entry = directory.lookup(code)
        suffix = question[match.end() :].lstrip()
        if (
            entry
            and not suffix.startswith("部门")
            and directory.department(entry) != code
        ):
            if suffix.startswith(("制程", "工序", "工艺")):
                continue
            raise _scope_problem()
        if code not in found:
            found.append(code)
    return found


def _request_assets(request, question, principal, directory):
    with directory.activate():
        route = route_question(question)
    names = directory.recognize(_active_request_text(question.lower()))
    selected = (
        directory.lookup(request.equipment_id, "equipment")
        if request.equipment_id
        else None
    )
    if request.equipment_id and (
        selected is None or names.equipment and selected not in names.equipment
    ):
        raise _scope_problem()
    equipment = names.equipment or ((selected,) if selected else ())
    mentioned = set(_mentioned_departments(question, directory))
    explicit = set(request.query_departments or ())
    permitted = set(catalog.capability_departments(principal))
    if not (mentioned | explicit) <= permitted:
        raise _denied()
    unresolved = set(names.unresolved) | set(route.scope_resolution.unresolved_mentions)
    if (
        equipment
        or names.products
        or explicit
        or (
            route.request_type not in {"explanation", "conversation"}
            and (
                route.scope_resolution.clarification_needed
                or names.processes
                or mentioned
                or re.search(r"设备|机台|产品|型号|制程|工艺|报警|生产|产线", question)
            )
        )
    ) and unresolved - mentioned:
        raise _scope_problem()
    if (
        not directory.demo
        and names.processes
        and route.request_type not in {"explanation", "conversation"}
        and (
            (not equipment and re.search(r"机台|设备", question))
            or (not names.products and re.search(r"产品|型号", question))
        )
    ):
        # A process name alone cannot narrow a source to an unnamed machine or product.
        raise _scope_problem()
    entities = [*equipment, *names.products]
    owners = {directory.department(asset) for asset in entities}
    if None in owners:
        raise _scope_problem()
    if (
        entities
        and principal.tenant_id != catalog.get_settings().enterprise_default_tenant_id
    ) or not owners <= permitted:
        raise _denied()
    if owners and any(scope and not owners <= scope for scope in (mentioned, explicit)):
        raise _denied()
    if len(equipment) > 1 or len(names.products) > 1 or equipment and names.products:
        raise _scope_problem()
    if equipment and any(step != equipment[0].process for step in names.processes):
        raise _scope_problem()
    if (
        names.products
        and names.processes
        and any(step != names.products[0].process for step in names.processes)
    ):
        raise _scope_problem()
    if names.processes and route.request_type not in {"explanation", "conversation"}:
        registered_steps = set(names.registered_processes) | {
            asset.process for asset in equipment
        }
        if set(names.processes) - registered_steps:
            raise _scope_problem()
        for step in names.processes:
            owner = directory.department(directory.lookup(step, "process"))
            # An individual machine may have an explicit owner in a shared process.
            if owner is None and not equipment:
                raise _scope_problem()
            if owner and (
                owner not in permitted
                or principal.tenant_id
                != catalog.get_settings().enterprise_default_tenant_id
            ):
                raise _denied()
    return route, equipment, names.products, owners


def check_requested_scope(request, principal, *, continuous):
    if not continuous and directory_mode() == "demo":
        return
    route, equipment, products, owners = _request_assets(
        request, request.message, principal, manufacturing_directory()
    )
    if not continuous and (
        equipment
        or products
        or request.query_departments
        or route.intent
        in {
            "capability_excursion",
            "yield_decline",
            "equipment_fault",
            "defect_analysis",
            "fab_diagnostic",
            "fab_overview",
            "enterprise_data",
        }
    ):
        # A demo header can identify a session, but it never supplies trusted department membership.
        raise _denied() if owners else _scope_problem()


def _alarm_skills(principal, rules, requested, version, question):
    if requested:
        package = require_skill(principal, requested)
        if not version or version != package.manifest.version:
            raise LoginProblem(
                409, "SKILL_VERSION_MISMATCH", "请重新选择当前发布版本的技能。"
            )
        return [package]
    packages = []
    for kind, name in rules:
        if kind != "skill":
            continue
        package = _installed(principal, name, required=False, rules=rules)
        if package and isinstance(
            catalog.workflow_for(package.manifest), DepartmentAlarmWorkflow
        ):
            packages.append(package)
    return packages


async def resolve_turn(guard, request, principal, history, progress):
    """Return a deterministic scoped answer or prepare the normal Agent's narrow tool set."""
    question = request.message.strip()
    previous = next(
        (
            m.get("metadata", {}).get("department_query", {})
            for m in reversed(history)
            if m["role"] == "assistant"
        ),
        {},
    )
    directory = manufacturing_directory()
    mentioned = _mentioned_departments(question, directory)
    explicit = list(dict.fromkeys(request.query_departments))
    if not request.skill_id:
        from .shift_chat import board_question, answer_board
        if board_question(question):
            return await answer_board(guard, principal, question, set(mentioned) | set(explicit), progress, _decision)
    available = list(dict.fromkeys(catalog.capability_departments(principal)))
    scope_reply = bool(
        mentioned
        and re.fullmatch(
            r"(?:选择|就查|改查|只查|查|看)?\s*[A-Za-z]+[。！!]?", question
        )
    )
    follow = bool(
        previous
        and (
            _FOLLOW.search(question)
            or scope_reply
            or previous.get("status") == "choose_scope"
            and explicit
            or previous.get("status") == "choose_skill"
            and request.skill_id
        )
    )
    selected, version = request.skill_id, request.skill_version
    if follow and previous.get("status") in {"choose_scope", "choose_skill"}:
        if not selected:
            selected, version = (
                previous.get("selected_skill"),
                previous.get("selected_version"),
            )
        guard.question = previous.get("question", question)
    route, equipment, products, owners = _request_assets(request, guard.question or question, principal, directory)
    if request.equipment_id and equipment and not route.equipment_ids:
        guard.question = (guard.question or question) + " " + equipment[0].id
        route = route_question(guard.question)
    package = require_skill(principal, selected) if selected else None
    choice = (
        {"selected_skill": selected, "selected_version": version} if selected else {}
    )
    alarm = bool(
        package
        and isinstance(catalog.workflow_for(package.manifest), DepartmentAlarmWorkflow)
    )
    alarm = (
        alarm
        or bool(_ALARM.search(question) and route.request_type != "explanation")
        or bool(follow and previous.get("topic") == "alarms")
    )
    business = (
        alarm
        or package
        or explicit
        or (
            route.request_type != "explanation"
            and (
                mentioned
                or route.intent
                not in {
                    "general_knowledge",
                    "sop_lookup",
                    "conversation",
                    "unknown",
                    "ambiguous",
                }
                or route.request_type in {"data_query", "diagnosis"}
            )
        )
    )
    if (
        principal.management is None and not (equipment or products or route.process_steps or explicit or mentioned or alarm)
        and route.intent in {"lot_commonality", "lot_trace", "general_knowledge", "conversation", "sop_lookup", "unknown", "ambiguous"}
    ):
        # Independent Lot handlers already restrict rows/references to the current tenant and owner.
        from ..core.lot_commonality_view import MODEL_VIEWS
        from ..tools.named_queries.contracts import LOT_QUERY_TOOLS

        guard.tools = frozenset({"search_knowledge", *MODEL_VIEWS, *LOT_QUERY_TOOLS})
        return None
    if not business:
        guard.tools = frozenset({"search_knowledge"})
        if len(mentioned) == 1 and mentioned[0] in available:
            guard.departments = tuple(mentioned)
        return None
    if any(d not in available for d in [*explicit, *mentioned]):
        raise LoginProblem(403, "QUERY_SCOPE_DENIED", "请求的部门超出当前业务权限。")
    if explicit and mentioned and set(explicit) != set(mentioned):
        return _decision(
            "文字和所选入口的部门不同，请确认本次查询部门。",
            choices=available,
            status="choose_scope",
            topic="alarms" if alarm else "query",
            question=question,
            **choice,
        )
    machines = {asset.id for asset in equipment}
    resolved = explicit or mentioned
    step_owners = {
        directory.department(directory.lookup(step, "process"))
        for step in route.process_steps
    }
    if step_owners - {None} - set(available):
        raise _denied()
    if None in step_owners and not owners:
        raise _scope_problem()
    defined_step_owners = step_owners - {None}
    if any(
        scope and not defined_step_owners <= set(scope)
        for scope in (explicit, mentioned)
    ):
        raise _scope_problem()
    if not resolved:
        if owners:
            resolved = sorted(owners)
        elif step_owners:
            resolved = sorted(step_owners)
        elif follow and previous.get("departments"):
            resolved = previous["departments"]
    if not resolved:
        return _decision(
            ("请指定本次查询的部门（" + "、".join(available) + "）。")
            if available
            else "当前身份没有可查询的部门。",
            choices=available,
            status="choose_scope",
            topic="alarms" if alarm else "query",
            question=question,
            **choice,
        )
    if len(resolved) > 1 and not re.search(r"比较|对比|分别|各自", question):
        return _decision(
            "请确认本轮查询的部门，或明确要求分别比较。",
            choices=resolved,
            status="choose_scope",
            topic="alarms" if alarm else "query",
            question=question,
            **choice,
        )
    if set(resolved) - set(available) or not owners <= set(resolved):
        raise _denied()
    guard.departments = tuple(resolved)
    guard.equipment_ids = tuple(asset.id for asset in equipment)
    guard.process_steps = route.process_steps
    if products:
        # Existing yield plans include fab-wide steps. They cannot prove a product-only employee scope.
        return _decision(
            "已识别产品。请指定可按该产品限定的查询，当前流程未读取业务数据。",
            resolved,
            status="clarification",
            topic="query",
        )
    if package and version != package.manifest.version:
        raise LoginProblem(409, "SKILL_VERSION_MISMATCH", "请重新选择当前发布版本的技能。")
    if alarm and not directory.demo:
        if not machines or len(resolved) != 1 or package:
            raise _scope_problem()
        guard.tools = frozenset({ALARM_TOOL})
        guard.pending = [{"tool": ALARM_TOOL, "department": resolved[0]}]
        guard.check()
        return None
    if not alarm:
        if len(resolved) != 1 or not route.process_steps or not step_owners <= set(resolved):
            raise _scope_problem()
        guard.tools = _PROCESS_TOOLS | {"search_knowledge"}
        return None
    from ..demo_data.department_alarms import DepartmentAlarms

    if not all(DepartmentAlarms.supports(d) for d in resolved):
        raise LoginProblem(
            409,
            "QUERY_SCOPE_UNAVAILABLE",
            "所选部门的报警来源未提供受限查询，未执行比较。",
        )
    rules = catalog.policies()
    skill = None
    if package or len(resolved) == 1:
        subject = scoped_principal(principal, resolved)
        packages = _alarm_skills(subject, rules, selected, version, question)
        if len(packages) > 1:
            choices = [
                {
                    "id": p.manifest.skill_id,
                    "version": p.manifest.version,
                    "title": p.manifest.title,
                    "owner": (rules["skill", p.manifest.skill_id]["access"] or {}).get(
                        "owner"
                    ),
                }
                for p in packages
            ]
            labels = "、".join(
                f"{p['owner'] or '通用'} · {p['id']} v{p['version']}" for p in choices
            )
            return _decision(
                "请在「选择技能」中选定要执行的流程：" + labels,
                resolved,
                topic="alarms",
                status="choose_skill",
                skills=choices,
                question=previous.get("question", question) if follow else question,
            )
        skill = packages[0] if packages else None
    if skill and (
        not isinstance(catalog.workflow_for(skill.manifest), DepartmentAlarmWorkflow)
        or {tool.name for tool in skill.manifest.tools} != {ALARM_TOOL}
    ):
        raise LoginProblem(
            409, "SKILL_DEPENDENCY_UNAVAILABLE", "所选技能与该受控流程的依赖不匹配。"
        )
    guard.tools = frozenset({ALARM_TOOL})
    guard.pending = [{"tool": ALARM_TOOL, "department": d} for d in resolved]
    if skill:
        guard.pending.extend(
            {
                "skill": skill.manifest.skill_id,
                "version": skill.manifest.version,
                "department": d,
            }
            for d in resolved
        )
    guard.check()
    machine = next(iter(machines), None)
    time_question = (
        previous.get("question", question)
        if follow and previous.get("status") in {"choose_scope", "choose_skill"}
        else question
    )
    window = _window(time_question, previous if follow else {})
    span = [t.isoformat() for t in window]
    result = _decision(
        "", resolved, topic="alarms", status="executed", window=span, groups=[]
    )
    lines = [f"查询窗口 {span[0]} 至 {span[1]}，按报警记录计数。"]
    workflow = (
        catalog.workflow_for(skill.manifest) if skill else DepartmentAlarmWorkflow()
    )
    for dept in resolved:
        observed = await asyncio.to_thread(
            workflow.query, guard, principal, dept, window, machine, result["run_id"]
        )
        guard.used(
            {"tool": ALARM_TOOL, "version": observed.tool_version, "department": dept},
            *(
                [
                    {
                        "skill": skill.manifest.skill_id,
                        "version": skill.manifest.version,
                        "department": dept,
                    }
                ]
                if skill
                else []
            ),
        )
        source = observed.sources[0].source_ref
        group = {
            "department": dept,
            "source": source,
            "window": span,
            "count": observed.row_count,
            "records": observed.data,
        }
        result["department_query"]["groups"].append(group)
        result["tool_trace"].append(
            {
                "tool": ALARM_TOOL,
                "tool_version": observed.tool_version,
                "status": "ok",
                "call_id": observed.call_id,
                "row_count": observed.row_count,
            }
        )
        lines.append(f"{dept} · {observed.row_count} 条 · 来源 {source}（本地模拟）")
        lines.extend(
            f"- {row['equipment_id']} · {row['event_time']} · {row['reason']}"
            for row in observed.data
        )
        if "最多" in question and observed.data:
            from collections import Counter

            counts = Counter(row["equipment_id"] for row in observed.data)
            peak = max(counts.values())
            leaders = "、".join(
                machine for machine, count in counts.items() if count == peak
            )
            lines.append(f"报警次数最多的机台为 {leaders}，各 {peak} 次。")
        await progress(
            {
                "event": "tool_finished",
                "tool": ALARM_TOOL,
                "status": "ok",
                "row_count": observed.row_count,
            }
        )
    if skill:
        result["skill_execution"] = {
            "id": skill.manifest.skill_id,
            "version": skill.manifest.version,
            "title": skill.manifest.title,
            "status": "executed",
            "selection": "manual" if package else "automatic",
        }
    result["answer"] = "\n".join(lines)
    return result
