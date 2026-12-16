from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.routing import APIRoute

import app.main as main
from app.api.routers import (
    admin,
    chat,
    enterprise,
    knowledge,
    models,
    monitor,
    reports,
    sessions,
    system,
)


class ApiRouterBoundaryTests(unittest.TestCase):
    def test_domain_modules_and_main_handler_aliases_are_registered(self):
        modules = (
            system,
            enterprise,
            reports,
            models,
            admin,
            chat,
            knowledge,
            sessions,
            monitor,
        )
        self.assertTrue(all(hasattr(module, "create_router") for module in modules))
        routes = [route for route in main.app.routes if isinstance(route, APIRoute)]
        self.assertEqual(
            len({(route.path, tuple(sorted(route.methods or ()))) for route in routes}),
            len(routes),
        )
        self.assertIs(
            main.dashboard,
            next(
                route.endpoint
                for route in routes
                if route.path == "/api/reports/dashboard"
            ),
        )
        self.assertNotIn("/api/knowledge/personal/jobs/events", {route.path for route in routes})
        expected_modules = {
            "/api/health": "app.api.routers.system",
            "/api/enterprise/context": "app.api.routers.enterprise",
            "/api/reports/dashboard": "app.api.routers.reports",
            "/api/settings/model": "app.api.routers.models",
            "/api/admin/overview": "app.api.routers.admin",
            "/api/knowledge/documents": "app.api.routers.knowledge",
            "/api/chat": "app.api.routers.chat",
            "/api/sessions": "app.api.routers.sessions",
            "/api/monitor/summary": "app.api.routers.monitor",
        }
        for path, module_name in expected_modules.items():
            endpoint = next(route.endpoint for route in routes if route.path == path)
            self.assertEqual(endpoint.__module__, module_name)

        expected_exports = {
            "_system_routes": {
                "render_versioned_page",
                "index",
                "admin_index",
                "health",
                "version",
            },
            "_enterprise_routes": {
                "enterprise_context",
                "_enterprise_page",
                "enterprise_manifest",
                "enterprise_summary",
                "enterprise_lots",
                "enterprise_process_runs",
                "enterprise_sensor_events",
            },
            "_model_routes": {"get_model_config", "set_model_config"},
            "_admin_routes": {
                "_compatibility_failure_report",
                "admin_overview",
                "admin_models",
                "admin_publish_model",
                "admin_update_model_status",
                "admin_update_model_capabilities",
                "admin_check_model_compatibility",
                "admin_delete_model",
                "admin_set_model_credential",
                "admin_clear_model_credential",
            },
            "_report_routes": {"dashboard", "capability"},
            "_knowledge_routes": {
                "knowledge_documents",
                "knowledge_document",
                "historical_cases",
                "historical_case",
                "rag_search",
            },
            "_session_routes": {
                "start_session",
                "session_list",
                "update_session",
                "delete_session",
                "restore_archived_session",
                "permanently_delete_session",
                "bulk_delete_sessions",
                "read_session",
                "read_agent_run_audit",
            },
            "_chat_routes": {"chat", "chat_stream"},
            "_monitor_routes": {
                "record_stream_telemetry",
                "monitor_summary",
                "monitor_events",
            },
        }
        for bundle_name, expected_keys in expected_exports.items():
            self.assertEqual(set(getattr(main, bundle_name).exports), expected_keys)
        paths = [route.path for route in routes]
        self.assertIn("/api/knowledge/personal/{retired_path:path}", paths)
        self.assertIn("/api/knowledge/jobs/{job_id}", paths)
        self.assertLess(
            paths.index("/api/sessions/bulk-delete"),
            paths.index("/api/sessions/{session_id}"),
        )

    def test_runtime_patches_flow_through_extracted_handlers(self):
        with patch.object(
            main, "report_bundle", return_value={"ok": True}
        ) as report_bundle:
            self.assertEqual(main.dashboard(), {"ok": True})
            report_bundle.assert_called_once_with(None, None)
        with patch.object(
            main, "read_events", return_value=[{"event": "first"}, {"event": "last"}]
        ):
            self.assertEqual(
                main.monitor_events("admin", 2), [{"event": "last"}, {"event": "first"}]
            )

    def test_admin_compatibility_reads_live_main_dependencies(self):
        row = {
            "provider": "openai",
            "provider_model": "model",
            "base_url": "https://example.test",
            "model_id": "model", "capabilities": {}, "api_format": "openai_chat",
        }
        settings = Mock(model_connection=Mock(api_key="key"))
        with (
            patch.object(main, "list_models", return_value=[row]),
            patch.object(main, "resolve_model_api_key", return_value="test"),
            patch.object(main, "get_settings", return_value=settings),
            patch.object(
                main,
                "check_model_compatibility",
                new=AsyncMock(return_value={"checks": []}),
            ) as compatibility,
            patch.object(
                main,
                "save_model_compatibility_report",
                return_value={"model_id": "model"},
            ),
            patch.object(main, "emit"),
        ):
            asyncio.run(main.admin_check_model_compatibility("model", "admin"))
            compatibility.assert_awaited_once()
