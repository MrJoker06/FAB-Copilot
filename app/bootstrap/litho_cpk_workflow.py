"""Controlled lithography capability Workflow."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from ..skills.policies.capability import validate_skill_evidence, validate_skill_evidence_v2
from ..skills.contracts import ComponentReference
from ..evidence.validator import EvidenceValidation
from ..intent_runtime.contracts import IntentRoute
from app.planning_runtime.playbook_contracts import PlaybookSelection
from ..planning_runtime.contracts import ExecutionPlan, PlanStep
from ..planning_runtime.service import create_requirements_plan
from ..skills.policies.manufacturing import named_evidence_requirements

TREND_TOOL = "get_capability_trend"
_TREND_STEP_ID = "S05"


def _with_trend_step(plan: ExecutionPlan) -> ExecutionPlan:
    """Add the Skill's weekly trend as optional context after the Cpk step.

    The shared capability Playbook has no trend requirement, so the step carries
    no evidence id and cannot change required coverage or conclusion strength.
    """
    capability = next(
        (step for step in plan.steps if step.tool == "get_process_capability"), None
    )
    if capability is None or any(step.tool == TREND_TOOL for step in plan.steps):
        raise LithoCpkWorkflowError("named capability plan is invalid")
    parameters = {
        key: capability.parameters[key]
        for key in ("start", "end", "process_step")
        if key in capability.parameters
    }
    step = PlanStep(
        step_id=_TREND_STEP_ID,
        title="设备级 Cpk 周趋势",
        tool=TREND_TOOL,
        parameters=parameters,
        parameter_sources={
            key: capability.parameter_sources[key]
            for key in parameters
            if key in capability.parameter_sources
        },
        evidence_ids=(),
        depends_on=(capability.step_id,),
        required=False,
        success_criteria=(
            "时间范围和制程与能力步骤一致。",
            "按周区分 Cpk 是持续偏低还是集中在个别周。",
        ),
        estimated_result_limit=capability.estimated_result_limit,
        scope_role="primary",
        semantic_id="process_capability_cpk_trend",
        grain="equipment_week",
        filter_provenance=capability.filter_provenance,
        evidence_kind="metric",
        evidence_scope=capability.evidence_scope,
        evidence_start=capability.evidence_start,
        evidence_end=capability.evidence_end,
    )
    budget = plan.budget
    budget = replace(
        budget,
        planned_tool_calls=budget.planned_tool_calls + 1,
        max_tool_calls=budget.max_tool_calls + 1,
        per_tool_limits={**budget.per_tool_limits, TREND_TOOL: 2},
    )
    # The extended plan differs from the shared named plan, so it gets its own id.
    return replace(
        plan,
        plan_id=f"{plan.plan_id}-litho-trend",
        steps=(*plan.steps, step),
        budget=budget,
    )


class LithoCpkWorkflowError(ValueError):
    """The trusted lithography workflow cannot form a safe existing plan."""


@dataclass(frozen=True, slots=True)
class LithoCpkWorkflow:
    """A fixed registry entry; it does not load code from a Skill package."""

    workflow_id: str = "litho-cpk-workflow"
    version: str = "3.0.0"
    evidence_policy_id: str = "capability-evidence"
    evidence_policy_version: str = "2.0.0"

    def __post_init__(self) -> None:
        if (
            self.workflow_id != "litho-cpk-workflow"
            or self.evidence_policy_id != "capability-evidence"
            or (self.version, self.evidence_policy_version) not in {
                ("2.1.0", "1.3.0"), ("3.0.0", "2.0.0")
            }
        ):
            raise LithoCpkWorkflowError("controlled workflow identity is fixed")

    def build(
        self, question: str, route: IntentRoute
    ) -> tuple[ExecutionPlan, PlaybookSelection]:
        if (
            not isinstance(question, str)
            or not question.strip()
            or not isinstance(route, IntentRoute)
            or route.intent != "capability_excursion"
            or route.clarification_needed
            or route.process_steps != ("LITHO",)
            or route.scope_resolution.scope_type != "process"
            or route.scope_resolution.resolved_ids != ("LITHO",)
        ):
            raise LithoCpkWorkflowError("lithography scope is not supported")
        plan = create_requirements_plan(
            question, route, requirements=self.evidence_requirements,
            required_inputs=("process_step", "time_range"),
        )
        if (
            plan.status != "ready"
            or any(step.tool == "query_manufacturing_data" or "sql" in step.parameters for step in plan.steps)
        ):
            raise LithoCpkWorkflowError("named capability plan is invalid")
        selection = PlaybookSelection("not_applicable", route.intent, None, (), "已选择光刻诊断技能。")
        return _with_trend_step(replace(
            plan, schema_version="1.2", planner_version="2.1.0",
            reason="已根据光刻诊断技能生成受控计划。",
        )), selection

    @property
    def evidence_requirements(self):
        return named_evidence_requirements("capability_excursion")

    def matches(self, question: str, route: IntentRoute) -> bool:
        return (
            route.intent == "capability_excursion"
            and route.request_type == "diagnosis"
            and route.process_steps == ("LITHO",)
            and route.scope_resolution.scope_type == "process"
        )

    @property
    def evidence_validator(self) -> Callable[..., EvidenceValidation]:
        return validate_skill_evidence_v2 if self.evidence_policy_version == "2.0.0" else validate_skill_evidence

    @property
    def required_evidence_policy(self) -> ComponentReference:
        """A trusted host requirement, independent of optional package fields."""
        return ComponentReference(self.evidence_policy_id, self.evidence_policy_version)
