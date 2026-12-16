"""Standalone recovery service tests.  No FAB application or business storage is used."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

import fab_recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "recovery"
        self.password = "synthetic-recovery-password"
        fab_recovery.initialize(self.directory, self.password)
        self.server = fab_recovery.start_server(self.directory)
        self.addCleanup(self.server.close)
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def test_cold_launcher_with_no_app_and_unavailable_directory_and_database(self):
        root = self.directory.parent
        for filename in ("run.py", "fab_recovery.py"):
            shutil.copy2(Path(fab_recovery.__file__).parent / filename, root)
        database = root / "unavailable.db"
        database.mkdir()
        env = {key:value for key,value in os.environ.items()
               if key.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "HOME", "TMP", "TEMP"}}
        env.update(FAB_PROJECT_ENV_FILE=str(root / "missing"), FAB_WORKSPACE_ENV_FILE=str(root / "missing"),
                   FAB_EMPLOYEE_LOGIN_MODE="verified", FAB_EMPLOYEE_PROVIDER="ldap",
                   FAB_LDAP_URI="ldaps://127.0.0.1:1", FAB_AGENT_DATABASE_PATH=str(database),
                   PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        with subprocess.Popen(
            [sys.executable, "-S", "-u", "run.py", "--recovery", "--recovery-dir", str(self.directory)],
            cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
        ) as process:
            try:
                process.stdout.readline()
                url = process.stdout.readline().strip()
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                server = url.split("/launch?")[0]
                self.opener.open(url, timeout=3).close()
                self.opener.open(Request(server + "/login", data=urlencode({"password":self.password}).encode(),
                                         headers={"Origin":server}), timeout=3).close()
                with self.opener.open(server + "/health", timeout=3) as response:
                    self.assertEqual(json.load(response)["business_data"], "unavailable")
                for path in ("/api/admin/models", "/api/admin/employees", "/api/reports/dashboard"):
                    with self.assertRaises(HTTPError):
                        self.opener.open(server + path, timeout=3)
                self.assertEqual(list(database.iterdir()), [])
            finally:
                process.terminate()
                process.wait(timeout=6)

    def request(self, path, *, data=None, headers=None):
        request = Request(self.server.url + path, data=data, headers=headers or {})
        return self.opener.open(request, timeout=3)

    def launch_page(self):
        ticket = self.server.state.create_launch()
        return self.request("/launch?" + urlencode({"ticket": ticket}))

    def login(self, password=None):
        self.launch_page()
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        return self.request(
            "/login",
            data=urlencode({"password": self.password if password is None else password}).encode(),
            headers=headers,
        )

    def test_launch_is_single_use_and_password_is_required_for_health(self):
        ticket = self.server.state.create_launch()
        response = self.request("/launch?" + urlencode({"ticket": ticket}))
        self.assertEqual(response.geturl(), self.server.url + "/login")
        self.assertIn("密码", response.read().decode("utf-8"))
        with self.assertRaises(HTTPError) as raised:
            self.request("/health")
        self.assertEqual(raised.exception.code, 401)
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        response = self.request("/login", data=urlencode({"password": self.password}).encode(), headers=headers)
        self.assertEqual(response.geturl(), self.server.url + "/")
        self.assertIn(b"recovery-console", self.request("/health").read())
        with self.assertRaises(HTTPError) as raised:
            self.request("/launch?" + urlencode({"ticket": ticket}))
        self.assertEqual(raised.exception.code, 410)

    def test_rejects_proxy_headers_bad_host_and_uninitialized_console(self):
        self.login()
        for headers in ({"Host": "outside.invalid"}, {"X-Forwarded-For": "127.0.0.1"}):
            with self.assertRaises(HTTPError) as raised:
                self.request("/health", headers=headers)
            self.assertEqual(raised.exception.code, 403)
        fresh = self.directory.parent / "fresh"
        with self.assertRaises(fab_recovery.RecoveryError):
            fab_recovery.start_server(fresh)

    def test_expired_session_cannot_open_diagnostics(self):
        now = [1000.0]
        self.server.state.clock = lambda: now[0]
        self.login()
        now[0] += 899
        self.assertEqual(self.request("/diagnostics").status, 200)
        now[0] += 1
        with self.assertRaises(HTTPError) as response:
            self.request("/diagnostics")
        self.assertEqual(response.exception.code, 401)

    def test_password_change_needs_session_origin_current_password_and_lockout(self):
        self.login()
        data = urlencode({"current": self.password, "new": "new-synthetic-password"}).encode()
        with self.assertRaises(HTTPError) as raised:
            self.request("/password", data=data)
        self.assertEqual(raised.exception.code, 403)
        bad = urlencode({"current": "wrong", "new": "new-synthetic-password"}).encode()
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        for _ in range(5):
            with self.assertRaises(HTTPError):
                self.request("/password", data=bad, headers=headers)
        with self.assertRaises(HTTPError) as raised:
            self.request("/password", data=data, headers=headers)
        self.assertEqual(raised.exception.code, 400)
        self.assertTrue(fab_recovery.verify_password(self.directory, self.password))

    def test_password_change_rotates_credential_and_ends_recovery_sessions(self):
        self.login()
        new_password = "new-synthetic-password"
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        response = self.request(
            "/password",
            data=urlencode({"current": self.password, "new": new_password}).encode(),
            headers=headers,
        )
        self.assertIn("已更新", response.read().decode("utf-8"))
        self.assertFalse(fab_recovery.verify_password(self.directory, self.password))
        self.assertTrue(fab_recovery.verify_password(self.directory, new_password))
        with self.assertRaises(HTTPError) as raised:
            self.request("/health")
        self.assertEqual(raised.exception.code, 401)

    def test_logout_revokes_server_session(self):
        self.login()
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        # urllib follows the deliberately unauthenticated redirect target.
        with self.assertRaises(HTTPError) as raised:
            self.request("/logout", data=b"", headers=headers)
        self.assertEqual(raised.exception.code, 401)
        with self.assertRaises(HTTPError) as raised:
            self.request("/health")
        self.assertEqual(raised.exception.code, 401)

    def test_wrong_password_is_rejected_and_diagnostics_are_local_only(self):
        self.launch_page()
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        with self.assertRaises(HTTPError) as raised:
            self.request("/login", data=urlencode({"password": "incorrect"}).encode(), headers=headers)
        self.assertEqual(raised.exception.code, 401)
        self.login()
        body = self.request("/health").read().decode("utf-8")
        self.assertIn('"normal_fab": "unprobed"', body)
        self.assertIn('"business_data": "unavailable"', body)
        self.assertNotIn("password", body.lower())

    def test_login_is_rate_limited_after_five_failures(self):
        self.launch_page()
        headers = {"Origin": self.server.url, "Content-Type": "application/x-www-form-urlencoded"}
        for _ in range(5):
            with self.assertRaises(HTTPError) as raised:
                self.request("/login", data=urlencode({"password": "incorrect"}).encode(), headers=headers)
            self.assertEqual(raised.exception.code, 401)
        with self.assertRaises(HTTPError) as raised:
            self.request("/login", data=urlencode({"password": self.password}).encode(), headers=headers)
        self.assertEqual(raised.exception.code, 401)

    def test_rejects_invalid_request_length(self):
        connection = HTTPConnection("127.0.0.1", self.server.httpd.server_port, timeout=3)
        connection.putrequest("POST", "/login", skip_host=True)
        connection.putheader("Host", f"127.0.0.1:{self.server.httpd.server_port}")
        connection.putheader("Origin", self.server.url)
        connection.putheader("Content-Length", "-1")
        connection.endheaders()
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        connection.close()

    def test_main_refuses_recovery_without_initialized_account(self):
        self.assertEqual(fab_recovery.main(["--recovery", "--recovery-dir", str(self.directory.parent / "absent")]), 2)


if __name__ == "__main__":
    unittest.main()
