"""DK-03/04: signed-in requests through the FAB application and real loopback HTTP."""
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import patch

from app.bootstrap.result_access_assembly import _access_claims
from app.core.identity import Principal
from app.knowledge import search_registry
from app.knowledge.search_contracts import FactoryCatalogResponseError, factory_reference_allowed
from app.tools.knowledge_search.contracts import KnowledgeSearchDenied, KnowledgeSearchInput, prepare_search
from app.tools.knowledge_search.http_backend import HttpKnowledgeBackend
from tests import test_employee_conversation_access as employee
from tests import test_employee_permissions as permissions
from tests.literag.fixtures import DOCUMENTS, TOOL_REQUEST
from tests.literag.server import serve


class KnowledgeIntegrationTests(unittest.TestCase):
    sign_in = permissions.EmployeePermissionTests.sign_in
    checked = permissions.EmployeePermissionTests.checked
    register = employee.EmployeeConversationTests.register
    appoint = permissions.EmployeePermissionTests.appoint
    chat = employee.EmployeeConversationTests.chat

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
            ("FAB_MODEL_API_KEY", "DEEPSEEK_", "FAB_KNOWLEDGE_DATABASE_PATH", "FAB_PERSONAL_DATABASE_PATH"))}))
        self.enterContext(patch.dict(os.environ, {
            "FAB_PROJECT_ENV_FILE": "absent.dk", "FAB_WORKSPACE_ENV_FILE": "absent.dk",
            "FAB_FACTORY_SEARCH_BACKEND": "literag", "FAB_MOCK_PERSONNEL_DATABASE_PATH": "",
            "FAB_KNOWLEDGE_PORTAL_ORIGINS": "https://knowledge.example.invalid",
            "FAB_DATA_PROVIDER": "synthetic", "FAB_MANUFACTURING_DIRECTORY": "demo",
        }))
        employee.EmployeeConversationTests.setUp(self)
        self.enterContext(patch.dict(search_registry._FACTORIES, {}))
        self.url, self.service, _ = self.enterContext(serve())
        self.issuer = self.service.grants
        self.user = Principal("p2", "MOCK003", authentication_scheme="verified", modules=("PH",))
        search_registry.register_factory_search_backend("literag", self.backend)

    def backend(self, **changes):
        params = dict(base_url=self.url, source_id="literag", synthetic=True, token_for=self.issue)
        return HttpKnowledgeBackend(**{**params, **changes})

    def issue(self, principal):
        if principal.tenant_id != "p2":
            raise PermissionError()
        return self.issuer.issue("demo-fab", principal.user_id)

    def test_portal_delegated_scope_and_explicit_disable(self):
        endpoint = "/api/admin/knowledge-portal"
        entry = "/api/knowledge/portal"
        value = {"url": "https://knowledge.example.invalid/rag", "enabled": True, "departments": ["ET"]}
        for url in ("https://knowledge.example.invalid@other.invalid/", "https://untrusted.invalid",
                    "https://knowledge.example.invalid/rag?token=private", "javascript:void(0)"):
            self.checked(self.chief.put(endpoint, json={**value, "url": url}), 422)
        self.checked(self.chief.put(endpoint, json=value))
        self.assertEqual(self.checked(self.manager.get(entry)), {"enabled": False})
        self.assertEqual(self.checked(self.staff.get(entry))["url"], value["url"])
        self.appoint(["PH"])
        managed = self.checked(self.manager.get(endpoint))
        self.assertNotIn("url", managed["config"])
        self.assertEqual(managed["options"], ["PH"])
        self.checked(self.manager.put(endpoint, json={**value, "revision": 1}), 403)
        self.checked(self.manager.put(endpoint, json={"revision": 1, "departments": ["ET"]}), 403)
        self.checked(self.manager.put(endpoint, json={"revision": 1, "departments": ["PH"]}))
        self.assertTrue(self.checked(self.manager.get(entry))["enabled"])
        self.assertTrue(self.checked(self.staff.get(entry))["enabled"])
        self.checked(self.chief.put(endpoint, json=value), 409)
        self.checked(self.chief.put(endpoint, json={**value, "enabled": False, "revision": 2}))
        self.assertEqual(self.checked(self.staff.get(entry)), {"enabled": False})
        self.assertFalse(self.service.calls)

    def test_catalog_and_search_authorize_before_source_and_recheck_each_version(self):
        path = "/api/rag/search?q=对准复核&process_step=LITHO"
        answer = self.checked(self.manager.get(path))
        self.assertEqual({r["reference_id"] for r in answer["results"]}, {"KB-101", "CASE-201"})
        self.assertEqual({r["reference_id"] for r in self.checked(self.staff.get(path))["results"]}, {"KB-102"})
        self.assertEqual(self.checked(self.manager.get("/api/knowledge/chunks/101"))["document"]["version"], "3")
        self.checked(self.staff.get("/api/knowledge/chunks/101"), 404)
        self.checked(self.staff.get("/api/cases/CASE-201"), 404)
        self.assertEqual(self.checked(self.manager.get("/api/rag/search?q=不存在的词条"))["count"], 0)
        self.register("tool", "search_knowledge", "PH", enabled=False)
        self.service.calls.clear()
        for route in (path, "/api/knowledge/documents", "/api/knowledge/chunks/101", "/api/cases", "/api/cases/CASE-201"):
            self.checked(self.manager.get(route), 403)
        self.assertFalse(self.service.calls)

    def test_unauthorized_outage_timeout_and_stale_reference_are_not_empty(self):
        _, query, _ = prepare_search(KnowledgeSearchInput.from_arguments(TOOL_REQUEST).resolve(), {})
        port = self.backend()
        with self.assertRaises(KnowledgeSearchDenied):
            port.search(replace(self.user, authentication_scheme="headers"), query)
        self.assertFalse(self.service.calls)
        hits = port.search(self.user, query)
        claims = list(_access_claims({"sources": hits}))
        self.assertEqual(len(claims), 2)
        for claim in claims:
            row = claim["source"]
            self.assertTrue(factory_reference_allowed(port, self.user, row))
            self.assertFalse(factory_reference_allowed(port, self.user, {**row, "version": "old"}))
            self.assertFalse(factory_reference_allowed(port, self.user, {**row, "knowledge_source_id": "other"}))
            self.assertFalse(factory_reference_allowed(port, self.user, {"source_type":"knowledge","chunk_id":101}))
        for fault in ("bad_id", "offline", "timeout", "bad_version"):
            with self.subTest(fault=fault), serve(fault=fault) as (url,state,_):
                other = self.backend(base_url=url, source_id="second", timeout=0.10 if fault=="timeout" else 5,
                                     token_for=lambda user: state.grants.issue("demo-fab",user.user_id))
                if fault == "bad_version":
                    from app.knowledge.search_contracts import authorized_candidates
                    with self.assertRaises(FactoryCatalogResponseError):
                        authorized_candidates(other, self.user, other.search(self.user,query))
                else:
                    with self.assertRaises(TimeoutError if fault == "timeout" else FactoryCatalogResponseError):
                        other.search(self.user, query)
        self.issuer.accounts.pop(("demo-fab", "MOCK003"))
        with self.assertRaises(KnowledgeSearchDenied):
            self.backend().search(self.user, query)

    def test_switch_endpoint_and_revision_then_remove_service(self):
        path = "/api/knowledge/chunks/101"
        self.assertEqual(self.checked(self.manager.get(path))["document"]["version"], "3")
        previous = self.service
        previous.calls.clear()
        revised = tuple((*r[:6], "对准复核记录新增设备编号。", "4") if r[2] == "KB-101" else r
                        for r in DOCUMENTS)
        with serve(documents=revised) as (url, newer, _):
            self.url, self.issuer = url, newer.grants
            doc = self.checked(self.manager.get(path))
            self.assertEqual(doc["document"]["version"], "4")
            self.assertIn("新增设备编号", str(doc))
            self.assertNotIn("量测时间和复核人", str(doc))
            self.assertTrue(newer.calls)
        # An offline selected address must never redirect to a still-live old instance.
        failed = self.manager.get(path)
        self.assertIn(failed.status_code, (502, 503, 504))
        self.assertNotIn("量测时间", failed.text)
        self.assertNotIn("新增设备编号", failed.text)
        self.assertFalse(previous.calls)
        self.assertTrue(self.chat("你好", client=self.manager)["answer"])
        with patch.dict(os.environ, {"FAB_SHIFT_BOARD_DEPARTMENTS": "PH"}):
            self.assertEqual(self.checked(self.manager.get("/api/shift-board/PH/messages"))["items"], [])
        self.assertFalse(previous.calls)

    def test_saved_result_page_loses_access_after_upstream_revoke(self):
        from app.agent_runtime.result_access_run import ResultAccessRun
        from app.bootstrap.storage_identity_assembly import configured_result_store

        question = "查一下光刻对准复核的 SOP 和历史案例"
        answer = self.chat(question, client=self.manager, client_message_id="kb-retry")
        sid = answer["session_id"]
        _, query, _ = prepare_search(KnowledgeSearchInput.from_arguments(TOOL_REQUEST).resolve(), {})
        hits = self.backend().search(self.user, query)
        # Use actual allowed results, repeated to exercise paging without a large corpus.
        run = ResultAccessRun(
            session_id=sid, run_id="knowledge-fixture", principal=self.user,
            store=configured_result_store(), enabled=True, authorize=lambda: True,
            snapshot_basis=lambda: {"version": 1, "claims": list(_access_claims({"sources": hits}))},
        )
        from datetime import date
        from app.agent_runtime.execution.loop_guard import ToolLoopGuard
        from app.intent_runtime.routing import route_question
        from app.planning_runtime.playbooks import select_playbook
        from app.planning_runtime.service import create_execution_plan

        route = route_question(question, date(2026, 12, 15))
        run.bind(ToolLoopGuard(create_execution_plan(question, route, select_playbook(route))))
        view = run.render("search_knowledge", hits * 12, call_id="search-demo", source_ref="kb:demo")
        self.assertEqual(view["result_access"]["status"], "saved")
        ref = view["result_access"]["result_ref"]
        run.close()
        result = self.chat("回读检索结果", sid, client=self.manager, tool_result_ref=ref)
        self.assertIn("KB-101", str(result["tool_result_page"]))
        cursor = result["tool_result_page"]["next_cursor"]
        self.assertTrue(cursor)
        self.issuer.accounts.pop(("demo-fab", "MOCK003"))
        for message, extra in [
            (question, {"client_message_id": "kb-retry"}),
            ("继续回读", {"tool_result_ref": ref, "tool_result_cursor": cursor}),
        ]:
            denied = self.chat(message, sid, client=self.manager, status=403, **extra)
            self.assertNotIn("KB-101", str(denied))
            self.assertNotIn("量测时间", str(denied))
        self.assertNotIn("量测时间", self.manager.get("/api/sessions/" + sid).text)

    def test_two_departments_have_distinct_sop_answers_in_both_chat_modes(self):
        question = "对准复核记录应包含什么？请查 SOP"
        for user, ref, excerpt, other in (
            (self.manager, "KB-101", "量测时间和复核人", "KB-102"),
            (self.staff, "KB-102", "转入时间及批号", "KB-101"),
        ):
            with self.subTest(ref=ref):
                reply = self.chat(question, client=user)
                self.assertIn(excerpt, reply["answer"])
                self.assertNotIn(other, json.dumps(reply))
                hit = next(row for row in reply["sources"] if row["reference_id"] == ref)
                if ref == "KB-101":
                    self.assertEqual((hit["page_number"], hit["version"]), (2, "3"))
                stream = user.post("/api/chat/stream", json={"message": question})
                self.assertIn(excerpt, stream.text)
                self.assertIn(ref, stream.text)
                self.assertNotIn(other, stream.text)

    def test_chat_sync_stream_and_history(self):
        message = "查一下光刻对准复核的 SOP 和历史案例"
        result = self.chat(message, client=self.manager)
        self.assertEqual({r["reference_id"] for r in result["sources"]}, {"KB-101", "CASE-201"})
        self.assertIn("量测时间和复核人", result["answer"])
        self.assertIn("[来源 KB-101]", result["answer"])
        self.assertNotIn("KB-102", json.dumps(result))
        self.assertTrue(any(row["tool"] == "search_knowledge" for row in result["tool_trace"]))
        stream = self.manager.post("/api/chat/stream", json={"message": message})
        self.assertIn("KB-101", stream.text)
        self.assertNotIn("KB-102", stream.text)
        session = "/api/sessions/" + result["session_id"]
        self.assertIn("KB-101", self.manager.get(session).text)
        self.issuer.accounts.pop(("demo-fab", "MOCK003"))
        old = self.checked(self.manager.get(session))
        self.assertTrue(old["access"]["read_only"])
        self.assertNotIn("KB-101", json.dumps(old))
