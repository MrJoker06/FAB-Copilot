"""DK-07. Isolated department board, employee cookie auth and real SQLite writes."""
import os
import sqlite3
from contextlib import closing
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from app.conversation import shift_messages as board
from tests import test_employee_conversation_access as employee
from tests import test_employee_permissions as users
from tests.test_chat_images import picture

BASE = "/api/shift-board"
PH = BASE + "/PH/messages"
ET = BASE + "/ET/messages"


class BoardTests(unittest.TestCase):
    sign_in = users.EmployeePermissionTests.sign_in
    checked = users.EmployeePermissionTests.checked
    appoint = users.EmployeePermissionTests.appoint
    grant = employee.EmployeeConversationTests.grant
    chat = employee.EmployeeConversationTests.chat

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "FAB_PROJECT_ENV_FILE": "absent.dk", "FAB_WORKSPACE_ENV_FILE": "absent.dk",
            "FAB_SHIFT_BOARD_DEPARTMENTS": "PH,ET", "FAB_SHIFT_BOARD_SCHEDULE": "day-night",
            "FAB_MOCK_PERSONNEL_DATABASE_PATH": "", "FAB_DATA_PROVIDER": "synthetic",
            "FAB_MANUFACTURING_DIRECTORY": "demo",
        }))
        employee.EmployeeConversationTests.setUp(self)
        self.peer = self.sign_in("MOCK004")
        self.original = dict(title="EXP-07 对准复核", kind="handover", body="已检查", equipment="EXP-07",
                             lot="LG7", next_step="下一班复测", observed="2025-10-08T01:30:00+08:00",
                             operation_id="unique-request")

    register = employee.EmployeeConversationTests.register

    def test_assistant_reads_single_department_and_revokes_saved_results(self):
        key = self.create()
        url = BASE+"/highlights"
        self.assertEqual([r["id"] for r in self.checked(self.peer.get(url))["active"]["items"]], [key])
        for name in ("list_shift_messages","get_shift_message"):
            self.register("tool", name, "PH")
        page = self.chat("上一班有什么没处理完的留言？", client=self.peer)
        self.assertIn("EXP-07", page["answer"])
        self.assertIn(key, page["answer"])
        self.assertEqual([r["tool"] for r in page["tool_trace"]], ["list_shift_messages"])
        response = self.peer.post("/api/chat/stream", json={"message":"查看留言 "+key+"，现场恢复了吗？"})
        self.assertIn("get_shift_message", response.text)
        self.assertIn("未核实", response.text)
        self.assertEqual(self.checked(self.peer.get(PH))["unread"], 1)
        self.grant("PH")
        self.chat("查询 PH 部门留言", client=self.staff, status=403)
        self.chat("查看留言 "+key, client=self.staff, status=403)
        self.register("tool", "list_shift_messages", "PH", enabled=False)
        archived = self.checked(self.peer.get("/api/sessions/"+page["session_id"]))
        self.assertTrue(archived["access"]["read_only"])
        self.assertNotIn("EXP-07", str(archived))
        self.chat("查询上一班留言", client=self.peer, status=403)

    def create(self):
        return self.checked(self.manager.post(PH, json=self.original))["id"]

    def event(self, user, key, version, action, body="", status=200):
        return self.checked(user.post(PH+"/"+key+"/events", json=dict(
            version=version, action=action, body=body, operation_id=uuid4().hex)), status)

    def test_status_read_filters_history_and_retries(self):
        key = self.create()
        path = PH+"/"+key
        self.assertEqual(key, self.create())
        self.checked(self.manager.post(PH, json={**self.original, "title":"other"}), 409)
        self.checked(self.manager.post(PH, json={**self.original, "author":"other"}), 422)
        self.assertEqual(self.checked(self.manager.get(PH))["unread"], 0)
        page = self.checked(self.peer.get(PH+"?shift=night&start=2025-10-07&end=2025-10-07&lot=LG7&q=复核"))
        self.assertEqual([r["id"] for r in page["items"]], [key])
        self.assertEqual(page["unread"], 1)
        self.checked(self.peer.post(path+"/read", json={"version":1}))
        self.assertEqual(self.checked(self.peer.get(PH))["unread"], 0)
        self.event(self.peer, key, 1, "take")
        self.event(self.manager, key, 2, "resolve", "越权", 403)
        self.event(self.peer, key, 2, "release", "下班交回")
        self.event(self.peer, key, 3, "reply", "复测正常")
        self.assertEqual(self.checked(self.manager.get(PH))["unread"], 1)
        self.event(self.peer, key, 4, "correct", "不能修改", 403)
        self.event(self.manager, key, 4, "correct", "复核一轮")
        self.event(self.manager, key, 5, "take")
        self.event(self.manager, key, 6, "resolve", "已确认")
        data = self.checked(self.peer.get(path+"?limit=2"))
        self.assertEqual((data["status"], data["next_cursor"], data["events"][0]["body"]),
                         ("resolved", 2, "已检查"))
        self.assertEqual(self.checked(self.peer.get(path+"?cursor=2"))["events"][-1]["body"], "已确认")
        self.event(self.manager, key, 7, "reopen", "新观察")
        self.assertEqual(self.checked(self.peer.get(path))["status"], "pending")

    def test_scope_support_attachments_and_disabled(self):
        key = self.create()
        path = PH+"/"+key
        self.grant("PH")
        self.assertEqual(self.checked(self.staff.get(BASE))["departments"], ["ET"])
        for url in (path, PH, PH+"?q=复核"):
            self.checked(self.staff.get(url), 403)
        self.checked(self.staff.get(ET+"/"+key), 404)
        self.checked(self.peer.post(PH, json={**self.original,"body":"tr_"+"a"*32}), 422)
        files = {"file": ("x.png", picture("red"), "image/png")}
        fields = dict(version=1, operation_id="image-request", confirm_department="ET")
        self.checked(self.peer.post(path+"/images", data=fields, files=files), 422)
        fields["confirm_department"] = "PH"
        self.checked(self.peer.post(path+"/images", data=fields, files=files))
        image = self.checked(self.manager.get(path))["events"][-1]["image_id"]
        url = path+"/images/"+image
        self.assertEqual(self.manager.get(url).content, picture("red"))
        self.checked(self.staff.get(url), 403)
        with patch.dict(os.environ, {"FAB_SHIFT_BOARD_DEPARTMENTS": ""}):
            self.checked(self.peer.get(url), 403)
            self.checked(self.chief.get(path), 403)

    def test_transfer_rechecks_existing_cookie_without_moving_the_original_post(self):
        key = self.create()
        path = self.root / "transfer.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE employees (ID_NO TEXT, department TEXT, display_name TEXT)")
            db.executemany("INSERT INTO employees VALUES (?,?,?)", [
                ("MOCK003", "ET", "原作者"), ("MOCK004", "PH", "接班人"),
            ])
        # Retain the real cookie and expire the existing five-minute identity cache.
        from app.persistence.employee_sessions import DIRECTORY_FRESH_SECONDS
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE employee_login_sessions SET checked_at=checked_at-? WHERE id_no=?",
                       (DIRECTORY_FRESH_SECONDS + 1, "MOCK003"))
        with patch.dict(os.environ, {"FAB_MOCK_PERSONNEL_DATABASE_PATH": str(path)}):
            self.assertEqual(self.checked(self.manager.get(BASE))["departments"], ["ET"])
            self.checked(self.manager.get(PH + "/" + key), 403)
            self.checked(self.manager.get(ET + "/" + key), 404)
            self.assertEqual(self.checked(self.peer.get(PH + "/" + key))["id"], key)
            self.event(self.peer, key, 1, "take")

    def test_race(self):
        key = self.create()
        def take(user):
            return user.post(PH+"/"+key+"/events", json={
                "version":1, "action":"take", "operation_id":uuid4().hex}).status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(take, [self.manager,self.peer])), [200,409])
        self.assertEqual(self.checked(self.peer.get(PH+"/"+key))["version"], 2)

    def test_moderation_audit_expiry_and_unknown_schedule(self):
        moment = datetime.now(board.SHIFT_TZ)
        data = dict(kind="notice", title="通知", body="注意", operation_id="notice-request",
                    expires=(moment+timedelta(hours=1)).isoformat())
        self.checked(self.peer.post(PH, json=data), 403)
        self.appoint(["PH"])
        self.checked(self.manager.post(ET, json=data), 403)
        with patch.dict(os.environ, {"FAB_SHIFT_BOARD_SCHEDULE":""}):
            key = self.checked(self.manager.post(PH, json=data))["id"]
        self.event(self.manager, key, 1, "pin")
        with patch.object(board, "now", return_value=moment+timedelta(hours=2)):
            result = self.checked(self.peer.get(PH+"/"+key))
            self.assertTrue(result["expired"])
            self.assertEqual(result["shift"], "unknown")
            self.assertFalse(result["pinned"])
        self.event(self.chief, key, 2, "archive", "已过期")
        self.assertEqual(self.checked(self.peer.get(PH+"/"+key))["events"][-1]["actor"], "MOCK001")
