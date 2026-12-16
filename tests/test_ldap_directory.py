"""Offline Python client checks. No directory listener, TLS handshake or company settings."""

import importlib.util
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.employee_directory import LoginProblem, verified_sources


@unittest.skipUnless(importlib.util.find_spec("ldap3"), "requires the optional LDAPS client")
class LdapDirectoryTests(unittest.TestCase):
    def test_verified_identity_and_directory_failure(self):
        import ldap3

        base = "dc=example,dc=invalid"
        reader = f"cn=reader,{base}"
        reader_secret, password = secrets.token_urlsafe(), secrets.token_urlsafe()

        def offline_connection(server, **kwargs):
            connection = ldap3.Connection(server, client_strategy=ldap3.MOCK_SYNC, **kwargs)
            add = connection.strategy.add_entry
            add(base, {"objectClass": "domain"})
            add(reader, {"userPassword": reader_secret})
            add(f"uid=ph.pe,{base}", {
                "uid": "ph.pe", "employeeNumber": "000042", "displayName": "Mock PH PE",
                "ou": "PH", "title": "PE", "userPassword": password,
            })
            return connection

        verified_sources.cache_clear()
        self.addCleanup(verified_sources.cache_clear)
        with tempfile.TemporaryDirectory() as folder:
            ca = Path(folder) / "unused.pem"
            ca.touch()
            env = {
                "FAB_LDAP_URI": "ldaps://127.0.0.1", "FAB_LDAP_CA_FILE": str(ca),
                "FAB_LDAP_BASE_DN": base, "FAB_LDAP_BIND_DN": reader,
                "FAB_LDAP_BIND_PASSWORD": reader_secret, "FAB_LDAP_DUTY_ATTRIBUTE": "title",
            }
            with (patch.dict(os.environ, env, clear=True),
                  patch("app.core.ldap_directory.Connection", side_effect=offline_connection) as connect):
                source = verified_sources("ldap")
                employee = source.authenticate("ph.pe", password)
                self.assertEqual(employee, "000042")
                self.assertEqual(source.department(employee), "PH")
                self.assertEqual(source.display_name(employee), "Mock PH PE")
                self.assertEqual(source.duty_roles(employee, "PH"), ("PE",))
                self.assertIsNone(source.duty_roles(employee, "ET"))
                with self.assertRaises(LoginProblem) as denied:
                    source.authenticate("ph.pe", reader_secret)
                self.assertEqual(denied.exception.status, 401)

                connect.side_effect = ConnectionError("offline")
                with self.assertRaises(LoginProblem) as unavailable:
                    source.authenticate("ph.pe", password)
                self.assertEqual(unavailable.exception.status, 503)
                self.assertIsNone(source.duty_roles(employee, "PH"))
                verified_sources.cache_clear()
                with self.assertRaises(LoginProblem) as startup:
                    verified_sources("ldap")
                self.assertEqual(startup.exception.status, 503)
