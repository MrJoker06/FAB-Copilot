"""P4 catalog, reviewed publication and execution with real HTTP and isolated storage."""

import io
import json
import unittest
import zipfile
from unittest.mock import patch

from app.bootstrap import capability_catalog as catalog
from app.demo_data.department_alarms import DepartmentAlarms
from tests import test_employee_conversation_access as conversations
from tests import test_employee_permissions as permissions


def archive(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path, content in files.items():
            bundle.writestr(path, content)
    return output.getvalue()


def guide(name, body="先核对交班范围。"):
    return f"---\nname: {name}\ndescription: 交班参考资料\n---\n\n{body}\n".encode()


class DutyCapabilityCardTests(unittest.TestCase):
    setUp = conversations.EmployeeConversationTests.setUp
    grant = conversations.EmployeeConversationTests.grant
    revoke = conversations.EmployeeConversationTests.revoke
    chat = conversations.EmployeeConversationTests.chat
    register = conversations.EmployeeConversationTests.register
    sign_in = permissions.EmployeePermissionTests.sign_in
    checked = permissions.EmployeePermissionTests.checked
    appoint = permissions.EmployeePermissionTests.appoint

    def stage(self, content, filename="SKILL.md", client=None, status=200):
        return self.checked(
            (client or self.chief).post(
                "/api/admin/skill-imports",
                params={"filename": filename},
                content=content,
            ),
            status,
        )

    def publish(self, draft, access=None, client=None, status=200):
        return self.checked(
            (client or self.chief).post(
                "/api/admin/skill-imports/" + draft["draft_id"] + "/publish",
                json={"access": access, "enabled": True, "groups": ["值班"]},
            ),
            status,
        )

    def listing(self, dept="home"):
        items = self.checked(
            self.staff.get("/api/capabilities", params={"department": dept})
        )["items"]
        return {i["name"]: i for i in items}

    def test_preview_cancel_stale_and_readable_reference(self):
        name = "handover-guide"
        old = self.stage(guide(name))
        self.assertFalse(old["chat_executable"])
        self.assertNotIn(name, self.listing())
        self.checked(self.chief.delete("/api/admin/skill-imports/" + old["draft_id"]))
        self.assertEqual(
            self.publish(old, status=404)["error_code"], "SKILL_DRAFT_NOT_FOUND"
        )
        files = {
            "kit/SKILL.md": guide(name),
            "kit/references/check.md": "交班前核对 WET。",
        }
        first = self.stage(archive(files), "kit.zip")
        second = self.stage(guide(name))
        wet = {"owner": "WET", "readers": []}
        self.publish(first, wet)
        self.assertEqual(
            self.publish(second, status=409)["error_code"], "SKILL_DRAFT_STALE"
        )
        self.assertNotIn(name, self.listing())
        grant = self.grant()
        item = self.listing("WET")[name]
        self.assertEqual(
            (item["owner"], item["resources"], item["chat_executable"]),
            ("WET", ["references/check.md"], False),
        )
        path = "/api/capabilities/skill/" + name + "/resource"
        query = {"path": "references/check.md", "department": "WET"}
        self.assertEqual(
            self.checked(self.staff.get(path, params=query))["text"], "交班前核对 WET。"
        )
        self.revoke(grant)
        self.checked(self.staff.get(path, params=query), 403)
        self.checked(self.staff.get(path, params={**query, "department": "all"}), 404)
        self.assertEqual(self.stage(guide(name))["groups"], ["值班"])

    def test_declared_workflow_and_version_binding_use_published_package(self):
        name = "wet-p4-alarm"
        deployed = catalog.skills_root() / "wet-equipment-diagnostic"
        doc = (
            (deployed / "SKILL.md")
            .read_text(encoding="utf-8")
            .replace("wet-equipment-diagnostic", name)
        )
        manifest = json.loads((deployed / "manifest.json").read_text(encoding="utf-8"))
        manifest["version"] = "1.2.0"
        files = {"SKILL.md": doc, "manifest.json": json.dumps(manifest)}
        wet = {"owner": "WET", "readers": []}
        self.grant()
        self.register("tool", "get_equipment_event_timeline", "ET")
        draft = self.stage(archive(files), "alarm.zip")
        self.assertTrue(draft["chat_executable"])
        self.assertEqual(
            draft["department_missing"]["WET"], ["get_equipment_event_timeline"]
        )
        self.assertEqual(draft["department_missing"]["ET"], [])
        self.publish(draft, wet)
        preview = self.checked(
            self.chief.get("/api/admin/capabilities/preview?department=WET")
        )["items"]
        self.assertEqual(
            next(i for i in preview if i["name"] == name)["missing"],
            ["get_equipment_event_timeline"],
        )
        self.assertFalse(self.listing("WET")[name]["dependencies_ready"])
        with patch.object(
            DepartmentAlarms, "fetch", side_effect=AssertionError("denied source")
        ):
            self.chat(
                "WET 昨晚设备异常排查", skill_id=name, skill_version="1.2.0", status=409
            )
        self.register("tool", "get_equipment_event_timeline", "WET", ["ET"])
        item = self.listing("WET")[name]
        self.assertTrue(item["dependencies_ready"])
        result = self.chat(
            "昨晚设备异常排查",
            query_departments=["WET"],
            skill_id=name,
            skill_version="1.2.0",
        )
        self.assertEqual(
            (result["skill_execution"]["id"], result["skill_execution"]["version"]),
            (name, "1.2.0"),
        )
        self.assertEqual(
            [
                r["equipment_id"]
                for r in result["department_query"]["groups"][0]["records"]
            ],
            ["WET-B1", "WET-B2"],
        )
        files["SKILL.md"] += "\n修订说明。\n"
        changed = self.stage(archive(files), "alarm.zip")
        self.assertEqual(
            self.publish(changed, wet, status=409)["error_code"],
            "SKILL_VERSION_CONFLICT",
        )
        self.assertNotIn("修订说明", self.listing("WET")[name]["instructions"])

    def test_scope_on_publish_and_invalid_import_preserve_live_release(self):
        self.appoint(["ET"])
        et = {"owner": "ET", "readers": []}
        draft = self.stage(guide("scope-guide"), client=self.manager)
        self.publish(draft, et, status=404)
        self.publish(draft, client=self.manager, status=403)
        self.assertNotIn("scope-guide", self.listing())
        self.publish(draft, et, self.manager)
        self.checked(
            self.manager.get("/api/admin/capabilities/preview?department=WET"), 403
        )
        self.checked(
            self.staff.get("/api/admin/capabilities/preview?department=ET"), 403
        )
        self.stage(guide("forbidden-guide"), client=self.staff, status=403)
        revision = self.stage(guide("scope-guide", "第二版"), client=self.manager)
        self.appoint(["PH"])
        self.publish(revision, et, self.manager, status=403)
        before = catalog.policies()
        storage = catalog.db_path().parent / "skill-packages"
        earlier = set(storage.rglob("*"))
        for files in (
            {"SKILL.md": guide("scope-guide"), "../outside.txt": "example"},
            {
                "SKILL.md": guide("scope-guide"),
                "references/R.md": "A",
                "references/r.md": "B",
            },
            {"SKILL.md": guide("scope-guide"), "program.py": "# sample"},
        ):
            with self.subTest(paths=list(files)):
                self.assertEqual(
                    self.stage(archive(files), "sample.zip", status=422)["error_code"],
                    "SKILL_IMPORT_INVALID",
                )
        self.assertEqual(catalog.policies(), before)
        self.assertEqual(set(storage.rglob("*")), earlier)
        self.assertFalse((self.root / "outside.txt").exists())
        self.assertIn("先核对", self.listing()["scope-guide"]["instructions"])

    def test_published_cpk_preview_matches_manual_and_automatic_dispatch(self):
        from datetime import datetime, timezone

        from app.core.settings import get_settings
        from app.demo_data.seed import generate_database

        settings = get_settings()
        generate_database(
            settings.manufacturing_database_path,
            days=7,
            end_date=datetime.now(timezone.utc).date(),
        )
        cpk = "litho-cpk-diagnostic"
        root = catalog.skills_root() / cpk
        files = {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*")
            if p.is_file()
        }
        self.publish(
            self.stage(archive(files), "litho.zip"), {"owner": "PH", "readers": []}
        )
        employee = self.sign_in("MOCK004")
        text = "排查过去7天光刻 Cpk 异常的原因"
        args = {"client": employee, "query_departments": ["PH"]}
        manual = {"skill_id": cpk, "skill_version": "2.0.1"}
        trend = "get_capability_trend"
        self.assertEqual(
            self.chat(text, **args, **manual, status=409)["error_code"],
            "SKILL_DEPENDENCY_UNAVAILABLE",
        )
        self.register("tool", trend, "PH")
        for selection, fields in (("manual", manual), ("automatic", {})):
            with self.subTest(selection=selection):
                result = self.chat(text, **args, **fields)
                skill = result["skill_execution"]
                self.assertEqual(
                    (skill["id"], skill["selection"], skill["status"]),
                    (cpk, selection, "executed"),
                )
                self.assertIn(
                    (trend, "succeeded"),
                    {(t["tool"], t["tool_status"]) for t in result["tool_trace"]},
                )
                stored = self.checked(
                    employee.get("/api/sessions/" + result["session_id"])
                )
                self.assertEqual(
                    stored["messages"][-1]["metadata"]["skill_execution"], skill
                )
