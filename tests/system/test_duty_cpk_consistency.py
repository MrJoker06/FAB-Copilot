"""HTTP regression for the published GaN Cpk duty-data slice.

This deliberately builds its own data files.  It exercises the same chat
endpoints an engineer uses without reading a configured model or user state.
"""

from __future__ import annotations

import json
import os
import sqlite3
import unittest
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from tests.system.support import isolated_system_environment

isolated_system_environment()

from fastapi.testclient import TestClient

from app.demo_data.gan_history import FILES
from app.demo_data.gan_publish import publish
from app.main import app
from app.tools.process_diagnostics.contracts import DiagnosticsQuery
from app.tools.process_diagnostics.data_source import SQLiteProcessDiagnosticsAdapter


class DutyCpkConsistencyTests(unittest.TestCase):
    """Keep the chat Cpk output tied to the published wafer-grain source."""

    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        publish(cls.root, 30, date(2026, 12, 11))
        cls.principal = SimpleNamespace(
            tenant_id="demo", user_id="cpk-http-fixture", roles=("analyst",)
        )
        cls.tool_rows: list[list[dict]] = []
        cls.start = date(2026, 11, 30)
        cls.end = date(2026, 12, 6)

    def _expected_rows(self):
        source = SQLiteProcessDiagnosticsAdapter(
            self.root / FILES["main"], None, demo_tenant_id="demo"
        )
        rows = list(source.fetch(DiagnosticsQuery(
            "capability", self.start, self.end, "LITHO", "LITHO-02"
        ), self.principal).rows)
        self.assertEqual(len(rows), 10)
        self.assertEqual({row["metric_unit"] for row in rows}, {"nm", "um"})
        with closing(sqlite3.connect(self.root / FILES["main"])) as con:
            expected_counts = dict(con.execute(
                "SELECT recipe,COUNT(*) FROM gan_measurements JOIN process_runs USING(run_id) "
                "WHERE measured_at >= '2026-11-30' AND measured_at < '2026-12-07' "
                "AND equipment_id='LITHO-02' GROUP BY recipe"
            ))
        self.assertEqual({row["recipe"]: row["samples"] for row in rows}, expected_counts)
        return rows

    def _headers(self):
        return {
            "X-Tenant-ID": self.principal.tenant_id,
            "X-User-ID": self.principal.user_id,
            "X-Roles": ",".join(self.principal.roles),
        }

    @contextmanager
    def _client(self):
        original_fetch = SQLiteProcessDiagnosticsAdapter.fetch

        def record_fetch(adapter, query, principal):
            result = original_fetch(adapter, query, principal)
            self.tool_rows.append(list(result.rows))
            return result

        with (
            patch.dict(os.environ, {
                "FAB_MANUFACTURING_DATABASE_PATH": str(self.root / FILES["main"]),
                "FAB_EQUIPMENT_DATABASE_PATH": str(self.root / FILES["equipment"]),
                "FAB_QUALITY_DATABASE_PATH": str(self.root / FILES["quality"]),
                "FAB_DEFAULT_TENANT_ID": self.principal.tenant_id,
                "FAB_MODEL_BASE_URL": "http://127.0.0.1:9",
                "FAB_MODEL_API_KEY": "",
                "DEEPSEEK_API_KEY": "",
            }),
            patch.object(SQLiteProcessDiagnosticsAdapter, "fetch", new=record_fetch),
            patch.object(httpx.AsyncClient, "send", side_effect=AssertionError("outbound HTTP prohibited")),
            TestClient(app) as client,
        ):
            yield client

    @staticmethod
    def _result(response):
        if response.status_code != 200:
            raise AssertionError(f"HTTP {response.status_code}: {response.text}")
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        events = [json.loads(line) for line in response.text.splitlines() if line]
        errors = [item for item in events if item.get("type") == "error"]
        if errors:
            raise AssertionError(errors)
        return next(item["result"] for item in events if item.get("type") == "result")

    def test_litho_cpk_sync_and_stream_use_the_same_published_rows(self):
        expected = self._expected_rows()
        self.tool_rows.clear()
        question = "查询 2026-11-30 至 2026-12-06 LITHO-02 的 Cpk。"
        with self._client() as client:
            sync_session = client.post("/api/sessions", headers=self._headers()).json()["session_id"]
            sync = self._result(client.post("/api/chat", json={
                "session_id": sync_session, "message": question,
            }, headers=self._headers()))
            self.assertEqual(sync["status"], "success")
            self.assertIn(("get_process_capability", "succeeded"), {
                (item["tool"], item["tool_status"]) for item in sync["tool_trace"]
            })

            stream_session = client.post("/api/sessions", headers=self._headers()).json()["session_id"]
            stream = self._result(client.post("/api/chat/stream", json={
                "session_id": stream_session, "message": question,
            }, headers=self._headers()))
            self.assertEqual(stream["status"], "success")
            self.assertEqual(
                [(item["tool"], item["tool_status"]) for item in stream["tool_trace"]],
                [(item["tool"], item["tool_status"]) for item in sync["tool_trace"]],
            )

            # The actual tool result is supplied to the final response model;
            # compare it to an independent read of the generated database.
            self.assertEqual(self.tool_rows, [expected, expected])

            history = client.get(f"/api/sessions/{stream_session}", headers=self._headers()).json()["messages"]
            self.assertEqual(history[-1]["metadata"]["tool_trace"], stream["tool_trace"])
