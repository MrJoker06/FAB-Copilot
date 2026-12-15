"""Shared, read-only normalization for SEMI E10-style state intervals.

An interval describes the state that applied from ``start_time`` for a known
duration.  Reports therefore must clip it to their requested window before
adding anything.  The functions here deliberately do not infer a missing
chamber or fill gaps with Standby.  Such a value would make a partial source
look like a complete equipment history.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal


class StateIntervalDataError(ValueError):
    """The source cannot describe trustworthy state intervals."""


_Coverage = Literal["complete", "partial", "conflict"]
_KNOWN_STATES = frozenset(
    {
        "Productive",
        "Standby",
        "Engineering",
        "Scheduled Downtime",
        "Unscheduled Downtime",
        "Non-Scheduled",
    }
)


def _instant(value: object) -> datetime:
    if not isinstance(value, str):
        raise StateIntervalDataError("invalid state interval start")
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise StateIntervalDataError("invalid state interval start") from exc
    # Business fixture timestamps are local, naive ISO strings.  A source
    # mixing offsets needs an adapter-level timezone decision before it can be
    # aggregated with those strings.
    if instant.tzinfo is not None:
        raise StateIntervalDataError("state interval timezone is not normalized")
    return instant


def _source_name(attached: bool) -> str:
    return "equipment.equipment_state_intervals" if attached else "equipment_state_intervals"


def state_rows(
    connection: sqlite3.Connection,
    start: str,
    end_exclusive: str,
    process_step: str | None = None,
    equipment_id: str | None = None,
    *,
    attached: bool = False,
) -> tuple[dict[str, object], ...]:
    """Return clipped per-equipment state accounting.

    ``recorded_minutes`` means known, non-conflicting state coverage.  A
    complete state history produces an availability percentage.  A gap or
    mutually exclusive state overlap leaves that percentage unavailable.
    ``time_basis`` tells a consumer whether the denominator is chamber-minutes
    or whole-equipment minutes.
    """
    lower, upper = _instant(start), _instant(end_exclusive)
    if upper <= lower:
        raise StateIntervalDataError("invalid state interval range")
    source = _source_name(attached)
    try:
        probe = connection.execute(f"SELECT * FROM {source} WHERE 0")
    except sqlite3.Error as exc:
        raise StateIntervalDataError("state interval source is unavailable") from exc
    columns = {item[0] for item in (probe.description or ())}
    required = {"equipment_id", "start_time", "duration_minutes", "semi_e10_state"}
    if not required <= columns:
        raise StateIntervalDataError("state interval source has invalid fields")
    has_chamber = "chamber" in columns
    chamber = "chamber" if has_chamber else "NULL AS chamber"
    clauses = [
        "start_time < ?",
        "duration_minutes > 0",
        "julianday(start_time) + duration_minutes / 1440.0 > julianday(?)",
    ]
    params: list[object] = [end_exclusive, start]
    if equipment_id:
        clauses.append("equipment_id = ?")
        params.append(equipment_id)
    elif process_step:
        clauses.append("equipment_id LIKE ?")
        params.append(f"{process_step}-%")
    try:
        raw = connection.execute(
            f"SELECT equipment_id, {chamber}, start_time, duration_minutes, semi_e10_state "
            f"FROM {source} WHERE {' AND '.join(clauses)}",
            tuple(params),
        ).fetchall()
    except sqlite3.Error as exc:
        raise StateIntervalDataError("state interval source is unavailable") from exc

    # An entry is (clipped start, clipped end, state).  Grouping by chamber
    # prevents two simultaneously active chambers from cancelling each other.
    grouped: dict[tuple[str, str | None], list[tuple[datetime, datetime, str]]] = defaultdict(list)
    for row in raw:
        equipment, chamber_value, started, duration, state = row
        if not isinstance(equipment, str) or not equipment.strip():
            raise StateIntervalDataError("invalid state interval equipment")
        if has_chamber and (not isinstance(chamber_value, str) or not chamber_value.strip()):
            raise StateIntervalDataError("invalid state interval chamber")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
            raise StateIntervalDataError("invalid state interval duration")
        if not isinstance(state, str) or not state.strip():
            raise StateIntervalDataError("invalid state interval state")
        interval_start = _instant(started)
        interval_end = interval_start + timedelta(minutes=float(duration))
        left, right = max(lower, interval_start), min(upper, interval_end)
        if right > left:
            grouped[(equipment, chamber_value if has_chamber else None)].append((left, right, state))

    totals: dict[str, dict[str, object]] = {}
    for (equipment, _chamber), intervals in grouped.items():
        # Sweep event counts rather than scanning every interval for every
        # boundary.  The active *state names* preserve duplicate same-state
        # rows as one state, so retry/replication cannot double-count time.
        events: dict[datetime, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for left, right, state in intervals:
            events[left][state] += 1
            events[right][state] -= 1
        edges = sorted(set(events) | {lower, upper})
        active_counts: dict[str, int] = defaultdict(int)
        known = productive = scheduled = unscheduled = 0.0
        gap = conflict = False
        invalid = False
        for index, left in enumerate(edges[:-1]):
            for state, delta in events[left].items():
                active_counts[state] += delta
                if active_counts[state] == 0:
                    del active_counts[state]
            right = edges[index + 1]
            active = set(active_counts)
            minutes = (right - left).total_seconds() / 60
            if not active:
                gap = True
                continue
            if len(active) != 1:
                conflict = True
                continue
            state = next(iter(active))
            if state not in _KNOWN_STATES:
                invalid = True
                continue
            known += minutes
            if state == "Productive":
                productive += minutes
            elif state == "Scheduled Downtime":
                scheduled += minutes
            elif state == "Unscheduled Downtime":
                unscheduled += minutes
        coverage: _Coverage = (
            "conflict" if conflict else "partial" if gap or invalid else "complete"
        )
        total = totals.setdefault(
            equipment,
            {"recorded_minutes": 0.0, "productive_minutes": 0.0,
             "scheduled_down_minutes": 0.0, "unscheduled_down_minutes": 0.0,
             "state_coverage": "complete"},
        )
        total["recorded_minutes"] = float(total["recorded_minutes"]) + known
        total["productive_minutes"] = float(total["productive_minutes"]) + productive
        total["scheduled_down_minutes"] = float(total["scheduled_down_minutes"]) + scheduled
        total["unscheduled_down_minutes"] = float(total["unscheduled_down_minutes"]) + unscheduled
        if coverage == "conflict" or (coverage == "partial" and total["state_coverage"] == "complete"):
            total["state_coverage"] = coverage

    rows: list[dict[str, object]] = []
    for equipment, total in totals.items():
        coverage = total["state_coverage"]
        assert coverage in {"complete", "partial", "conflict"}
        recorded = float(total["recorded_minutes"])
        productive = float(total["productive_minutes"])
        rows.append({
            "equipment_id": equipment,
            "recorded_minutes": round(recorded, 1),
            "productive_minutes": round(productive, 1),
            "productive_pct": round(100.0 * productive / recorded, 2) if coverage == "complete" and recorded else None,
            "unscheduled_down_minutes": round(float(total["unscheduled_down_minutes"]), 1),
            "scheduled_down_minutes": round(float(total["scheduled_down_minutes"]), 1),
            "time_basis": "chamber" if has_chamber else "equipment",
            "state_coverage": coverage,
        })
    return tuple(sorted(rows, key=lambda row: (
        row["productive_pct"] is None, row["productive_pct"] if row["productive_pct"] is not None else float("inf"),
        -float(row["unscheduled_down_minutes"]), str(row["equipment_id"]),
    )))
