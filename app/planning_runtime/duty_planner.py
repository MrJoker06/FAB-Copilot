"""Plan duty requests from confirmed scope and installed read capabilities."""

from __future__ import annotations

import re
from dataclasses import replace
from ..skills.policies.duty_reports import ALARM_REASONS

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
_DIAGNOSE = re.compile(r"根因|为何|为什么|怎么回事|排查|诊断|分析|整改|传感器")
_CPK_OTHER = re.compile(
    r"规格|对比|比较|阈值|达标|合格|超标|高于|低于|均值|方差|标准差|恢复|根因|原因"
)
_LOT_FACTS = re.compile(r"身份|状态|产品|是什么批次|基本信息|在哪里")
_LOT_DETAILS = re.compile(r"履历|路径|加工|路线|追踪|异常|缺陷|晶圆图|经过")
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
            if ALARM_REASONS.search(question):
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
