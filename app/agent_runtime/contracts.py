"""Small, side-effect-free contracts for an Agent run lifecycle."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, TypeAlias

if TYPE_CHECKING:
    from ..planning_runtime.contracts import ExecutionPlan
    from .ports import EvidenceValidator


ProgressCallback = Callable[[dict], Any]
AgentRunResult: TypeAlias = dict[str, Any]


def model_connection_configured(connection: Any) -> bool:
    """The configured connection owns its credential policy."""
    return bool(connection.api_key) or getattr(connection, "credential_optional", False)


@dataclass(frozen=True, slots=True)
class AgentRunRequest:
    """The legacy Agent implementation input without normalization or copies."""

    question: str
    history: list[dict] | None
    run_id: str
    thinking: bool = False
    thinking_effort: str = "off"
    thinking_dialect: str = ""
    session_id: str | None = None
    result_ref: str | None = None
    result_cursor: str | None = None


@dataclass(slots=True)
class AgentRunLifecycle:
    """Timing state owned by the public Agent run entrypoint."""

    started_monotonic: float
    started_at: str
    first_answer_delta_monotonic: float | None = None

    def observe_progress(self, event: dict, now: float) -> None:
        if (
            event.get("event") == "answer_delta"
            and self.first_answer_delta_monotonic is None
        ):
            self.first_answer_delta_monotonic = now

    def duration_ms(self, completed_monotonic: float) -> float:
        return round((completed_monotonic - self.started_monotonic) * 1000, 1)

    def first_token_ms(self) -> float | None:
        if self.first_answer_delta_monotonic is None:
            return None
        return round(
            (self.first_answer_delta_monotonic - self.started_monotonic) * 1000,
            1,
        )


@dataclass(frozen=True, slots=True)
class ContextStageResult:
    """Context-stage values passed unchanged to routing."""

    resolution: Any
    usage: dict
    direct_route: Any
    selected_model_id: str


@dataclass(frozen=True, slots=True)
class RoutingStageResult:
    """Routing-stage values passed unchanged to planning and execution."""

    analysis_question: str
    intent_route: Any
    turn_decision: Any
    started_monotonic: float


@dataclass(frozen=True, slots=True)
class PlanningStageResult:
    """Planning-stage values passed unchanged to execution."""

    execution_plan: ExecutionPlan
    validate_evidence: EvidenceValidator
    system_messages: tuple[str, ...] = ()
    result_metadata: dict = field(default_factory=dict)
    audit_metadata: dict = field(default_factory=dict)
    local_synthesis: bool = False


@dataclass(frozen=True, slots=True)
class PreparationResult:
    """The complete pre-tool preparation result without domain-object copies."""

    context: ContextStageResult
    routing: RoutingStageResult
    planning: PlanningStageResult
