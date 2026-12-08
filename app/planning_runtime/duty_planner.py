"""Plan duty requests from confirmed scope and installed read capabilities."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

from ..core.manufacturing_directory import manufacturing_directory
from ..intent_runtime.contracts import IntentRoute
from ..skills.policies.manufacturing import REQUIREMENTS, lookup_requirements
from .contracts import ExecutionPlan
from .queries import _lot_ids
from .service import create_requirements_plan

_SHIFT = re.compile(r"昨晚|昨班|当班|本班|上班次|夜班|白班|早班|晚班|班次")
_ALARM = re.compile(r"报警|报了几次警|警报|\balarm\b", re.IGNORECASE)
_ALARM_COUNT = re.compile(
    r"次数|几次|几条|多少|总数|数量|计数|列.*报警|报警记录|(?:有没有|有无|是否有)报警|\bcount\b",
    re.IGNORECASE,
)
_ALARM_REASONS = re.compile(
    r"原因.{0,6}(?:分布|统计|重复|最多)|(?:哪种|哪个|什么).{0,8}原因.{0,8}(?:最多|重复)|重复最多"
)
_DIAGNOSE = re.compile(r"根因|为何|为什么|怎么回事|排查|诊断|分析|整改|传感器")
_CPK_OTHER = re.compile(
    r"规格|对比|比较|阈值|达标|合格|超标|高于|低于|均值|方差|标准差|恢复|根因|原因"
)
_LOT_FACTS = re.compile(r"身份|状态|产品|是什么批次|基本信息|在哪里")
_LOT_DETAILS = re.compile(r"履历|路径|加工|路线|追踪|异常|缺陷|晶圆图|经过")
_RELATIVE_REPLY = re.compile(
    r"(?:那|换成|改查)?\s*(今天|昨天|前天|昨晚|本班)(?:呢|的数据)?[？?。！!]*"
)


def resolve_lookup_reply(question: str, history: list[dict]) -> str | None:
    """Use only the scope of the immediately preceding completed report."""
    if not history or history[-1].get("role") != "assistant":
        return None
    metadata = history[-1].get("metadata")
    if not isinstance(metadata, dict):
        return None
    plan = metadata.get("execution_plan")
    profiles = {
        "equipment-cpk": ("get_process_capability", "Cpk 是多少"),
        "equipment-alarm-count": ("get_equipment_event_timeline", "报警次数"),
        "equipment-alarm-reasons": ("get_equipment_event_timeline", "报警原因分布"),
    }
    if not isinstance(plan, dict) or plan.get("status") != "ready":
        return None
    profile = plan.get("evidence_profile")
    if not isinstance(profile, str) or profile not in profiles:
        return None
    tool, metric = profiles[profile]
    scope, steps = plan.get("scope_contract"), plan.get("steps")
    if (
        not isinstance(scope, dict)
        or not isinstance(steps, list)
        or len(steps) != 1
        or not isinstance(steps[0], dict)
    ):
        return None
    ids, arguments = scope.get("primary_scope_ids"), steps[0].get("parameters")
    if (
        scope.get("primary_scope_type") != "equipment"
        or not isinstance(ids, list)
        or len(ids) != 1
        or not isinstance(ids[0], str)
        or manufacturing_directory().lookup(ids[0], "equipment") is None
        or steps[0].get("tool") != tool
        or not isinstance(arguments, dict)
    ):
        return None
    trace = metadata.get("tool_trace")
    if (
        not isinstance(trace, list)
        or len(trace) != 1
        or not isinstance(trace[0], dict)
        or trace[0].get("tool_status") != "succeeded"
    ):
        return None
    reply = question.strip()
    relative = _RELATIVE_REPLY.fullmatch(reply)
    if relative:
        return f"查询 {relative[1]} {ids[0]} {metric}"
    if (
        profile.startswith("equipment-alarm-")
        and re.match(r"其中|里面|这些|那", reply)
        and _ALARM_REASONS.search(reply)
    ):
        try:
            start, end = (
                date.fromisoformat(arguments[key]) for key in ("start", "end")
            )
        except (ValueError, TypeError, KeyError):
            return None
        return f"查询 {start} 至 {end} {ids[0]} 报警原因分布"
    return None


def create_lookup_plan(question: str, route: IntentRoute) -> ExecutionPlan | None:
    """Plan direct fact retrieval from the requested operation and its arguments."""
    profile = None
    if route.intent == "sop_lookup":
        profile = "sop-references"
    elif (
        route.intent == "lot_trace"
        and len(_lot_ids(question)) == 1
        and _LOT_FACTS.search(question)
        and not _LOT_DETAILS.search(question)
    ):
        profile = "lot-identity"
    elif (
        len(route.equipment_ids) == 1
        and route.scope_resolution.scope_type == "equipment"
    ):
        if (
            route.intent == "equipment_fault"
            and _ALARM.search(question)
            and not _DIAGNOSE.search(question)
        ):
            if _ALARM_REASONS.search(question):
                profile = "equipment-alarm-reasons"
            elif _ALARM_COUNT.search(question):
                profile = "equipment-alarm-count"
        elif (
            route.intent == "capability_excursion"
            and route.request_type == "data_query"
            and re.search(r"\bcpk\b", question, re.IGNORECASE)
            and not _CPK_OTHER.search(question)
        ):
            profile = "equipment-cpk"
    if profile is None:
        return None
    report = profile.startswith("equipment-")
    # A default multi-month search is too broad for a single-machine fact request.
    if report and route.time_range.assumed and not _SHIFT.search(question):
        route = replace(
            route,
            clarification_needed=True,
            clarification_questions=("请提供要查询的日期或起止日期。",),
        )
    return create_requirements_plan(
        question,
        route,
        requirements=lookup_requirements(profile),
        required_inputs=("lot_id",) if profile == "lot-identity" else (),
        evidence_profile=profile,
        shift_query=report and bool(_SHIFT.search(question)),
    )


def create_duty_plan(question: str, route: IntentRoute) -> ExecutionPlan:
    """Build a named plan without selecting a legacy domain declaration."""
    lookup = create_lookup_plan(question, route)
    if lookup is not None:
        return replace(lookup, schema_version="1.2", planner_version="2.1.0")
    if route.intent in REQUIREMENTS:
        profile = f"diagnostic:{route.intent}"
        required_inputs = {
            "capability_excursion": ("process_step", "time_range"),
            "lot_trace": ("lot_id",),
        }.get(route.intent, ("time_range",))
        diagnostic = create_requirements_plan(
            question,
            route,
            requirements=lookup_requirements(profile),
            required_inputs=required_inputs,
            evidence_profile=profile,
        )
        return replace(diagnostic, schema_version="1.2", planner_version="2.1.0")
    plan = create_requirements_plan(
        question,
        route,
        requirements=None,
        selection_status="clarification_required"
        if route.intent == "ambiguous"
        else "unsupported",
    )
    budget = replace(
        plan.budget,
        per_tool_limits={
            name: limit
            for name, limit in plan.budget.per_tool_limits.items()
            if name != "query_manufacturing_data"
        },
    )
    return replace(plan, schema_version="1.2", planner_version="2.1.0", budget=budget)


_DUTY_DATE_REPLY = re.compile(
    r"(?:(?:确认(?:改查)?|改查|查|就查)\s*)?(20\d{2}-\d{2}-\d{2})\s*全天(?:记录|数据)?[。！!]*"
)


def resolve_duty_date_reply(question: str, history: list[dict]) -> str | None:
    """Resume only an immediately preceding day-grain clarification."""
    matched = _DUTY_DATE_REPLY.fullmatch(question.strip())
    if not matched or not history or history[-1].get("role") != "assistant":
        return None
    try:
        day = date.fromisoformat(matched[1])
    except ValueError:
        return None
    metadata = history[-1].get("metadata")
    if not isinstance(metadata, dict):
        return None
    plan = metadata.get("execution_plan")
    if (
        not isinstance(plan, dict)
        or plan.get("status") != "clarification_required"
        or plan.get("missing_inputs") != ["supported_time_range"]
    ):
        return None
    route, contract = metadata.get("intent_route"), metadata.get("answer_contract")
    if not isinstance(route, dict) or not isinstance(contract, dict):
        return None
    equipment = route.get("equipment_ids")
    policy = contract.get("evidence_policy_ref")
    if (
        not isinstance(equipment, list)
        or len(equipment) != 1
        or not isinstance(equipment[0], str)
        or not re.fullmatch(r"[A-Z]+-[0-9]{1,3}[A-Z]?", equipment[0])
        or not isinstance(policy, dict)
    ):
        return None
    component = policy.get("component_id")
    if route.get("intent") == "equipment_fault":
        if component in {"PB-DUTY-ALARMS", "equipment-alarm-count"}:
            return f"查询 {day} {equipment[0]} 报警次数"
        if component == "equipment-alarm-reasons":
            return f"查询 {day} {equipment[0]} 报警原因分布"
    if route.get("intent") == "capability_excursion" and component in {
        "PB-DUTY-CPK",
        "equipment-cpk",
    }:
        return f"查询 {day} {equipment[0]} 的 Cpk 是多少"
    return None
