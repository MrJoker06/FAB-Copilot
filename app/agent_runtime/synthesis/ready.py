"""Ready-plan final synthesis, with live legacy dependencies injected per call."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
import time
import traceback
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ...core.tool_result_projection import truncation_prompt_note
from ...evidence.answer_synthesizer import AnswerSynthesisReport, SynthesizedAnswer
from ..result_access_run import current_result_access, ResultAccessRun, stream_result_model, ResultRequestLimit


READY_SYNTHESIS_MAX_TOKENS = 8192
DEEPSEEK_THINKING_READY_SYNTHESIS_MAX_TOKENS = 32768
SYNTHESIS_REPAIR_MAX_TOKENS = 2048
SYNTHESIS_REPAIR_MAX_SECONDS = 10.0


def ready_synthesis_max_tokens(provider: str, thinking: bool) -> int:
    """Reserve enough completion budget for DeepSeek reasoning before submit_analysis."""
    return DEEPSEEK_THINKING_READY_SYNTHESIS_MAX_TOKENS if provider == "deepseek" and thinking else READY_SYNTHESIS_MAX_TOKENS


def _invalid_submit_arguments(assistant: dict[str, Any]) -> str | None:
    """Return malformed submit_analysis arguments, never interpreting prose."""
    calls = assistant.get("tool_calls") or []
    if len(calls) != 1 or calls[0].get("function", {}).get("name") != "submit_analysis":
        return None
    raw = calls[0].get("function", {}).get("arguments") or "{}"
    try:
        value = json.loads(raw)
        return None if isinstance(value, dict) else str(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return str(raw)


def valid_submit_analysis(assistant: dict[str, Any]) -> dict[str, Any] | None:
    """Accept only the sole allowed correction output; never coerce prose."""
    calls = assistant.get("tool_calls") or []
    if len(calls) != 1 or calls[0].get("function", {}).get("name") != "submit_analysis":
        return None
    try:
        value = json.loads(calls[0].get("function", {}).get("arguments") or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


_SALVAGEABLE_SUBMISSION_FIELDS = {
    "analysis_protocol_version": str, "conclusion": str,
    "conclusion_evidence_refs": list, "conclusion_claim": dict, "facts": list,
    "inferences": list, "hypotheses": list, "recommendations": list,
    "limitations": list, "source_refs": list,
}


def salvage_submit_analysis(raw_arguments: str) -> dict[str, Any] | None:
    """Recover only independently complete top-level JSON values from a cut payload."""
    decoder = json.JSONDecoder()
    recovered: dict[str, Any] = {}
    index = 0
    length = len(raw_arguments)
    def skip_space(position: int) -> int:
        while position < length and raw_arguments[position].isspace():
            position += 1
        return position
    index = skip_space(index)
    if index >= length or raw_arguments[index] != "{":
        return None
    index += 1
    while True:
        index = skip_space(index)
        if index >= length or raw_arguments[index] == "}":
            break
        try:
            field, index = decoder.raw_decode(raw_arguments, index)
        except (TypeError, ValueError, json.JSONDecodeError):
            break
        if not isinstance(field, str):
            break
        index = skip_space(index)
        if index >= length or raw_arguments[index] != ":":
            break
        index = skip_space(index + 1)
        try:
            value, index = decoder.raw_decode(raw_arguments, index)
        except (TypeError, ValueError, json.JSONDecodeError):
            break
        expected = _SALVAGEABLE_SUBMISSION_FIELDS.get(field)
        if expected is not None and isinstance(value, expected):
            recovered[field] = value
        index = skip_space(index)
        if index >= length:
            break
        if raw_arguments[index] == "}":
            break
        if raw_arguments[index] != ",":
            break
        index += 1
    substantive = any(recovered.get(field) for field in (
        "conclusion", "facts", "inferences", "hypotheses", "recommendations",
    ))
    if not substantive:
        return None
    limitations = recovered.get("limitations")
    if not isinstance(limitations, list):
        limitations = []
        recovered["limitations"] = limitations
    limitations.append(
        "submit_analysis 参数被截断；服务端仅保留了可独立解析的字段，未推断缺失内容。"
    )
    recovered["_repair_events"] = [{
        "reason": "truncated_submit_analysis",
        "affected_field": "parseable_top_level_fields",
        "outcome": "deterministic_partial_salvage",
    }]
    return recovered


async def request_synthesis_correction(
    session: Any,
    connection: Any,
    messages: list[dict[str, str]],
    invalid_arguments: str,
    completion_token_budget: int,
    wall_time_seconds: float,
    run_id: str,
    iteration: int,
    *,
    deps: "ReadySynthesisDependencies",
) -> tuple[dict[str, Any] | None, dict[str, Any], str | None, str]:
    """Make the single allowed synthesis-only correction request.

    The caller owns the combined original+repair budget and the open model
    session.  A correction never receives business tools, and callers must
    locally synthesize on any error.
    """
    max_tokens = min(SYNTHESIS_REPAIR_MAX_TOKENS, max(0, completion_token_budget))
    if max_tokens <= 0 or wall_time_seconds <= 0:
        return None, {}, None, "budget_exhausted"
    payload = {
        "model": connection.model,
        "messages": [
            *messages,
            {"role": "system", "content": "上一条 submit_analysis 参数不完整。仅修复为一个完整 JSON 对象并再次调用 submit_analysis；不得输出正文、不得调用任何业务工具、不得补造证据。"},
            {"role": "user", "content": json.dumps({"invalid_submit_analysis": invalid_arguments[:6000]}, ensure_ascii=False)},
        ],
        "temperature": 0,
        "tools": [deps.submit_analysis_tool],
        "max_tokens": max_tokens,
        **deps.provider_request_options(connection.provider, False),
    }
    if connection.provider != "deepseek":
        payload["tool_choice"] = "auto"
    state: dict[str, Any] = {"answer_emitted": False, "suppress_embedded_tool_json": True}
    started = deps.perf_counter()
    deps.emit("model_call_started", run_id, phase="synthesis_repair", iteration=iteration,
              attempt=1, model=connection.model, message_count=len(payload["messages"]),
              business_tool_selection_enabled=False, completion_token_budget=max_tokens,
              wall_time_budget_ms=round(wall_time_seconds * 1000, 1))
    try:
        assistant, usage, response_id = await asyncio.wait_for(
            stream_result_model(session, payload, None, state),
            timeout=wall_time_seconds,
        )
    except Exception as exc:
        deps.emit("model_call_finished", run_id, status="error", phase="synthesis_repair",
                  iteration=iteration, attempt=1, model=connection.model,
                  duration_ms=round((deps.perf_counter() - started) * 1000, 1),
                  error_type=type(exc).__name__, answer_emitted=False,
                  business_tool_selection_enabled=False, repair_outcome="local_fallback")
        return None, {}, None, "unavailable_or_timeout"
    deps.emit("model_call_finished", run_id, status="success", phase="synthesis_repair",
              iteration=iteration, attempt=1, model=connection.model,
              duration_ms=round((deps.perf_counter() - started) * 1000, 1),
              input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0),
              total_tokens=usage.get("total_tokens", 0), answer_emitted=False,
              business_tool_selection_enabled=False, repair_outcome="submitted")
    return assistant, usage, response_id, "submitted"


@dataclass(slots=True)
class ReadySynthesisDependencies:
    submit_analysis_tool: dict[str, Any]
    synthesizer_system_message: Callable[[Any], str]
    synthesize_legacy_answer: Callable[..., Any]
    synthesize_submission: Callable[..., Any]
    ready_synthesis_fallback: Callable[[Any, Any, list[Any], str], Any]
    provider_request_options: Callable[..., dict[str, Any]]
    retryable_model_error: Callable[[Exception], bool]
    model_failure_reason: Callable[[Exception], str]
    model_retry_delay: Callable[[float, int, Exception], float]
    audit_assistant: Callable[[dict | None], dict]
    emit: Callable[..., None]
    stage_memory_messages: Callable[[str, list[dict] | None], list[dict[str, str]]]
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep
    perf_counter: Callable[[], float] = time.perf_counter


def ready_synthesis_messages(
    question: str,
    plan: Any,
    validation: Any,
    contract: Any,
    observations: list[Any],
    *,
    deps: ReadySynthesisDependencies,
    plan_metadata: dict | None = None,
) -> list[dict[str, str]]:
    evidence: list[dict[str, Any]] = []
    access = current_result_access() or ResultAccessRun()
    refs = []
    for index, item in enumerate(observations):
        result = item.result if item.status == "success" else None
        meta: dict[str, Any] | None = None
        ref = item.source_ref or f"TOOL:{index}"
        refs.append(ref if item.status == "success" else None)
        if item.status == "success":
            view = access.render(item.tool, result, call_id=item.source_ref or f"ready-{index}",
                source_ref=ref, scope=getattr(item, "arguments", {}), reuse_source=True)
            result, meta = view["data"], view.get("truncation")
        entry: dict[str, Any] = {
            "source_ref": item.source_ref,
            "tool": item.tool,
            "status": item.status,
            "result": result,
            "error": item.error,
        }
        if meta is not None:
            entry["truncation"] = dict(
                meta, note=truncation_prompt_note(item.tool, meta)
            )
        if item.status == "success":
            for field in ("result_access", "preview", "preview_format", "source_limit"):
                if field in view:
                    entry[field] = view[field]
        evidence.append(entry)
    task = {
        "question": question,
        "plan_id": plan.plan_id,
        "intent": plan.route_intent,
        **(plan_metadata or {}),
        **({"evidence_profile": plan.evidence_profile} if getattr(plan, "evidence_profile", None) else {}),
        "scope": {
            "type": plan.scope_contract.primary_scope_type,
            "ids": plan.scope_contract.primary_scope_ids,
        },
        "validation": {
            "coverage": validation.coverage,
            "risks": [item.message for item in validation.risks],
            "conflicts": [item.message for item in validation.conflicts],
        },
        "analysis_protocol": {
            "version": "2.0",
            "direct_facts": "声明语义、范围、时间和角色；调用级来源的 kind/grain 由服务端补全。",
            "composite_inferences": "关联至少两个已验证事实索引，并给出面向用户的依据和不确定性。",
        },
        "evidence": evidence,
    }
    messages = deps.stage_memory_messages("ready_synthesis", None) + [
        {
            "role": "system",
            "content": ("你是 Fab Copilot 的最终综合器。业务工具已由服务端确定性执行；依据下面已验证证据最终单独调用 submit_analysis。"
                        "仅当服务端提供 read_tool_result 时，可在剩余额度内先单独回读已保存结果；回读不产生新证据，不能重新查询或虚构业务来源。"),
        },
        {"role": "system", "content": deps.synthesizer_system_message(contract), "_fab_tool_result":True},
        {
            "role": "user",
            "_fab_tool_result":True,
            "_fab_evidence_refs": refs,
            "content": json.dumps(
                task, ensure_ascii=False, separators=(",", ":"), default=str
            ),
        },
    ]
    return messages if current_result_access() is not None else access.fit_messages({"messages": messages})


def ready_synthesis_fallback(
    validation: Any,
    contract: Any,
    observations: list[Any],
    reason: str,
    *,
    deps: ReadySynthesisDependencies,
    lookup_profile: str | None = None,
) -> Any:
    lookup = synthesize_duty_lookup(validation, contract, observations, profile=lookup_profile)
    if lookup is not None:
        return lookup
    succeeded = [item.source_ref for item in observations if item.status == "success"]
    failed = [item.source_ref for item in observations if item.status != "success"]
    coverage = validation.coverage
    lines = [
        (
            "本次证据检查不可用，不能给出已验证的生产诊断。"
            if getattr(validation, "assessment_status", None) == "check_failed"
            else "确定性取证已经完成，但模型综合阶段未能生成可验证的结构化结论。"
        ),
        f"必需证据覆盖 {coverage['required_covered']}/{coverage['required_total']}。",
        f"已完成来源：{', '.join(item for item in succeeded if item) or '无'}。",
    ]
    if failed:
        lines.append(f"未完成来源：{', '.join(item for item in failed if item)}。")
    lines.append(
        f"综合降级原因：{reason}。请稍后重试模型综合；本次不会重复执行制造数据工具。"
    )
    return deps.synthesize_legacy_answer(
        "\n\n".join(lines), contract,
        repair_events=({
            "reason": reason,
            "affected_field": "submit_analysis",
            "outcome": "local_evidence_safe_fallback",
        },),
    )


def synthesize_duty_lookup(validation, contract, observations, *, profile=None) -> SynthesizedAnswer | None:
    """Render fixed reports from the completed call, without a model rewrite."""
    component = profile or (getattr(contract, "evidence_policy_ref", None) or {}).get("component_id")
    if component not in {
        "equipment-cpk", "equipment-alarm-count", "equipment-alarm-reasons",
    } or validation.assessment_status != "checked":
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
            if (equipment, value) in verified and type(value) in {int, float}:
                metric = row.get("metric_name", "量测指标")
                samples = row.get("samples")
                detail = f"（样本 {samples}）" if type(samples) is int else ""
                lines.append(f"- {metric} 的 Cpk 为 {value}{detail}。")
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


def synthesize_ready_assistant(
    assistant: dict[str, Any],
    contract: Any,
    sources: list[dict],
    validation: Any,
    observations: list[Any],
    run_id: str,
    *,
    deps: ReadySynthesisDependencies,
) -> Any:
    """Accept exactly one structured submit_analysis call, with legacy fallback behavior."""
    tool_calls = assistant.get("tool_calls") or []
    if (
        len(tool_calls) == 1
        and tool_calls[0].get("function", {}).get("name") == "submit_analysis"
    ):
        try:
            raw_arguments = tool_calls[0].get("function", {}).get("arguments") or "{}"
            submission = json.loads(raw_arguments)
            if not isinstance(submission, dict):
                raise ValueError("submit_analysis 参数必须是 JSON 对象")
            return deps.synthesize_submission(
                submission, contract, sources, status="structured",
                repair_events=tuple(assistant.get("_server_repair_events", ())),
            )
        except Exception as exc:
            deps.emit(
                "answer_submission_rejected",
                run_id,
                iteration=1,
                error_type="invalid_json",
                error_message=str(exc),
                execution_mode="synthesis_only",
                repair_reason="truncated_or_invalid_submit_analysis",
                repair_outcome="local_evidence_safe_fallback",
            )
            salvaged = salvage_submit_analysis(raw_arguments)
            if salvaged is not None:
                repair_events = tuple(salvaged.pop("_repair_events", ()))
                return deps.synthesize_submission(
                    salvaged, contract, sources, status="repaired", repair_events=repair_events,
                )
            return deps.ready_synthesis_fallback(
                validation,
                contract,
                observations,
                "模型提交的结构化结果无效",
            )
    raw_content = str(assistant.get("content") or "")
    if not tool_calls and raw_content.strip():
        return deps.synthesize_legacy_answer(raw_content, contract, sources)
    return deps.ready_synthesis_fallback(
        validation,
        contract,
        observations,
        "模型没有提交允许的 submit_analysis 结果",
    )


async def request_ready_synthesis(
    session, connection, settings, messages, run_id, thinking, retry_budget, *, deps,
    thinking_effort="off", thinking_dialect="",
):
    access = current_result_access()
    if access is not None:
        messages = access.fit_messages({"messages": messages}, session)
    if access is None or not any(item.get("status") == "saved" for item in access.notices):
        return await _request_ready_once(session, connection, settings, messages, run_id, thinking, retry_budget,
            deps=deps, thinking_effort=thinking_effort, thinking_dialect=thinking_dialect)
    active_messages = list(messages)
    totals = {"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}
    for _ in range(6):
        if access.request_count >= 5 and access.reader is not None:
            access.reader.phase = "final"
        assistant, usage, response_id, state = await _request_ready_once(
            session,connection,settings,active_messages,run_id,thinking,retry_budget,
            deps=deps,thinking_effort=thinking_effort,thinking_dialect=thinking_dialect)
        for key in totals:
            totals[key] += int(usage.get(key,0) or 0)
        calls = assistant.get("tool_calls") or []
        reads = [call for call in calls if call.get("function",{}).get("name") == "read_tool_result"]
        if not reads:
            return assistant,totals,response_id,state
        if len(calls) != 1 or not access.can_read():
            raise ResultRequestLimit("回读必须单独调用且具有剩余额度")
        call = reads[0]
        page = await access.read(call["function"].get("arguments") or "{}")
        active_messages.extend([assistant, {"role":"tool","tool_call_id":call["id"],
            "content":json.dumps(page,ensure_ascii=False,separators=(",",":")),"_fab_result_read":True}])
    raise ResultRequestLimit("综合请求次数已用尽")


async def _request_ready_once(
    session: Any,
    connection: Any,
    settings: Any,
    messages: list[dict[str, str]],
    run_id: str,
    thinking: bool,
    retry_budget: int,
    *,
    deps: ReadySynthesisDependencies,
    thinking_effort: str = "off",
    thinking_dialect: str = "",
) -> tuple[dict[str, Any], dict[str, Any], str | None, dict[str, Any]]:
    payload: dict[str, Any] = {
        "model": connection.model,
        "messages": messages,
        "temperature": 0.15,
        "tools": [deps.submit_analysis_tool],
        "max_tokens": ready_synthesis_max_tokens(connection.provider, thinking),
        **deps.provider_request_options(
            connection.provider,
            thinking,
            thinking_effort,
            connection.model,
            thinking_dialect,
        ),
    }
    access = current_result_access()
    if access is not None and access.can_read() and any(item.get("status") == "saved" for item in access.notices):
        payload["tools"].append(access.tool_view())
    if not (connection.provider == "deepseek" and thinking):
        payload["tool_choice"] = "auto"
    for attempt in range(1, retry_budget + 2):
        started = deps.perf_counter()
        deps.emit(
            "model_call_started",
            run_id,
            phase="ready_plan_synthesis",
            iteration=1,
            attempt=attempt,
            model=connection.model,
            message_count=len(messages),
            thinking_requested=thinking,
            thinking_effective=False,
            reasoning_effort=payload.get("reasoning_effort")
            or (payload.get("chat_template_kwargs") or {}).get("reasoning_effort"),
            business_tool_selection_enabled=False,
            full_content={"request": payload},
        )
        state: dict[str, Any] = {
            "answer_emitted": False,
            "suppress_embedded_tool_json": True,
        }
        try:
            assistant, usage, response_id = await stream_result_model(session, payload, None, state)
        except Exception as exc:
            retryable = deps.retryable_model_error(exc)
            will_retry = retryable and attempt <= retry_budget
            deps.emit(
                "model_call_finished",
                run_id,
                status="error",
                phase="ready_plan_synthesis",
                iteration=1,
                attempt=attempt,
                model=connection.model,
                duration_ms=round((deps.perf_counter() - started) * 1000, 1),
                error_type=type(exc).__name__,
                retryable=retryable,
                will_retry=will_retry,
                answer_emitted=False,
                business_tool_selection_enabled=False,
                failure_reason=deps.model_failure_reason(exc),
                full_content={
                    "error_message": str(exc),
                    "traceback": traceback.format_exc(),
                },
            )
            if not will_retry:
                raise
            delay = deps.model_retry_delay(
                settings.model_retry_base_seconds, attempt, exc
            )
            deps.emit(
                "model_call_retry_scheduled",
                run_id,
                phase="ready_plan_synthesis",
                attempt=attempt,
                next_attempt=attempt + 1,
                delay_ms=round(delay * 1000, 1),
                error_type=type(exc).__name__,
            )
            await deps.sleep(delay)
            continue
        deps.emit(
            "model_call_finished",
            run_id,
            status="success",
            phase="ready_plan_synthesis",
            iteration=1,
            attempt=attempt,
            model=connection.model,
            duration_ms=round((deps.perf_counter() - started) * 1000, 1),
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
            finish_reason=state.get("finish_reason")
            or ("tool_calls" if assistant.get("tool_calls") else "stop"),
            response_id=response_id,
            first_content_ms=state.get("first_content_ms"),
            max_content_gap_ms=state.get("max_content_gap_ms", 0),
            content_delta_count=state.get("content_delta_count", 0),
            content_chars=state.get("content_chars", 0),
            stream_duration_ms=state.get("stream_duration_ms"),
            reasoning_length=int(state.get("reasoning_length", 0)),
            content_length=len(str(assistant.get("content") or "")),
            thinking_requested=thinking,
            thinking_effective=bool(
                thinking and int(state.get("reasoning_length", 0)) > 0
            ),
            reasoning_effort=payload.get("reasoning_effort")
            or (payload.get("chat_template_kwargs") or {}).get("reasoning_effort"),
            business_tool_selection_enabled=False,
            full_content={"response": deps.audit_assistant(assistant)},
        )
        invalid_arguments = _invalid_submit_arguments(assistant)
        if invalid_arguments is not None:
            token_cap = ready_synthesis_max_tokens(connection.provider, thinking)
            used = int(usage.get("completion_tokens", 0) or 0)
            repaired, repair_usage, repair_response_id, repair_outcome = await request_synthesis_correction(
                session, connection, messages, invalid_arguments,
                token_cap - used, SYNTHESIS_REPAIR_MAX_SECONDS - (deps.perf_counter() - started),
                run_id, 1, deps=deps,
            )
            if repaired is not None:
                repaired_submission = valid_submit_analysis(repaired)
                if repaired_submission is not None:
                    repaired["_server_repair_events"] = ({
                        "reason": "truncated_or_invalid_submit_analysis",
                        "affected_field": "submit_analysis",
                        "outcome": "model_correction_accepted",
                    },)
                    repaired["tool_calls"][0]["function"]["arguments"] = json.dumps(repaired_submission, ensure_ascii=False)
                    assistant = repaired
                    response_id = repair_response_id or response_id
                    usage = {
                        key: int(usage.get(key, 0) or 0) + int(repair_usage.get(key, 0) or 0)
                        for key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                    }
                    deps.emit("answer_submission_repair", run_id, iteration=1,
                              repair_reason="truncated_or_invalid_submit_analysis",
                              repair_outcome=repair_outcome)
                else:
                    deps.emit("answer_submission_repair", run_id, iteration=1,
                              repair_reason="truncated_or_invalid_submit_analysis",
                              repair_outcome="invalid_correction_response")
            else:
                deps.emit("answer_submission_repair", run_id, iteration=1,
                          repair_reason="truncated_or_invalid_submit_analysis",
                          repair_outcome=repair_outcome)
        return assistant, usage, response_id, state
    raise RuntimeError("模型综合请求未返回结果")
