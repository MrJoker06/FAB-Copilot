"""Fixed report Tool operations; programmatic calls use no model."""

from __future__ import annotations

from app.core.storage_identity_ports import storage_identity_bindings
from app.core.report_dates import timestamp_bounds
from .contracts import health_rows
from .data_source import health_aggregates


def equipment_health(
    start: str | None = None,
    end: str | None = None,
    process_step: str | None = None,
    equipment_id: str | None = None,
) -> list[dict]:
    start, end = timestamp_bounds(start, end)
    with storage_identity_bindings().session_factory() as connection:
        aggregates = health_aggregates(
            connection, start, end, process_step.upper() if process_step else None,
            equipment_id.upper() if equipment_id else None,
        )
    return health_rows(aggregates)
