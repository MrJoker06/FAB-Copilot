"""DK-06: synthetic private data must stay offline, including pending deletions."""
import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from app.bootstrap.result_access_assembly import saved_answer_allowed
from app.core.identity import Principal
from app.persistence import database
from app.tools.knowledge_search.contracts import KnowledgeSearchInput, KnowledgeSearchInputError
from tests import test_employee_conversation_access as employee
from tests import test_employee_permissions as users


class KnowledgeRetirement(unittest.TestCase):
    sign_in = users.EmployeePermissionTests.sign_in
    checked = users.EmployeePermissionTests.checked
    chat = employee.EmployeeConversationTests.chat

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "FAB_PROJECT_ENV_FILE": "absent.dk", "FAB_WORKSPACE_ENV_FILE": "absent.dk",
            "FAB_MOCK_PERSONNEL_DATABASE_PATH": "", "FAB_DATA_PROVIDER": "synthetic",
            "FAB_MANUFACTURING_DIRECTORY": "demo", "FAB_PERSONAL_DATABASE_PATH": "",
            "FAB_KNOWLEDGE_DATABASE_PATH": "", "FAB_MODEL_API_KEY": "", "DEEPSEEK_API_KEY": "",
        }))
        employee.EmployeeConversationTests.setUp(self)
        self.old = self.root / "retired.db"
        os.environ["FAB_PERSONAL_DATABASE_PATH"] = str(self.old)

    def test_no_mount_create_or_restore(self):
        database.initialize()
        self.assertFalse(self.old.exists())
        with closing(sqlite3.connect(self.old)) as db, db:
            db.executescript("CREATE TABLE personal_knowledge_jobs(status TEXT);"
                             "INSERT INTO personal_knowledge_jobs VALUES('deleting');"
                             "CREATE TABLE personal_knowledge_chunks(content TEXT);"
                             "INSERT INTO personal_knowledge_chunks VALUES('DK-PRIVATE');")
        raw = self.old.read_bytes()
        original = self.root / "retired" / "old.txt"
        original.parent.mkdir()
        original.write_bytes(b"DK-PRIVATE")
        os.environ["FAB_PERSONAL_KNOWLEDGE_STORAGE_PATH"] = str(original.parent)
        from fastapi.testclient import TestClient
        from app.main import app
        from app.demo_data import database as demo
        with TestClient(app):
            for client in (database, demo):
                with closing(client.connect()) as db:
                    attached = {r[1] for r in db.execute("PRAGMA database_list")}
                    self.assertNotIn("personal",attached)
                    self.assertIn("agent",attached)
                    self.assertIn("knowledge",attached)
        self.assertEqual(self.old.read_bytes(), raw)
        self.assertEqual(original.read_bytes(), b"DK-PRIVATE")

    def test_tombstones_and_knowledge_scope(self):
        for method, route in (
            ("POST","personal/documents"), ("GET","personal/jobs/events"),
            ("GET","jobs/old-job"), ("GET","personal/documents/old/file"),
            ("PATCH","personal/documents/old"), ("DELETE","personal/documents/old"),
            ("GET","personal/chunks/private"), ("POST","personal/search-preview"),
        ):
            response = self.staff.request(method, "/api/knowledge/"+route)
            self.assertEqual(response.status_code,410)
            self.assertEqual(response.json()["error_code"],"PERSONAL_KNOWLEDGE_RETIRED")
        with patch.dict(os.environ, {"FAB_PERSONAL_KNOWLEDGE_API_TOKEN":"synthetic"}):
            self.checked(self.staff.get("/api/knowledge/jobs/old-job"),401)
            self.checked(self.staff.get("/api/knowledge/shared/documents"),401)
        self.checked(self.staff.get("/api/rag/search?q=交班记录&source_type=personal"),422)
        with self.assertRaises(KnowledgeSearchInputError):
            KnowledgeSearchInput.from_arguments({"query":"交班记录","source_types":["personal"]}).resolve()
        self.assertEqual(KnowledgeSearchInput(query="交班记录").resolve().source_types,("knowledge","case"))
        self.assertFalse(self.old.exists())
        self.assertFalse(saved_answer_allowed(Principal("demo","a"), {
            "sources":[{"source_type":"personal","reference_id":"PERSONAL-X","chunk_id":"old"}]}))

    def test_old_personal_location_beats_prior_valid_access_basis(self):
        import json
        for marker in ({"source_type":"personal"}, {"reference_id":"PERSONAL-legacy"}):
            old = self.chat("你好")
            sid = old["session_id"]
            metadata = {"sources":[marker], "access_basis":{"version":1,"claims":[]}}
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("UPDATE chat_messages SET content=?, metadata_json=? WHERE session_id=? AND role='assistant'",
                           ("DK-PRIVATE", json.dumps(metadata),sid))
                db.execute("UPDATE chat_sessions SET title=?, last_message_preview=? WHERE session_id=?",
                           ("DK-PRIVATE","DK-PRIVATE",sid))
            archive = self.checked(self.staff.get("/api/sessions/"+sid))
            self.assertTrue(archive["access"]["read_only"])
            self.assertNotIn("DK-PRIVATE",str(archive))
            self.assertNotIn("DK-PRIVATE",self.staff.get("/api/sessions").text)
            self.chat("继续",sid,status=403)
            self.assertFalse(saved_answer_allowed(Principal("demo","a"),metadata))
        self.assertTrue(self.chat("你好")["answer"])

    def test_old_citations_are_not_confused_with_plain_words_or_client_ids(self):
        from app.bootstrap.result_access_assembly import retired_reference

        self.assertTrue(retired_reference({"content": "依据 [来源 PERSONAL-abc]"}))
        self.assertTrue(retired_reference({"reference_ids": ["PERSONAL-old"]}))
        self.assertTrue(retired_reference("PERSONAL-d1f5fc66-8cff-4736-bced-fac04ae1dbd4"))
        result = self.chat("解释 personal-settings 这个英文词", client_message_id="personal-client-01")
        sid = result["session_id"]
        history = self.checked(self.staff.get("/api/sessions/" + sid))
        self.assertFalse(history["access"]["read_only"])
        self.assertIn("personal-settings", str(history))
        self.assertTrue(self.chat("你好", sid)["answer"])

    def test_no_search_or_rewrite_for_explicit_request(self):
        for message in ("检索我的知识库","查一下我上传的文件"):
            result = self.chat(message)
            self.assertEqual(result["mode"],"knowledge_retired")
            self.assertEqual(result["tool_trace"],[])
            self.assertIn("已停用", result["answer"])
            response = self.staff.post("/api/chat/stream",json={"message":message})
            self.assertIn("knowledge_retired",response.text)
            self.assertNotIn("search_knowledge",response.text)
        self.assertFalse(self.old.exists())
