"""Opt-in protocol acceptance. Never use an inherited directory or credential."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.ldap_test import ROOT, application_env
from scripts.ldap_test_directory import create_directory, start_directory


@unittest.skipUnless(os.getenv("FAB_TEST_LDAPS") == "1", "requires local developer LDAPS harness")
class DirectoryTransportTests(unittest.TestCase):
    def test_authentication_and_network_failure(self):
        from app.core.employee_directory import LoginProblem, verified_sources

        scratch = ROOT / "runtime" / "quality"
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            folder = Path(tmp)
            other = create_directory(folder / "unrelated")
            with start_directory(folder / "directory") as service:
                env = application_env(folder, service.environment)
                from run import _web_transport
                with patch.dict(os.environ, env, clear=True):
                    with self.assertRaises(ValueError):
                        _web_transport("0.0.0.0")
                    os.environ.update(FAB_HTTPS_CERT_FILE=str(service.directory / "server.pem"),
                                      FAB_HTTPS_KEY_FILE=str(service.directory / "server.key"))
                    self.assertIn("--ssl-certfile", _web_transport("0.0.0.0"))
                accounts = json.loads((service.directory / "accounts.json").read_text("utf-8"))
                wrong_ca = dict(env, FAB_LDAP_CA_FILE=str(other / "ca.pem"))
                self.assert_closed(wrong_ca)
                with patch.dict(os.environ, env, clear=True):
                    verified_sources.cache_clear()
                    self.addCleanup(verified_sources.cache_clear)
                    source = verified_sources("ldap")
                    self.assertEqual(source.authenticate("ph.pe", accounts["ph.pe"]), "000042")
                    self.assertEqual(source.department("000042"), "PH")
                    self.assertEqual(source.display_name("000042"), "Mock PH PE")
                    self.assertEqual(source.duty_roles("000042", "PH"), ("PE",))
                    self.assertEqual(source.duty_roles("000043", "PH"), ("EE",))
                    self.assertEqual(source.duty_roles("000046", "MFG"), ())
                    with self.assertRaises(LoginProblem) as rejected:
                        source.authenticate("ph.pe", accounts["ph.ee"])
                    self.assertEqual(rejected.exception.status, 401)
                    service.close()
                    with self.assertRaises(LoginProblem) as unavailable:
                        source.authenticate("ph.pe", accounts["ph.pe"])
                    self.assertEqual(unavailable.exception.status, 503)
                    self.assertIsNone(source.duty_roles("000042", "PH"))
                self.assert_closed(env)

    def assert_closed(self, env):
        result = subprocess.run(
            [sys.executable, "run.py", "--source-mode", "worktree", "--port", "18897"],
            cwd=ROOT, env=env, capture_output=True, check=False, timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Authentication unavailable", result.stderr)
        self.assertNotIn(env["FAB_LDAP_BIND_PASSWORD"].encode(), result.stderr + result.stdout)
        self.assertFalse(any(Path(env["FAB_INSTANCE_ROOT"]).rglob("*.db")))
        self.assertFalse(any(Path(env["FAB_INSTANCE_ROOT"]).rglob("*.json")))
