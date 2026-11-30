"""Execution-plan preparation and progress reporting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..contracts import PlanningStageResult


@dataclass(slots=True)
class PlanningDependencies:
    plan_request: Callable[[str, Any, str, Any], Awaitable[PlanningStageResult]]
    notify: Callable[..., Awaitable[None]]
    emit: Callable[..., None]
    plan_message: Callable[[Any], str]


async def prepare_planning_stage(
    question: str, route: Any, run_id: str, progress: Any, *, deps: PlanningDependencies
) -> PlanningStageResult:
    planning = await deps.plan_request(question, route, run_id, progress)
    plan = planning.execution_plan
    deps.emit(
        "execution_plan_created",
        run_id,
        plan_id=plan.plan_id,
        status=plan.status,
        planner_version=plan.planner_version,
        primary_scope_type=plan.scope_contract.primary_scope_type,
        primary_scope_ids=list(plan.scope_contract.primary_scope_ids),
        context_only_tools=list(plan.scope_contract.context_only_tools),
        step_count=len(plan.steps),
        required_evidence_count=len(plan.required_evidence_ids),
        planned_tool_calls=plan.budget.planned_tool_calls,
        max_tool_calls=plan.budget.max_tool_calls,
        missing_inputs=list(plan.missing_inputs),
        **({"evidence_profile": plan.evidence_profile} if plan.evidence_profile else {}),
        **planning.audit_metadata,
    )
    return planning


async def emit_plan_progress(
    progress: Any,
    planning: PlanningStageResult,
    *,
    deps: PlanningDependencies,
) -> None:
    await deps.notify(
        progress,
        {
            "event": "stage",
            "stage": "plan",
            "message": deps.plan_message(planning.execution_plan),
            "plan": planning.execution_plan.to_dict(),
        },
    )
