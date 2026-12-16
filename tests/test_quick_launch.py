"""Isolation guarantees for the local quick-start launcher."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app.demo_data.preview import PREVIEW_EMPLOYEE_ID, preview_employee_sources
from app.persistence.employee_sessions import _token_key
from fab_isolated import isolated_environment
from quick_start import _instance_path, _require_available_loopback_port


class QuickLaunchTests(unittest.TestCase):
    def test_preview_ticket_is_one_time_and_cannot_select_another_identity(self):
        sources = preview_employee_sources("t" * 40, time.time() + 60)
        self.assertEqual(sources.authenticate(PREVIEW_EMPLOYEE_ID, "t" * 40), PREVIEW_EMPLOYEE_ID)
        self.assertEqual(sources.duty_roles(PREVIEW_EMPLOYEE_ID, "MFG"), ("PE", "EE"))
        with self.assertRaisesRegex(Exception, "EMPLOYEE_CREDENTIALS_INVALID"):
            sources.authenticate(PREVIEW_EMPLOYEE_ID, "t" * 40)
        other = preview_employee_sources("u" * 40, time.time() + 60)
        with self.assertRaisesRegex(Exception, "EMPLOYEE_CREDENTIALS_INVALID"):
            other.authenticate("MOCK003", "u" * 40)

    def test_preview_ticket_expiry_blocks_login(self):
        with self.assertRaisesRegex(ValueError, "expired"):
            preview_employee_sources("t" * 40, time.time() - 1)


    def test_isolated_environment_drops_credentials_and_keeps_all_state_under_instance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            root.mkdir()
            instance = Path(temporary) / "preview"
            inherited = {
                "DEEPSEEK_API_KEY": "must-not-leak",
                "FAB_MODEL_API_KEY": "must-not-leak",
                "FAB_DATABASE_PATH": "outside.db",
                "FAB_WORKSPACE_ENV_FILE": "outside.env",
            }
            with patch.dict(os.environ, inherited, clear=False):
                environment = isolated_environment(root, instance, mode="preview")
            self.assertNotIn("DEEPSEEK_API_KEY", environment)
            self.assertEqual(environment["FAB_MODEL_API_KEY"], "")
            self.assertEqual(environment["FAB_ISOLATED_MODE"], "preview")
            self.assertEqual(Path(environment["FAB_DATABASE_PATH"]).parent, instance / "data")
            self.assertEqual(Path(environment["FAB_AGENT_DATABASE_PATH"]).parent, instance / "state")
            self.assertEqual(Path(environment["FAB_PROJECT_ENV_FILE"]).parent, instance / "config")
            self.assertFalse(Path(environment["FAB_PROJECT_ENV_FILE"]).exists())
            self.assertEqual(environment["FAB_MODEL_BASE_URL"], "http://127.0.0.1:9")

    def test_isolated_environment_rejects_regular_or_source_overlapping_modes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "source"
            root.mkdir()
            with self.assertRaisesRegex(ValueError, "isolated mode"):
                isolated_environment(root, Path(temporary) / "preview", mode="normal")
            with self.assertRaisesRegex(ValueError, "must not overlap"):
                isolated_environment(root, root, mode="preview")

    def test_launcher_rejects_a_previously_bound_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            with self.assertRaisesRegex(RuntimeError, "already in use"):
                _require_available_loopback_port(listener.getsockname()[1])

    def test_preview_blocks_outbound_even_to_a_configured_loopback_directory(self):
        # Audit hooks last for the process lifetime. Exercise the guard in a child.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            child = subprocess.run(
                [sys.executable, "-c", """
import socket, sys
from app.demo_data.isolated_network import restrict_outbound
restrict_outbound()
endpoint = ("127.0.0.1", int(sys.argv[1]))
with socket.socket() as client:
    for action in (lambda: socket.getaddrinfo(*endpoint), lambda: client.connect(endpoint)):
        try:
            action()
        except PermissionError:
            continue
        raise AssertionError("outbound request was allowed")
""", str(port)],
                cwd=Path(__file__).resolve().parents[1],
                env=dict(os.environ, FAB_ISOLATED_MODE="preview", FAB_LDAP_URI=f"ldaps://127.0.0.1:{port}"),
                capture_output=True, timeout=10, check=False,
            )
            self.assertEqual(child.returncode, 0, child.stderr)

    def test_new_preview_realm_cannot_reuse_retained_session_data(self):
        token = "a" * 43
        self.assertNotEqual(
            _token_key(token, "preview:first:"),
            _token_key(token, "preview:second:"),
        )

    def test_keep_data_only_reopens_an_explicit_preview_instance(self):
        with tempfile.TemporaryDirectory() as root, patch("quick_start.PROJECT", Path(root).resolve()):
            first = _instance_path(True, 8860)
            self.assertEqual(_instance_path(True, 8860), first)
            sibling = first.parent / "kept-8861"
            sibling.mkdir()
            with self.assertRaises(RuntimeError):
                _instance_path(True, 8861)
            self.assertEqual(list(sibling.iterdir()), [])
