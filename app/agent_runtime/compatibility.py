from __future__ import annotations

import asyncio
import functools
import inspect
import json
import time
import traceback
import uuid
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

import httpx

from .tools.catalog import TOOLS  # noqa: F401 - legacy dynamic export
from .tools.registry import TOOL_HANDLERS, search_agent_knowledge
from .contracts import PlanningStageResult, ProgressCallback
from .dependencies import (
    AvailabilityDependencies as CoordinatorAvailabilityDependencies,  # noqa: F401 - legacy dynamic export
    CoordinatorDependencies,
    LoopDependencies as CoordinatorLoopDependencies,  # noqa: F401 - legacy dynamic export
    ModelDependencies as CoordinatorModelDependencies,  # noqa: F401 - legacy dynamic export
    PreparationDependencies as CoordinatorPreparationDependencies,  # noqa: F401 - legacy dynamic export
    ReadyDependencies as CoordinatorReadyDependencies,  # noqa: F401 - legacy dynamic export
)
from .preparation import (
    ContextProtocolError as _RuntimeContextProtocolError,
    prepare_agent_run,  # noqa: F401 - legacy dynamic export
)
from .preparation.context import (
    ContextStageDependencies,
    ResolverDependencies,
    context_json_arguments as _context_json_arguments_runtime,
    context_protocol_correction as _context_protocol_correction_runtime,
    normalized_context_protocol_error as _normalized_context_protocol_error_runtime,
    resolve_conversation_turn as _resolve_conversation_turn_runtime,
    strip_json_fence as _strip_json_fence_runtime,
)
from .preparation.pipeline import PreparationDependencies
from .preparation.planning import PlanningDependencies
from .preparation.routing import RoutingDependencies
from .execution import (
    AgentLoopContext,  # noqa: F401 - legacy dynamic export
    execute_ready_plan as _execute_ready_plan_runtime,
    ready_step_order as _ready_step_order_runtime,
    run_agent_loop as _run_agent_loop_runtime,  # noqa: F401 - legacy dynamic export
)
from .execution.ready_dispatch import ReadyDispatchBinding
from .retrieval import (
    RetrievalDependencies,
    has_knowledge_fallback_disclosure as _has_knowledge_fallback_disclosure_runtime,
    knowledge_fallback_state as _knowledge_fallback_state_runtime,
    normalize_general_knowledge_answer as _normalize_general_knowledge_answer_runtime,
    prefetch_general_knowledge as _prefetch_general_knowledge_runtime,
    usable_knowledge_result as _usable_knowledge_result_runtime,
)
from .synthesis import (
    OfflineAnswerDependencies,
    ReadySynthesisDependencies,
    build_ready_model_unavailable_result as _build_ready_model_unavailable_result_runtime,  # noqa: F401 - legacy dynamic export
    build_result as _build_result_runtime,  # noqa: F401 - legacy dynamic export
    offline_answer as _offline_answer_runtime,
    ready_synthesis_fallback as _ready_synthesis_fallback_runtime,
    ready_synthesis_messages as _ready_synthesis_messages_runtime,
    request_synthesis_correction as _request_synthesis_correction_runtime,
    request_ready_synthesis as _request_ready_synthesis_runtime,
    synthesize_ready_assistant as _synthesize_ready_assistant_runtime,
)
from .telemetry import (
    emit_answer_synthesis as _emit_answer_synthesis_runtime,
    notify as _notify_runtime,
    stream_answer as _stream_answer_runtime,
    trace_reference_counts as _trace_reference_counts_runtime,
)
from .tools.executor import (
    execute_registered_tool as _execute_registered_tool_runtime,
    parse_tool_arguments as _parse_tool_arguments_runtime,
)
from ..evidence.answer_synthesizer import (
    MODEL_KNOWLEDGE_DISCLOSURE,
    MODEL_KNOWLEDGE_REF,
    SUBMIT_ANALYSIS_TOOL,
    AnswerSynthesisReport,
    create_answer_contract,
    synthesize_legacy_answer,
    synthesize_submission,
    synthesizer_system_message,
)
from .assistant_capabilities import build_meta_response
from ..telemetry.audit import content_fingerprint, emit
from ..core.settings import Settings, get_settings  # noqa: F401 - legacy dynamic export
from ..memory_system.contracts import ContextResolution
from ..memory_system.context.builder import (
    context_system_message,  # noqa: F401 - legacy dynamic export
    build_stage_memory_messages,
)
from ..memory_system.context.history import build_contextualizer_messages
from ..memory_system.context.protocol import CONTEXTUALIZER_RESPONSE_FORMAT
from ..memory_system.context.resolver import (
    resolve_question_context,
    semantic_context_resolution,
    unresolved_context,
)
from ..conversation.decision_arbiter import arbitrate_decision, recover_active_flow
from ..bootstrap.evidence_assembly import synthesize_duty_lookup, validate_evidence
from ..evidence.validator import (
    EvidenceObservation,
    validator_system_message,  # noqa: F401 - legacy dynamic export
)
from ..intent_runtime.contracts import IntentRoute
from ..intent_runtime.routing import route_question, routing_system_message  # noqa: F401 - legacy dynamic export
from ..intent_runtime.rules import INTENT_LABELS
from ..knowledge.decision import (
    RetrievalDecision,
    assess_retrieval,
    required_scopes,
    retrieval_system_message,  # noqa: F401 - legacy dynamic export
    rewrite_query,
    usable_result,
)
from .execution.loop_guard import ToolLoopGuard
from ..model_gateway.compatibility import provider_request_options
from ..model_gateway.gateway import HttpModelGateway
from ..model_gateway.health import (
    claim_model_call,
    get_model_health,
    record_model_failure,
    record_model_success,
)
from ..model_gateway.registry import effective_agent_settings, public_user_model_config  # noqa: F401 - legacy dynamic export
from ..model_gateway.streaming import (
    audit_assistant,
    model_error_category,
    model_retry_delay,
    retryable_model_error,
    stream_completion,
)
from ..bootstrap.default_coordinator_assembly import build_default_coordinator_dependencies
from ..planning_runtime.contracts import ExecutionPlan, PlanStep
from ..planning_runtime.service import create_execution_plan, planner_system_message  # noqa: F401 - legacy dynamic export
from app.core.manufacturing_terms import MANUFACTURING_STEPS as MANUFACTURING_STEPS
from app.tools.equipment_health.reports import equipment_health
from app.tools.production_reports.reports import fab_overview
from ..conversation.turn_decision import TurnDecision, build_turn_decision

