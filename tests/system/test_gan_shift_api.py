"""Exercise the real page/report/chat/history contracts with synthetic business stores."""

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.system.support import isolated_system_environment

isolated_system_environment()

from fastapi.testclient import TestClient

from app.core.identity import VERIFIED_IDENTITY_SCOPE_KEY
from app.core.identity_contracts import IdentityClaims
from app.core.settings import get_settings
from app.demo_data.gan_history import FILES, build
from app.main import app


class GanChecklistHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        build(root, 30, date(2026, 12, 11))
        cls.tenant = get_settings().enterprise_default_tenant_id
        cls.settings = SimpleNamespace(
            enterprise_data_provider="synthetic",
            enterprise_default_tenant_id=cls.tenant,
            manufacturing_database_path=root / FILES["main"],
            equipment_database_path=root / FILES["equipment"],
        )

    def test_shift_report_both_chat_modes_and_revoked_history(self):
        departments = ("PH",)

        async def verified(scope, receive, send):
            if scope["type"] == "http":
                scope[VERIFIED_IDENTITY_SCOPE_KEY] = IdentityClaims(
                    self.tenant,
                    "synthetic-duty-reader",
                    ("analyst", "PE"),
                    "verified",
                    modules=departments,
                )
            await app(scope, receive, send)

        with (
            patch.dict(
                os.environ,
                {
                    "FAB_DUTY_CHECKLIST_SOURCE": "gan",
                    "FAB_REQUIRE_VERIFIED_IDENTITY": "true",
                },
            ),
            patch("app.demo_data.gan_shift.get_settings", return_value=self.settings),
            patch(
                "app.main.run_agent",
                side_effect=AssertionError("unexpected model call"),
            ),
            TestClient(verified) as client,
        ):

            def read(at):
                res = client.get(
                    "/api/reports/duty-checklist",
                    params={
                        "work_date": "2026-12-11",
                        "role": "PE",
                        "shift": "night",
                        "as_of": f"2026-12-11T{at}:00+08:00",
                    },
                )
                self.assertEqual(res.status_code, 200, res.text)
                self.assertIn("no-store", res.headers["Cache-Control"])
                return next(x for x in res.json()["checks"] if x["id"] == "lots")

            self.assertEqual(read("21:00")["records"], [])
            item = read("22:00")
            ref = item["reference"]
            target = "GN-261211-04"
            self.assertIn(target, str(item["records"]))
            detail = client.get("/api/reports/duty-check", params={"reference": ref})
            self.assertIn("no-store", detail.headers["Cache-Control"])
            self.assertEqual(detail.json(), item)
            for path in ("/api/chat", "/api/chat/stream"):
                response = client.post(
                    path, json={"message": "请说明这条开班记录", "duty_check_ref": ref}
                )
                self.assertEqual(response.status_code, 200, response.text)
                result = (
                    json.loads(response.text.splitlines()[-1])["result"]
                    if path.endswith("stream")
                    else response.json()
                )
                self.assertEqual(result["mode"], "duty_checklist")
                self.assertIn(target, result["answer"])
                self.assertIn("未见放行", result["answer"])
                session = "/api/sessions/" + result["session_id"]
                self.assertIn(target, client.get(session).text)
            departments = ("WET",)
            for path in ("/api/chat", "/api/chat/stream"):
                response = client.post(
                    path, json={"message": "继续", "duty_check_ref": ref}
                )
                self.assertEqual(response.status_code, 403, response.text)
                self.assertNotIn(target, response.text)
            self.assertEqual(
                client.get(
                    "/api/reports/duty-check", params={"reference": ref}
                ).status_code,
                403,
            )
            self.assertNotIn(target, client.get(session).text)
