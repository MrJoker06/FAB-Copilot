"""Equipment report follow-ups and deterministic presentation of verified readings."""
from __future__ import annotations

from collections import Counter
from datetime import date
import re

from ...core.cpk_readings import cpk_reading
from ...core.manufacturing_directory import manufacturing_directory
from ...evidence.answer_synthesizer import AnswerSynthesisReport, SynthesizedAnswer

REPORT_PROFILES = frozenset({"equipment-cpk", "equipment-alarm-count", "equipment-alarm-reasons"})

ALARM_REASONS = re.compile(
    r"原因.{0,6}(?:分布|统计|重复|最多)|(?:哪种|哪个|什么).{0,8}原因.{0,8}(?:最多|重复)|重复最多"
)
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
        and ALARM_REASONS.search(reply)
    ):
        try:
            start, end = (
                date.fromisoformat(arguments[key]) for key in ("start", "end")
            )
        except (ValueError, TypeError, KeyError):
            return None
        return f"查询 {start} 至 {end} {ids[0]} 报警原因分布"
    return None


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
        or manufacturing_directory().lookup(equipment[0], "equipment") is None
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


def synthesize_duty_lookup(validation, contract, observations, *, profile=None) -> SynthesizedAnswer | None:
    """Render fixed reports from the completed call, without a model rewrite."""
    component = profile or (getattr(contract, "evidence_policy_ref", None) or {}).get("component_id")
    if component not in REPORT_PROFILES or validation.assessment_status != "checked":
        return None
    capability = component == "equipment-cpk"
    title = "制程能力报表" if capability else "设备事件时间线"
    tool = "get_process_capability" if capability else "get_equipment_event_timeline"
    calls = [item for item in observations if item.tool == tool]
    if len(calls) != 1:
        return None
    call = calls[0]
    ref = call.source_ref
    args = call.arguments
    descriptor = contract.source_semantics.get(ref, {})
    equipment = validation.primary_scope_ids[0] if len(validation.primary_scope_ids) == 1 else None
    start = args.get("start") or descriptor.get("start")
    end = args.get("end") or descriptor.get("end")
    if not (equipment and start and end and ref):
        return None
    scope = f"{equipment}，{start} 至 {end}（日期口径）"
    lines = [f"{scope}。来源：{title} [数据 {ref.removeprefix('TOOL:')}]。"]
    rows = call.result
    if call.status == "blocked":
        lines = [f"{scope}。当前调用受限，未能读取{title}。"]
    elif call.status != "success":
        timeout = "超时" in (call.error or "") or "timeout" in (call.error or "").lower()
        failure = "读取超时" if timeout else "读取失败"
        lines = [f"{scope}。{title}{failure}，请查阅来源状态后重试。"]
    elif not isinstance(rows, list) or any(
        not isinstance(row, dict) or (not capability and row.get("equipment_id") != equipment) for row in rows
    ) or validation.conflicts:
        lines.append("来源范围或记录存在冲突，需核对原始报表。")
    elif capability:
        verified = (getattr(validation, "capability_values", None) or {}).get(ref, ())
        selected = [row for row in rows if row.get("equipment_id") == equipment]
        for row in selected[:8]:
            value = row.get("cpk")
            if type(value) in {int, float} and cpk_reading(row) in verified:
                metric = row.get("metric_name") or "量测指标"
                identity = [str(row[key]) for key in ("recipe", "product", "layer_name") if row.get(key)]
                label = " · ".join([metric, *identity])
                notes = []
                if type(row.get("samples")) is int:
                    grain = {"wafer": "片级", "run": "过站"}.get(row.get("sample_grain"), "")
                    notes.append(f"{grain}样本 {row['samples']}")
                for key, name in (("spec_lsl", "LSL"), ("spec_usl", "USL")):
                    if row.get(key) is not None:
                        notes.append(f"{name} {row[key]} {row.get('metric_unit') or ''}".strip())
                detail = "（" + "，".join(notes) + "）" if notes else ""
                lines.append(f"- {label} 的 Cpk 为 {value}{detail}。")
        if len(lines) == 1:
            lines.append("该范围内未取得可核对的 Cpk 数值。")
        elif len(selected) > 8:
            lines.append("正文展示前 8 个指标，请打开来源查看其余记录。")
        lines.extend(issue.message for issue in validation.risks if issue.code == "small_sample")
    elif any(not row.get("event_type") for row in rows):
        lines.append("部分事件缺少类型，无法确认报警总数。")
    else:
        records = [row for row in rows if str(row["event_type"]).casefold() in {"alarm", "报警"}]
        alarms = len(records)
        if len(rows) >= 100:
            lines.append(f"返回的前 100 条事件中有 {alarms} 条报警。已达到来源上限，无法确认该范围内的报警总数。")
        else:
            lines.append(f"该来源在上述范围内记录了 {alarms} 条报警。")
        if component == "equipment-alarm-reasons" and records:
            reasons = [str(row.get("reason") or "").strip() for row in records]
            groups = Counter(reason for reason in reasons if reason)
            if not groups or any(not reason for reason in reasons) or len(rows) >= 100:
                lines.append("报警原因或覆盖范围不完整，无法确认哪种原因最多。")
            else:
                maximum = max(groups.values())
                leaders = sorted(reason for reason, count in groups.items() if count == maximum)
                lines.append(f"按来源记录的原因文本统计，最多的是 {'、'.join(leaders)}，各 {maximum} 条。")
    return SynthesizedAnswer("\n\n".join(lines), AnswerSynthesisReport(
        schema_version=contract.schema_version,
        synthesizer_version=contract.synthesizer_version,
        plan_id=contract.plan_id,
        status="structured",
        sections=("查询结果",),
        source_refs=(ref,) if call.status == "success" else (),
        invalid_source_refs=(),
        moved_claims=0,
        wording_adjustments=(),
    ))
