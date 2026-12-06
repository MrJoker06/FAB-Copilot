"""Serve the isolated P1 browser instance until its worker requests shutdown."""

import logging
import os
import sys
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
        EmployeeTestServer(root / "stop", int(sys.argv[2]) if len(sys.argv) > 2 else 0).run()
    finally:
        logging.shutdown()


if __name__ == "__main__":
    main()
