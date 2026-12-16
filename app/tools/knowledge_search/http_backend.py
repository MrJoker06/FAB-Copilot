"""Governed HTTP knowledge source. Authentication is supplied by the deployment."""
from __future__ import annotations

import json
import re
import ssl
import time
from functools import lru_cache
from dataclasses import asdict
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from app.agent_runtime.tools.contracts import ToolSourceKind
from app.knowledge.search_contracts import (
    FactoryCatalogResponseError,
    validate_factory_candidates,
    validate_historical_case,
    validate_historical_cases,
    validate_knowledge_document,
    validate_knowledge_documents,
)
from app.tools.knowledge_search.contracts import KnowledgeSearchDenied, validate_aliases


@lru_cache(maxsize=1)
def _tls_context():
    return ssl.create_default_context()


def _invalid():
    return FactoryCatalogResponseError("Knowledge source returned an invalid response")


class HttpKnowledgeBackend:
    """One bounded operation (aliases, retrieval and citation checks) per registry resolution."""

    def __init__(self, base_url, *, source_id, token_for, synthetic=False, timeout=5.0):
        url = urlsplit(base_url)
        if (not url.hostname or url.query or url.fragment or url.username is not None
                or re.search(r"[\s\\]", base_url) or url.port == 0
                or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", source_id)):
            raise ValueError("Invalid knowledge source configuration")
        if synthetic:
            if url.hostname not in ("127.0.0.1", "localhost", "::1") or url.scheme != "http":
                raise ValueError("Synthetic source requires a loopback address")
        elif url.scheme != "https":
            raise ValueError("Knowledge service requires HTTPS")
        if not callable(token_for) or not 0 < timeout <= 30:
            raise ValueError("Missing knowledge service credentials or budget")
        self.base_url = base_url.rstrip("/") + "/internal/v1/knowledge/"
        self.knowledge_source_id = source_id
        self.token_for = token_for
        self.tool_source_kind = ToolSourceKind.FAKE if synthetic else ToolSourceKind.KNOWLEDGE
        self.timeout = timeout
        self.deadline = None

    def _request(self, principal, path, body=None, *, detail=False):
        if (getattr(principal, "authentication_scheme", None) != "verified"
                or "analyst" not in principal.roles):
            raise KnowledgeSearchDenied()
        if self.deadline is None:
            self.deadline = time.monotonic() + self.timeout
        if self.deadline <= time.monotonic():
            raise TimeoutError()
        try:
            token = self.token_for(principal)
        except PermissionError:
            raise KnowledgeSearchDenied() from None
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_.~+/=-]{1,8192}", token):
            raise _invalid()
        request_id = uuid4().hex
        headers = {"X-Request-ID": request_id, "Authorization": "Bearer " + token, "Accept": "application/json"}
        try:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            with httpx.stream("POST" if body is not None else "GET", self.base_url + path,
                              headers=headers, json=body, timeout=remaining, follow_redirects=False,
                              trust_env=False, verify=_tls_context()) as response:
                if response.headers.get("X-Request-ID") != request_id:
                    raise _invalid()
                if response.status_code == 403:
                    raise KnowledgeSearchDenied()
                if response.status_code == 404 and detail:
                    return None
                if response.status_code in (408, 504):
                    raise TimeoutError()
                if (response.status_code != 200 or
                        response.headers.get("content-type", "").split(";")[0] != "application/json"):
                    raise _invalid()
                raw = bytearray()
                for part in response.iter_bytes():
                    if time.monotonic() > self.deadline:
                        raise TimeoutError()
                    if len(raw) + len(part) > 2_097_152:
                        raise _invalid()
                    raw.extend(part)
                result = json.loads(raw)
                json.dumps(result, allow_nan=False)
        except httpx.TimeoutException:
            raise TimeoutError() from None
        except (httpx.HTTPError, ValueError, RecursionError):
            raise _invalid() from None
        if body is not None:
            if not isinstance(result, dict) or result.get("request_id") != request_id:
                raise _invalid()
            return result.get("candidates")
        return result

    def _row(self, principal, row, kind):
        if not isinstance(row, dict) or row.get("source_type", kind) != kind:
            raise _invalid()
        if (row.get("tenant_id", principal.tenant_id) != principal.tenant_id
                or row.get("user_id", principal.user_id) != principal.user_id
                or any(key in row for key in ("owner_user_id", "knowledge_owner_id", "owner_id", "tenant"))):
            raise _invalid()
        for key in ("title", "source", "version", "reference_id"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise _invalid()
        allowed = ("title", "source", "version", "reference_id", "section", "page_number",
                   "status", "case_status", "process_steps", "process_step", "equipment_id",
                   "equipment_family", "equipment_families", "owner", "effective_date",
                   "defect_type", "authority", "chunk_id", "first_chunk_id",
                   "case_id", "tags", "root_cause_confidence", "occurred_date", "excerpt",
                   "problem", "summary", "solution", "result", "root_cause", "content")
        return {**{key: row[key] for key in allowed if key in row},
                "source_type": kind, "knowledge_source_id": self.knowledge_source_id}

    def defect_aliases(self, principal):
        payload = self._request(principal, "aliases")
        if not isinstance(payload, dict) or any(not isinstance(items, list) for items in payload.values()):
            raise _invalid()
        try:
            return validate_aliases({key: tuple(items) for key, items in payload.items()})
        except RuntimeError:
            raise _invalid() from None

    def search(self, principal, request):
        data = self._request(principal, "retrieval", asdict(request))
        try:
            rows = validate_factory_candidates(data)
        except ValueError:
            raise _invalid() from None
        if len(rows) > request.candidate_limit:
            raise _invalid()
        seen = set()
        output = []
        for item in rows:
            kind = item["source_type"]
            row = self._row(principal, item, kind)
            if (kind not in request.source_types or row["reference_id"] in seen
                    or not isinstance(row.get("excerpt"), str) or not row["excerpt"].strip()):
                raise _invalid()
            if kind == "knowledge":
                if type(row.get("chunk_id")) is not int or row["chunk_id"] <= 0:
                    raise _invalid()
            elif not isinstance(row.get("case_id"), str) or not row["case_id"].strip():
                raise _invalid()
            seen.add(row["reference_id"])
            output.append(row)
        return output

    def list_knowledge_documents(self, principal):
        rows = validate_knowledge_documents(self._request(principal, "documents"))
        return [self._row(principal, row, "knowledge") for row in rows]

    def list_historical_cases(self, principal):
        rows = validate_historical_cases(self._request(principal, "cases"))
        return [self._row(principal, row, "case") for row in rows]

    def get_knowledge_document(self, principal, chunk_id):
        if type(chunk_id) is not int or chunk_id <= 0:
            return None
        detail = validate_knowledge_document(
            chunk_id, self._request(principal, f"chunks/{chunk_id}", detail=True))
        if detail is None:
            return None
        doc = self._row(principal, detail["document"], "knowledge")
        chunks = [self._row(principal, row, "knowledge") for row in detail["chunks"]]
        if any(row["version"] != doc["version"] or row.get("status") != "Active" for row in chunks):
            raise _invalid()
        return {"selected_chunk_id": chunk_id, "document": doc, "chunks": chunks}

    def get_historical_case(self, principal, case_id):
        if not isinstance(case_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", case_id):
            return None
        row = validate_historical_case(case_id, self._request(principal, f"cases/{case_id}", detail=True))
        return self._row(principal, row, "case") if row else None
