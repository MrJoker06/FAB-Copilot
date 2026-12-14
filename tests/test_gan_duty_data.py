"""Independent checks on the published duty dataset and its real SQLite read paths."""

import json
import os
import sqlite3
import statistics
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.demo_data.gan_history import FILES
from app.demo_data.gan_publish import publish
from app.tools.lot_commonality.contracts import LotCommonalityAccessError
from app.tools.lot_commonality.sqlite_source import SQLiteLotHistorySource
from app.tools.named_queries.contracts import validate_named_query_output
from app.tools.named_queries.data_source import SQLiteNamedQueryAdapter
from app.tools.process_diagnostics.data_source import SQLiteProcessDiagnosticsAdapter


class GanDutyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.end = date(2026, 12, 11)
        cls.info = publish(cls.root, 30, cls.end)
        cls.con = sqlite3.connect(
            (cls.root / FILES["main"]).as_uri() + "?mode=ro", uri=True
        )
        cls.addClassCleanup(cls.con.close)
        for key in ("equipment", "quality"):
            cls.con.execute(
                f"ATTACH DATABASE ? AS {key}",
                ((cls.root / FILES[key]).as_uri() + "?mode=ro",),
            )
        cls.principal = SimpleNamespace(
            tenant_id="demo", user_id="engineer", roles=("engineer",)
        )

    def test_route_and_qualified_revisions_are_observable(self):
        con = self.con
        self.assertEqual(self.info["lots"], 120)
        self.assertEqual(
            set(
                dict(
                    con.execute(
                        "SELECT module,COUNT(*) FROM gan_recipes GROUP BY module"
                    )
                )
            ),
            {"EPI", "PH", "ET", "WET", "TF", "DF", "CP"},
        )
        self.assertEqual(
            con.execute(
                "SELECT COUNT(DISTINCT layer) FROM gan_recipes WHERE process_step='LITHO'"
            ).fetchone()[0],
            5,
        )
        self.assertEqual(
            con.execute(
                "SELECT DISTINCT product FROM gan_recipes WHERE layer='FILM_CHECK'"
            ).fetchall(),
            [("GAN-HEMT-H",)],
        )
        rows = con.execute("""SELECT g.revision,g.equipment_json,g.duration_min,g.setpoint_c,g.target,
            COUNT(*),MIN(p.duration_sec),MAX(p.duration_sec),AVG(p.temperature_c)
            FROM gan_recipes g JOIN process_runs p USING(recipe) WHERE g.product='GAN-HEMT-S'
            AND g.process_step='ETCH' AND g.layer='OPEN' GROUP BY g.revision ORDER BY g.revision""").fetchall()
        self.assertEqual(
            [(r[0], json.loads(r[1]), *r[2:5]) for r in rows],
            [(1, ["ETCH-01", "ETCH-07"], 20, 62, 720), (2, ["ETCH-07"], 26, 57, 720)],
        )
        for _, _, minutes, temp, _, count, shortest, longest, measured in rows:
            self.assertGreater(count, 10)
            self.assertEqual((shortest, longest), (minutes * 60, minutes * 60))
            self.assertAlmostEqual(measured, temp, delta=1)
        self.assertIsNone(
            con.execute(
                "SELECT 1 FROM process_runs p JOIN gan_recipes g USING(recipe) "
                "WHERE NOT EXISTS(SELECT 1 FROM json_each(g.equipment_json) WHERE value=p.equipment_id)"
            ).fetchone()
        )

    def test_pass_order_and_downtime(self):
        self.assertIsNone(
            self.con.execute("""SELECT 1 FROM process_runs p JOIN gan_pass_details d USING(run_id)
            JOIN process_runs n ON n.lot_id=p.lot_id AND n.operation_seq=p.operation_seq+1
            WHERE n.run_time < d.track_out_at""").fetchone()
        )
        self.assertIsNone(
            self.con.execute("""SELECT 1 FROM equipment.equipment_events e JOIN process_runs p
            ON e.equipment_id=p.equipment_id JOIN gan_pass_details d USING(run_id) WHERE e.event_type='PM'
            AND julianday(p.run_time) < julianday(e.event_time)+e.duration_minutes/1440
            AND julianday(d.track_out_at)>julianday(e.event_time)""").fetchone()
        )
        self.assertTrue(
            self.con.execute("""SELECT 1 FROM gan_pass_details d JOIN process_runs p USING(run_id)
            JOIN process_runs old ON old.run_id=d.rework_of WHERE old.lot_id=p.lot_id AND old.recipe=p.recipe
            AND old.pass_flag=0 AND p.rework_flag=1 AND old.operation_seq+2=p.operation_seq""").fetchone()
        )

    def test_cp_reconciles_and_wip_has_no_future_results(self):
        con = self.con
        self.assertIsNone(
            con.execute("""SELECT 1 FROM quality.wafer_maps m JOIN quality.gan_cp_sites s
            USING(lot_id,wafer_no) GROUP BY m.lot_id,m.wafer_no HAVING COUNT(*)!=m.tested_dies
            OR SUM(s.bin!=1)!=m.failed_dies""").fetchone()
        )
        self.assertIsNone(
            con.execute("""SELECT 1 FROM lots l JOIN quality.wafer_maps m USING(lot_id)
            GROUP BY l.lot_id HAVING l.good_wafers!=SUM(m.failed_dies<=2) OR l.complete_time IS NULL""").fetchone()
        )
        self.assertTrue(
            con.execute("SELECT 1 FROM gan_holds WHERE released_at IS NULL").fetchone()
        )
        affected, other = (
            con.execute("""WITH sample AS (SELECT p.lot_id,ws.wafer_no FROM gan_wafer_passes ws
            JOIN process_runs p USING(run_id) WHERE p.scenario_id='OPEN-B-CD' AND ws.chamber='CH-B')
            SELECT AVG(CASE WHEN a.lot_id IS NOT NULL THEN m.failed_dies END),
            AVG(CASE WHEN a.lot_id IS NULL THEN m.failed_dies END) FROM quality.wafer_maps m
            LEFT JOIN sample a USING(lot_id,wafer_no)""").fetchone()
        )
        self.assertGreater(affected, other)
        sql, params = SQLiteNamedQueryAdapter._sql(
            SimpleNamespace(kind="lot_identity", lot_id="GN-261211-04")
        )
        con.row_factory = sqlite3.Row
        try:
            row = dict(con.execute(sql, params).fetchone())
        finally:
            con.row_factory = None
        self.assertEqual(row["status"], "Hold")
        self.assertTrue(
            all(
                row[k] is None
                for k in (
                    "complete_time",
                    "good_wafers",
                    "yield_rate",
                    "cycle_time_hours",
                )
            )
        )
        validate_named_query_output("lot_identity", [row])

    def test_lot_reader_returns_wafer_ids_and_preserves_uncertainty(self):
        source = SQLiteLotHistorySource(
            self.root / FILES["main"],
            demo_tenant_id="demo",
            timezone_name="Asia/Shanghai",
            utc_offset_minutes=480,
            page_size=5,
        )
        lots = ("GN-261204-03", "GN-261204-04")
        result = source.fetch(lots, self.principal)
        self.assertEqual(result.source["pass_identity"], "source_pass_id")
        for lot, want in zip(lots, ((8, 4), (8, 3))):
            row = next(
                p for p in result.lots[lot].passes if p["operation_key"] == "OPEN/ETCH"
            )
            self.assertEqual(
                [len(item["wafer_ids"]) for item in row["chambers"]], list(want)
            )
            self.assertEqual(row["chamber_set_complete"], sum(want) == 12)
            self.assertEqual(
                row["allocated_wafer_total"], 12 if sum(want) == 12 else None
            )
        with (
            patch.object(
                source, "_connect", side_effect=AssertionError("unauthorized read")
            ),
            self.assertRaises(LotCommonalityAccessError),
        ):
            source.fetch(lots, SimpleNamespace(tenant_id="other"))

    def test_capability_counts_only_compatible_observations(self):
        src = SQLiteProcessDiagnosticsAdapter(
            self.root / FILES["main"], None, demo_tenant_id="demo"
        )
        query = SimpleNamespace(
            kind="capability",
            start=date(2026, 11, 12),
            end_exclusive=date(2026, 12, 12),
            process_step="ETCH",
            equipment_id="ETCH-07",
        )
        rows = src._rows(self.root / FILES["main"], query)
        self.assertEqual(len(rows), 4)
        for row in rows:
            recipe = row["recipe"]
            self.assertEqual(row["sample_grain"], "wafer")
            count = self.con.execute(
                "SELECT COUNT(*) FROM gan_measurements JOIN process_runs USING(run_id) "
                "WHERE recipe=? AND equipment_id='ETCH-07'",
                (recipe,),
            ).fetchone()[0]
            self.assertEqual(row["samples"], count)

    def test_litho_weekly_matches_independent_wafer_groups_and_attached_report(self):
        from app.core.sqlite_support import install_sqlite_functions
        from app.tools.capability_trend.contracts import CapabilityTrendQuery, validate_capability_trend_output
        from app.tools.capability_trend.sqlite_source import SQLiteCapabilityTrendSource
        from app.tools.process_diagnostics.contracts import DiagnosticsQuery
        from app.tools.process_diagnostics import reports

        start, end = date(2026, 11, 30), date(2026, 12, 6)
        path = self.root / FILES["main"]
        args = (start, end, "LITHO", "LITHO-02")
        weekly = SQLiteCapabilityTrendSource(path, demo_tenant_id="demo")
        standard = SQLiteProcessDiagnosticsAdapter(path, None, demo_tenant_id="demo")
        trend = list(weekly.fetch(CapabilityTrendQuery(*args), self.principal).rows)
        validate_capability_trend_output(trend)
        rows = list(standard.fetch(DiagnosticsQuery("capability", *args), self.principal).rows)
        self.assertEqual((len(rows), len(trend)), (10, 10))
        self.assertEqual({r["metric_unit"] for r in rows}, {"nm", "um"})
        samples = {}
        for recipe, unit, lower, upper, value in self.con.execute(
            "SELECT recipe,measurement_unit,spec_lsl,spec_usl,value "
            "FROM gan_measurements JOIN process_runs USING(run_id) "
            "WHERE measured_at >= '2026-11-30' AND measured_at < '2026-12-07' "
            "AND equipment_id='LITHO-02'"
        ):
            samples.setdefault((recipe, unit, lower, upper), []).append(value)
        self.assertEqual(len(samples), 10)
        for row in rows:
            values = samples[(row["recipe"], row["metric_unit"], row["spec_lsl"], row["spec_usl"])]
            mean = statistics.mean(values)
            sigma = statistics.pstdev(values)
            distance = min(mean - row["spec_lsl"], row["spec_usl"] - mean)
            self.assertEqual(row["samples"], len(values))
            self.assertAlmostEqual(row["mean_value"], mean, delta=0.000501)
            self.assertAlmostEqual(row["sigma"], sigma, delta=0.000501)
            self.assertEqual(row["cpk"], round(distance / (3 * sigma), 2) if sigma else None)
            match = next(r for r in trend if r["recipe"] == row["recipe"])
            self.assertEqual({k: row[k] for k in row.keys() & match.keys()},
                             {k: match[k] for k in row.keys() & match.keys()})
        with closing(sqlite3.connect(":memory:")) as hub:
            install_sqlite_functions(hub)
            hub.row_factory = sqlite3.Row
            hub.execute("ATTACH DATABASE ? AS manufacturing", (str(path),))
            with patch.object(reports, "storage_identity_bindings",
                              return_value=SimpleNamespace(session_factory=lambda: hub)):
                page = reports.process_capability(str(start), str(end), "LITHO")
        self.assertEqual([r for r in page if r["equipment_id"] == "LITHO-02"], rows)

    def test_state_minutes_agree_across_direct_reports_and_dispatched_tools(self):
        import asyncio
        from app.bootstrap.tool_sources_demo import build_local_sources, run_tool_sources
        from app.tools.equipment_health import reports as health
        from app.tools.operational_reports import reports as productivity

        sources = build_local_sources(*(self.root / FILES[k] for k in ("main", "equipment", "quality")),
                                      as_of=self.end)
        bindings = SimpleNamespace(session_factory=lambda: self.con)
        for start, end, down in (("2026-12-09", "2026-12-09", 120), ("2026-12-05", "2026-12-08", 0)):
            args = {"start": start, "end": end, "equipment_id": "ETCH-07"}
            for module, fn in ((health, health.equipment_health), (productivity, productivity.equipment_productivity)):
                with patch.object(module, "storage_identity_bindings", return_value=bindings):
                    direct = fn(**args)
                self.assertEqual(len(direct), 1)
                row = direct[0]
                self.assertEqual((row["time_basis"], row["state_coverage"]), ("chamber", "complete"))
                if module is health:
                    self.assertEqual(row["downtime_minutes"], down)
                    if start != end:
                        self.assertEqual((row["events"], row["event_minutes"]), (12, 36))
                else:
                    self.assertEqual((row["scheduled_down_minutes"], row["unscheduled_down_minutes"]), (down, 0))
                    if start == end:
                        self.assertEqual((row["recorded_minutes"], row["productive_minutes"], row["productive_pct"]),
                                         (2880, 150, 5.21))
                for mode in ("ready", "loop"):
                    result = asyncio.run(run_tool_sources(
                        sources, tool="get_" + fn.__name__, mode=mode, as_of=self.end, arguments=args,
                    ))
                    self.assertEqual(result["status"], "succeeded", result["error"])
                    self.assertEqual(result["data"], direct)
                    self.assertTrue(result["sources"])

    def test_mid_publish_failure_restores_all_three_files(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            publish(root, 2, self.end)
            originals = {n: (root / n).read_bytes() for n in FILES.values()}
            move = os.replace

            def fail_once(src, dst):
                if (
                    Path(src).name == FILES["equipment"]
                    and Path(dst) == root / FILES["equipment"]
                ):
                    raise OSError("test: installation interrupted")
                move(src, dst)

            with (
                patch("app.demo_data.gan_publish.os.replace", side_effect=fail_once),
                self.assertRaisesRegex(OSError, "interrupted"),
            ):
                publish(root, 3, self.end, replace=True)
            self.assertEqual(
                {n: (root / n).read_bytes() for n in FILES.values()}, originals
            )
            self.assertFalse(list(root.glob(".gan-rebuild-*")))

    def test_replace_preserves_catalog_and_refuses_unknown_or_partial_data(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            publish(root, 3, self.end)
            protected = root / "ai_operations.db"
            protected.write_bytes(b"not a simulation")
            with closing(sqlite3.connect(root / FILES["quality"])) as con, con:
                con.execute(
                    "UPDATE defect_types SET is_active=0 WHERE canonical_name='Scratch'"
                )
            with self.assertRaises(ValueError):
                publish(root, 2, self.end)
            publish(root, 2, self.end, replace=True)
            with closing(sqlite3.connect(root / FILES["quality"])) as con:
                self.assertEqual(
                    con.execute(
                        "SELECT is_active FROM defect_types WHERE canonical_name='Scratch'"
                    ).fetchone(),
                    (0,),
                )
            self.assertEqual(protected.read_bytes(), b"not a simulation")
            with closing(sqlite3.connect(root / FILES["main"])) as con, con:
                con.execute("UPDATE simulation_metadata SET profile_id='unverified'")
            with self.assertRaises(ValueError):
                publish(root, 2, self.end, replace=True)
            (root / FILES["equipment"]).unlink()
            with self.assertRaisesRegex(ValueError, "incomplete"):
                publish(root, 2, self.end, replace=True)


if __name__ == "__main__":
    unittest.main()