if TYPE_CHECKING:
    from app.planning_runtime.playbook_contracts import PlaybookSelection

LEGACY_SYSTEM_PROMPT = f"""你是晶圆厂制造分析 Agent「Fab Copilot」。你的职责是基于工具返回的真实数据回答问题。

当前日期是 {date.today().isoformat()}。用户说“最近N天”时，以这个日期为结束日期准确计算起始日期；未指定时间范围时使用最近90天。

规则：
1. 涉及数字、趋势、设备、批次时必须先调用数据工具，不得猜测。
2. 涉及 SOP、规范、处置建议、工艺解释或历史经验时调用 search_knowledge。该工具会联合检索当前用户个人知识、正式知识与历史案例，引用时必须使用返回的 reference_id，格式为 [来源 PERSONAL-编号]、[来源 KB-数字] 或 [来源 CASE-编号]。引用只放在支撑对应内容的位置，不在答案末尾重复列出或总结来源。
3. 先给结论，再给证据；区分事实、推断和建议。不要宣称相关性就是因果性。
4. 报告百分比时说明时间范围和样本量。若数据不足，明确说明。
5. 不执行写库操作。高风险建议（停机、报废、配方变更）必须要求工程师复核。
6. 回答使用简洁中文，日期使用 YYYY-MM-DD。
7. 本演示系统的制程能力判定统一使用 Cpk 1.33：低于 1.33 为能力不足，1.33 至 1.67 为观察区间，高于或等于 1.67 为稳定；不得自行改写阈值。
8. 历史案例只能用于生成和排序根因假设，不能证明当前问题具有相同根因。必须结合当前制造数据说明案例的相似点、差异和待验证项。
9. 检索结果包含 retrieval.confidence、final_score 和 selection_reason。若所有结果均为 low，必须说明检索证据不足并请求补充站点、设备、缺陷或时间范围；不得用低置信度材料形成确定性结论。
10. 需要调用工具时直接返回 tool_calls，该轮 content 必须为空；只有所有工具调用完成后的最终结论才输出文字。
11. 企业数据工具返回的是可复现模拟数据。get_enterprise_fab_summary 的 aggregation.exact=false 表示确定性投影，不得把 simulated=true 的结果表述为真实生产观测，也不得把 query_enterprise_data 样本外推为全量统计。
12. 只有用户明确询问企业模拟数据、数据规模、数据接口或投影分析时才使用 enterprise 工具；日常设备、批次、良率和异常分析继续使用标准制造数据工具，禁止在同一结论中无说明地混合两套数据口径。
13. 系统会在用户问题前提供 intent_route。它只用于限定分析范围和推荐取证工具，不是制造事实；若标记需要澄清，不得用无范围的工具调用代替澄清。
14. domain_playbook 定义当前领域的证据与回答契约。必须优先覆盖 required=true 的证据；缺失时明确降级结论，不得宣称模板本身就是证据。
15. execution_plan 是当前问题的结构化取证计划。按 depends_on 处理步骤依赖，使用给定参数并覆盖 required=true 的步骤；计划或预算本身不代表工具已经执行成功。
16. runtime_guard 会强制限制总工具数、单工具次数、相同参数重复调用和无进展轮次。进入仅综合模式后不得继续调用工具，必须基于已有证据作答并说明证据缺口。
17. evidence_validation 是对实际工具证据的确定性校验结果。逐条核对结论及其引用，披露相关的缺失、部分覆盖、样本风险、时间或范围偏差、低置信度来源和事实冲突。
18. 对已选择 Domain Playbook 的问题，最终答案必须调用 submit_analysis 提交面向用户的结构化内容；不要输出隐藏思维链。事实必须有合法证据引用，推断、假设、建议和限制必须分开提交。
19. search_knowledge 已执行但没有返回可用内容时，可以用模型通用知识回答一般性技术问题，但必须明确告知用户知识库无结果；不得把模型通用知识表述为厂内 SOP、配方、规格、历史案例或当前生产事实。
20. intent_route.intent=general_knowledge 时，服务端会先分别检索个人知识与工厂知识并提供 knowledge_retrieval 判定。必须遵守该判定：优先使用可用来源，只有明确允许时才补充模型通用知识；不得索要无关的制程、设备、批次或时间范围。
21. intent_route.intent=conversation 时只回答助手身份、能力或问候，不调用知识库、制造数据或模型工具，也不附加知识库无结果声明。

数据库字段提示：
- lots: lot_id, product, technology_nm, route, priority, start_time, complete_time, status, wafer_count, good_wafers, yield_rate(0-1), cycle_time_hours, hold_hours
- process_runs: lot_id, operation_seq, layer_name, process_step, equipment_id, chamber, recipe, run_time, queue_hours, rework_flag, temperature_c, pressure_torr, duration_sec, thickness_nm, uniformity_pct, defect_density, measurement_name, measurement_value, measurement_unit, spec_lsl, spec_usl, pass_flag, excursion_code
- equipment_events: equipment_id, event_time, event_type, duration_minutes, severity, reason
- defect_records: lot_id, detected_time, process_step, defect_type, count, disposition
- sensor_readings: lot_id, operation_seq, process_step, equipment_id, chamber, sample_time, signal_name, signal_value, signal_unit, is_missing, is_outlier
- equipment_state_intervals: equipment_id, chamber, start_time, duration_minutes, semi_e10_state, reason
- wafer_maps: lot_id, wafer_no, detected_time, process_step, equipment_id, pattern_class, tested_dies, failed_dies

simulation_scenarios 为评测真值表，Agent 无权访问，不得尝试查询。
"""

