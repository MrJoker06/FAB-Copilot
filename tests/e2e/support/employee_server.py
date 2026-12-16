"""Serve the isolated P1 browser instance until its worker requests shutdown."""

import logging
import os
import sqlite3
import sys
from contextlib import ExitStack, closing
from datetime import date
from pathlib import Path

import uvicorn


class EmployeeTestServer(uvicorn.Server):
    def __init__(self, stop_file: Path, port: int = 0):
        super().__init__(
            uvicorn.Config(
                "app.main:app", host="127.0.0.1", port=port, log_level="warning"
            )
        )
        self.stop_file = stop_file

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            if getattr(self, "fixture_url", None):
                from tests.literag.vision import install_fixture

                install_fixture(self.fixture_url, "demo-fab", "MOCK004")
            port = self.servers[0].sockets[0].getsockname()[1]
            print(f"http://127.0.0.1:{port}", flush=True)

    async def on_tick(self, counter):
        return self.stop_file.exists() or await super().on_tick(counter)


def main():
    password = os.environ["FAB_MOCK_EMPLOYEE_PASSWORD"]
    for key in tuple(os.environ):
        if key.startswith(("FAB_", "DEEPSEEK_", "AGENT_")):
            del os.environ[key]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    root = Path(sys.argv[1]).resolve(strict=True)
    os.environ.update(
        {
            "FAB_PROJECT_ENV_FILE": str(root / "absent"),
            "FAB_WORKSPACE_ENV_FILE": str(root / "absent"),
            "FAB_EMPLOYEE_LOGIN_MODE": "local_mock",
            "FAB_INITIAL_SUPER_ADMIN_ID_NO": "MOCK001",
            "FAB_MOCK_EMPLOYEE_PASSWORD": password,
            "FAB_GIT_COMMIT": "unversioned",
            "FAB_DATABASE_DIR": str(root / "departments"),
            "FAB_DATABASE_PATH": str(root / "legacy.db"),
            "FAB_RUNTIME_DATABASE_DIR": str(root / "state"),
            "FAB_LOCAL_MODELS_PATH": str(root / "models.json"),
            "FAB_MODEL_CREDENTIALS_PATH": str(root / "credentials.json"),
            "FAB_MODEL_BASE_URL": "http://127.0.0.1:9",
            "FAB_SHARED_DOCUMENTS_ROOT": str(root / "shared"),
            "FAB_REPORT_DIRECTORY_PATH": str(root / "reports.json"),
            "FAB_PERSONAL_KNOWLEDGE_STORAGE_PATH": str(root / "personal"),
            "AGENT_LOG_PATH": str(root / "events.jsonl"),
            "AGENT_RUN_LOG_DIR": str(root / "runs"),
        }
    )
    try:
        with ExitStack() as stack:
            if "--duty" in sys.argv[3:]:
                from app.demo_data.gan_history import build

                build(root / "departments", 30, date(2026, 12, 11))
                duty = root / "duty.db"
                with closing(sqlite3.connect(duty)) as db, db:
                    db.execute("CREATE TABLE jobs (ID_NO TEXT, DEPARTMENT TEXT, DUTY_ROLE TEXT)")
                    db.execute("CREATE VIEW DUTY_ROLES AS SELECT ID_NO, DEPARTMENT, DUTY_ROLE FROM jobs")
                    db.executemany("INSERT INTO jobs VALUES (?,?,?)", [
                        ("MOCK003", "PH", "PE"), ("MOCK003", "ET", "EE"),
                        ("MOCK004", "PH", "EE"), ("MOCK008", "TF", "EE"),
                    ])
                os.environ["FAB_MOCK_DUTY_DATABASE_PATH"] = str(duty)
                os.environ["FAB_DUTY_CHECKLIST_SOURCE"] = "gan"
            if {"--literag", "--board-only"}.intersection(sys.argv[3:]):
                os.environ["FAB_SHIFT_BOARD_DEPARTMENTS"] = "PH,ET"
                os.environ["FAB_SHIFT_BOARD_SCHEDULE"] = "day-night"
            if "--literag" in sys.argv[3:]:
                from tests.literag.server import serve

                portal, service, _ = stack.enter_context(serve(password=os.environ["LITERAG_TEST_PASSWORD"]))
                os.environ["FAB_FACTORY_SEARCH_BACKEND"] = "literag"
                from app.knowledge.search_registry import register_factory_search_backend
                from app.tools.knowledge_search.http_backend import HttpKnowledgeBackend

                register_factory_search_backend("literag", lambda: HttpKnowledgeBackend(
                    portal, source_id="literag", synthetic=True,
                    token_for=lambda user: service.grants.issue(user.tenant_id, user.user_id),
                ))
                refused, _, _ = stack.enter_context(serve(allow_frame=False))
                # Use a different host so that the FAB cookie never reaches the iframe.
                origins = [url.replace("127.0.0.1", "localhost") for url in (portal, refused)]
                os.environ["FAB_KNOWLEDGE_PORTAL_ORIGINS"] = ",".join(origins)
                print("portals", *origins, flush=True)
            server = EmployeeTestServer(root / "stop", int(sys.argv[2]) if len(sys.argv) > 2 else 0)
            if "--literag" in sys.argv[3:]:
                from tests.literag.vision import vision_server

                server.fixture_url, _, _ = stack.enter_context(serve(application=vision_server()))
            server.run()
    finally:
        logging.shutdown()


if __name__ == "__main__":
    main()
