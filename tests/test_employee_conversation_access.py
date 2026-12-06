"""P3 acceptance through employee cookies, scoped business handlers and durable conversations."""

import json
import os
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

from app.bootstrap import department_chat
from app.demo_data.department_alarms import DepartmentAlarms
from tests import test_employee_permissions as permission_fixture


class EmployeeConversationTests(unittest.TestCase):
    sign_in = permission_fixture.EmployeePermissionTests.sign_in
    checked = permission_fixture.EmployeePermissionTests.checked

    def setUp(self):
        permission_fixture.EmployeePermissionTests.setUp(self)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "FAB_LOCAL_MODELS_PATH": str(self.root / "models.json"),
                    "FAB_MODEL_CREDENTIALS_PATH": str(self.root / "credentials.json"),
                    "FAB_MODEL_BASE_URL": "http://127.0.0.1:9",
                    "FAB_TOOL_RESULT_DATABASE_PATH": str(self.root / "results.db"),
                },
            )
        )
        self.endpoint = "/api/admin/employees/MOCK006/support"
        from app.model_gateway.registry import ensure_model_catalog

        ensure_model_catalog()

    def grant(self, department="WET", **period):
        return self.checked(
            self.chief.post(self.endpoint, json={"department": department, **period})
        )["grant_id"]

    def revoke(self, key):
        self.checked(self.chief.delete(f"{self.endpoint}/{key}"))

    def chat(self, text, sid=None, *, status=200, client=None, **extra):
        response = (client or self.staff).post(
            "/api/chat", json={"message": text, "session_id": sid, **extra}
        )
        return self.checked(response, status)

    def read(self, sid):
        return self.checked(self.staff.get("/api/sessions/" + sid))

    def register(self, kind, name, owner, readers=(), enabled=True):
        return self.checked(
            self.chief.put(
                f"/api/admin/capabilities/{kind}/{name}",
                json={
                    "enabled": enabled,
                    "access": {"owner": owner, "readers": list(readers)},
                },
            )
        )

    def counts(self, sid):
        with closing(sqlite3.connect(self.db)) as db:
            return tuple(
                db.execute(
                    f"SELECT count(*) FROM {table} WHERE session_id=?", (sid,)
                ).fetchone()[0]
                for table in ("chat_messages", "agent_runs")
            )

    def test_scope_revoke_restore_and_denied_retries(self):
        grant = self.grant()
        self.register("tool", department_chat.ALARM_TOOL, "WET", ["ET"])
        self.checked(self.staff.get("/api/capabilities"))
        only_et = self.chat("查询 ET 昨晚的报警")["session_id"]
        self.assertIn("ET-A1", self.read(only_et)["messages"][-1]["content"])
        with patch.object(
            DepartmentAlarms, "fetch", side_effect=AssertionError("unexpected source")
        ):
            ambiguous = self.chat("查询昨晚的设备报警")
        mixed = ambiguous["session_id"]
        self.assertEqual(set(ambiguous["department_query"]["choices"]), {"ET", "WET"})
        first = self.chat("ET", mixed)
        self.assertEqual(first["department_query"]["groups"][0]["count"], 1)
        wet = self.chat("查 WET 昨晚的报警", mixed, client_message_id="wet-query-0001")
        detail = self.chat("同批报警明细", mixed)
        self.assertEqual(
            [
                r["equipment_id"]
                for r in detail["department_query"]["groups"][0]["records"]
            ],
            ["WET-B1", "WET-B2"],
        )
        self.assertNotIn("ET-A1", detail["answer"])
        self.assertEqual(
            self.chat("查询 ET 中的报警", mixed, equipment_id="WET-B1", status=403)[
                "error_code"
            ],
            "QUERY_SCOPE_DENIED",
        )
        self.checked(
            self.staff.patch(
                "/api/sessions/" + mixed, json={"title": "受限 WET-B1 标题"}
            )
        )
        before = self.counts(mixed)
        self.revoke(grant)
        view = self.read(mixed)
        self.assertTrue(view["access"]["read_only"])
        self.assertIn("WET", view["access"]["reason"])
        self.assertIn("ET-A1", json.dumps(view, ensure_ascii=False))
        self.assertNotIn("WET-B1", json.dumps(view, ensure_ascii=False))
        self.assertEqual(self.checked(self.staff.get("/api/sessions?q=WET-B1")), [])
        audit = self.staff.get("/api/agent-runs/" + wet["run_id"] + "/audit")
        self.assertEqual(audit.status_code, 404)
        with (
            patch.object(
                DepartmentAlarms, "fetch", side_effect=AssertionError("revoked source")
            ),
            patch("app.main.run_agent", side_effect=AssertionError("revoked model")),
        ):
            for path in ("/api/chat", "/api/chat/stream"):
                for key in ("wet-query-0001", "new-query-0002"):
                    self.assertEqual(
                        self.checked(
                            self.staff.post(
                                path,
                                json={
                                    "message": "查 WET 昨晚的报警",
                                    "session_id": mixed,
                                    "client_message_id": key,
                                },
                            ),
                            403,
                        )["error_code"],
                        "SESSION_READ_ONLY",
                    )
        self.assertEqual(self.counts(mixed), before)
        self.assertFalse(self.read(only_et)["access"]["read_only"])
        self.assertIn("ET-A1", self.chat("查 ET 设备报警", only_et)["answer"])
        self.assertEqual(
            self.sign_in("MOCK005").get("/api/sessions/" + mixed).status_code, 404
        )
        self.grant()
        self.assertFalse(self.read(mixed)["access"]["read_only"])
        self.assertIn("WET-B2", self.chat("WET 昨晚的报警", mixed)["answer"])

    def test_skills_comparison_deadline_and_partial_restoration(self):
        now = 1900000000
        deadline = datetime.fromtimestamp(now + 10, timezone.utc).isoformat()
        with patch("app.persistence.employee_access.time") as clock:
            clock.time.return_value = now
            self.grant(ends_at=deadline)
            self.register("tool", department_chat.ALARM_TOOL, "WET", ["ET"])
            for dept in ("ET", "WET"):
                self.register("skill", dept.lower() + "-equipment-diagnostic", dept)
            both = self.chat("比较 ET 与 WET 昨晚的设备报警")
            groups = both["department_query"]["groups"]
            self.assertEqual(
                [(g["department"], g["count"]) for g in groups], [("ET", 1), ("WET", 2)]
            )
            self.assertEqual(groups[0]["window"], groups[1]["window"])
            selected = self.chat(
                "WET 昨晚设备异常排查",
                skill_id="wet-equipment-diagnostic",
                skill_version="1.0.0",
            )
            sid = selected["session_id"]
            self.assertEqual(
                selected["skill_execution"]["id"], "wet-equipment-diagnostic"
            )
            self.register("skill", "et-equipment-diagnostic", "ET", ["WET"])
            with patch.object(
                DepartmentAlarms,
                "fetch",
                side_effect=AssertionError("ambiguous or unsupported source"),
            ):
                candidates = self.chat("WET 昨晚设备异常排查")
                self.assertEqual(len(candidates["department_query"]["skills"]), 2)
                self.chat(
                    "WET 昨晚设备异常排查",
                    skill_id="wet-equipment-diagnostic",
                    skill_version="1.9.0",
                    status=409,
                )
                self.chat("PH 昨晚的报警", status=403)
                with patch.dict(
                    DepartmentAlarms.equipment, {"ET": ("ET-A1",)}, clear=True
                ):
                    self.chat("比较 ET 和 WET 的报警", status=409)
                self.register("tool", department_chat.ALARM_TOOL, "WET", ["ET"], False)
                self.chat(
                    "WET 昨晚设备异常排查",
                    skill_id="wet-equipment-diagnostic",
                    skill_version="1.0.0",
                    status=409,
                )
            clock.time.return_value = now + 10
            self.assertTrue(self.read(sid)["access"]["read_only"])
            self.grant()
            self.assertTrue(self.read(sid)["access"]["read_only"])
            self.register("tool", department_chat.ALARM_TOOL, "WET", ["ET"])
            self.assertFalse(self.read(sid)["access"]["read_only"])
            self.assertIn(
                "WET-B1",
                self.chat(
                    "WET 昨晚设备异常排查",
                    sid,
                    skill_id="wet-equipment-diagnostic",
                    skill_version="1.0.0",
                )["answer"],
            )

    def test_midstream_revocation_stops_delivery_and_archives_successfully_read_data(
        self,
    ):
        grant = self.grant()
        sid = self.checked(self.staff.post("/api/sessions"))["session_id"]
        calls = []
        fetch = DepartmentAlarms.fetch

        def changing(source, query, principal):
            calls.append(source.department)
            rows = fetch(source, query, principal)
            self.revoke(grant)
            return rows

        with patch.object(DepartmentAlarms, "fetch", changing):
            response = self.staff.post(
                "/api/chat/stream",
                json={"session_id": sid, "message": "比较 WET 与 ET 昨晚的报警"},
            )
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[-1]["error"]["error_code"], "SESSION_READ_ONLY")
        self.assertFalse(any(event["type"] == "result" for event in events))
        self.assertNotIn("WET-B1", response.text)
        self.assertEqual(calls, ["WET"])
        self.assertTrue(self.read(sid)["access"]["read_only"])
        self.assertEqual([m["role"] for m in self.read(sid)["messages"]], ["user"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM agent_runs WHERE session_id=? AND status='success'",
                    (sid,),
                ).fetchall()
            )
        self.grant()
        self.assertFalse(self.read(sid)["access"]["read_only"])

    def test_deadline_scope_and_real_model_request(self):
        import httpx

        from app.model_gateway.gateway import HttpModelSession

        now = 1900000000
        self.register("tool", "get_capability_trend", "ET")
        payloads = []

        async def capture(session, payload, progress, state=None):
            payloads.append(payload)
            return (
                {"role": "assistant", "content": "工程术语说明"},
                {},
                "offline-response",
            )

        with (
            patch("app.persistence.employee_access.time") as clock,
            patch.dict(os.environ, {"FAB_MODEL_API_KEY": self.password}),
            patch.object(HttpModelSession, "stream", capture),
            patch.object(
                httpx.AsyncClient, "send", side_effect=AssertionError("external HTTP")
            ),
        ):
            clock.time.return_value = now
            self.grant(
                ends_at=datetime.fromtimestamp(now + 10, timezone.utc).isoformat()
            )
            only_et = self.chat("ET 昨晚的报警")["session_id"]
            sid = self.chat("WET 昨晚的报警")["session_id"]
            self.chat("ET 昨晚的报警", sid)
            self.chat("说明一下 WET 的设备维护原理", sid)
            self.assertTrue(payloads)
            self.assertNotIn("ET-A1", json.dumps(payloads, ensure_ascii=False))
            self.assertTrue(
                all(
                    t["function"]["name"] != "get_capability_trend"
                    for p in payloads
                    for t in p.get("tools", [])
                )
            )
            clock.time.return_value = now + 10
            self.assertTrue(self.read(sid)["access"]["read_only"])
            self.assertFalse(self.read(only_et)["access"]["read_only"])
            payloads.clear()
            self.chat(
                "说明一下设备维护原理",
                history=[{"role": "assistant", "content": "WET-B2"}],
            )
            self.assertTrue(payloads)
            self.assertNotIn("WET-B2", json.dumps(payloads, ensure_ascii=False))
            before = len(payloads)
            self.chat("解释一下设备维护原理", sid, status=403)
            self.assertEqual(len(payloads), before)

    def test_legacy_known_and_unknown_requirements_and_isolated_model_input(self):
        grant = self.grant()
        sid = self.chat("查 WET 昨晚的报警")["session_id"]
        unknown = self.chat("查 ET 昨晚的报警")["session_id"]
        legacy = {
            "tool_trace": [
                {
                    "tool": "get_process_capability",
                    "tool_status": "succeeded",
                    "tool_version": "1.0.0",
                    "sources": [
                        {"source_kind": "sqlite", "scope": {"process_steps": ["WET"]}}
                    ],
                }
            ]
        }
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "UPDATE chat_messages SET metadata_json='{}' WHERE session_id IN (?,?)",
                (sid, unknown),
            )
            db.execute(
                "UPDATE chat_messages SET metadata_json=? WHERE session_id=? AND role='assistant'",
                (json.dumps(legacy), sid),
            )
        self.assertFalse(self.read(sid)["access"]["read_only"])
        self.assertTrue(self.read(unknown)["access"]["read_only"])
        self.assertTrue(
            all(m["metadata"].get("restricted") for m in self.read(unknown)["messages"])
        )
        self.revoke(grant)
        self.assertTrue(self.read(sid)["access"]["read_only"])
        self.assertNotIn("WET-B2", str(self.read(sid)))
        self.grant()
        self.assertFalse(self.read(sid)["access"]["read_only"])
        self.assertTrue(self.read(unknown)["access"]["read_only"])
        with closing(sqlite3.connect(self.db)) as db, db:
            for metadata in ([], {"department_query": {"skills": [None]}}):
                db.execute(
                    "UPDATE chat_messages SET metadata_json=? WHERE session_id=?",
                    (json.dumps(metadata), unknown),
                )
                db.commit()
                view = self.read(unknown)
                self.assertTrue(view["access"]["read_only"])
                self.assertTrue(all(m["metadata"].get("restricted") for m in view["messages"]))
        captured = []

        async def model(question, history, progress, **options):
            captured.append(history)
            return {
                "answer": "通用说明",
                "model": "offline-test",
                "sources": [],
                "tool_trace": [],
            }

        grant = self.checked(self.chief.get("/api/admin/employees/MOCK006"))["support"][
            0
        ]["grant_id"]
        self.revoke(grant)
        with patch("app.main.run_agent", model):
            self.chat(
                "解释一下术语", history=[{"role": "assistant", "content": "WET-B2"}]
            )
        self.assertEqual(captured, [[]])

    def test_expiry_at_final_commit_rolls_back_answer_and_success_record(self):
        from app.persistence.execution_store import RunExecutionRecorder

        now = 1900000000
        complete = RunExecutionRecorder.complete
        with patch("app.persistence.employee_access.time") as clock:
            clock.time.return_value = now
            self.grant(
                ends_at=datetime.fromtimestamp(now + 10, timezone.utc).isoformat()
            )
            sid = self.checked(self.staff.post("/api/sessions"))["session_id"]

            def expires(recorder, result, *, transaction):
                complete(recorder, result, transaction=transaction)
                clock.time.return_value = now + 10

            with patch.object(RunExecutionRecorder, "complete", expires):
                self.chat("WET 昨晚的报警", sid, status=403)
            self.assertEqual(self.counts(sid), (1, 0))
            self.assertTrue(self.read(sid)["access"]["read_only"])

    def test_snapshot_attachment_and_derived_answer_rechecked(self):
        from app.bootstrap.storage_identity_assembly import configured_result_store
        from app.tools.lot_commonality.analysis import create_snapshot
        from tests.test_lot_commonality_analysis import PRINCIPAL, FixtureSource, _json

        grant = self.grant()
        sid = self.chat("WET 昨晚的设备报警")["session_id"]
        ref = configured_result_store().save(
            tenant_id="p2",
            owner_id="MOCK006",
            session_id=sid,
            run_id="fixture-run",
            call_id="fixture-alarm",
            content=[{"alarm": "WET-B2"}] * 45,
            metadata={
                "tool": department_chat.ALARM_TOOL,
                "scope": {"department": "WET"},
                "queried_at": "2026-12-05T22:00:00+08:00",
                "source_ref": "mock:alarms",
                "access_basis": {"version": 1, "claims": [{"department": "WET"}]},
            },
            permit=lambda: True,
        )
        page = self.chat("回读报警快照", sid, tool_result_ref=ref)
        self.assertIn("WET-B2", page["answer"])
        cursor = page["tool_result_page"]["next_cursor"]
        self.assertTrue(cursor)
        source = FixtureSource(_json("source_passes.json"))
        payload = _json("contract_examples.json")["examples"]["create_analysis"][
            "request"
        ]
        snapshot = create_snapshot(payload, source, PRINCIPAL).to_dict()
        stored = configured_result_store().save_analysis(
            kind="lot_commonality",
            tenant_id="p2",
            owner_id="MOCK006",
            session_id=sid,
            content={**snapshot, "_chat_access": [{"department": "WET"}]},
            now=datetime.now(timezone.utc),
            retention=None,
            permit=lambda _: True,
        )
        ref_url = "/api/lot-commonality/analyses/" + stored["analysis_ref"]
        self.checked(self.staff.get(ref_url))
        with patch(
            "app.main.run_agent",
            return_value={"answer": "派生内容 WET-B2", "sources": [], "tool_trace": []},
        ):
            derived = self.chat("整理附件", analysis_ref=stored["analysis_ref"])
        self.assertTrue(derived["access_basis"]["claims"])
        self.revoke(grant)
        self.assertNotIn("WET-B2", str(self.read(derived["session_id"])))
        self.chat(
            "回读下一页",
            sid,
            tool_result_ref=ref,
            tool_result_cursor=cursor,
            status=403,
        )
        self.checked(self.staff.get(ref_url), 404)
        self.checked(self.sign_in("MOCK005").get(ref_url), 404)
