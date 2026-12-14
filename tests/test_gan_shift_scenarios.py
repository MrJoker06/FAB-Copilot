import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.bootstrap.shift_checklist import checklist, read_check
from app.core.identity import Principal
from app.core.shift_schedule import ChecklistError
from app.demo_data.gan_history import FILES, build


class GanShiftScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        build(cls.root, 30, date(2026, 12, 11))

    def setUp(self):
        self.settings = SimpleNamespace(
            enterprise_data_provider="synthetic",
            enterprise_default_tenant_id="local",
            manufacturing_database_path=self.root / FILES["main"],
            equipment_database_path=self.root / FILES["equipment"],
        )
        for override in (
            patch("app.demo_data.gan_shift.get_settings", return_value=self.settings),
            patch.dict(os.environ, {"FAB_DUTY_CHECKLIST_SOURCE": "gan"}),
        ):
            override.start()
            self.addCleanup(override.stop)
        self.user = Principal("local", "synthetic-engineer")

    def view(self, role, day, shift, time, principal=None):
        instant = datetime.fromisoformat(f"{day}T{time}:00+08:00")
        page = checklist(
            principal or self.user, role, date.fromisoformat(day), shift, as_of=instant
        )
        return {i["id"]: i for i in page["checks"]}

    def test_hold_visible_only_after_2128_and_partial_handover_is_not_a_release(self):
        def holds(t):
            return self.view("PE", "2026-12-11", "night", t)["lots"]

        self.assertEqual(
            (holds("21:00")["count"], holds("21:27")["status"]), (0, "clear")
        )
        hold = holds("21:28")
        self.assertEqual(
            [(r["object"], r["observed_at"]) for r in hold["records"]],
            [("GN-261211-04", "2026-12-11T21:28:00+08:00")],
        )
        self.assertEqual(read_check(self.user, hold["reference"]), hold)
        next_day = self.view("PE", "2026-12-12", "day", "08:05")
        self.assertEqual(next_day["lots"]["status"], "unavailable")
        self.assertIsNone(next_day["lots"]["count"])
        handed = next_day["handover"]
        self.assertEqual(handed["coverage_end"], "2026-12-11T23:59:59+08:00")
        self.assertIn("未见放行", handed["records"][0]["detail"])
        self.assertIn(
            ("GN-261115-01", "独立复测逾期未回传"),
            [(r["object"], r["detail"]) for r in handed["records"]],
        )
        self.assertNotIn("GN-261114-01", [r["object"] for r in handed["records"]])

    def test_independent_measurement_and_late_or_missing_results(self):
        def records(day, shift, t):
            return self.view("PE", day, shift, t)["metrology"]["records"]

        earlier = records("2026-11-14", "day", "13:39")
        self.assertTrue(any("逾期未回传" in r["detail"] for r in earlier))
        self.assertFalse(
            any("晚到" in r["detail"] or "3.2 um" in r["detail"] for r in earlier)
        )
        later = records("2026-11-14", "day", "13:40")
        self.assertTrue(
            any(
                r["object"] == "GN-261114-01"
                and "晚到" in r["detail"]
                and "3.2 um" in r["detail"]
                for r in later
            )
        )
        self.assertTrue(
            any(
                r["object"] == "GN-261115-01" and "逾期未回传" in r["detail"]
                for r in records("2026-11-15", "day", "12:00")
            )
        )
        with closing(sqlite3.connect(self.settings.manufacturing_database_path)) as db:
            anomaly = db.execute(
                "SELECT recipe FROM process_runs WHERE lot_id='GN-261114-01' AND process_step='EPI'"
            ).fetchone()[0]
            self.assertGreater(
                db.execute(
                    "SELECT COUNT(*) FROM process_runs WHERE recipe=? AND pass_flag=1",
                    (anomaly,),
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM process_runs WHERE process_step='EPI' AND recipe LIKE '%.v2' AND pass_flag=0"
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(DISTINCT recipe) FROM process_runs WHERE process_step='EPI' AND recipe LIKE '%.v2'"
                ).fetchone()[0],
                2,
            )
        with closing(sqlite3.connect(self.settings.equipment_database_path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM sensor_readings WHERE signal_name='Reference thermocouple' "
                    "AND is_missing=1 AND signal_value IS NULL"
                ).fetchone()[0],
                2,
            )

    def test_work_order_recovery_and_clear_alarm_have_separate_evidence(self):
        early = self.view("EE", "2026-11-14", "day", "19:37")["equipment"]
        self.assertEqual(early["status"], "resolved")
        self.assertEqual(
            {r["object"] for r in early["records"]}, {"EE-CVD02-261114-OBS"}
        )
        at_handover = self.view("EE", "2026-11-14", "night", "20:08")
        self.assertEqual(at_handover["handover"]["records"][0]["state"], "down")
        self.assertNotIn("监控检查已通过", json.dumps(at_handover, ensure_ascii=False))
        closed = self.view("EE", "2026-11-14", "night", "20:30")["equipment"]
        self.assertEqual(closed["status"], "resolved")
        self.assertIn("未确认产品损失", closed["records"][-1]["detail"])
        self.assertIn("GN-261113-04", closed["records"][-1]["detail"])
        with closing(sqlite3.connect(self.settings.equipment_database_path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT equipment_id,chamber,duration_minutes FROM equipment_state_intervals "
                    "WHERE semi_e10_state='Unscheduled Downtime'"
                ).fetchall(),
                [("CVD-02", "CH-A", 40)],
            )
            db.execute(
                "ATTACH DATABASE ? AS mes",
                (str(self.settings.manufacturing_database_path),),
            )
            self.assertIsNone(
                db.execute("""SELECT 1 FROM equipment_state_intervals s
                JOIN mes.process_runs p USING(equipment_id) JOIN mes.gan_pass_details d USING(run_id)
                WHERE semi_e10_state='Unscheduled Downtime' AND julianday(p.run_time)<julianday(s.start_time)+s.duration_minutes/1440
                AND d.track_out_at>s.start_time""").fetchone()
            )

    def test_same_reference_requires_original_role_tenant_departments_and_source(self):
        tf = Principal(
            "local",
            "id",
            ("EE",),
            "verified",
            modules=("ET",),
            support_departments=("TF",),
        )
        item = self.view("EE", "2026-11-14", "night", "20:08", tf)["equipment"]
        self.assertEqual(read_check(tf, item["reference"]), item)
        et = replace(tf, support_departments=())
        self.assertEqual(
            self.view("EE", "2026-11-14", "night", "20:08", et)["equipment"]["records"],
            [],
        )
        for subject in (
            et,
            replace(tf, roles=("PE",)),
            replace(tf, tenant_id="other"),
            self.user,
        ):
            with self.assertRaises(ChecklistError) as failed:
                read_check(subject, item["reference"])
            self.assertEqual(failed.exception.status, 403)
        with patch.dict(os.environ, {"FAB_DUTY_CHECKLIST_SOURCE": ""}):
            with self.assertRaises(ChecklistError) as failed:
                read_check(tf, item["reference"])
            self.assertEqual(failed.exception.status, 503)
        forged = item["reference"].rsplit("/", 1)[0] + "/all"
        with self.assertRaises(ChecklistError):
            read_check(tf, forged)

    def test_unavailable_source_is_not_zero_and_is_not_created(self):
        self.settings.equipment_database_path = self.root / "not-installed.db"
        with self.assertRaises(ChecklistError) as failed:
            self.view("EE", "2026-11-14", "day", "12:00")
        self.assertEqual(
            (failed.exception.code, failed.exception.status),
            ("SOURCE_UNAVAILABLE", 503),
        )
        self.assertFalse(self.settings.equipment_database_path.exists())
        self.settings.enterprise_data_provider = "company"
        with self.assertRaises(ChecklistError) as failed:
            self.view("PE", "2026-12-11", "night", "22:00")
        self.assertEqual(failed.exception.status, 503)

    def test_equipment_store_from_another_cohort_cannot_be_read_or_replaced(self):
        from app.demo_data.gan_publish import publish

        with tempfile.TemporaryDirectory() as temp:
            copies = Path(temp)
            for filename in FILES.values():
                shutil.copyfile(self.root / filename, copies / filename)
            self.settings.equipment_database_path = copies / FILES["equipment"]
            with (
                closing(sqlite3.connect(self.settings.equipment_database_path)) as db,
                db,
            ):
                db.execute("UPDATE gan_dataset SET seed=seed+1")
            with self.assertRaises(ChecklistError) as failed:
                self.view("EE", "2026-11-14", "night", "20:08")
            self.assertEqual(
                (failed.exception.code, failed.exception.status),
                ("SOURCE_UNAVAILABLE", 503),
            )
            with self.assertRaisesRegex(ValueError, "different synthetic dataset"):
                publish(copies, 30, date(2026, 12, 11), replace=True)
