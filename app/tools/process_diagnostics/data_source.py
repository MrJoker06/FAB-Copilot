"""Read-only SQLite adapter for fixed process diagnostics reports."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from app.core.sqlite_support import install_sqlite_functions
from app.agent_runtime.tools.contracts import ToolPrincipal, ToolSource, ToolSourceKind
from app.tools.process_diagnostics.contracts import (
    DiagnosticsDataError,
    DiagnosticsQuery,
    DiagnosticsSnapshot,
    DiagnosticsTimeoutError,
    diagnostics_scope,
)


def capability_sql(
    connection: sqlite3.Connection,
    start: str,
    end_exclusive: str,
    process_step: str | None,
    equipment_id: str | None = None,
    *,
    weekly: bool = False,
) -> tuple[str, tuple[object, ...]]:
    """Use one population and one grouping for the report, Tool and weekly trend.

    The direct report may use an attached database. Resolve tables the same way
    SQLite does for unqualified reads, including on the in-memory report hub.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(process_runs)")}
    measured = bool(connection.execute("PRAGMA table_info(gan_measurements)").fetchone())
    source = "process_runs p"
    if measured:
        source += " JOIN gan_measurements m ON m.run_id = p.run_id"
    elif connection.execute("PRAGMA table_info(recipe_measurement_samples)").fetchone():
        raise sqlite3.DatabaseError("missing underlying measurement samples")
    stamp = "m.measured_at" if measured else "p.run_time"
    value = "m.value" if measured else "p.measurement_value"
    grain = "wafer" if measured else "run"
    recipe = "p.recipe" if "recipe" in columns else "NULL"
    layer = "p.layer_name" if "layer_name" in columns else "NULL"
    product = "p.product" if "product" in columns else "NULL"
    if product == "NULL" and "lot_id" in columns:
        lot_columns = {row[1] for row in connection.execute("PRAGMA table_info(lots)")}
        if {"product", "lot_id"} <= lot_columns:
            source += " LEFT JOIN lots l ON l.lot_id = p.lot_id"
            product = "l.product"
    clauses = [f"{stamp} >= ?", f"{stamp} < ?", f"{value} IS NOT NULL"]
    params: list[object] = [start, end_exclusive]
    if process_step:
        clauses.append("p.process_step = ?")
        params.append(process_step)
    if equipment_id:
        clauses.append("p.equipment_id = ?")
        params.append(equipment_id)
    # Legacy stores can lack entire dimensions. A missing key inside a
    # declared dimension must never pool unrelated observations.
    identities = ("p.measurement_name", "p.measurement_unit", recipe, layer, product)
    invalid = " OR ".join(
        f"NULLIF(TRIM({field}), '') IS NULL" for field in identities if field != "NULL"
    )
    if connection.execute(
        f"SELECT 1 FROM {source} WHERE {' AND '.join(clauses)} AND ({invalid}) LIMIT 1", params
    ).fetchone():
        raise sqlite3.DatabaseError("incomplete capability identity")
    dimensions = "process_step, equipment_id, metric_name, metric_unit, spec_lsl, spec_usl"
    if measured or any(field != "NULL" for field in (recipe, layer, product)):
        dimensions += ", recipe, layer_name, product, sample_grain"
    period = ""
    week = ""
    extrema = "ROUND(lo, 3) AS min_value, ROUND(hi, 3) AS max_value,"
    order = "cpk, process_step, equipment_id"
    if weekly:
        week = f"date({stamp}, 'weekday 0', '-6 days') AS week_start,"
        period = """week_start, MAX(week_start, ?) AS period_start,
                    MIN(date(week_start, '+6 days'), date(?, '-1 day')) AS period_end,"""
        params.extend((start, end_exclusive))
        extrema = ""
        order = "process_step, equipment_id, week_start"
    group = ("week_start, " if weekly else "") + dimensions
    sql = f"""WITH scoped AS (
        SELECT {week} p.process_step, p.equipment_id, {value} AS x,
               p.measurement_name AS metric_name, p.measurement_unit AS metric_unit,
               p.spec_lsl, p.spec_usl, {recipe} AS recipe, {layer} AS layer_name,
               {product} AS product, '{grain}' AS sample_grain
          FROM {source} WHERE {" AND ".join(clauses)}
    ), stats AS (
        SELECT {group}, COUNT(*) AS samples, AVG(x) AS mean_value,
               MIN(x) AS lo, MAX(x) AS hi,
               CASE WHEN MIN(x) = MAX(x) THEN 0.0
                    ELSE SQRT(MAX(0.0, AVG(x*x) - AVG(x)*AVG(x))) END AS sigma
          FROM scoped GROUP BY {group}
    )
    SELECT {period} {dimensions}, samples, ROUND(mean_value, 3) AS mean_value,
           ROUND(sigma, 3) AS sigma, {extrema}
           ROUND(CASE
             WHEN spec_lsl IS NULL THEN (spec_usl - mean_value) / (3.0 * NULLIF(sigma, 0))
             WHEN spec_usl IS NULL THEN (mean_value - spec_lsl) / (3.0 * NULLIF(sigma, 0))
             ELSE MIN((spec_usl - mean_value) / (3.0 * NULLIF(sigma, 0)),
                      (mean_value - spec_lsl) / (3.0 * NULLIF(sigma, 0)))
           END, 2) AS cpk
      FROM stats ORDER BY {order}, {dimensions}"""
    return sql, tuple(params)


