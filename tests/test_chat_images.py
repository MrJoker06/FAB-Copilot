"""Authenticated DK-05 smoke tests against an isolated vision transport, never a live model."""
import io
import json
import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from PIL import Image

from tests import test_employee_conversation_access as employee
from tests import test_employee_permissions as users
from tests.literag.server import serve
from tests.literag.vision import install_fixture, vision_server

UPLOAD = "/api/chat/attachments"


def picture(color, size=(30, 20)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class ImageTests(unittest.TestCase):
    sign_in = users.EmployeePermissionTests.sign_in
    checked = users.EmployeePermissionTests.checked
    chat = employee.EmployeeConversationTests.chat

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {key: "" for key in os.environ if
            key.startswith(("FAB_MODEL_API_KEY", "DEEPSEEK_", "FAB_KNOWLEDGE_DATABASE_PATH",
                            "FAB_PERSONAL_DATABASE_PATH", "OPENAI_API_KEY"))}))
        self.enterContext(patch.dict(os.environ, {
            "FAB_PROJECT_ENV_FILE": "absent.dk", "FAB_WORKSPACE_ENV_FILE": "absent.dk",
            "FAB_MOCK_PERSONNEL_DATABASE_PATH": "", "FAB_DATA_PROVIDER": "synthetic",
            "FAB_MANUFACTURING_DIRECTORY": "demo", "FAB_CHAT_VISION_DEPLOYMENTS": "",
        }))
        employee.EmployeeConversationTests.setUp(self)
        url, self.upstream, _ = self.enterContext(serve(application=vision_server()))
        install_fixture(url, "p2", "MOCK006")

    def upload(self, color):
        return self.checked(self.staff.post(UPLOAD, files={"file": ("ignored.png", picture(color), "image/png")}))["id"]

    def test_private_draft_send_followup_stream_and_delete(self):
        key, other = self.upload("red"), self.upload("blue")
        url = UPLOAD + "/" + key
        self.assertEqual(self.staff.get(url).content, picture("red"))
        self.checked(self.manager.get(url), 404)
        self.checked(self.manager.delete(url), 404)
        self.chat("这里有什么？", client=self.manager, attachment_ids=[key], status=404)
        first = self.chat("这里有什么？", attachment_ids=[key], client_message_id="first-img")
        sid = first["session_id"]
        self.assertEqual(first["answer"], "图片颜色为红色")
        self.assertEqual(first["context_usage"]["input_tokens"], 433)
        self.assertGreater(first["context_usage"]["input_breakdown"]["content"]["tokens"], 1024)
        self.assertNotIn("base64", json.dumps(first))
        self.assertEqual(self.staff.get(url+"?session_id="+sid).content, picture("red"))
        self.checked(self.staff.get(url), 404)
        self.checked(self.staff.delete(url), 404)
        self.chat("这里有什么？", sid, attachment_ids=[key], client_message_id="first-img")
        self.chat("这里有什么？", sid, attachment_ids=[other], client_message_id="first-img", status=409)
        self.chat("这里有什么？", attachment_ids=[key], status=404)
        self.assertEqual(len(self.upstream.requests), 1)
        response = self.staff.post("/api/chat/stream", json={
            "message": "按照顺序分别描述", "session_id": sid, "attachment_ids": [other, key]})
        self.assertIn("图片颜色为蓝色、红色", response.text)
        self.assertEqual(len(self.upstream.requests), 2)
        self.assertNotIn("base64", response.text)
        history = self.checked(self.staff.get("/api/sessions/"+sid))
        self.assertEqual(history["messages"][0]["metadata"]["attachment_ids"], [key])
        self.assertNotIn("base64", json.dumps(history))
        self.checked(self.manager.get(url+"?session_id="+sid), 404)
        self.checked(self.staff.delete("/api/sessions/"+sid))
        self.checked(self.staff.delete("/api/sessions/"+sid+"/permanent"))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM chat_attachment_data").fetchone()[0], 0)

    def test_validation_expiry_and_forbidden_deployments(self):
        for raw, mime in ((b"not-an-image","image/png"), (picture("red"),"image/jpeg")):
            self.checked(self.staff.post(UPLOAD, files={"file": ("ok.png",raw,mime)}),422)
        key = self.upload("red")
        for data in ({"attachment_ids":[key]*2}, {"attachment_ids":[key], "skill_id":"a"},
                     {"attachment_ids":[key]*5}, {"attachment_ids":["https://invalid.invalid"]}):
            self.chat("分析这张图片", status=422, **data)
        with patch.dict(os.environ, {"FAB_CHAT_VISION_DEPLOYMENTS":"[]"}):
            self.chat("解释图片", attachment_ids=[key], status=422)
        from app.model_gateway.vision import _allowed_address
        for url in ("https://api.deepseek.com", "http://1.1.1.1", "http://127.0.0.1@public.invalid"):
            self.assertFalse(_allowed_address(url))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE chat_attachments SET created_at=0 WHERE attachment_id=?", (key,))
        self.checked(self.staff.get(UPLOAD+"/"+key),404)
        self.checked(self.staff.delete(UPLOAD+"/"+key))
        self.assertFalse(self.upstream.requests)

    def test_budget_and_service_failure(self):
        key = self.upload("blue")
        grants = json.loads(os.environ["FAB_CHAT_VISION_DEPLOYMENTS"])
        grants[0]["max_image_tokens"] = 7500
        with patch.dict(os.environ, {"FAB_CHAT_VISION_DEPLOYMENTS": json.dumps(grants)}):
            self.chat("解释图片", attachment_ids=[key], status=422)
        self.assertFalse(self.upstream.requests)
        self.upstream.fail = True
        response = self.staff.post("/api/chat/stream", json={"message":"解释图片", "attachment_ids":[key]})
        self.assertIn("视觉服务", response.text)
        self.assertNotIn("private error", response.text)
        session = json.loads(response.text.splitlines()[0])["session_id"]
        self.upstream.fail = False
        self.assertEqual(self.chat("说明颜色", session, attachment_ids=[key])["answer"], "图片颜色为蓝色")
