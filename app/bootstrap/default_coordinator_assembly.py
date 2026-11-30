"""Default v2 coordinator assembly using named plans and per-run tools."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Any, Mapping

from ..core.identity import current_principal
from ..planning_runtime.duty_planner import create_duty_plan
from ..planning_runtime.service import create_requirements_plan
from .legacy_agent_assembly import build_coordinator_dependencies
from .evidence_assembly import validate_planned_evidence
from .storage_identity_assembly import install_default_storage_identity
from .result_access_assembly import make_result_access_run

if TYPE_CHECKING:
    from ..agent_runtime.coordinator_state import CoordinatorRunState
    from ..agent_runtime.dependencies import CoordinatorDependencies
    from ..agent_runtime.execution.loop_guard import ToolLoopGuard
    from ..agent_runtime.ports import RuntimeSettings
    from ..agent_runtime.preparation.pipeline import PreparationDependencies
    from ..agent_runtime.synthesis.fallback import PrecomputedTools
    from ..planning_runtime.contracts import ExecutionPlan
    from .default_tool_assembly import DefaultRunTools

# Importing app.agent_runtime.service reaches this module, so direct Python
# callers of run_agent get the same storage/identity bindings as app.main.
install_default_storage_identity()


def build_default_coordinator_dependencies(
    namespace: Mapping[str, Any],
) -> CoordinatorDependencies:
    """Preserve the live compatibility facade while selecting the v2 capability."""
    preparation_factory = namespace["_agent_preparation_dependencies"]

    def prepared_plan(plan):
        return namespace["PlanningStageResult"](
            plan,
            partial(validate_evidence, plan),
            system_messages=(namespace["planner_system_message"](plan, legacy=False),),
            local_synthesis=plan.evidence_profile in {
                "equipment-cpk", "equipment-alarm-count", "equipment-alarm-reasons",
            },
        )

    async def direct_lookup(question, route, _run_id, _progress):
        return prepared_plan(create_duty_plan(question, route))

    def agent_preparation_dependencies() -> PreparationDependencies:
        from .duty_chat_skill import current_chat_skill_request

        request = current_chat_skill_request()
        if request is None:
            return preparation_factory(plan_request=direct_lookup)

        def adjust_routing(routing):
            request.resolve_automatic(routing)
            skill = request.selected
            if skill is None:
                return routing
            return replace(
                routing,
                analysis_question=skill.question,
                intent_route=skill.route,
                turn_decision=replace(
                    routing.turn_decision, route=skill.route.intent,
                    active_flow=f"task:{skill.route.intent}",
                ),
            )

        async def direct_chat_plan(question, route, run_id, progress):
            skill = request.selected
            if skill is None:
                return await direct_lookup(question, route, run_id, progress)
            base = create_requirements_plan(question, route, requirements=None)
            planned = skill.planning(route, base)
            return prepared_plan(planned)

        return replace(preparation_factory(plan_request=direct_chat_plan), adjust_routing=adjust_routing)

    def tool_run_factory(
        *,
        settings: RuntimeSettings,
        plan: ExecutionPlan,
        guard: ToolLoopGuard,
        run_id: str,
    ) -> DefaultRunTools:
        # Import lazily so historical explicit assembly remains importable alone.
        from ..agent_runtime.result_access_run import current_result_access
        from .default_tool_assembly import build_default_run_tools
        from .duty_chat_skill import current_chat_skill
        from . import capability_catalog
        from .tool_bindings import _LEGACY_BINDINGS

        return build_default_run_tools(
            management=capability_catalog,
            skill=current_chat_skill(),
            settings=settings,
            principal=current_principal(),
            plan=plan,
            guard=guard,
            run_id=run_id,
            usable_knowledge_result=namespace["_usable_knowledge_result"],
            handlers=namespace["TOOL_HANDLERS"],
            baseline_handlers=_LEGACY_BINDINGS,
            session_id=getattr(current_result_access(), "session_id", None),
        )

    async def offline_tool_runner(
        state: CoordinatorRunState,
    ) -> PrecomputedTools | None:
        from ..agent_runtime.execution.loop_dispatch import (
            execute_dispatched_loop_round,
        )
        from ..agent_runtime.execution.loop_response import LoopResponse, ModelToolCall
        from ..agent_runtime.synthesis.fallback import PrecomputedTools

        deps = dependencies
        # A default native run must never fall through to the historical local
        # callbacks.  Even routes which intentionally select no business reads get
        # an explicit empty native bundle; legacy replay still uses ``None``.
        precomputed_tools = (
            PrecomputedTools(trace=[], observations=[], results={})
            if getattr(getattr(state, "tool_run", None), "loop", None) is not None
            else None
        )
        loop_binding = getattr(getattr(state, "tool_run", None), "loop", None)
        if (
            loop_binding is not None
            and state.intent_route.intent
            not in {
                "general_knowledge",
                "conversation",
                "unknown",
                "ambiguous",
                # Lot groups come from the user; there is no offline default query.
                "lot_commonality",
            }
            and state.execution_plan.status != "clarification_required"
        ):
            response = LoopResponse(
                "tools",
                "",
                (
                    ModelToolCall("offline-overview", "get_fab_overview", "{}"),
                    ModelToolCall("offline-equipment", "get_equipment_health", "{}"),
                ),
            )
            outcome = await execute_dispatched_loop_round(
                state.execution_plan,
                state.loop_guard,
                state.run_id,
                1,
                response,
                state.progress,
                binding=loop_binding,
                notify=deps.notify,
                emit_event=deps.emit,
            )
            values: dict[str, object] = {}
            for result_item in outcome.tool_results:
                if result_item.status.value == "succeeded":
                    values[result_item.tool_name] = result_item.data
            precomputed_tools = PrecomputedTools(
                trace=outcome.trace,
                observations=[
                    deps.evidence_observation_type(**item)
                    for item in outcome.observation_payloads
                ],
                results=values,
            )
        return precomputed_tools

    from .duty_chat_skill import current_chat_skill

    def skill_synthesis_messages(*args):
        messages = namespace["_ready_synthesis_messages_for_plan"](*args)
        skill = current_chat_skill()
        if skill is None or skill.binding is None:
            return messages
        skill.require_current()
        return [
            *({"role": item.role, "content": item.content} for item in skill.binding.model_context),
            *messages,
        ]

    def validate_evidence(plan, observations):
        skill = current_chat_skill()
        if skill is not None:
            from .skill_assembly import check_workflow_evidence

            skill.require_current()
            if skill.binding is None:
                return check_workflow_evidence(skill.workflow, plan, observations)
            if plan == skill.binding.plan:
                validation = skill.binding.check_evidence(observations).validation
                if validation is not None:
                    return validation
        return validate_planned_evidence(plan, observations)

    dependencies = build_coordinator_dependencies(
        namespace,
        agent_preparation_dependencies=agent_preparation_dependencies,
        tool_loop_guard_factory=namespace["ToolLoopGuard"],
        ready_synthesis_messages=skill_synthesis_messages,
        ready_synthesis_fallback=namespace["_ready_synthesis_fallback_for_plan"],
        synthesize_ready_assistant=namespace["_synthesize_ready_assistant_for_plan"],
    )
    return replace(
        dependencies,
        tool_run_factory=tool_run_factory,
        offline_tool_runner=offline_tool_runner,
        result_access_factory=make_result_access_run,
    )