class SQLiteProcessDiagnosticsAdapter:
    """Query one explicit SQLite store per diagnostic kind, without attachment."""

    def __init__(
        self,
        manufacturing_path: Path | None,
        equipment_path: Path | None,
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
        self.manufacturing_path = (
            Path(manufacturing_path) if manufacturing_path is not None else None
        )
        self.equipment_path = (
            Path(equipment_path) if equipment_path is not None else None
        )
        self.demo_tenant_id = demo_tenant_id
        self.busy_timeout_ms = busy_timeout_ms
        self.query_timeout_ms = query_timeout_ms

    @staticmethod
    def _uri(path: Path) -> str:
        return f"{path.resolve().as_uri()}?mode=ro"

    @staticmethod
    def _sensor_sql(query: DiagnosticsQuery) -> tuple[str, tuple[object, ...]]:
        clauses = ["sample_time >= ? AND sample_time < ?"]
        params: list[object] = [
            query.start.isoformat(),
            query.end_exclusive.isoformat(),
        ]
        for column, value in (
            ("process_step", query.process_step),
            ("equipment_id", query.equipment_id),
            ("signal_name", query.signal_name),
        ):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value.upper() if column == "process_step" else value)
        sql = f"""SELECT process_step, equipment_id, signal_name, MAX(signal_unit) AS signal_unit,
                       COUNT(*) AS samples,
                       SUM(is_missing) AS missing_samples,
                       SUM(is_outlier) AS flagged_outliers,
                       ROUND(AVG(signal_value), 5) AS mean_value,
                       ROUND(MIN(signal_value), 5) AS min_value,
                       ROUND(MAX(signal_value), 5) AS max_value
                FROM sensor_readings
                WHERE {" AND ".join(clauses)}
                GROUP BY process_step, equipment_id, signal_name
                ORDER BY flagged_outliers DESC, missing_samples DESC, process_step, equipment_id
                LIMIT 100"""
        return sql, tuple(params)

    def _rows(
        self, path: Path | None, query: DiagnosticsQuery
    ) -> tuple[dict[str, object], ...]:
        connection: sqlite3.Connection | None = None
        started = time.monotonic()
        locally_timed_out = False
        rows: tuple[dict[str, object], ...] = ()
        close_failed = False
        try:
            if path is None or not path.is_file():
                raise DiagnosticsDataError("process-diagnostics source is unavailable")
            connection = sqlite3.connect(
                self._uri(path), uri=True, timeout=self.busy_timeout_ms / 1000
            )
            install_sqlite_functions(connection)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")

            def progress() -> int:
                nonlocal locally_timed_out
                locally_timed_out = (
                    time.monotonic() - started
                ) * 1000 > self.query_timeout_ms
                return int(locally_timed_out)

            connection.set_progress_handler(progress, 1000)
            if query.kind == "capability":
                sql, params = capability_sql(
                    connection, query.start.isoformat(), query.end_exclusive.isoformat(),
                    query.process_step, query.equipment_id,
                )
            elif query.kind == "sensors":
                sql, params = self._sensor_sql(query)
            else:
                raise DiagnosticsDataError("process-diagnostics source is unavailable")
            rows = tuple(
                dict(row) for row in connection.execute(sql, params).fetchall()
            )
        except DiagnosticsDataError:
            raise
        except sqlite3.Error:
            if locally_timed_out:
                raise DiagnosticsTimeoutError(
                    "process-diagnostics source timed out"
                ) from None
            raise DiagnosticsDataError(
                "process-diagnostics source is unavailable"
            ) from None
        except (OSError, ValueError):
            raise DiagnosticsDataError(
                "process-diagnostics source is unavailable"
            ) from None
        finally:
            if connection is not None:
                try:
                    connection.close()
                except (sqlite3.Error, OSError, ValueError):
                    close_failed = True
        if close_failed:
            raise DiagnosticsDataError("process-diagnostics source is unavailable")
        return rows

    def fetch(
        self, query: DiagnosticsQuery, principal: ToolPrincipal
    ) -> DiagnosticsSnapshot:
        if principal.tenant_id != self.demo_tenant_id:
            raise DiagnosticsDataError("process-diagnostics source is unavailable")
        if query.kind == "capability":
            rows = self._rows(self.manufacturing_path, query)
        elif query.kind == "sensors":
            rows = self._rows(self.equipment_path, query)
        else:
            raise DiagnosticsDataError("process-diagnostics source is unavailable")
        return DiagnosticsSnapshot(
            query,
            rows,
            ToolSource(
                f"sqlite:process-diagnostics:{query.kind}",
                "sqlite-process-diagnostics",
                ToolSourceKind.SQLITE,
                diagnostics_scope(query, principal),
            ),
        )
