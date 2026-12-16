"""Run with python -m tests.literag.service. Synthetic credentials only."""

from __future__ import annotations

import argparse
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .catalog import build_database, visible
from .fixtures import DOCUMENTS, EMPLOYEES, TENANT

PREFIX = "/internal/v1/knowledge"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Kind = Literal["knowledge", "case"]


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    process_step: Text | None
    equipment_id: Text | None
    defect_type: Text | None


class Retrieval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    raw_query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)]
    inferred_filters: Filters
    candidate_limit: int = Field(ge=1, le=50)
    source_types: list[Kind] = Field(min_length=1, max_length=2, json_schema_extra={"uniqueItems": True})

    @field_validator("source_types")
    @classmethod
    def distinct(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("duplicate source type")
        return value


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee: Text
    password: Text


class Error(BaseModel):
    error_code: str
    detail: str
    retryable: bool
    request_id: str


class Candidate(BaseModel):
    model_config = ConfigDict(extra="allow")
    source_type: Kind
    reference_id: str
    title: str
    version: str
    excerpt: str
    source: str


class Results(BaseModel):
    request_id: str
    candidates: list[Candidate]


class Delegations:
    """An in-memory, revocable grant per synthetic identity. Never accept client-supplied scopes."""

    def __init__(self):
        self.accounts = dict(EMPLOYEES)
        self.tokens = {}

    def issue(self, tenant, user, ttl=60):
        if (tenant, user) not in self.accounts:
            raise PermissionError("Unknown synthetic identity")
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        self.tokens = {k: v for k, v in self.tokens.items() if v[2] > now}
        self.tokens[token] = (tenant, user, now + ttl)
        return token

    def resolve(self, token):
        tenant, user, expires = self.tokens.get(token, ("", "", 0))
        if expires <= time.monotonic():
            raise HTTPException(401)
        department = self.accounts.get((tenant, user))
        if not department:
            raise HTTPException(403)
        return tenant, department


def create_service(root: Path, *, password: str, documents=DOCUMENTS, allow_frame=True,
                   grants=None, fault=None):
    if not password:
        raise ValueError("Missing isolated test password")
    catalog = root / "articles.sqlite"
    build_database(catalog, documents)
    grants = grants or Delegations()
    app = FastAPI(title="liteRAG offline test service", version="1.0.0", docs_url=None, redoc_url=None)
    app.openapi_version = "3.1.1"
    app.state.calls = []
    app.state.grants = grants
    bearer = HTTPBearer(auto_error=False)

    def problem(req, code):
        label = {400: "INVALID_ARGUMENTS", 401: "AUTHENTICATION_REQUIRED", 403: "FORBIDDEN",
                 404: "NOT_FOUND", 422: "INVALID_ARGUMENTS"}.get(code, "KNOWLEDGE_UNAVAILABLE")
        return JSONResponse(status_code=code, content={
            "error_code": label, "detail": "资料不可用" if code != 422 else "请求参数无效",
            "request_id": req.state.call_id, "retryable": code in (429, 503, 504)})

    @app.middleware("http")
    async def trace(req: Request, call_next):
        call_id = req.headers.get("X-Request-ID", "")
        valid = re.fullmatch(r"[A-Za-z0-9._-]{1,100}", call_id)
        req.state.call_id = call_id if valid else secrets.token_hex(10)
        if req.url.path.startswith(PREFIX) and not valid:
            response = problem(req, 400)
        else:
            response = await call_next(req)
        response.headers["X-Request-ID"] = req.state.call_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        if req.url.path == "/":
            parents = "http://127.0.0.1:* http://localhost:*" if allow_frame else "'none'"
            response.headers["Content-Security-Policy"] = f"frame-ancestors {parents}; base-uri 'none'; form-action 'none'"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(req, error):
        return problem(req, error.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(req, _error):
        return problem(req, 422)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def page():
        return Path(__file__).with_name("index.html").read_text(encoding="utf-8")

    @app.post("/session", include_in_schema=False)
    def login(data: Login):
        if ((TENANT, data.employee) not in grants.accounts
                or not secrets.compare_digest(data.password.encode(), password.encode())):
            raise HTTPException(401)
        return {"token": grants.issue(TENANT, data.employee, ttl=900)}

    def authorize(req: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        identity = grants.resolve(credentials.credentials if credentials else "")
        app.state.calls.append((req.url.path, req.state.call_id))
        if fault == "offline":
            raise HTTPException(503)
        if fault == "timeout":
            time.sleep(0.35)
        return identity

    errors = {code: {"model": Error} for code in (400, 401, 403, 404, 422, 503)}

    @app.get(PREFIX + "/aliases", responses=errors)
    def aliases(identity=Depends(authorize)) -> dict[str, list[str]]:
        return {}

    @app.post(PREFIX + "/retrieval", response_model=Results, responses=errors)
    def retrieval(req: Request, data: Retrieval, identity=Depends(authorize)):
        filters = data.inferred_filters
        # The miniature corpus has no equipment- or defect-specific SOPs.
        rows = [] if filters.equipment_id or filters.defect_type else visible(
            catalog, identity, data.source_types, query=data.raw_query,
            process=filters.process_step, limit=data.candidate_limit)
        if fault == "bad_version":
            rows = [dict(row, version="obsolete") for row in rows]
        return {"request_id": "mismatch" if fault == "bad_id" else req.state.call_id, "candidates": rows}

    @app.get(PREFIX + "/documents", responses=errors)
    def documents_index(identity=Depends(authorize)) -> list[dict]:
        return [dict(row, first_chunk_id=row["chunk_id"]) for row in visible(catalog, identity, ["knowledge"])]

    @app.get(PREFIX + "/chunks/{chunk_id}", responses=errors)
    def document(chunk_id: int, identity=Depends(authorize)) -> dict:
        rows = visible(catalog, identity, ["knowledge"], reference=f"KB-{chunk_id}")
        if not rows:
            raise HTTPException(404)
        row = rows[0]
        return {"selected_chunk_id": chunk_id, "document": row, "chunks": [dict(row, content=row["excerpt"])]}

    @app.get(PREFIX + "/cases", responses=errors)
    def case_index(identity=Depends(authorize)) -> list[dict]:
        return visible(catalog, identity, ["case"])

    @app.get(PREFIX + "/cases/{case_id}", responses=errors)
    def case(case_id: str, identity=Depends(authorize)) -> dict:
        rows = visible(catalog, identity, ["case"], reference=case_id)
        if not rows:
            raise HTTPException(404)
        return rows[0]

    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--deny-frame", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="literag-") as tmp:
        app = create_service(Path(tmp), password=os.environ.get("LITERAG_TEST_PASSWORD", ""),
                             allow_frame=not args.deny_frame)
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