_DEFAULT_PLANNING_RULES = {
    "7.": "7. 依据本次量测的规格、样本和已提供的判定标准解释 Cpk。缺少适用门槛时只报告读数与限制。",
    "11.": "11. 依据工具返回的来源、覆盖范围及模拟标记解释数据。aggregation.exact=false 表示投影；抽样或截断结果仅代表已返回记录。",
    "12.": "12. 按问题和已授权范围选择工具，引用各自来源。跨来源汇总前确认口径一致。",
    "14.": "14. 计划和证据校验定义本轮需要覆盖的证据。必须优先覆盖 required=true 的证据，缺失时说明缺口并收窄结论。",
    "18.": "18. 计划要求结构化回答时，使用 submit_analysis 提交面向用户的内容。事实应引用合法证据，推断、假设、建议与限制分别提交。输出只包含可公开的内容。",
}
_DEFAULT_PROMPT_PREFIX = "\n".join(
    _DEFAULT_PLANNING_RULES.get(line.partition(".")[0] + ".", line)
    for line in LEGACY_SYSTEM_PROMPT.split("\n数据库字段提示：", 1)[0].split("\n")
)
_DEFAULT_PROMPT_PREFIX = _DEFAULT_PROMPT_PREFIX.replace(
    "simulation_scenarios 为评测真值表，Agent 无权访问，不得尝试查询。",
    "评测真值数据仅供系统使用，Agent 无权访问，不得尝试查询。",
)
SYSTEM_PROMPT = _DEFAULT_PROMPT_PREFIX + """

22. 只能调用服务端提供的具名结构化工具及其已声明参数；不得生成或请求 SQL、表名、字段目录、查询文本或其他未声明的数据访问方式。
"""


