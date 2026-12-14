"""Independent interval arithmetic for production-time reporting."""

from __future__ import annotations

import sqlite3
import unittest

from app.tools.equipment_health.state_intervals import state_rows


class StateIntervalTests(unittest.TestCase):
    def _connection(self, *, chamber: bool = True):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute(
            "CREATE TABLE equipment_state_intervals (equipment_id TEXT, "
            + ("chamber TEXT, " if chamber else "")
            + "start_time TEXT, duration_minutes REAL, semi_e10_state TEXT)"
        )
        return connection

    def test_two_complete_chambers_are_counted_as_chamber_minutes(self):
        con = self._connection()
        con.executemany(
            "INSERT INTO equipment_state_intervals VALUES (?,?,?,?,?)",
            [
                ("ETCH-07", "CH-A", "2026-12-09", 1440, "Standby"),
                ("ETCH-07", "CH-B", "2026-12-09", 150, "Productive"),
                ("ETCH-07", "CH-B", "2026-12-09T02:30", 120, "Scheduled Downtime"),
                ("ETCH-07", "CH-B", "2026-12-09T04:30", 1170, "Standby"),
            ],
        )
        row = state_rows(con, "2026-12-09", "2026-12-10", equipment_id="ETCH-07")[0]
        self.assertEqual(row, {
            "equipment_id": "ETCH-07", "recorded_minutes": 2880.0,
            "productive_minutes": 150.0, "productive_pct": 5.21,
            "unscheduled_down_minutes": 0.0, "scheduled_down_minutes": 120.0,
            "time_basis": "chamber", "state_coverage": "complete",
        })

    def test_clips_boundaries_and_marks_gaps_or_conflicts(self):
        con = self._connection()
        con.executemany(
            "INSERT INTO equipment_state_intervals VALUES (?,?,?,?,?)",
            [
                ("CMP-01", "CH-A", "2026-01-01T23:00", 120, "Productive"),
                ("CMP-01", "CH-A", "2026-01-02T02:00", 60, "Standby"),
                ("CMP-02", "CH-A", "2026-01-02", 120, "Productive"),
                ("CMP-02", "CH-A", "2026-01-02T01:00", 60, "Scheduled Downtime"),
            ],
        )
        rows = {row["equipment_id"]: row for row in state_rows(con, "2026-01-02", "2026-01-03")}
        self.assertEqual((rows["CMP-01"]["recorded_minutes"], rows["CMP-01"]["productive_minutes"], rows["CMP-01"]["productive_pct"], rows["CMP-01"]["state_coverage"]), (120.0, 60.0, None, "partial"))
        self.assertEqual((rows["CMP-02"]["recorded_minutes"], rows["CMP-02"]["productive_minutes"], rows["CMP-02"]["productive_pct"], rows["CMP-02"]["state_coverage"]), (60.0, 60.0, None, "conflict"))

    def test_legacy_equipment_rows_remain_supported(self):
        con = self._connection(chamber=False)
        con.execute(
            "INSERT INTO equipment_state_intervals VALUES ('CMP-01','2026-01-02',1440,'Productive')"
        )
        row = state_rows(con, "2026-01-02", "2026-01-03")[0]
        self.assertEqual((row["time_basis"], row["state_coverage"], row["productive_pct"]), ("equipment", "complete", 100.0))

    def test_parallel_pm_and_opposite_edges_count_only_the_intersection(self):
        con = self._connection()
        con.executemany(
            "INSERT INTO equipment_state_intervals VALUES ('ETCH-07',?,?,?,?)",
            [
                ("A", "2026-01-01T23:30", 90, "Scheduled Downtime"),
                ("B", "2026-01-02", 60, "Scheduled Downtime"),
                ("A", "2026-01-02T01:00", 1440, "Productive"),
                ("B", "2026-01-02T01:00", 1380, "Standby"),
                ("B", "2026-01-03", 60, "Unscheduled Downtime"),
            ],
        )
        row = state_rows(con, "2026-01-02", "2026-01-03")[0]
        self.assertEqual(row["recorded_minutes"], 2880)
        self.assertEqual(row["scheduled_down_minutes"], 120)
        self.assertEqual(row["unscheduled_down_minutes"], 0)
        self.assertEqual(row["productive_minutes"], 1380)
        self.assertEqual(row["state_coverage"], "complete")
        self.assertEqual(row["time_basis"], "chamber")

    def test_duplicate_same_state_is_not_double_counted_and_invalid_state_is_partial(self):
        con = self._connection()
        con.executemany(
            "INSERT INTO equipment_state_intervals VALUES (?,?,?,?,?)",
            [
                ("EPI-01", "CH-A", "2026-01-02", 720, "Productive"),
                ("EPI-01", "CH-A", "2026-01-02", 720, "Productive"),
                ("EPI-01", "CH-A", "2026-01-02T12:00", 720, "Mystery State"),
            ],
        )
        row = state_rows(con, "2026-01-02", "2026-01-03")[0]
        self.assertEqual(
            (row["recorded_minutes"], row["productive_minutes"], row["productive_pct"], row["state_coverage"]),
            (720.0, 720.0, None, "partial"),
        )

    def test_attached_source_is_read_from_equipment_schema_only(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        self.addCleanup(con.close)
        con.execute("ATTACH DATABASE ':memory:' AS equipment")
        con.execute(
            "CREATE TABLE equipment.equipment_state_intervals (equipment_id TEXT, chamber TEXT, "
            "start_time TEXT, duration_minutes REAL, semi_e10_state TEXT)"
        )
        con.execute(
            "INSERT INTO equipment.equipment_state_intervals VALUES ('ETCH-08','CH-A','2026-01-02',1440,'Productive')"
        )
        row = state_rows(con, "2026-01-02", "2026-01-03", attached=True)[0]
        self.assertEqual(
            (row["time_basis"], row["state_coverage"], row["productive_pct"]),
            ("chamber", "complete", 100.0),
        )


if __name__ == "__main__":
    unittest.main()
