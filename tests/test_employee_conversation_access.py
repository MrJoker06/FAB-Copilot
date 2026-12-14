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

    def test_duty_cpk_respects_support_expiry_in_both_chat_modes(self):
        from datetime import date

        import httpx

        from app.demo_data.gan_history import FILES
        from app.demo_data.gan_publish import publish
        from app.tools.process_diagnostics.data_source import SQLiteProcessDiagnosticsAdapter

        data = self.root / "sample"
        publish(data, 30, date(2026, 12, 11))
        question = "查询 2026-11-30 至 2026-12-06 LITHO-02 的 Cpk 是多少"
        calls = []
        real_fetch = SQLiteProcessDiagnosticsAdapter.fetch

        def observe(adapter, query, principal):
            calls.append((query.equipment_id, str(query.start), str(query.end)))
            return real_fetch(adapter, query, principal)

        now = 1900000000
        with (
            patch.dict(os.environ, {
                "FAB_MANUFACTURING_DIRECTORY": "demo",
                "FAB_MANUFACTURING_DATABASE_PATH": str(data / FILES["main"]),
                "FAB_EQUIPMENT_DATABASE_PATH": str(data / FILES["equipment"]),
            }),
            patch("app.persistence.employee_access.time") as clock,
            patch.object(SQLiteProcessDiagnosticsAdapter, "fetch", observe),
            patch.object(httpx.AsyncClient, "send", side_effect=AssertionError("external HTTP")) as outbound,
        ):
            clock.time.return_value = now
            for path in ("/api/chat", "/api/chat/stream"):
                self.checked(self.staff.post(path, json={"message": question}), 403)
            self.assertFalse(calls)
            self.grant("PH", ends_at=datetime.fromtimestamp(now + 10, timezone.utc).isoformat())
            for path in ("/api/chat", "/api/chat/stream"):
                response = self.staff.post(path, json={"message": question})
                self.assertEqual(response.status_code, 200, response.text)
                if path.endswith("/stream"):
                    events = [json.loads(line) for line in response.text.splitlines() if line]
                    self.assertFalse([e for e in events if e["type"] == "error"])
                    result = next(e["result"] for e in events if e["type"] == "result")
                else:
                    result = response.json()
                self.assertEqual(result["department_query"]["departments"], ["PH"])
                self.assertEqual([(step["tool"], step["tool_status"], step["row_count"])
                                  for step in result["tool_trace"]], [("get_process_capability", "succeeded", 10)])
                self.assertIn("GAN-HEMT-H.MESA.LITHO.v1", result["answer"])
                self.assertIn("LSL 1047.5 nm", result["answer"])
                self.assertIn("0.43", result["answer"])
                sid = result["session_id"]
                self.assertEqual(self.read(sid)["messages"][-1]["content"], result["answer"])
            self.assertEqual(calls, [("LITHO-02", "2026-11-30", "2026-12-06")] * 2)
            calls.clear()
            clock.time.return_value = now + 10
            self.assertTrue(self.read(sid)["access"]["read_only"])
            for path in ("/api/chat", "/api/chat/stream"):
                denied = self.staff.post(path, json={"message": question, "session_id": sid})
                self.assertEqual(denied.status_code, 403)
                self.assertNotIn("GAN-HEMT", denied.text)
            self.assertFalse(calls)
            outbound.assert_not_called()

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

    def test_attachment_snapshot_reads_per_phase(self):
        from datetime import timedelta
        from app.bootstrap.lot_commonality_assembly import ResultStoreAnalyses
        from app.bootstrap.storage_identity_assembly import configured_result_store
        from app.api.services import chat, chat_stream
        from app.tools.lot_commonality.analysis import create_snapshot
        from tests.test_lot_commonality_analysis import PRINCIPAL, FixtureSource, _json

        payload = _json("contract_examples.json")["examples"]["create_analysis"]["request"]
        snapshot = create_snapshot(payload, FixtureSource(_json("source_passes.json")), PRINCIPAL).to_dict()
        now = datetime.now(timezone.utc)
        for module, path in ((chat, "/api/chat"), (chat_stream, "/api/chat/stream")):
            for failure in (None, "expired", "revoked", "unscoped"):
                with self.subTest(path=path, failure=failure):
                    grant = self.grant()
                    content = dict(snapshot)
                    if failure != "unscoped":
                        content["_chat_access"] = [{"department": "WET"}]
                    ref = configured_result_store().save_analysis(
                        kind="lot_commonality", tenant_id="p2", owner_id="MOCK006",
                        session_id=None, content=content, now=now, retention=timedelta(days=1),
                        permit=lambda _: True,
                    )["analysis_ref"]
                    reads = []
                    phase = "prepare"
                    load = ResultStoreAnalyses.load
                    authorize = module.authorized_question

                    def counted(store, **args):
                        reads.append(phase)
                        if phase == "execute" and failure == "expired":
                            args["now"] = now + timedelta(days=2)
                        return load(store, **args)

                    def prepared(*args):
                        nonlocal phase
                        question = authorize(*args)
                        phase = "execute"
                        if failure == "revoked":
                            self.revoke(grant)
                        return question

                    with (patch.object(ResultStoreAnalyses, "load", counted),
                          patch.object(module, "authorized_question", prepared),
                          patch("app.main.run_agent", return_value={"answer": "fixture answer", "sources": [],
                                                                    "tool_trace": []}) as agent):
                        response = self.staff.post(path, json={"message": "整理附件", "analysis_ref": ref})
                        if failure == "unscoped":
                            self.assertEqual(self.checked(response, 403)["error_code"], "QUERY_SCOPE_UNAVAILABLE")
                        elif failure:
                            if path == "/api/chat":
                                self.assertGreaterEqual(response.status_code, 400, response.text)
                            else:
                                events = [json.loads(line) for line in response.text.splitlines()]
                                self.assertIn("error", [event["type"] for event in events])
                                self.assertNotIn("result", [event["type"] for event in events])
                            self.assertNotIn("fixture answer", response.text)
                        else:
                            self.assertEqual(response.status_code, 200)
                            self.assertIn("fixture answer", response.text)
                            self.assertIn(ref, agent.call_args.args[0])
                        self.assertEqual(agent.call_count, int(failure is None))
                    if failure != "revoked":
                        self.revoke(grant)
                    self.assertEqual(reads.count("prepare"), 1)
                    self.assertEqual(reads.count("execute"), 0 if failure == "unscoped" else 1)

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