async def _notify(progress: ProgressCallback | None, event: dict) -> None:
    await _notify_runtime(progress, event)


async def _stream_answer(progress: ProgressCallback | None, answer: str) -> None:
    await _stream_answer_runtime(
        progress,
        answer,
        notify_callback=_notify,
        yield_control=asyncio.sleep,
    )


def _emit_answer_synthesis(run_id: str, report: AnswerSynthesisReport) -> None:
    _emit_answer_synthesis_runtime(
        run_id,
        report,
        emit_event=emit,
    )


def _trace_reference_counts(result: dict[str, Any]) -> dict[str, int]:
    return _trace_reference_counts_runtime(
        result,
        model_knowledge_ref=MODEL_KNOWLEDGE_REF,
    )


def _offline_answer(
    question: str,
    intent_route: IntentRoute,
    playbook_selection: PlaybookSelection,
    execution_plan: ExecutionPlan,
    loop_guard: ToolLoopGuard,
    context_resolution: ContextResolution | None = None,
    turn_decision: TurnDecision | None = None,
    runtime_context: dict | None = None,
    run_id: str | None = None,
    fallback_reason: str = "missing_api_key",
) -> dict:
    planning = PlanningStageResult(
        execution_plan,
        functools.partial(validate_evidence, execution_plan, playbook_selection.selected_playbook),
        result_metadata={"domain_playbook": playbook_selection.to_dict()},
    )
    return _offline_answer_for_plan(
        question, intent_route, planning, loop_guard, context_resolution, turn_decision,
        runtime_context, run_id, fallback_reason, legacy_replay=True,
    )


def _offline_answer_for_plan(
    question: str,
    intent_route: IntentRoute,
    planning: PlanningStageResult,
    loop_guard: ToolLoopGuard,
    context_resolution: ContextResolution | None = None,
    turn_decision: TurnDecision | None = None,
    runtime_context: dict | None = None,
    run_id: str | None = None,
    fallback_reason: str = "missing_api_key",
    *,
    legacy_replay: bool = False,
) -> dict:
    return _offline_answer_runtime(
        question, intent_route, planning, loop_guard,
        context_resolution, turn_decision, runtime_context, run_id, fallback_reason,
        deps=OfflineAnswerDependencies(
            create_answer_contract=create_answer_contract,
            synthesize_legacy_answer=synthesize_legacy_answer, build_meta_response=build_meta_response,
            fab_overview=fab_overview, equipment_health=equipment_health, emit=emit,
            evidence_observation_type=EvidenceObservation,
        ),
        legacy_replay=legacy_replay,
    )


def _routing_progress_message(route: IntentRoute) -> str:
    if route.intent == "unknown":
        return "尚未识别明确分析目标，正在准备澄清问题"
    if route.intent == "ambiguous":
        return "识别到多个分析目标，正在确认优先路径"
    if route.intent == "general_knowledge":
        return "已识别为知识问题，正在检索个人知识与工厂知识"
    if route.intent == "conversation":
        return "已识别为助手对话，正在直接回答"
    scope = "、".join(route.equipment_ids or route.process_steps)
    scope_text = f" · {scope}" if scope else ""
    return f"已识别为{route.intent_label}{scope_text}，正在限定数据范围"


def _playbook_progress_message(selection: PlaybookSelection) -> str:
    if selection.selected_playbook is not None:
        playbook = selection.selected_playbook
        return f"已加载 {playbook.title} · v{playbook.playbook_version}"
    if selection.status == "clarification_required":
        return "存在多个领域模板，正在等待确认主分析目标"
    return "当前问题使用通用分析规则"


def select_playbook(route: IntentRoute) -> PlaybookSelection:
    from ..planning_runtime.playbooks import select_playbook as select

    return select(route)


