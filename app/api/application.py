from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncContextManager, Callable

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles


@dataclass(frozen=True)
class ApplicationDependencies:
    ensure_department_databases: Callable[[], None]
    recover_interrupted_executions: Callable[[], None]
    ensure_model_catalog: Callable[[], None]
    db_session: Callable
    manufacturing_steps: tuple | list
    generate_database: Callable[[], None]
    seed_reference_data: Callable[[], None]
    pending_personal_jobs: Callable[[], object]
    process_personal_document: Callable
    process_personal_document_deletion: Callable
    to_thread: Callable = asyncio.to_thread
    initialize_result_storage: Callable[[], None] | None = None
    resume_shared_documents: Callable[[], None] | None = None


def lifespan_for(deps: ApplicationDependencies):
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        deps.ensure_department_databases()
        if deps.initialize_result_storage is not None:
            deps.initialize_result_storage()
        deps.recover_interrupted_executions()
        if deps.resume_shared_documents is not None:
            await deps.to_thread(deps.resume_shared_documents)
        deps.ensure_model_catalog()
        with deps.db_session() as connection:
            populated_steps = {
                row[0]
                for row in connection.execute(
                    "SELECT DISTINCT process_step FROM process_runs WHERE measurement_value IS NOT NULL"
                )
            }
            has_sensor_data = bool(
                connection.execute("SELECT EXISTS(SELECT 1 FROM sensor_readings LIMIT 1)").fetchone()[0]
            )
            max_operation = connection.execute("SELECT MAX(operation_seq) FROM process_runs").fetchone()[0] or 0
            knowledge_count = connection.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0]
        if not set(deps.manufacturing_steps).issubset(populated_steps) or not has_sensor_data or max_operation < 18:
            deps.generate_database()
        elif knowledge_count == 0:
            deps.seed_reference_data()
        for document_id, owner_user_id, job_id, status in deps.pending_personal_jobs():
            worker = deps.process_personal_document_deletion if status == "deleting" else deps.process_personal_document
            await deps.to_thread(worker, document_id, owner_user_id, job_id)
        yield
    return lifespan


class RevalidatingStaticFiles(StaticFiles):
    """Make browsers revalidate UI assets instead of silently using stale ones."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if path.lower().endswith((".html", ".js", ".css")):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


def frontend_static_directory(project_dir: Path) -> Path | None:
    """Resolve the bundled or independently supplied web assets."""
    override = os.getenv("FAB_FRONTEND_DIR", "").strip()
    root = Path(override).expanduser() if override else project_dir / "frontend"
    if override and not root.is_absolute():
        raise ValueError("FAB_FRONTEND_DIR must be an absolute path")
    if not override and not root.exists():
        return None
    static_dir = root / "static"
    if not all((static_dir / page).is_file() for page in ("index.html", "admin.html")):
        raise ValueError("Frontend must contain static/index.html and static/admin.html")
    return static_dir


def create_application(
    *,
    lifespan: Callable[[FastAPI], AsyncContextManager[None]],
    project_dir: Path,
    frontend_static_dir: Path | None,
    principal_context_middleware,
    request_audit_middleware,
) -> FastAPI:
    app = FastAPI(
        title="Fab Insight Agent",
        version="1.0.0",
        description="虚拟半导体制造报表、RAG 与数据分析 Agent",
        lifespan=lifespan,
    )
    app.add_middleware(principal_context_middleware)
    app.add_middleware(request_audit_middleware)
    if frontend_static_dir is not None:
        app.mount(
            "/static",
            RevalidatingStaticFiles(directory=frontend_static_dir),
            name="static",
        )
    # Only public, synthetic display materials belong in this optional folder.
    display_materials = project_dir / "display_mock_data"
    if display_materials.is_dir():
        app.mount(
            "/display_mock_data",
            RevalidatingStaticFiles(directory=display_materials),
            name="display_mock_data",
        )
    return app
