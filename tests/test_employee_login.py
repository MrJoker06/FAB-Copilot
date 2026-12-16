"""P1 on the real HTTP application, with disposable local state and no network."""

import json
import logging
import os
import secrets
import socket
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.employee_login import COOKIE
from app.core.employee_directory import LoginProblem
from app.demo_data.employee_directory import mock_employee_sources, mock_personnel_table
from app.main import app
from app.persistence.department_schemas import AGENT_SCHEMA
from app.persistence.employee_sessions import EmployeeSessions
from app.persistence.personnel_directory import PersonnelQuery
from app.telemetry import audit


ORIGIN = "http://127.0.0.1"


class EmployeeLoginTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "agent.db"
        self.password = secrets.token_urlsafe(24)
        self.env = {
            "FAB_EMPLOYEE_LOGIN_MODE": "local_mock",
            "FAB_MOCK_PERSONNEL_DATABASE_PATH": "",
            "FAB_MOCK_DUTY_DATABASE_PATH": "",
            "FAB_REQUIRE_VERIFIED_IDENTITY": "false",
            "FAB_MOCK_EMPLOYEE_PASSWORD": self.password,
            "FAB_AGENT_DATABASE_PATH": str(self.path),
            "FAB_REPORT_DIRECTORY_PATH": str(root / "reports.json"),
            "FAB_DEFAULT_TENANT_ID": "p1",
        }
        self.enterContext(patch.dict(os.environ, self.env))
        self.enterContext(patch.object(audit, "RUN_LOG_DIR", root / "logs"))
        network_attempts = []
        original_connect = socket.socket.connect

        def local_connect(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in (
                "127.0.0.1",
                "::1",
            ):
                network_attempts.append(address[0])
                raise AssertionError("unexpected network access")
            return original_connect(sock, address)

        self.enterContext(patch.object(socket.socket, "connect", local_connect))
        self.addCleanup(self.assertEqual, network_attempts, [])
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(AGENT_SCHEMA)
        self.client = TestClient(
            app, base_url=ORIGIN, client=("127.0.0.1", 30001), follow_redirects=False
        )
        self.addCleanup(self.client.close)

    def login(self, employee="MOCK006", password=None, **extra):
        return self.client.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN},
            json={
                "id_no": employee,
                "password": self.password if password is None else password,
                **extra,
            },
        )

    def session_count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT count(*) FROM employee_login_sessions"
            ).fetchone()[0]

    def problem(self, response, status, code):
        self.assertEqual(
            (response.status_code, response.json().get("error_code")), (status, code)
        )

    def test_fourteen_employees_and_leading_zero_on_http_and_protected_data(self):
        expected = {
            "MOCK001": "EPI",
            "MOCK002": "EPI",
            "MOCK003": "PH",
            "MOCK004": "PH",
            "MOCK005": "ET",
            "MOCK006": "ET",
            "MOCK007": "TF",
            "MOCK008": "TF",
            "MOCK009": "DF",
            "MOCK010": "DF",
            "MOCK011": "WET",
            "MOCK012": "WET",
            "MOCK015": "CP",
            "MOCK016": "CP",
            "000042": "PH",
        }
        depts = sorted(set(expected.values()))
        Path(self.env["FAB_REPORT_DIRECTORY_PATH"]).write_text(
            json.dumps(
                {
                    "folders": [
                        {"id": d.lower(), "name": d, "access": {"owner": d}}
                        for d in depts
                    ],
                    "reports": [
                        {
                            "id": d.lower(),
                            "title": d,
                            "url": "/report",
                            "folder_id": d.lower(),
                        }
                        for d in depts
                    ],
                }
            )
        )
        for employee, dept in expected.items():
            with self.subTest(employee=employee):
                result = self.login(employee)
                self.assertEqual(result.status_code, 200)
                identity = {"id_no": employee, "main_department": dept}
                self.assertTrue(result.json()["display_name"])
                self.assertEqual(result.json(), {**identity, "display_name": result.json()["display_name"]})
                self.assertEqual(self.client.get("/api/auth/me").json(), identity)
                reports = self.client.get("/api/reports/directory").json()
                self.assertEqual([item["title"] for item in reports["reports"]], [dept])
        self.assertEqual(self.session_count(), 1)

    def test_refusals_are_distinct_and_do_not_create_a_session(self):
        for employee, pwd, status, code in [
            ("MOCK006", "wrong", 401, "EMPLOYEE_CREDENTIALS_INVALID"),
            ("NO_ACCOUNT", self.password, 401, "EMPLOYEE_CREDENTIALS_INVALID"),
            ("", self.password, 401, "EMPLOYEE_CREDENTIALS_INVALID"),
            ("MOCK006", "", 401, "EMPLOYEE_CREDENTIALS_INVALID"),
            ("MOCK013", self.password, 403, "EMPLOYEE_NOT_LISTED"),
            ("MOCK-BLANK", self.password, 403, "EMPLOYEE_DEPARTMENT_MISSING"),
            ("MOCK-CONFLICT", self.password, 403, "EMPLOYEE_DIRECTORY_CONFLICT"),
            ("MOCK014", self.password, 403, "EMPLOYEE_DEPARTMENT_CLOSED"),
        ]:
            with self.subTest(employee=employee):
                self.problem(self.login(employee, pwd), status, code)
        self.assertEqual(self.session_count(), 0)
        self.problem(
            self.client.get("/api/reports/directory"), 401, "EMPLOYEE_LOGIN_REQUIRED"
        )

    def test_display_name_is_optional_and_escaped_for_the_signed_in_employee(self):
        self.assertEqual(self.login("000042").status_code, 200)
        for name, label, expected_name in [
            ("  A & <B>  ", "A &amp; &lt;B&gt;（000042）", "A & <B>"),
            ("   ", "000042", None),
            (None, "000042", None),
        ]:
            with self.subTest(name=name), patch(
                "app.demo_data.employee_directory._DISPLAY_NAMES", {"000042": name}
            ):
                page = self.client.get("/")
                self.assertEqual(page.status_code, 200)
                self.assertIn(f'<span id="employeeIdentity">{label}</span>', page.text)
                profile = self.client.get("/api/auth/permissions").json()
                self.assertEqual((profile["display_name"], profile["main_department"]), (expected_name, "PH"))

    def test_unavailable_sources_do_not_issue_identity_from_a_password_or_personnel_row_alone(
        self,
    ):
        with (
            patch(
                "app.demo_data.employee_directory.verify_mock_credentials",
                side_effect=OSError(self.password),
            ),
            patch(
                "app.demo_data.employee_directory.mock_personnel_table",
                side_effect=AssertionError("unexpected personnel query"),
            ) as people,
        ):
            self.problem(self.login(), 503, "EMPLOYEE_AUTH_UNAVAILABLE")
            people.assert_not_called()
        with patch(
            "app.demo_data.employee_directory.mock_personnel_table",
            side_effect=OSError(self.password),
        ):
            self.problem(self.login(), 503, "PERSONNEL_UNAVAILABLE")
        self.assertEqual(self.session_count(), 0)

    def test_first_platform_owner_can_belong_to_a_closed_department(self):
        for target, password, status, code in (
            ("MOCK014", "incorrect", 401, "EMPLOYEE_CREDENTIALS_INVALID"),
            ("MOCK013", self.password, 403, "EMPLOYEE_NOT_LISTED"),
            ("MOCK-CONFLICT", self.password, 403, "EMPLOYEE_DIRECTORY_CONFLICT"),
            ("MOCK-BLANK", self.password, 403, "EMPLOYEE_DEPARTMENT_MISSING"),
        ):
            with self.subTest(target=target), patch.dict(os.environ, {"FAB_INITIAL_SUPER_ADMIN_ID_NO": target}):
                self.problem(self.login(target, password), status, code)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM employee_admin_roles").fetchone()[0], 0)
        with patch.dict(os.environ, {"FAB_INITIAL_SUPER_ADMIN_ID_NO": "MOCK014"}):
            self.problem(self.login("MOCK017"), 403, "EMPLOYEE_DEPARTMENT_CLOSED")
            signed = self.login("MOCK014")
            self.assertEqual(signed.status_code, 200)
            identity = {"id_no": "MOCK014", "main_department": "MFG"}
            self.assertEqual(signed.json(), {**identity, "display_name": "小满"})
            self.assertEqual(self.client.get("/api/auth/me").json(), identity)
            self.assertEqual(self.login("MOCK014").status_code, 200)
            permissions = self.client.get("/api/auth/permissions").json()
            self.assertEqual(permissions["management"]["role"], "super_admin")
            self.assertEqual(permissions["management"]["departments"], ["CP","DF","EPI","ET","PH","TF","WET"])
        with patch.dict(os.environ, {"FAB_INITIAL_SUPER_ADMIN_ID_NO": "MOCK018"}):
            self.problem(self.login("MOCK018"), 403, "EMPLOYEE_DEPARTMENT_CLOSED")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT actor, action, subject FROM employee_access_audit").fetchall(),
                             [("MOCK014", "bootstrap", "MOCK014")])

    def test_directory_uses_authenticated_string_and_readonly_named_bind(self):
        with patch(
            "app.demo_data.employee_directory.verify_mock_credentials",
            return_value="000042",
        ):
            self.assertEqual(
                self.login("MOCK006").json(),
                {"id_no": "000042", "main_department": "PH", "display_name": "黎安"},
            )
        with (
            mock_personnel_table() as connection,
            self.assertRaises(sqlite3.OperationalError),
        ):
            connection.execute("DELETE FROM employees")
        with self.assertRaises(ValueError):
            PersonnelQuery(mock_personnel_table, "employees where 1=1", "department")
        with self.assertRaisesRegex(LoginProblem, "EMPLOYEE_NOT_LISTED"):
            mock_employee_sources().department("000042' OR '1'='1")

    def test_forged_identity_shared_admin_and_cross_origin_writes_are_rejected(self):
        for name in ("X-User-ID", "X-Department", "X-Roles", "X-Tenant-ID"):
            self.problem(
                self.client.get("/api/reports/directory", headers={name: "fake"}),
                403,
                "CLIENT_IDENTITY_REJECTED",
            )
        for origin in (None, "http://other.invalid", "null"):
            headers = {"Origin": origin} if origin else {}
            self.problem(
                self.client.post(
                    "/api/auth/login",
                    headers=headers,
                    json={"id_no": "MOCK006", "password": self.password},
                ),
                403,
                "REQUEST_ORIGIN_REJECTED",
            )
        self.problem(
            self.login(main_department="WET", roles=["admin"]), 422, "VALIDATION_ERROR"
        )
        self.assertEqual(self.session_count(), 0)
        self.assertEqual(self.login().status_code, 200)
        self.problem(
            self.client.get("/api/auth/me", headers={"X-Modules": "WET"}),
            403,
            "CLIENT_IDENTITY_REJECTED",
        )
        self.problem(
            self.client.post(
                "/api/auth/logout", headers={"Origin": "https://elsewhere.invalid"}
            ),
            403,
            "REQUEST_ORIGIN_REJECTED",
        )
        with patch.dict(os.environ, {"FAB_ADMIN_API_TOKEN": self.password}):
            for path in ("/api/admin/overview", "/api/monitor/events"):
                self.problem(
                    self.client.get(
                        path, headers={"Authorization": f"Bearer {self.password}"}
                    ),
                    403,
                    "ADMIN_ACCESS_DENIED",
                )
        self.assertEqual(
            self.client.get("/api/auth/me").json()["main_department"], "ET"
        )

    def test_rotate_logout_replay_and_expire_at_exact_deadline(self):
        now = [1_000.0]
        store = EmployeeSessions(self.path, "p1", lambda: now[0])
        with patch("app.api.employee_login.EmployeeSessions", return_value=store):
            signed = self.login()
            for flag in ("HttpOnly", "SameSite=strict", "Path=/"):
                self.assertIn(flag, signed.headers["set-cookie"])
            first = self.client.cookies[COOKIE]
            self.assertEqual(self.login("MOCK011").status_code, 200)
            second = self.client.cookies[COOKIE]
            self.assertNotEqual(first, second)
            self.problem(
                self.client.get(
                    "/api/auth/me", headers={"Cookie": f"{COOKIE}={first}"}
                ),
                401,
                "EMPLOYEE_LOGIN_REQUIRED",
            )
            self.assertEqual(
                self.client.post(
                    "/api/auth/logout", headers={"Origin": ORIGIN}
                ).status_code,
                204,
            )
            self.assertEqual(self.session_count(), 0)
            self.problem(
                self.client.get(
                    "/api/auth/me", headers={"Cookie": f"{COOKIE}={second}"}
                ),
                401,
                "EMPLOYEE_LOGIN_REQUIRED",
            )
            self.login()
            now[0] += 8 * 3600
            self.problem(
                self.client.get("/api/auth/me"), 401, "EMPLOYEE_LOGIN_REQUIRED"
            )

    def test_cache_boundary_fails_closed_then_rechecks_transfer_and_closed_department(
        self,
    ):
        now = [1_000.0]
        store = EmployeeSessions(self.path, "p1", lambda: now[0])
        with patch("app.api.employee_login.EmployeeSessions", return_value=store):
            self.login()
            with patch(
                "app.demo_data.employee_directory.mock_personnel_table",
                side_effect=OSError(),
            ):
                now[0] += 299
                self.assertEqual(
                    self.client.get("/api/auth/me").json()["main_department"], "ET"
                )
                self.problem(self.login(), 503, "PERSONNEL_UNAVAILABLE")
                now[0] += 1
                self.problem(
                    self.client.get("/api/auth/me"), 503, "PERSONNEL_UNAVAILABLE"
                )
            with patch(
                "app.demo_data.employee_directory.EMPLOYEES",
                [("WET", "MOCK006", "MOCK012")],
            ):
                self.assertEqual(
                    self.client.get("/api/auth/me").json()["main_department"], "WET"
                )
            now[0] += 300
            with patch(
                "app.demo_data.employee_directory.EMPLOYEES",
                [("MFG", "MOCK006", "MOCK012")],
            ):
                self.problem(
                    self.client.get("/api/auth/me"), 403, "EMPLOYEE_DEPARTMENT_CLOSED"
                )
            self.problem(
                self.client.get("/api/auth/me"), 401, "EMPLOYEE_LOGIN_REQUIRED"
            )

    def test_concurrent_revocation_wins_over_directory_refresh(self):
        now = [1_000.0]
        store = EmployeeSessions(self.path, "p1", lambda: now[0])
        session = store.issue("MOCK006", "ET", now[0], "")
        now[0] += 300

        def revoke_during_lookup(_employee):
            EmployeeSessions(self.path, "p1").revoke(session)
            return "ET"

        with self.assertRaisesRegex(LoginProblem, "EMPLOYEE_LOGIN_REQUIRED"):
            store.resolve(session, revoke_during_lookup)
        self.assertEqual(self.session_count(), 0)

    def test_mock_directory_and_separate_duty_view_use_only_verified_home_and_id(self):
        path = self.path.with_name("duty.db")
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE jobs (ID_NO TEXT, DEPARTMENT TEXT, DUTY_ROLE TEXT);
                CREATE VIEW DUTY_ROLES AS SELECT ID_NO, DEPARTMENT, DUTY_ROLE FROM jobs;
                INSERT INTO jobs VALUES ('000042','PH','PE'), ('000042','ET','EE'),
                                        ('MOCK006','PH','EE'), ('MOCK006','ET','EE');
            """)
        with patch.dict(os.environ, {
            "FAB_MOCK_DUTY_DATABASE_PATH": str(path), "FAB_DUTY_CHECKLIST_SOURCE": "demo",
        }):
            with patch("app.demo_data.employee_directory.verify_mock_credentials", return_value="000042"):
                self.assertEqual(self.login("MOCK006").json(), {
                    "id_no": "000042", "main_department": "PH", "display_name": "黎安",
                })
            profile = self.client.get("/api/auth/permissions").json()
            self.assertEqual(profile["duty_roles"], ["PE"])
            self.assertEqual(profile["management"]["role"], "engineer")
            self.assertEqual(profile["support"], [])
            listing = "/api/reports/duty-checklist"
            data = self.client.get(listing).json()
            self.assertEqual(data["available_roles"], ["PE"])
            self.problem(self.client.get(listing + "?role=EE"), 403, "CAPABILITY_DENIED")
            detail = "/api/reports/duty-check?reference=" + data["checks"][0]["reference"]
            self.assertEqual(self.client.get(detail).json()["records"][0]["object"], "LOT-SHIFT-001")
            cookie = self.client.cookies[COOKIE]
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("DELETE FROM jobs WHERE ID_NO='000042' AND DEPARTMENT='PH'")
            for url in (listing, detail):
                result = self.client.get(url)
                self.problem(result, 403, "DUTY_ROLE_UNASSIGNED")
                self.assertNotIn("LOT-SHIFT-001", result.text)
            self.assertEqual(self.client.get("/api/auth/permissions").json()["duty_roles"], [])
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("DROP VIEW DUTY_ROLES")
            for url in (listing, detail):
                result = self.client.get(url)
                self.problem(result, 503, "DUTY_ROLE_UNAVAILABLE")
                self.assertNotIn("LOT-SHIFT-001", result.text)
                self.assertNotIn(str(path), result.text)
            self.assertIsNone(self.client.get("/api/auth/permissions").json()["duty_roles"])
            self.assertEqual(self.client.get("/api/auth/me").json()["id_no"], "000042")
            self.assertEqual(self.client.cookies[COOKIE], cookie)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE VIEW DUTY_ROLES AS SELECT * FROM jobs")
                db.execute("INSERT INTO jobs VALUES ('000042','PH','EE')")
            self.assertEqual(self.client.get(listing).json()["available_roles"], ["EE"])
            self.problem(self.client.get(detail), 403, "CAPABILITY_DENIED")
            self.assertEqual(self.client.cookies[COOKIE], cookie)

    def test_duty_source_is_read_only_and_rejects_untrusted_or_conflicting_rows(self):
        path = self.path.with_name("duties.db")
        with patch.dict(os.environ, {"FAB_MOCK_DUTY_DATABASE_PATH": str(path)}):
            self.assertEqual(self.login("MOCK003").status_code, 200)
            profile = "/api/auth/permissions"
            self.assertIsNone(self.client.get(profile).json()["duty_roles"])
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE DUTY_ROLES (ID_NO TEXT, DEPARTMENT TEXT, DUTY_ROLE TEXT)")
                db.execute("INSERT INTO DUTY_ROLES VALUES ('MOCK003','PH','admin')")
            self.assertIsNone(self.client.get(profile).json()["duty_roles"])
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE DUTY_ROLES SET DUTY_ROLE='PE'")
                db.execute("INSERT INTO DUTY_ROLES VALUES ('MOCK003','PH','EE')")
            self.assertIsNone(self.client.get(profile).json()["duty_roles"])
            self.assertEqual(self.client.get("/admin").status_code, 403)
            query = mock_employee_sources().shift_roles
            self.assertEqual(query("MOCK003' OR 1=1 --", "PH"), ())
            with query.connection_factory() as db, self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM DUTY_ROLES")

    def test_local_mode_is_explicit_and_cannot_replace_strict_or_remote_identity(self):
        for env in (
            {"FAB_REQUIRE_VERIFIED_IDENTITY": "true"},
            {"FAB_EMPLOYEE_LOGIN_MODE": "typo"},
        ):
            with self.subTest(env=env), patch.dict(os.environ, env):
                self.problem(self.login(), 503, "EMPLOYEE_LOGIN_CONFIGURATION")
        with patch.dict(os.environ, {"FAB_EMPLOYEE_LOGIN_MODE": "off"}):
            self.assertEqual(self.login().status_code, 404)
        remote = TestClient(app, base_url=ORIGIN, client=("192.0.2.8", 50100))
        self.addCleanup(remote.close)
        self.problem(remote.get("/login"), 403, "EMPLOYEE_MOCK_LOCAL_ONLY")
        self.problem(
            self.client.get("/login", headers={"Host": "nonlocal.example"}),
            403,
            "EMPLOYEE_MOCK_LOCAL_ONLY",
        )
        self.assertEqual(self.session_count(), 0)

    def test_https_cookie_and_explicit_logout_while_directory_is_offline(self):
        secure_origin = "https://127.0.0.1"
        client = TestClient(app, base_url=secure_origin, client=("127.0.0.1", 30101))
        self.addCleanup(client.close)
        issued = client.post(
            "/api/auth/login",
            headers={"Origin": secure_origin},
            json={"id_no": "MOCK006", "password": self.password},
        )
        self.assertEqual(issued.status_code, 200)
        self.assertIn("Secure", issued.headers["set-cookie"])
        with patch(
            "app.demo_data.employee_directory.mock_personnel_table",
            side_effect=OSError(),
        ):
            logout = client.post("/api/auth/logout", headers={"Origin": secure_origin})
        self.assertEqual(logout.status_code, 204)
        self.assertEqual(self.session_count(), 0)
        self.problem(client.get("/api/auth/me"), 401, "EMPLOYEE_LOGIN_REQUIRED")

    def test_real_full_audit_and_state_never_store_password_or_cookie(self):
        target = self.path.with_name("p1-audit.jsonl")
        logger = logging.Logger("p1-audit")
        handler = logging.FileHandler(target, encoding="utf-8")
        self.addCleanup(handler.close)
        logger.addHandler(handler)
        expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        with (
            patch.object(audit, "_logger", logger),
            patch.dict(
                os.environ,
                {
                    "AGENT_LOG_CONTENT": "full",
                    "AGENT_LOG_FULL_TEST_MODE": "true",
                    "AGENT_LOG_FULL_EXPIRES_AT": expiry,
                },
            ),
        ):
            self.assertEqual(audit.log_content_policy()["effective_mode"], "full")
            self.login()
            cookie = self.client.cookies[COOKIE]
            self.client.get("/api/auth/me")
            self.client.get("/api/version")
            self.client.post(
                "/api/auth/login",
                content=self.password,
                headers={"Origin": ORIGIN, "Content-Type": "application/json"},
            )
        log = target.read_text(encoding="utf-8")
        self.assertIn("api_request_finished", log)
        self.assertIn('"user_id":"MOCK006"', log)
        for secret in (self.password, cookie):
            self.assertNotIn(secret, log)
            self.assertNotIn(secret.encode(), self.path.read_bytes())
