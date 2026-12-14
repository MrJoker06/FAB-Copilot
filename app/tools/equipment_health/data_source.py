"""Read-only two-store SQLite adapter for the equipment-health pilot."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from app.core.sqlite_support import install_sqlite_functions
from app.agent_runtime.tools.contracts import (
    ToolPrincipal,
    ToolScope,
    ToolSource,
    ToolSourceKind,
)
from app.tools.equipment_health.contracts import (
    EquipmentHealthAggregate,
    EquipmentHealthDataError,
    EquipmentHealthQuery,
    EquipmentHealthSnapshot,
    EquipmentHealthTimeoutError,
)
from app.tools.equipment_health.state_intervals import state_rows


def health_aggregates(
    connection: sqlite3.Connection,
    start: str,
    end_exclusive: str,
    process_step: str | None = None,
    equipment_id: str | None = None,
    *,
    attached: bool = False,
) -> tuple[EquipmentHealthAggregate, ...]:
    """Join run evidence, event observations and authoritative state evidence.

    Equipment events retain their duration as ``event_minutes``.  They are
    separate from E10 state, which is the only evidence that can establish a
    downtime value for this Tool.
    """
    run_filter = " AND equipment_id = ?" if equipment_id else (
        " AND process_step = ?" if process_step else ""
    )
    event_filter = " AND equipment_id = ?" if equipment_id else (
        " AND equipment_id LIKE ?" if process_step else ""
    )
    run_params: tuple[object, ...] = (equipment_id,) if equipment_id else (
        (process_step,) if process_step else ()
    )
    event_params: tuple[object, ...] = (equipment_id,) if equipment_id else (
        (f"{process_step}-%",) if process_step else ()
    )
    event_table = "equipment.equipment_events" if attached else "equipment_events"
    rows = connection.execute(
        f"""WITH run_stats AS (
            SELECT equipment_id, COUNT(*) AS runs,
                   SUM(CASE WHEN excursion_code IS NOT NULL THEN 1 ELSE 0 END) AS excursions,
                   ROUND(AVG(defect_density), 3) AS avg_defect_density,
                   ROUND(100.0 * AVG(pass_flag), 2) AS pass_pct
              FROM process_runs
             WHERE run_time >= ? AND run_time < ? {run_filter}
             GROUP BY equipment_id
        ), event_stats AS (
            SELECT equipment_id, COUNT(*) AS events,
                   ROUND(SUM(duration_minutes), 1) AS event_minutes
              FROM {event_table}
             WHERE event_time >= ? AND event_time < ? {event_filter}
             GROUP BY equipment_id
        )
        SELECT r.equipment_id, r.runs, r.excursions, r.avg_defect_density,
               r.pass_pct, COALESCE(e.events, 0), COALESCE(e.event_minutes, 0)
          FROM run_stats r LEFT JOIN event_stats e USING(equipment_id)""",
        (start, end_exclusive, *run_params, start, end_exclusive, *event_params),
    ).fetchall()
    # PRAGMA also resolves unqualified tables on the attached report hub.
    # Only the absence of a state source permits event-only results.
    state_table = "equipment.table_info(equipment_state_intervals)" if attached else "table_info(equipment_state_intervals)"
    states = {}
    if connection.execute(f"PRAGMA {state_table}").fetchone() is not None:
        states = {
            str(row["equipment_id"]): row
            for row in state_rows(
                connection, start, end_exclusive, process_step, equipment_id,
                attached=attached,
            )
        }
    aggregates = []
    for row in rows:
        equipment, runs, excursions, defect_density, pass_pct, events, event_minutes = row
        state = states.get(str(equipment))
        coverage = str(state["state_coverage"]) if state else "unavailable"
        basis = str(state["time_basis"]) if state else "unavailable"
        downtime = (
            float(state["scheduled_down_minutes"]) + float(state["unscheduled_down_minutes"])
            if state and coverage == "complete" else None
        )
        aggregates.append(EquipmentHealthAggregate(
            str(equipment), int(runs), int(excursions), float(defect_density),
            float(pass_pct), int(events), downtime, float(event_minutes), basis, coverage,
        ))
    return tuple(aggregates)


class SQLiteEquipmentHealthAdapter:
    def __init__(
        self,
        manufacturing_path: str | Path,
        equipment_path: str | Path,
        *,
        demo_tenant_id: str,
        busy_timeout_ms: int = 500,
        query_timeout_ms: int = 2000,
    ) -> None:
        if (
            isinstance(busy_timeout_ms, bool)
            or not isinstance(busy_timeout_ms, int)
            or not 0 < busy_timeout_ms <= 10_000
            or isinstance(query_timeout_ms, bool)
            or not isinstance(query_timeout_ms, int)
            or not 0 < query_timeout_ms <= 30_000
        ):
            raise ValueError("SQLite timeouts must be finite positive bounded integers")
        self.manufacturing_path = Path(manufacturing_path)
        self.equipment_path = Path(equipment_path)
        self.demo_tenant_id = demo_tenant_id
        self.busy_timeout_ms = busy_timeout_ms
        self.query_timeout_ms = query_timeout_ms

    @staticmethod
    def _uri(path: Path) -> str:
        return f"{path.resolve().as_uri()}?mode=ro"

    def fetch(
        self, query: EquipmentHealthQuery, principal: ToolPrincipal
    ) -> EquipmentHealthSnapshot:
        if principal.tenant_id != self.demo_tenant_id:
            raise EquipmentHealthDataError("equipment-health source is unavailable")
        if not self.manufacturing_path.is_file() or not self.equipment_path.is_file():
            raise EquipmentHealthDataError("equipment-health source is unavailable")
        connection = None
        started = time.monotonic()
        locally_timed_out = False
        try:
            connection = sqlite3.connect(
                self._uri(self.manufacturing_path),
                uri=True,
                timeout=self.busy_timeout_ms / 1000,
            )
            install_sqlite_functions(connection)
            connection.execute("PRAGMA query_only = ON")
            connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
            connection.execute(
                "ATTACH DATABASE ? AS equipment", (self._uri(self.equipment_path),)
            )
            connection.execute("PRAGMA equipment.query_only = ON")

            def progress() -> int:
                nonlocal locally_timed_out
                locally_timed_out = (
                    time.monotonic() - started
                ) * 1000 > self.query_timeout_ms
                return int(locally_timed_out)

            connection.set_progress_handler(progress, 1000)
            aggregates = health_aggregates(
                connection, query.start.isoformat(), query.end_exclusive.isoformat(),
                query.process_step, query.equipment_id, attached=True,
            )
        except (sqlite3.Error, OSError, ValueError, OverflowError, EquipmentHealthDataError) as exc:
            if locally_timed_out:
                raise EquipmentHealthTimeoutError(
                    "equipment-health source timed out"
                ) from exc
            raise EquipmentHealthDataError(
                "equipment-health source is unavailable"
            ) from exc
        finally:
            if connection is not None:
                connection.close()
        scope = ToolScope(
            principal.tenant_id,
            query.start,
            query.end,
            (query.equipment_id,) if query.equipment_id else (),
            (query.process_step,) if query.process_step else (),
            grain="equipment",
        )
        return EquipmentHealthSnapshot(
            query,
            aggregates,
            ToolSource(
                "sqlite:demo-equipment-health",
                "sqlite-equipment-health",
                ToolSourceKind.SQLITE,
                scope,
            ),
        )
