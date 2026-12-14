"""Fixed report Tool operations; programmatic calls use no model."""

from __future__ import annotations

from typing import Any

from app.core.storage_identity_ports import storage_identity_bindings
from app.persistence.connection import rows_to_dicts
from app.core.report_dates import timestamp_bounds
from .data_source import capability_sql


def process_capability(start: str | None = None, end: str | None = None, process_step: str | None = None) -> list[dict]:
    start, end_exclusive = timestamp_bounds(start, end)
    with storage_identity_bindings().session_factory() as connection:
        sql, params = capability_sql(
            connection, start, end_exclusive, process_step.upper() if process_step else None,
        )
        rows = connection.execute(sql, params).fetchall()
    return rows_to_dicts(rows)


def sensor_summary(
    start: str | None = None,
    end: str | None = None,
    process_step: str | None = None,
    equipment_id: str | None = None,
    signal_name: str | None = None,
) -> list[dict]:
    start, end = timestamp_bounds(start, end)
    clauses = ["sample_time >= ? AND sample_time < ?"]
    params: list[Any] = [start, end]
    for column, value in (("process_step", process_step), ("equipment_id", equipment_id), ("signal_name", signal_name)):
        if value:
            clauses.append(f"{column} = ?")
            params.append(value.upper() if column == "process_step" else value)
    with storage_identity_bindings().session_factory() as connection:
        rows = connection.execute(
            f"""SELECT process_step, equipment_id, signal_name, MAX(signal_unit) AS signal_unit,
                       COUNT(*) AS samples,
                       SUM(is_missing) AS missing_samples,
                       SUM(is_outlier) AS flagged_outliers,
                       ROUND(AVG(signal_value), 5) AS mean_value,
                       ROUND(MIN(signal_value), 5) AS min_value,
                       ROUND(MAX(signal_value), 5) AS max_value
                FROM sensor_readings
                WHERE {' AND '.join(clauses)}
                GROUP BY process_step, equipment_id, signal_name
                ORDER BY flagged_outliers DESC, missing_samples DESC, process_step, equipment_id
                LIMIT 100""",
            params,
        ).fetchall()
    return rows_to_dicts(rows)
