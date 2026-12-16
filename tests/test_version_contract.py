from __future__ import annotations

import re
import unittest
from pathlib import Path

from app.core.settings import APP_VERSION, PROJECT_DIR
from app.main import render_versioned_page


class VersionContractTests(unittest.TestCase):
    def test_core_settings_preserves_project_resource_anchor(self):
        self.assertEqual(PROJECT_DIR, Path(__file__).resolve().parents[1])
        self.assertTrue((PROJECT_DIR / "data").is_dir())

    def test_current_build_version_is_bumped_for_deploy012(self):
        self.assertEqual(APP_VERSION, "20260820-2")

    def test_board_and_images_replace_personal_upload(self):
        html = (Path(__file__).parents[1] / "frontend" / "static" / "index.html").read_text(encoding="utf-8")

        self.assertNotIn('id="knowledgeUploadFile"', html)
        self.assertIn('id="chatImageFiles"', html)
        self.assertIn('id="openSharedUpload"', html)
        self.assertIn('/static/app/shift/board.js?v=__APP_VERSION__', html)
        self.assertNotIn('/static/personal_', html)
        self.assertIn('/static/thinking_control.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/knowledge/controller.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/model/controller.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/dashboard/controller.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/chat/presenter.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/sessions/controller.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/chat/controller.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/layout/controller.js?v=__APP_VERSION__', html)
        self.assertIn('/static/app/bootstrap.js?v=__APP_VERSION__', html)
        self.assertRegex(html, r'<select id="thinkingEffort"[^>]*>\s*<option value="off">')
        self.assertNotIn('id="personalKnowledgeMetadataDialog"', html)
        root = Path(__file__).parents[1] / "frontend" / "static"
        script = (root / "app.js").read_text(encoding="utf-8")
        layout_controller = (root / "app" / "layout" / "controller.js").read_text(encoding="utf-8")
        bootstrap = (root / "app" / "bootstrap.js").read_text(encoding="utf-8")
        knowledge_controller = (root / "app" / "knowledge" / "controller.js").read_text(encoding="utf-8")
        self.assertIn('FabKnowledgeController.createKnowledgeController', script)
        self.assertIn('FabLayoutController.createLayoutController', script)
        self.assertIn('FabAppBootstrap.createBootstrap', script)
        self.assertIn('function showView', layout_controller)
        self.assertIn('async function init', bootstrap)
        self.assertNotIn('personalKnowledgeAdd', script)
        self.assertNotIn('personalKnowledgeAdd', knowledge_controller)
        self.assertNotIn('data-open-knowledge-upload', knowledge_controller)

    def test_rendered_pages_share_the_active_build_version(self):
        for page in ("index", "admin"):
            with self.subTest(page=page):
                response = render_versioned_page(page)
                html = response.body.decode("utf-8")
                resource_versions = re.findall(r'(?:href|src)="/static/[^"?]+\?v=([^"&]+)"', html)
                self.assertEqual(response.headers["cache-control"], "no-cache, no-store, must-revalidate")
                self.assertIn(f'<meta name="app-version" content="{APP_VERSION}">', html)
                self.assertTrue(resource_versions)
                self.assertTrue(all(version == APP_VERSION for version in resource_versions))
                self.assertNotIn("__APP_VERSION__", html)

    def test_admin_compatibility_contract(self):
        root = Path(__file__).parents[1] / "frontend" / "static"
        html = (root / "admin.html").read_text(encoding="utf-8")
        script = (root / "admin.js").read_text(encoding="utf-8")
        self.assertIn('id="editCapabilitiesDialog"', html)
        self.assertIn("能力探针仅在主动执行时联网", html)
        self.assertIn('data-action="compatibility"', script)
        self.assertIn('data-action="capabilities"', script)
        self.assertIn("/compatibility-check", script)
        self.assertIn("/capabilities", script)
        self.assertNotIn("正在执行兼容性检查", script)
        self.assertIn("能力探针通过", script)
        self.assertIn("探针中…", script)
        self.assertIn("能力探针失败：", script)
        self.assertIn("compatibility-details", script)