def playbook_system_message(selection: PlaybookSelection) -> str:
    from ..planning_runtime.playbooks import playbook_system_message as render

    return render(selection)


def _legacy_plan_fields(plan: ExecutionPlan) -> dict:
    return {"playbook_id": plan.playbook_id, "playbook_version": plan.playbook_version}


def _legacy_loop_guard(plan: ExecutionPlan) -> ToolLoopGuard:
    if plan.playbook_id is None:
        return ToolLoopGuard(plan)
    return ToolLoopGuard(plan, unplanned_tool_message="{tool} 不在当前 Domain Playbook 的确定性执行计划中。")


async def _legacy_plan_request(
    question: str, route: IntentRoute, run_id: str, progress: ProgressCallback | None
) -> PlanningStageResult:
    selection = select_playbook(route)
    selected = selection.selected_playbook
    payload = selection.to_dict()
    emit(
        "playbook_selected", run_id, status=selection.status, route_intent=route.intent,
        playbook_id=selected.playbook_id if selected else None,
        playbook_version=selected.playbook_version if selected else None,
        candidate_playbooks=[item.playbook_id for item in selection.candidate_playbooks],
    )
    await _notify(progress, {
        "event": "stage", "stage": "playbook",
        "message": _playbook_progress_message(selection), "playbook": payload,
    })
    plan = create_execution_plan(question, route, selection)
    return PlanningStageResult(
        plan, functools.partial(validate_evidence, plan, selected),
        system_messages=(playbook_system_message(selection), planner_system_message(plan)),
        result_metadata={"domain_playbook": payload},
        audit_metadata=_legacy_plan_fields(plan),
        local_synthesis=plan.playbook_id in _LEGACY_LOOKUP_PROFILES,
    )


def _plan_progress_message(plan: ExecutionPlan) -> str:
    if plan.status == "ready":
        return f"执行计划已生成 · {len(plan.steps)} 步 · 预算 {plan.budget.max_tool_calls} 次工具调用"
    if plan.status == "clarification_required":
        return "执行计划等待补充必要范围"
    return "当前问题不使用领域执行计划"


def _emit_evidence_validation(run_id: str, iteration: int, validation: dict[str, Any]) -> None:
    coverage = validation["coverage"]
    emit(
        "evidence_validation_completed",
        run_id,
        iteration=iteration,
        plan_id=validation["plan_id"],
        required_total=coverage["required_total"],
        required_covered=coverage["required_covered"],
        required_coverage_pct=coverage["required_coverage_pct"],
        risk_count=len(validation["risks"]),
        conflict_count=len(validation["conflicts"]),
    )


def _knowledge_fallback_state(
    intent_route: IntentRoute,
    observations: list[EvidenceObservation],
    sources: dict[str, dict],
) -> dict[str, Any]:
    return _knowledge_fallback_state_runtime(
        intent_route,
        observations,
        sources,
        model_knowledge_disclosure=MODEL_KNOWLEDGE_DISCLOSURE,
    )


def _usable_knowledge_result(query: str, result: dict[str, Any]) -> bool:
    return _usable_knowledge_result_runtime(query, result, usable_result=usable_result)


def _parse_tool_arguments(raw_arguments: Any) -> tuple[dict[str, Any], Exception | None]:
    """Compatibility facade for one model tool argument payload."""
    parsed = _parse_tool_arguments_runtime(raw_arguments)
    return parsed.arguments, parsed.error


