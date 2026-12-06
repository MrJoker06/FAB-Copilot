"""Resolve an employee's query scope before giving a source or model any business context."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, time, timedelta
from uuid import uuid4

from ..agent_runtime.tools.contracts import ToolExecutionContext, ToolExecutionLimits
from ..core.employee_directory import OPEN_DEPARTMENTS, LoginProblem
from ..core.settings import get_settings
from ..demo_data.department_alarms import DepartmentAlarms, last_night
from ..demo_data.shift_checklist import SHIFT_TZ
from ..intent_runtime.routing import route_question
from ..tools.named_queries.binding import create_named_query_binding
from . import capability_catalog as catalog
from .conversation_access import PROCESS_DEPARTMENTS, scoped_principal
from .duty_chat_skill import _installed, require_skill

ALARM_TOOL = "get_equipment_event_timeline"
_DEPT = re.compile(
    r"(?<![A-Z0-9_-])("
    + "|".join(sorted(OPEN_DEPARTMENTS | {"MFG"}))
    + r")(?![A-Z0-9_-])",
    re.IGNORECASE,
)
_MACHINE = re.compile(
    r"(?<![A-Z0-9_-])([A-Z]{2,8}-[A-Z0-9]+(?:-[A-Z0-9]+)*)(?![A-Z0-9_-])", re.IGNORECASE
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


def check_requested_scope(request, principal):
    departments = list(
        dict.fromkeys(
            request.query_departments
            or [v.upper() for v in _DEPT.findall(request.message)]
        )
    )
    machines = {v.upper() for v in _MACHINE.findall(request.message)}
    if request.equipment_id:
        machines.add(request.equipment_id.upper())
    available = catalog.capability_departments(principal)
    if any(d not in available for d in departments):
        raise LoginProblem(403, "QUERY_SCOPE_DENIED", "请求的部门超出当前业务权限。")
    if (
        _ALARM.search(request.message)
        and departments
        and machines
        and (
            len(departments) != 1
            or not machines <= set(DepartmentAlarms.equipment.get(departments[0], ()))
        )
    ):
        raise LoginProblem(403, "QUERY_SCOPE_DENIED", "机台不属于所选部门。")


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
    mentioned = list(dict.fromkeys(v.upper() for v in _DEPT.findall(question)))
    explicit = list(dict.fromkeys(request.query_departments))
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
    route = route_question(guard.question or question)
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
    machines = set(_MACHINE.findall(question))
    if request.equipment_id:
        machines.add(request.equipment_id)
    machines = {v.upper() for v in machines}
    owners = {
        d for d, ids in DepartmentAlarms.equipment.items() if machines.intersection(ids)
    }
    resolved = explicit or mentioned
    if not resolved:
        if follow and previous.get("departments"):
            resolved = previous["departments"]
        elif len(owners) == 1:
            resolved = list(owners)
        elif route.process_steps and all(
            s in PROCESS_DEPARTMENTS for s in route.process_steps
        ):
            resolved = list(
                dict.fromkeys(PROCESS_DEPARTMENTS[s] for s in route.process_steps)
            )
        elif len(available) == 1:
            resolved = available
    if not resolved:
        return _decision(
            "查" + "还是".join(available) + "？",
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
    if (
        any(d not in available for d in resolved)
        or alarm
        and machines
        and (
            len(machines) != 1
            or len(resolved) != 1
            or not machines <= set(DepartmentAlarms.equipment.get(resolved[0], ()))
        )
    ):
        raise LoginProblem(
            403, "QUERY_SCOPE_DENIED", "所选部门或机台不属于本轮获准范围。"
        )
    guard.departments = tuple(resolved)
    if not alarm:
        if len(resolved) > 1:
            raise LoginProblem(
                409, "QUERY_SCOPE_UNAVAILABLE", "该来源尚不能按部门分别查询比较。"
            )
        if package and version != package.manifest.version:
            raise LoginProblem(
                409, "SKILL_VERSION_MISMATCH", "请重新选择当前发布版本的技能。"
            )
        if (
            request.equipment_id
            or not route.process_steps
            or any(
                PROCESS_DEPARTMENTS.get(step) not in resolved
                for step in route.process_steps
            )
        ):
            raise LoginProblem(
                409,
                "QUERY_SCOPE_UNAVAILABLE",
                "该业务来源无法核实所选部门和对象，未执行查询。",
            )
        guard.tools = _PROCESS_TOOLS | {"search_knowledge"}
        return None
    if get_settings().employee_login_mode != "local_mock" or not all(
        d in DepartmentAlarms.equipment for d in resolved
    ):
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
