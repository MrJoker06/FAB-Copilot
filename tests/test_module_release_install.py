"""Fresh-environment acceptance tests for the delivery-only installer."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "scripts" / "verify_module_release.py"
spec = importlib.util.spec_from_file_location("verify_module_release", VERIFY)
assert spec and spec.loader
verify_module_release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_module_release)


class ModuleReleaseInstallTests(unittest.TestCase):
    def test_delivered_demo_reports_results_and_requires_explicit_model_wheels(self):
        from scripts import module_release

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            delivery = root / "delivery"
            release = module_release.build(delivery, build_id="module-demo-test")
            command = [
                sys.executable,
                "-I",
                "-X",
                "utf8",
                str(delivery / "verify_module_release.py"),
                "--delivery",
                str(delivery),
            ]
            for profile, expected_exit in (
                ("memory_context", 0),
                ("model_transport", 2),
            ):
                report_path = root / f"{profile}.json"
                work = root / profile
                result = subprocess.run(
                    [
                        *command,
                        "--demo",
                        profile,
                        "--work-dir",
                        str(work),
                        "--report",
                        str(report_path),
                    ],
                    cwd=root,
                    capture_output=True,
                    encoding="utf-8",
                    check=False,
                )
                self.assertEqual(
                    result.returncode, expected_exit, result.stdout + result.stderr
                )
                report = json.loads(report_path.read_text(encoding="utf-8"))
                self.assertEqual(report, json.loads(result.stdout))
                self.assertEqual(report["module_id"], profile)
                self.assertEqual(report["release"]["build_id"], release["build_id"])
                if expected_exit:
                    self.assertEqual(report["status"], "NOTRUN")
                    self.assertEqual(report["reason"], "offline_wheelhouse_required")
                    self.assertFalse(work.exists())
                else:
                    self.assertEqual(report["status"], "PASS")
                    self.assertEqual(report["network_calls"], 0)
                    self.assertIn(
                        "app/memory_system/context/history.py",
                        report["installed_imports"],
                    )
                    self.assertTrue(
                        set(report["installed_imports"])
                        <= set(release["profiles"][profile]["source_files"])
                    )
                    self.assertEqual(
                        report["cases"][0]["result"]["history"],
                        [
                            {
                                "role": "assistant",
                                "content": "[message_id=3] CMP-02 报警 3 次",
                            }
                        ],
                    )
                    self.assertEqual(report["cases"][1]["result"]["history"], [])

    def test_delivery_copy_installs_real_tools_and_skill_in_isolated_venv(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            delivery = root / "delivery"
            # The builder itself is the normal release entrypoint.  Importing it
            # here avoids a checkout-derived installer in the acceptance phase.
            sys.path.insert(0, str(ROOT / "scripts"))
            import module_release

            module_release.build(delivery, build_id="fresh-install-test")
            with self.assertRaisesRegex(ValueError, "outside delivery"):
                verify_module_release.verify(delivery, delivery / "recursive", None)
            self.assertFalse((delivery / "recursive").exists())
            report = verify_module_release.verify(delivery, root / "work", None)
            self.assertEqual(
                report["profiles"]["tool_sources+skill_release"]["status"],
                "PASS",
                report,
            )
            self.assertEqual(
                report["profiles"]["model_transport"]["status"], "NOTRUN", report
            )

    def test_model_transport_uses_explicit_offline_wheelhouse_when_available(
        self,
    ) -> None:
        wheelhouse = ROOT / "runtime" / "quality" / "mod-024-20261110-r1" / "wheelhouse"
        if not wheelhouse.is_dir():
            self.skipTest("MOD-024 offline wheelhouse is intentionally local evidence")
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            sys.path.insert(0, str(ROOT / "scripts"))
            import module_release

            delivery = root / "delivery"
            module_release.build(delivery, build_id="offline-model-test")
            report = verify_module_release.verify(delivery, root / "work", wheelhouse)
            self.assertEqual(
                report["profiles"]["model_transport"]["status"],
                "PASS",
                json.dumps(report, indent=2),
            )


if __name__ == "__main__":
    unittest.main()