def _execute_registered_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Compatibility facade resolving the live mutable tool registry."""
    return _execute_registered_tool_runtime(name, arguments, TOOL_HANDLERS)


def _normalize_general_knowledge_answer(answer: str) -> str:
    return _normalize_general_knowledge_answer_runtime(answer)


def _has_knowledge_fallback_disclosure(answer: str) -> bool:
    return _has_knowledge_fallback_disclosure_runtime(answer)


def _ready_step_order(plan: ExecutionPlan) -> tuple[PlanStep, ...]:
    """Compatibility facade for the extracted ready-plan ordering stage."""
    return _ready_step_order_runtime(plan)


async def _execute_ready_plan(
    plan: ExecutionPlan,
    loop_guard: ToolLoopGuard,
    run_id: str,
    progress: ProgressCallback | None,
    *,
    dispatch_binding: ReadyDispatchBinding | None = None,
) -> tuple[list[dict[str, Any]], list[EvidenceObservation], dict[str, dict[str, Any]]]:
    """Compatibility facade using current module globals as live dependencies."""
    if dispatch_binding is not None:
        return await _execute_ready_plan_runtime(
            plan, loop_guard, run_id, progress,
            notify=_notify,
            emit_event=emit,
            execute_tool=None,
            usable_knowledge_result=_usable_knowledge_result,
            dispatch_binding=dispatch_binding,
        )
    return await _execute_ready_plan_runtime(
        plan, loop_guard, run_id, progress,
        notify=_notify,
        emit_event=emit,
        execute_tool=_execute_registered_tool,
        usable_knowledge_result=_usable_knowledge_result,
    )


def _ready_synthesis_dependencies(*, fallback=None) -> ReadySynthesisDependencies:
    """Resolve synthesis facades at call time so legacy patches remain live."""
    return ReadySynthesisDependencies(
        submit_analysis_tool=SUBMIT_ANALYSIS_TOOL,
        synthesizer_system_message=synthesizer_system_message,
        synthesize_legacy_answer=synthesize_legacy_answer,
        synthesize_submission=synthesize_submission,
        ready_synthesis_fallback=_ready_synthesis_fallback_for_plan if fallback is None else fallback,
        provider_request_options=provider_request_options,
        retryable_model_error=_retryable_model_error,
        model_failure_reason=_model_failure_reason,
        model_retry_delay=_model_retry_delay,
        audit_assistant=_audit_assistant,
        emit=emit,
        stage_memory_messages=build_stage_memory_messages,
        sleep=asyncio.sleep,
        perf_counter=time.perf_counter,
    )


def _ready_synthesis_messages(
    question: str,
    plan: ExecutionPlan,
    validation: Any,
    contract: Any,
    observations: list[EvidenceObservation],
) -> list[dict[str, str]]:
    return _ready_synthesis_messages_for_plan(
        question, plan, validation, contract, observations,
        plan_metadata=_legacy_plan_fields(plan),
    )


def _ready_synthesis_messages_for_plan(
    question: str,
    plan: ExecutionPlan,
    validation: Any,
    contract: Any,
    observations: list[EvidenceObservation],
    *,
    plan_metadata: dict | None = None,
) -> list[dict[str, str]]:
    return _ready_synthesis_messages_runtime(
        question, plan, validation, contract, observations, deps=_ready_synthesis_dependencies(),
        plan_metadata=plan_metadata,
    )


_LEGACY_LOOKUP_PROFILES = {
    "PB-DUTY-CPK": "equipment-cpk",
    "PB-DUTY-ALARMS": "equipment-alarm-count",
}


def _ready_synthesis_fallback(
    validation: Any,
    contract: Any,
    observations: list[EvidenceObservation],
    reason: str,
):
    return _ready_synthesis_fallback_for_plan(
        validation, contract, observations, reason,
        lookup_profile=_LEGACY_LOOKUP_PROFILES.get(
            (getattr(contract, "evidence_policy_ref", None) or {}).get("component_id")
        ),
    )


def _ready_synthesis_fallback_for_plan(
    validation: Any,
    contract: Any,
    observations: list[EvidenceObservation],
    reason: str,
    *,
    lookup_profile: str | None = None,
):
    report = synthesize_duty_lookup(validation, contract, observations, profile=lookup_profile)
    if report is not None:
        return report
    return _ready_synthesis_fallback_runtime(
        validation, contract, observations, reason, deps=_ready_synthesis_dependencies(),
    )


async def _request_ready_synthesis_session(
    session: Any,
    connection: Any,
    settings: Any,
    messages: list[dict[str, str]],
    run_id: str,
    thinking: bool,
    retry_budget: int,
    *,
    thinking_effort: str = "off",
    thinking_dialect: str = "",
) -> tuple[dict[str, Any], dict[str, Any], str | None, dict[str, Any]]:
    """Synthesis-only model request over an open ModelGatewayPort session."""
    return await _request_ready_synthesis_runtime(
        session, connection, settings, messages, run_id, thinking, retry_budget,
        thinking_effort=thinking_effort,
        thinking_dialect=thinking_dialect,
        deps=_ready_synthesis_dependencies(),
    )



async def _request_synthesis_correction_session(
    session: Any,
    connection: Any,
    messages: list[dict[str, str]],
    invalid_arguments: str,
    completion_token_budget: int,
    wall_time_seconds: float,
    run_id: str,
    iteration: int,
) -> tuple[dict[str, Any] | None, dict[str, Any], str | None, str]:
    """One synthesis-only correction request over an open ModelGatewayPort session."""
    return await _request_synthesis_correction_runtime(
        session, connection, messages, invalid_arguments,
        completion_token_budget, wall_time_seconds, run_id, iteration,
        deps=_ready_synthesis_dependencies(),
    )


def _synthesize_ready_assistant(
    assistant: dict[str, Any],
    contract: Any,
    sources: list[dict],
    validation: Any,
    observations: list[EvidenceObservation],
    run_id: str,
) -> Any:
    """Compatibility facade for final Ready assistant parsing."""
    return _synthesize_ready_assistant_for_plan(
        assistant, contract, sources, validation, observations, run_id,
        fallback=_ready_synthesis_fallback,
    )


def _synthesize_ready_assistant_for_plan(
    assistant: dict[str, Any],
    contract: Any,
    sources: list[dict],
    validation: Any,
    observations: list[EvidenceObservation],
    run_id: str,
    *,
    fallback=None,
) -> Any:
    return _synthesize_ready_assistant_runtime(
        assistant,
        contract,
        sources,
        validation,
        observations,
        run_id,
        deps=_ready_synthesis_dependencies(fallback=fallback),
    )


async def _prefetch_general_knowledge(
    question: str,
    run_id: str,
    loop_guard: ToolLoopGuard,
    observations: list[EvidenceObservation],
    trace: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    progress: ProgressCallback | None,
    *,
    dispatch_binding: Any = None,
) -> RetrievalDecision:
    return await _prefetch_general_knowledge_runtime(
        question,
        run_id,
        loop_guard,
        observations,
        trace,
        sources,
        progress,
        deps=RetrievalDependencies(
            required_scopes=required_scopes,
            rewrite_query=rewrite_query,
            assess_retrieval=assess_retrieval,
            execute_tool=_execute_registered_tool,
            usable_result=_usable_knowledge_result,
            notify=_notify,
            emit=emit,
            perf_counter=time.perf_counter,
        ),
        dispatch_binding=dispatch_binding,
    )


async def _stream_completion(
    client: httpx.AsyncClient,
    endpoint: str,
    headers: dict,
    request_payload: dict,
    progress: ProgressCallback | None,
    stream_state: dict[str, Any] | None = None,
    *, api_format: str = "openai_chat", continuations: dict | None = None,
) -> tuple[dict, dict, str | None]:
    return await stream_completion(
        client,
        endpoint,
        headers,
        request_payload,
        progress,
        stream_state,
        notify=_notify,
        disclosure_checker=_has_knowledge_fallback_disclosure,
        api_format=api_format,
        continuations=continuations,
    )


def _audit_assistant(assistant: dict | None) -> dict:
    return audit_assistant(assistant)


def _retryable_model_error(exc: Exception) -> bool:
    return retryable_model_error(exc)


def _model_error_category(exc: Exception) -> str:
    return model_error_category(exc)


def _model_failure_reason(exc: Exception) -> str:
    """Classify audits without presenting local protocol faults as network failures."""
    if isinstance(exc, ContextProtocolError):
        return exc.code
    if _retryable_model_error(exc):
        return _model_error_category(exc)
    if isinstance(exc, (ValueError, json.JSONDecodeError)):
        return "protocol_error"
    return "internal_error"


def _model_retry_delay(base_seconds: float, retry_number: int, exc: Exception) -> float:
    return model_retry_delay(base_seconds, retry_number, exc)


ContextProtocolError = _RuntimeContextProtocolError

def _strip_json_fence(content: str) -> str:
    return _strip_json_fence_runtime(content)


def _context_json_arguments(assistant: dict) -> dict:
    return _context_json_arguments_runtime(assistant, protocol_error=ContextProtocolError)


def _context_protocol_correction(error: ContextProtocolError) -> dict:
    return _context_protocol_correction_runtime(error)


def _normalized_context_protocol_error(error: ContextProtocolError, finish_reason: str | None) -> ContextProtocolError:
    return _normalized_context_protocol_error_runtime(error, finish_reason)


async def _resolve_conversation_turn(
    question: str,
    history: list[dict] | None,
    settings: Any,
    run_id: str,
    progress: ProgressCallback | None,
    direct_route: IntentRoute | None = None,
    thinking: bool = False,
    health_model_id: str | None = None,
    health_recovery_trial: bool = False,
) -> tuple[ContextResolution, dict]:
    return await _resolve_conversation_turn_runtime(
        question,
        history,
        settings,
        run_id,
        progress,
        direct_route,
        thinking,
        health_model_id,
        health_recovery_trial,
        deps=_agent_preparation_dependencies().context.resolver,
    )


def _agent_preparation_dependencies(*, plan_request=None) -> PreparationDependencies:
    """Resolve compatibility dependencies when a run starts, not at import time."""
    return PreparationDependencies(
        context=ContextStageDependencies(
            resolver=ResolverDependencies(
                resolve_question_context=resolve_question_context,
                unresolved_context=unresolved_context,
                build_messages=build_contextualizer_messages,
                response_format=CONTEXTUALIZER_RESPONSE_FORMAT,
                provider_options=provider_request_options,
                model_gateway=HttpModelGateway(
                    client_factory=httpx.AsyncClient,
                    stream_completion=_stream_completion,
                ),
                semantic_resolution=semantic_context_resolution,
                notify=_notify,
                emit=emit,
                perf_counter=time.perf_counter,
                timeout=asyncio.timeout,
                sleep=asyncio.sleep,
                failure_reason=_model_failure_reason,
                retryable_error=_retryable_model_error,
                error_category=_model_error_category,
                retry_delay=_model_retry_delay,
                audit_assistant=_audit_assistant,
                record_failure=record_model_failure,
                record_success=record_model_success,
                content_fingerprint=content_fingerprint,
            ),
            notify=_notify,
            emit=emit,
            perf_counter=time.perf_counter,
            isinstance_settings=lambda value: isinstance(value, Settings),
            public_model_config=public_user_model_config,
            route_question=route_question,
            get_model_health=get_model_health,
            claim_model_call=claim_model_call,
            resolve_turn=_resolve_conversation_turn,
        ),
        routing=RoutingDependencies(
            route_question=route_question,
            recover_active_flow=recover_active_flow,
            arbitrate_decision=arbitrate_decision,
            build_turn_decision=build_turn_decision,
            intent_labels=set(INTENT_LABELS),
            notify=_notify,
            emit=emit,
            perf_counter=time.perf_counter,
            progress_message=_routing_progress_message,
        ),
        planning=PlanningDependencies(
            plan_request=plan_request if plan_request is not None else _legacy_plan_request,
            notify=_notify,
            emit=emit,
            plan_message=_plan_progress_message,
        ),
    )


def _coordinator_dependencies() -> CoordinatorDependencies:
    """Capture current module facades for one coordinator invocation."""
    return build_default_coordinator_dependencies(globals())

from types import FunctionType
from collections.abc import Callable

_FACADE_NAMES = [
    name for name, value in globals().items()
    if callable(value) and getattr(value, "__module__", None) == __name__
    and name not in {"_RuntimeContextProtocolError"}
]
_TEMPLATE_FUNCTIONS = {name: globals()[name] for name in _FACADE_NAMES}
_EXPORT_NAMES = [
    name for name in globals()
    if not name.startswith("__") and name not in {"FunctionType", "Callable"}
]

class AgentCompatibilityFacade:
    """Run compatibility templates against a fresh app.agent_runtime.service namespace snapshot."""

    def __init__(self, namespace_provider: Callable[[], dict[str, Any]]):
        self._namespace_provider = namespace_provider

    def call(self, name: str, *args, **kwargs):
        ns = dict(self._namespace_provider())
        template = _TEMPLATE_FUNCTIONS[name]
        bound = FunctionType(template.__code__, ns, template.__name__, template.__defaults__, template.__closure__)
        bound.__kwdefaults__ = template.__kwdefaults__
        return bound(*args, **kwargs)


def install_agent_compatibility_exports(target: dict[str, Any], facade: AgentCompatibilityFacade) -> None:
    """Install stable names and per-call forwarding wrappers into app.agent_runtime.service."""
    for name in _EXPORT_NAMES:
        target.setdefault(name, globals()[name])
    for name in _FACADE_NAMES:
        template = _TEMPLATE_FUNCTIONS[name]
        if inspect.iscoroutinefunction(template):
            @functools.wraps(template)
            async def forward(*args, _name=name, **kwargs):
                return await facade.call(_name, *args, **kwargs)
        else:
            @functools.wraps(template)
            def forward(*args, _name=name, **kwargs):
                return facade.call(_name, *args, **kwargs)
        target[name] = forward
