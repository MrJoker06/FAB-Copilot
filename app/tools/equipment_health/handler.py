"""Consumer-owned equipment-health handler with no registry or SQL knowledge."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from app.agent_runtime.tools.contracts import (
    ToolExecutionContext,
    ToolExecutionState,
    ToolResult,
    ToolScope,
    ToolStatus,
)
from app.tools.equipment_health.contracts import (
    EquipmentHealthDataError,
    EquipmentHealthInput,
    EquipmentHealthPort,
    EquipmentHealthQuery,
    health_rows,
    validate_equipment_health_output,
)


@dataclass(frozen=True, slots=True)
class EquipmentHealthDependencies:
    port: EquipmentHealthPort
    today: Callable[[], date]


def equipment_health_handler(
    input_value: EquipmentHealthInput,
    context: ToolExecutionContext[EquipmentHealthDependencies],
) -> ToolResult[list[dict[str, object]]]:
    deps = context.dependencies
    query: EquipmentHealthQuery = input_value.resolve(deps.today())
    snapshot = deps.port.fetch(query, context.principal)
    expected_scope = ToolScope(
        context.principal.tenant_id,
        query.start,
        query.end,
        (query.equipment_id,) if query.equipment_id else (),
        (query.process_step,) if query.process_step else (),
        grain="equipment",
    )
    if snapshot.query != query or snapshot.source.scope != expected_scope:
        raise EquipmentHealthDataError("source returned an inconsistent scope")
    if query.equipment_id and any(
        row.equipment_id != query.equipment_id for row in snapshot.rows
    ):
        raise EquipmentHealthDataError(
            "source returned equipment outside requested scope"
        )
    rows = health_rows(snapshot.rows)
    validate_equipment_health_output(rows)
    return ToolResult(
        context.call_id,
        "get_equipment_health",
        "1.0.0",
        ToolStatus.SUCCEEDED,
        ToolExecutionState.COMPLETED,
        data=rows,
        sources=(snapshot.source,),
        row_count=len(rows),
    )
