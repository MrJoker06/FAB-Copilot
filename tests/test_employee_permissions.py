"""P2 HTTP acceptance against real isolated policy stores and synthetic personnel."""

import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.knowledge import search_registry
from app.persistence.department_schemas import AGENT_SCHEMA
from app.persistence.employee_access import EmployeeAccess
from app.telemetry import audit
from tests.test_factory_search_backend_boundary import RecordingCatalogBackend


ORIGIN = "http://127.0.0.1"
OPEN = ["CP", "DF", "EPI", "ET", "PH", "TF", "WET"]
WET = {"owner": "WET", "readers": []}
TOOL = "/api/admin/capabilities/tool/get_capability_trend"
SKILL = "/api/admin/capabilities/skill/litho-cpk-diagnostic"
PEOPLE = "/api/admin/employees/"


class EmployeePermissionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root / "agent.db"
        self.password = secrets.token_urlsafe(24)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "FAB_EMPLOYEE_LOGIN_MODE": "local_mock",
                    "FAB_REQUIRE_VERIFIED_IDENTITY": "false",
                    "FAB_INITIAL_SUPER_ADMIN_ID_NO": "MOCK001",
                    "FAB_AGENT_DATABASE_PATH": str(self.db),
                    "FAB_DEFAULT_TENANT_ID": "p2",
                    "FAB_ADMIN_API_TOKEN": self.password,
                    "FAB_MOCK_EMPLOYEE_PASSWORD": self.password,
                    "FAB_PERSONAL_KNOWLEDGE_API_TOKEN": "",
                    "FAB_SHARED_DOCUMENTS_ROOT": str(self.root / "docs"),
                    "FAB_REPORT_DIRECTORY_PATH": str(self.root / "reports.json"),
                    "FAB_RUNTIME_DATABASE_DIR": str(self.root / "state"),
                    "FAB_DATABASE_DIR": str(self.root / "departments"),
                    "FAB_DATABASE_PATH": str(self.root / "legacy.db"),
                    "FAB_AGENT_STATE_POSTGRESQL_DSN": "",
                },
            )
        )
        self.enterContext(patch.object(audit, "RUN_LOG_DIR", self.root / "logs"))
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(AGENT_SCHEMA)
        self.staff = self.sign_in("MOCK006")
        self.manager = self.sign_in("MOCK003")
        self.chief = self.sign_in("MOCK001")

    def sign_in(self, employee):
        client = TestClient(
            app, base_url=ORIGIN, client=("127.0.0.1", 30901), follow_redirects=False
        )
        self.addCleanup(client.close)
        client.headers["Origin"] = ORIGIN
        self.assertEqual(
            client.post(
                "/api/auth/login", json={"id_no": employee, "password": self.password}
            ).status_code,
            200,
        )
        return client

    def checked(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def appoint(self, departments=None):
        body = {"role": "admin"}
        if departments is not None:
            body["departments"] = departments
        return self.checked(self.chief.put(PEOPLE + "MOCK003/role", json=body))

    def audit(self, subject):
        with closing(sqlite3.connect(self.db)) as db:
            return [
                (actor, action, json.loads(before), json.loads(after))
                for actor, action, before, after in db.execute(
                    "SELECT actor,action,before_json,after_json FROM employee_access_audit WHERE subject=? ORDER BY event_id",
                    (subject,),
                )
            ]

    def test_bootstrap_is_explicit_once_and_scoped_to_tenant(self):
        self.assertEqual(self.audit("MOCK001")[0][:2], ("MOCK001", "bootstrap"))
        with patch.dict(os.environ, {"FAB_INITIAL_SUPER_ADMIN_ID_NO": "000042"}):
            other = self.sign_in("000042")
            self.checked(other.get("/admin"), 403)
        self.checked(
            self.chief.put(PEOPLE + "MOCK001/role", json={"role": "engineer"}), 409
        )
        self.checked(
            self.chief.put(PEOPLE + "000042/role", json={"role": "super_admin"})
        )
        self.checked(other.put(PEOPLE + "MOCK001/role", json={"role": "engineer"}))
        relogged = self.sign_in("MOCK001")
        self.checked(relogged.get("/api/admin/models"), 403)
        self.assertEqual([r[1] for r in self.audit("MOCK001")], ["bootstrap", "role"])
        another = EmployeeAccess(self.db, "other").rights("000042")
        self.assertEqual((another[0].role, another[1]), ("engineer", ()))

    def test_companywide_super_admin_nomination_preserves_business_scope_and_revokes_access(self):
        self.appoint(["WET"])
        target = PEOPLE + "MOCK014"
        promote = {"role": "super_admin"}
        self.checked(self.staff.put(target + "/role", json=promote), 403)
        self.checked(self.manager.get(target), 403)
        self.checked(self.manager.put(target + "/role", json=promote), 403)
        profile = self.checked(self.chief.get(target))
        self.assertEqual((profile["main_department"], profile["management"]["role"]), ("MFG", "engineer"))
        self.checked(self.chief.post(target + "/support", json={"department":"ET"}), 403)
        self.checked(self.chief.put(target + "/role", json={"role":"admin"}), 403)
        for employee in ("MOCK013", "MOCK-BLANK", "MOCK-CONFLICT"):
            self.checked(self.chief.put(PEOPLE + employee + "/role", json=promote), 403)
            self.assertEqual(self.audit(employee), [])

        self.checked(self.chief.put(target + "/role", json=promote))
        owner = self.sign_in("MOCK014")
        self.assertEqual(self.checked(owner.get("/api/auth/me"))["main_department"], "MFG")
        self.assertEqual(owner.get("/admin").status_code, 200)
        self.assertIn("小满（MOCK014）", owner.get("/").text)
        owner_profile = self.checked(owner.get("/api/auth/permissions"))
        self.assertEqual(
            (owner_profile["display_name"], owner_profile["main_department"], owner_profile["management"]["role"]),
            ("小满", "MFG", "super_admin"),
        )
        self.assertEqual(owner_profile["management"]["departments"], OPEN)
        catalog = self.checked(owner.get("/api/capabilities", params={"department": "home"}))
        self.assertEqual((catalog["home"], catalog["departments"]), (None, OPEN))
        self.assertTrue(all(item.get("owner") is None for item in catalog["items"]))
        for route, status, code in (
            ("/api/capabilities", 403, "QUERY_SCOPE_DENIED"),
            ("/api/admin/capabilities/preview", 422, "DEPARTMENT_NOT_OPEN"),
        ):
            refused = self.checked(owner.get(route, params={"department": "MFG"}), status)
            self.assertEqual(refused["error_code"], code)

        self.assertEqual(self.checked(owner.get(PEOPLE + "MOCK018"))["main_department"], "IT")
        self.checked(owner.put(PEOPLE + "MOCK018/role", json=promote))
        successor = self.sign_in("MOCK018")
        self.checked(successor.put(PEOPLE + "MOCK001/role", json={"role": "engineer"}))
        self.checked(successor.put(target + "/role", json={"role": "engineer"}))
        denial = self.checked(owner.get("/api/auth/me"), 403)
        self.assertEqual(denial["error_code"], "EMPLOYEE_DEPARTMENT_CLOSED")
        self.checked(owner.get("/api/admin/employees/MOCK006"), 401)
        self.assertEqual(self.checked(successor.get("/api/auth/me"))["main_department"], "IT")
        self.checked(successor.put(PEOPLE + "MOCK018/role", json={"role":"engineer"}), 409)
        self.assertEqual([(a, after["role"]) for a, _, _, after in self.audit("MOCK014")],
                         [("MOCK001", "super_admin"), ("MOCK018", "engineer")])

    def test_profile_uses_the_configured_local_personnel_database(self):
        path = self.root / "personnel.db"
        with closing(sqlite3.connect(path)) as database, database:
            database.execute(
                "CREATE TABLE employees (ID_NO TEXT, department TEXT, display_name TEXT)"
            )
            database.executemany(
                "INSERT INTO employees VALUES (?, ?, ?)",
                [("MOCK001", "EPI", "Existing owner"), ("MOCK014", "MFG", "小满")],
            )
        with patch.dict(os.environ, {"FAB_MOCK_PERSONNEL_DATABASE_PATH": str(path)}):
            self.checked(self.chief.put(PEOPLE + "MOCK014/role", json={"role": "super_admin"}))
            owner = self.sign_in("MOCK014")
            url = "/api/auth/permissions"
            profile = self.checked(owner.get(url))
            self.assertEqual(
                (profile["display_name"], profile["main_department"], profile["management"]["role"]),
                ("小满", "MFG", "super_admin"),
            )
            self.assertIn("小满（MOCK014）", owner.get("/").text)
            with closing(sqlite3.connect(path)) as database, database:
                database.execute(
                    "UPDATE employees SET display_name = ? WHERE ID_NO = ?",
                    ("Updated in database", "MOCK014"),
                )
            self.assertEqual(self.checked(owner.get(url))["display_name"], "Updated in database")
            self.assertIn("Updated in database（MOCK014）", owner.get("/").text)
            self.assertEqual(self.checked(owner.get(url))["management"]["departments"], OPEN)

    def test_default_snapshot_shrink_empty_and_revoke_on_existing_cookie(self):
        self.assertEqual(self.appoint()["departments"], OPEN)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(
                json.loads(
                    db.execute(
                        "SELECT departments FROM employee_admin_roles WHERE id_no='MOCK003'"
                    ).fetchone()[0]
                ),
                OPEN,
            )
        registration = {"enabled": True, "access": WET}
        self.checked(self.manager.put(SKILL, json=registration))
        self.assertEqual(self.appoint(["WET"])["departments"], ["WET"])
        self.checked(self.manager.put(SKILL, json=registration))
        self.checked(
            self.manager.put(SKILL, json={**registration, "access": None}), 403
        )
        self.checked(
            self.manager.put(
                SKILL,
                json={**registration, "access": {"owner": "WET", "readers": ["PH"]}},
            ),
            403,
        )
        self.checked(
            self.chief.put(
                SKILL,
                json={**registration, "access": {"owner": "WET", "readers": ["PH"]}},
            )
        )
        self.checked(
            self.manager.put(SKILL, json=registration), 403
        )  # Removing someone else's access also affects them.
        self.checked(
            self.manager.put(
                "/api/admin/capabilities/tool/get_capability_trend", json=registration
            )
        )
        self.checked(
            self.manager.put(
                "/api/admin/capabilities/tool/search_knowledge", json=registration
            ),
            403,
        )
        self.checked(self.manager.get("/api/admin/models"), 403)
        self.checked(self.manager.get("/api/monitor/events"), 403)
        self.checked(
            self.manager.put(PEOPLE + "MOCK003/role", json={"role": "super_admin"}), 403
        )
        self.checked(
            self.manager.put(PEOPLE + "MOCK005/role", json={"role": "admin"}), 403
        )
        for client in (self.staff, self.manager):
            self.checked(
                client.put(
                    PEOPLE + "MOCK005/role",
                    json={"role": "admin"},
                    headers={"Authorization": "Bearer " + self.password},
                ),
                403,
            )
        self.checked(
            self.manager.put(
                TOOL, json=registration, headers={"X-Roles": "super_admin"}
            ),
            403,
        )
        self.assertEqual(self.appoint([])["departments"], [])
        history = self.checked(self.chief.get(PEOPLE + "MOCK003"))["role_history"]
        self.assertEqual(
            (
                history[0]["actor"],
                history[0]["before"]["departments"],
                history[0]["after"]["departments"],
            ),
            ("MOCK001", ["WET"], []),
        )
        self.checked(self.manager.put(TOOL, json=registration), 403)
        self.checked(self.manager.get(PEOPLE + "MOCK006"), 403)
        self.checked(self.chief.put(PEOPLE + "MOCK003/role", json={"role": "engineer"}))
        self.checked(self.manager.get("/admin"), 403)
        self.assertEqual(
            [r[3]["departments"] for r in self.audit("MOCK003")],
            [OPEN, ["WET"], [], []],
        )
        with closing(sqlite3.connect(self.root / "capability_directory.db")) as db:
            events = [
                json.loads(v)
                for (v,) in db.execute(
                    "SELECT event_json FROM resource_access_audit ORDER BY event_id"
                )
            ]
        self.assertEqual(
            [e["actor"] for e in events], ["MOCK003", "MOCK001", "MOCK003"]
        )
        self.assertEqual(events[1]["before"]["access"], WET)

    def test_support_intervals_dedup_exact_deadline_revocation_and_isolation(self):
        self.appoint(["WET"])
        for route in (TOOL, SKILL):
            self.checked(self.chief.put(route, json={"enabled": True, "access": WET}))
        other = self.sign_in("MOCK005")
        names = {"get_capability_trend", "litho-cpk-diagnostic"}

        def capabilities(client):
            return {
                i["name"]
                for i in self.checked(client.get("/api/capabilities"))["items"]
            } & names

        for client in (self.staff, self.manager, other):
            self.assertEqual(capabilities(client), set())
        url = PEOPLE + "MOCK006/support"
        now = 1900000000
        iso = lambda timestamp: datetime.fromtimestamp(
            timestamp, timezone.utc
        ).isoformat()
        period = {
            "department": "WET",
            "starts_at": iso(now + 1),
            "ends_at": iso(now + 10),
        }
        with patch("app.persistence.employee_access.time") as clock:
            clock.time.return_value = now
            self.checked(self.staff.post(url, json=period), 403)
            self.checked(
                self.manager.post(PEOPLE + "MOCK014/support", json=period), 403
            )
            self.checked(
                self.manager.post(url, json={**period, "department": "PH"}), 403
            )
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(
                    pool.map(
                        lambda _: self.checked(self.manager.post(url, json=period)),
                        range(4),
                    )
                )
            self.assertEqual(len({r["grant_id"] for r in results}), 1)
            self.assertEqual(results[0]["status"], "scheduled")
            self.assertEqual(capabilities(self.staff), set())
            clock.time.return_value = now + 1
            self.assertEqual(capabilities(self.staff), names)
            self.assertEqual(capabilities(other), set())
            self.assertEqual(
                self.checked(self.staff.get("/api/auth/me"))["main_department"], "ET"
            )
            self.checked(self.manager.post(url, json={"department": "WET"}), 409)
            self.checked(
                self.manager.post(
                    url, json={**period, "starts_at": "2030-01-01T00:00:00"}
                ),
                422,
            )
            clock.time.return_value = now + 10
            expired = self.checked(self.staff.get("/api/auth/permissions"))
            self.assertEqual(
                (expired["support"], expired["recent"][0]["status"]), ([], "expired")
            )
            self.assertEqual(capabilities(self.staff), set())
            unlimited = self.checked(self.manager.post(url, json={"department": "WET"}))
            clock.time.return_value += 1
            self.assertEqual(
                self.checked(self.manager.post(url, json={"department": "WET"}))[
                    "grant_id"
                ],
                unlimited["grant_id"],
            )
            self.assertEqual(capabilities(self.staff), names)
            self.checked(
                self.manager.delete(
                    PEOPLE + "MOCK005/support/" + str(unlimited["grant_id"])
                ),
                404,
            )
            self.checked(self.manager.delete(url + "/" + str(unlimited["grant_id"])))
            self.checked(self.manager.delete(url + "/" + str(unlimited["grant_id"])))
            self.assertEqual(capabilities(self.staff), set())
            self.assertEqual(
                [
                    r["status"]
                    for r in self.checked(self.staff.get("/api/auth/permissions"))[
                        "recent"
                    ]
                ],
                ["revoked", "expired"],
            )
        events = self.audit("MOCK006")
        self.assertEqual(
            [(r[0], r[1]) for r in events],
            [("MOCK003", "grant"), ("MOCK003", "grant"), ("MOCK003", "revoke")],
        )
        self.assertEqual(events[-1][2]["grant_id"], events[-1][3]["grant_id"])
        self.assertEqual(events[-1][3]["revoked_by"], "MOCK003")

    def test_reports_and_shared_documents_keep_separate_authorization(self):
        self.appoint(["WET"])
        url = "/api/admin/report-directory"
        report = {
            "id": "wet-link",
            "title": "WET link",
            "url": "/wet",
            "folder_id": "wet",
        }
        self.checked(
            self.chief.put(
                url,
                json={
                    "folders": [
                        {"id": "wet", "name": "WET", "access": WET},
                        {"id": "ph", "name": "PH", "access": {"owner": "PH"}},
                    ],
                    "reports": [report, {**report, "id": "ph-link", "folder_id": "ph"}],
                },
            )
        )
        view = self.checked(self.manager.get(url))
        self.assertEqual([r["id"] for r in view["reports"]], ["wet-link"])
        view["reports"][0]["title"] = "updated"
        view = self.checked(self.manager.put(url, json=view))
        self.assertEqual(len(self.checked(self.chief.get(url))["reports"]), 2)
        view["folders"][0]["access"] = None
        self.checked(self.manager.put(url, json=view), 403)
        self.checked(self.manager.post(url + "/preview", json={"modules": ["PH"]}), 403)
        self.checked(self.manager.put("/api/admin/shared-document-areas", json=WET))
        upload = self.checked(
            self.manager.post(
                "/api/admin/shared-documents",
                files={"file": ("wet.txt", b"wet-procedure", "text/plain")},
                data={"area": "WET", "kind": "sop"},
            ),
            202,
        )
        doc = "/api/admin/shared-documents/" + upload["document_id"]
        patch_data = {
            "kind": "sop",
            "title": "procedure",
            "enabled": True,
            "area": None,
        }
        self.checked(self.manager.patch(doc, json=patch_data), 403)
        self.checked(self.manager.patch(doc, json={**patch_data, "area": "WET"}))
        self.checked(
            self.manager.post(PEOPLE + "MOCK006/support", json={"department": "WET"})
        )
        self.assertEqual(
            self.checked(self.staff.get("/api/reports/directory"))["reports"], []
        )
        docs = self.checked(self.staff.get("/api/knowledge/shared/documents"))
        self.assertEqual((docs["areas"], docs["items"]), ([], []))
        self.checked(
            self.staff.get(
                "/api/knowledge/shared/documents/" + upload["document_id"] + "/file"
            ),
            404,
        )
        self.checked(
            self.chief.put(
                "/api/admin/shared-document-areas",
                json={"owner": "WET", "readers": ["PH"]},
            )
        )
        self.checked(self.manager.get(doc + "/file"), 403)
        self.checked(
            self.manager.put("/api/admin/shared-document-areas", json=WET), 403
        )
        self.checked(self.manager.patch(doc, json={**patch_data, "area": "WET"}), 403)
        self.checked(self.manager.post(doc + "/retry"), 403)
        self.assertEqual(
            self.checked(self.manager.get("/api/admin/shared-documents"))["items"], []
        )
        with closing(sqlite3.connect(self.root / "docs" / "documents.db")) as db:
            events = [
                json.loads(v)
                for (v,) in db.execute(
                    "SELECT event_json FROM resource_access_audit ORDER BY event_id"
                )
            ]
        self.assertEqual(events[-1]["before"], WET)
        self.assertEqual(events[-1]["after"]["readers"], ["PH"])
        report_history = json.loads(
            (self.root / "reports.json").read_text(encoding="utf-8")
        )["access_audit"]
        self.assertTrue(
            any(
                e["actor"] == "MOCK001" and e["subject"] == "folders/wet"
                for e in report_history
            )
        )

    def test_rag_and_reference_use_home_membership_during_wet_support(self):
        class WetCatalog(RecordingCatalogBackend):
            def get_knowledge_document(self, principal, chunk_id):
                if "WET" in principal.modules:
                    return super().get_knowledge_document(principal, chunk_id)
                return None

        backend = WetCatalog()
        member = self.sign_in("MOCK011")
        self.checked(
            self.chief.post(PEOPLE + "MOCK006/support", json={"department": "WET"})
        )
        with (
            patch.dict(os.environ, {"FAB_FACTORY_SEARCH_BACKEND": "p2-wet"}),
            patch.dict(search_registry._FACTORIES, {"p2-wet": lambda: backend}),
        ):
            for client, expected in [(self.staff, []), (member, [9])]:
                results = self.checked(
                    client.get("/api/rag/search", params={"q": "光刻颗粒"})
                )["results"]
                self.assertEqual([r["chunk_id"] for r in results], expected)
                self.checked(
                    client.get("/api/knowledge/chunks/9"), 200 if expected else 404
                )
        self.assertEqual(
            self.checked(self.staff.get("/api/auth/permissions"))["support"][0][
                "department"
            ],
            "WET",
        )

    def test_report_inheritance_hidden_siblings_and_old_page_after_downgrade(self):
        self.appoint()
        url = "/api/admin/report-directory"
        initial = {
            "folders": [
                {"id": "root", "name": "公共文件夹"},
                {"id": "wet", "parent_id": "root", "name": "WET", "access": WET},
                {"id": "sub", "parent_id": "wet", "name": "继承 WET"},
                {
                    "id": "ph",
                    "parent_id": "root",
                    "name": "PH",
                    "access": {"owner": "PH"},
                },
            ],
            "reports": [
                {"id": "one", "title": "WET link", "url": "/wet", "folder_id": "sub"},
                {"id": "two", "title": "PH link", "url": "/ph", "folder_id": "ph"},
            ],
        }
        self.checked(self.manager.put(url, json=initial))
        old = self.checked(self.manager.get(url))
        self.appoint(["WET"])
        self.checked(self.manager.put(url, json=old), 403)
        view = self.checked(self.manager.get(url))
        self.assertEqual({f["id"] for f in view["folders"]}, {"root", "wet", "sub"})
        self.assertEqual([r["id"] for r in view["reports"]], ["one"])
        view["folders"][0]["name"] = "更改公共目录"
        self.checked(self.manager.put(url, json=view), 403)
        view = self.checked(self.manager.get(url))
        view["reports"][0]["folder_id"] = "root"
        self.checked(self.manager.put(url, json=view), 403)
        view["reports"] = []
        self.checked(self.manager.put(url, json=view))
        self.assertEqual(
            [r["id"] for r in self.checked(self.chief.get(url))["reports"]], ["two"]
        )