class ManufacturingDirectoryChatTests(unittest.TestCase):
    sign_in = permission_fixture.EmployeePermissionTests.sign_in
    checked = permission_fixture.EmployeePermissionTests.checked

    def setUp(self):
        from app.model_gateway.gateway import HttpModelSession
        from app.model_gateway.registry import ensure_model_catalog
        from app.tools.named_queries.data_source import SQLiteNamedQueryAdapter

        permission_fixture.EmployeePermissionTests.setUp(self)
        self.path = self.root / "catalog.json"
        self.document = {
            "schema_version": 1,
            "processes": [
                {"id": "CMP", "department": "ET", "aliases": ["研磨段"]},
                {"id": "CLEAN", "department": "WET", "aliases": ["WET", "湿法"]},
                {"id": "EPI", "department": "EPI", "aliases": ["外延", "MOCVD"]},
            ],
            "equipment": [
                {"id": "MXR-77", "process": "CMP", "aliases": ["磨机甲"]},
                {"id": "AQ-96", "process": "CLEAN", "aliases": ["湿洗乙"]},
            ],
            "products": [
                {"id": "GaN-R73", "department": "ET", "aliases": ["蓝晶七号"]}
            ],
        }
        self.write_catalog()
        equipment = self.root / "equipment.db"
        with closing(sqlite3.connect(equipment)) as db, db:
            db.execute(
                "CREATE TABLE equipment_events(equipment_id TEXT, event_time TEXT,event_type TEXT,duration_minutes INT,severity TEXT,reason TEXT)"
            )
            db.executemany(
                "INSERT INTO equipment_events VALUES (?,?,?,?,?,?)",
                [
                    (
                        "MXR-77",
                        "2026-08-07T09:00:00",
                        "Alarm",
                        5,
                        "warning",
                        "磨机甲测试记录",
                    ),
                    (
                        "AQ-96",
                        "2026-08-07T10:00:00",
                        "Alarm",
                        5,
                        "warning",
                        "其他部门受限记录",
                    ),
                    (
                        "MXR-77",
                        "2026-08-08T10:00:00",
                        "Alarm",
                        5,
                        "warning",
                        "下一日记录",
                    ),
                ],
            )
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "FAB_MANUFACTURING_DIRECTORY": str(self.path),
                    "FAB_EQUIPMENT_DATABASE_PATH": str(equipment),
                    "FAB_LOCAL_MODELS_PATH": str(self.root / "models.json"),
                    "FAB_MODEL_CREDENTIALS_PATH": str(self.root / "credentials.json"),
                    "FAB_MODEL_BASE_URL": "http://127.0.0.1:9",
                },
            )
        )
        ensure_model_catalog()
        self.calls = []
        original = SQLiteNamedQueryAdapter.fetch

        def observe(adapter, query, principal):
            self.calls.append(
                (query.kind, query.equipment_id, str(query.start), str(query.end))
            )
            return original(adapter, query, principal)

        self.enterContext(patch.object(SQLiteNamedQueryAdapter, "fetch", observe))
        self.model = self.enterContext(
            patch.object(
                HttpModelSession, "stream", side_effect=AssertionError("model called")
            )
        )
        self.demo = self.enterContext(
            patch.object(
                DepartmentAlarms, "fetch", side_effect=AssertionError("demo called")
            )
        )

    def write_catalog(self):
        self.path.write_text(
            json.dumps(self.document, ensure_ascii=False), encoding="utf-8"
        )

    def post(self, stream, text, client=None, **fields):
        return (client or self.staff).post(
            "/api/chat/stream" if stream else "/api/chat",
            json={"message": text, **fields},
        )

    def result(self, response, stream):
        self.assertEqual(response.status_code, 200, response.text)
        if not stream:
            return response.json()
        events = [json.loads(row) for row in response.text.splitlines() if row]
        self.assertFalse([e for e in events if e["type"] == "error"], events)
        return next(e["result"] for e in events if e["type"] == "result")

    def test_new_machine_uses_its_exact_source_scope_in_both_chat_modes(self):
        for stream in (False, True):
            result = self.result(
                self.post(stream, "查询 2026-08-07 磨机甲 的报警次数"), stream
            )
            self.assertEqual(result["intent_route"]["equipment_ids"], ["MXR-77"])
            self.assertEqual(
                result["execution_plan"]["steps"][0]["parameters"]["equipment_id"],
                "MXR-77",
            )
            self.assertEqual(result["department_query"]["departments"], ["ET"])
            self.assertEqual(
                [
                    (x["tool"], x["tool_status"], x["row_count"])
                    for x in result["tool_trace"]
                ],
                [("get_equipment_event_timeline", "succeeded", 1)],
            )
            self.assertIn("1 条报警", result["answer"])
            self.assertNotIn("其他部门受限记录", json.dumps(result, ensure_ascii=False))
        self.assertEqual(
            self.calls, [("equipment_events", "MXR-77", "2026-08-07", "2026-08-07")] * 2
        )
        self.model.assert_not_called()
        self.demo.assert_not_called()

    def test_denial_unknown_conflict_and_missing_catalog_have_zero_calls(self):
        other_department = self.sign_in("MOCK012")
        for stream in (False, True):
            response = self.post(
                stream, "查询 2026-08-07 磨机甲 的报警次数", client=other_department
            )
            self.assertEqual(response.status_code, 403, response.text)
            self.assertNotIn("MXR-77", response.text)
            self.assertNotIn("磨机甲测试记录", response.text)
            for question, fields, code in (
                ("查询 AQ-96 报警次数", {}, 403),
                ("查询 磨机甲 报警次数", {"query_departments": ["WET"]}, 403),
                ("查询 磨机甲 报警次数", {"equipment_id": "AQ-96"}, 409),
                ("查询 MXR-999 的报警次数", {}, 409),
                ("查询 磨机甲 和机台 UNKNOWN 的报警次数", {}, 409),
                ("查询 磨机甲 与 GHOST 的报警次数", {}, 409),
                ("查询研磨段机台幽灵号的制程能力", {}, 409),
                ("查询 研磨段 中的报警", {"query_departments": ["WET"]}, 403),
                ("查询 磨机甲 和 MXR-999 的报警次数", {}, 409),
            ):
                with self.subTest(question=question, fields=fields, stream=stream):
                    response = self.post(stream, question, **fields)
                    self.assertEqual(response.status_code, code, response.text)
                    self.assertNotIn("其他部门受限记录", response.text)
                    self.assertNotIn("AQ-96", response.text)
            with patch.dict(
                os.environ,
                {"FAB_MANUFACTURING_DIRECTORY": str(self.root / "missing.json")},
            ):
                response = self.post(stream, "查询 ET 中的 ET-A1 报警次数")
                self.assertEqual(response.status_code, 409, response.text)
        self.document["equipment"].append(
            {"id": "ZZ-15", "process": "CLEAN", "aliases": ["磨机甲"]}
        )
        self.write_catalog()
        for stream in (False, True):
            response = self.post(stream, "查询 磨机甲 的报警次数")
            self.assertEqual(response.status_code, 409, response.text)
            self.assertNotIn("ZZ-15", response.text)
        self.assertEqual(self.calls, [])
        self.model.assert_not_called()
        self.demo.assert_not_called()

    def test_catalog_product_aliases_and_unowned_scopes(self):
        from app.core.manufacturing_directory import manufacturing_directory
        from app.intent_runtime.routing import route_question

        directory = manufacturing_directory()
        for term, step, owner in (
            ("湿法", "CLEAN", "WET"),
            ("WET", "CLEAN", "WET"),
            ("外延", "EPI", "EPI"),
            ("MOCVD", "EPI", "EPI"),
            ("研磨段", "CMP", "ET"),
        ):
            with self.subTest(term=term):
                self.assertEqual(
                    route_question("查" + term + "的制程能力").process_steps, (step,)
                )
                self.assertEqual(directory.department(directory.lookup(term)), owner)
        from app.knowledge.search_query import tokenize_query

        self.assertIn("epi", tokenize_query("MOCVD"))
        self.assertNotIn("cvd", tokenize_query("MOCVD"))
        route = route_question("查询 蓝晶七号 的生产情况")
        self.assertEqual(
            (route.scope_resolution.scope_type, route.scope_resolution.resolved_ids),
            ("product", ("GaN-R73",)),
        )
        for stream in (False, True):
            product = self.result(self.post(stream, "查询 蓝晶七号 的生产情况"), stream)
            self.assertEqual(product["department_query"]["status"], "clarification")
            self.assertEqual(product["department_query"]["departments"], ["ET"])
            denied = self.post(
                stream, "查询 蓝晶七号 的生产情况", client=self.sign_in("MOCK012")
            )
            self.assertEqual(denied.status_code, 403)
            self.assertNotIn("GaN-R73", denied.text)
        self.document["processes"][0].pop("department")
        self.write_catalog()
        self.assertEqual(self.post(False, "查询 磨机甲 报警次数").status_code, 409)
        missing = self.result(self.post(True, "查询昨晚的设备报警"), True)
        self.assertEqual(missing["department_query"]["status"], "choose_scope")
        self.assertEqual(self.calls, [])
        self.model.assert_not_called()

    def test_missing_or_invalid_production_directory_never_uses_demo(self):
        from app.core.manufacturing_directory import manufacturing_directory
        from app.intent_runtime.routing import route_question

        for mode in ("", "off", "relative.json", str(self.root / "absent")):
            with (
                self.subTest(mode=mode),
                patch.dict(
                    os.environ,
                    {
                        "FAB_MANUFACTURING_DIRECTORY": mode,
                        "FAB_EMPLOYEE_LOGIN_MODE": "off",
                    },
                ),
            ):
                directory = manufacturing_directory()
                self.assertFalse(directory.demo)
                self.assertIsNone(directory.lookup("ET-A1"))
                self.assertIsNone(directory.department(directory.lookup("CMP")))
                self.assertTrue(
                    route_question(
                        "查询 CMP-02 报警次数"
                    ).scope_resolution.clarification_needed
                )
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(self.post(False, "查 ET 中的 ET-A1 报警").status_code, 409)
        self.assertEqual(self.calls, [])
        self.demo.assert_not_called()
        self.model.assert_not_called()

    def test_verified_identity_and_forged_department_headers(self):
        from fastapi.testclient import TestClient

        from app.core.identity import VERIFIED_IDENTITY_SCOPE_KEY
        from app.core.identity_contracts import IdentityClaims

        async def verified(scope, receive, send):
            if scope["type"] == "http":
                scope[VERIFIED_IDENTITY_SCOPE_KEY] = IdentityClaims(
                    "p2",
                    "directory-user",
                    authentication_scheme="verified",
                    modules=("ET",),
                )
            await permission_fixture.app(scope, receive, send)

        with (
            patch.dict(
                os.environ,
                {
                    "FAB_EMPLOYEE_LOGIN_MODE": "off",
                    "FAB_REQUIRE_VERIFIED_IDENTITY": "true",
                },
            ),
            TestClient(verified) as client,
        ):
            for stream in (False, True):
                result = self.result(
                    self.post(stream, "查询 2026-08-07 磨机甲 报警次数", client=client),
                    stream,
                )
                self.assertEqual(result["department_query"]["departments"], ["ET"])
                self.assertIn("1 条报警", result["answer"])
                session_id = result["session_id"]
        self.assertEqual(len(self.calls), 2)
        self.calls.clear()
        with (
            patch.dict(os.environ, {"FAB_EMPLOYEE_LOGIN_MODE": "off"}),
            TestClient(
                permission_fixture.app,
                headers={"X-Modules": "ET", "X-Roles": "administrator", "X-User-ID": "directory-user", "X-Tenant-ID": "p2"},
            ) as client,
        ):
            saved = self.checked(client.get("/api/sessions/" + session_id))
            self.assertTrue(saved["access"]["read_only"])
            self.assertNotIn("MXR-77", json.dumps(saved, ensure_ascii=False))
            self.assertNotIn("磨机甲", json.dumps(saved, ensure_ascii=False))
            for stream in (False, True):
                response = self.post(stream, "查询 磨机甲 报警次数", client=client)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("MXR-77", response.text)
        self.assertEqual(self.calls, [])
        self.model.assert_not_called()

    def test_directory_ownership_conflicts_and_shared_names(self):
        # A department spelling can also be an explicitly configured process alias.
        self.document["processes"][2]["department"] = "ET"
        self.document["equipment"][1]["process"] = "WET"
        self.write_catalog()
        from app.core.manufacturing_directory import manufacturing_directory

        directory = manufacturing_directory()
        self.assertEqual(directory.lookup("湿洗乙").process, "CLEAN")
        self.assertEqual(directory.recognize("EPI部门").processes, ())
        for stream in (False, True):
            self.assertEqual(self.post(stream, "查询 EPI 昨晚的报警").status_code, 409)
            self.assertEqual(
                self.post(stream, "查询 EPI部门 昨晚的报警").status_code, 403
            )
        self.document["equipment"][0]["department"] = "WET"
        self.write_catalog()
        for stream in (False, True):
            result = self.post(stream, "查询 2026-08-07 磨机甲 的报警次数")
            self.assertEqual(result.status_code, 409)
            self.assertNotIn("MXR-77", result.text)
        self.assertEqual(self.calls, [])
        self.model.assert_not_called()

    def test_process_vocabulary_without_registered_alias_cannot_authorize(self):
        from app.intent_runtime.routing import route_question

        self.document["processes"][1]["aliases"] = ["WET"]
        self.write_catalog()
        self.assertEqual(route_question("查询湿法制程能力").process_steps, ("CLEAN",))
        wet_user = self.sign_in("MOCK012")
        for stream in (False, True):
            response = self.post(stream, "查询湿法制程能力", client=wet_user)
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.calls, [])
        self.demo.assert_not_called()
        self.model.assert_not_called()

    def test_revoking_support_after_resolution_stops_before_source_and_model(self):
        from app.tools.process_diagnostics.data_source import (
            SQLiteProcessDiagnosticsAdapter,
        )

        endpoint = "/api/admin/employees/MOCK006/support"
        resolve = department_chat.resolve_turn
        with patch.object(
            SQLiteProcessDiagnosticsAdapter,
            "fetch",
            side_effect=AssertionError("revoked source called"),
        ) as source:
            for stream in (False, True):
                grant_id = self.checked(
                    self.chief.post(endpoint, json={"department": "WET"})
                )["grant_id"]

                async def revoke_before_execution(
                    guard, *args, current_grant_id=grant_id
                ):
                    result = await resolve(guard, *args)
                    self.assertEqual(guard.departments, ("WET",))
                    self.checked(self.chief.delete(f"{endpoint}/{current_grant_id}"))
                    return result

                with patch.object(
                    department_chat, "resolve_turn", revoke_before_execution
                ):
                    response = self.post(stream, "查询 2026-08-07 湿法的制程能力")
                if stream:
                    events = [
                        json.loads(row) for row in response.text.splitlines() if row
                    ]
                    self.assertEqual(
                        events[-1]["error"]["error_code"], "QUERY_SCOPE_DENIED"
                    )
                    self.assertNotIn("result", [event["type"] for event in events])
                else:
                    self.assertEqual(response.status_code, 403, response.text)
                    self.assertEqual(
                        response.json()["error_code"], "QUERY_SCOPE_DENIED"
                    )
            source.assert_not_called()
        self.assertEqual(self.calls, [])
        self.model.assert_not_called()
