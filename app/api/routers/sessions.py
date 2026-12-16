from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ...bootstrap.result_access_assembly import filter_saved_history, saved_answer_allowed, retired_reference
from ...bootstrap.conversation_access import employee, present, require_session
from ...conversation.result_lifecycle import SessionResultCleanupPending
from ..schemas import BulkSessionDeleteRequest, SessionUpdateRequest
from .runtime import NamespaceProvider, RouterBundle


def create_router(deps: NamespaceProvider) -> RouterBundle:
    def start_session() -> dict:
        return deps()["create_session"]()

    def session_list(
        q: str = Query("", max_length=100),
        limit: int = Query(100, ge=1, le=200),
        include_archived: bool = False,
    ) -> list[dict]:
        runtime = deps()
        principal = runtime["current_principal"]()
        found, offset = [], 0
        needle = q.strip().casefold()
        while len(found) < limit:
            rows = runtime["list_sessions"]("", 50, include_archived, offset=offset)
            for row in rows:
                try:
                    original = runtime["get_session"](row["session_id"])
                    if not employee(principal) and not retired_reference(original["messages"]):
                        if needle in (row["title"] + " " + (row.get("last_message_preview") or "")).casefold():
                            found.append(row)
                        continue
                    view = present(original, principal)
                except ValueError:  # Concurrent deletion.
                    continue
                preview = next((m["content"][:160] for m in reversed(view["messages"])
                                if not m["metadata"].get("restricted")), "")
                if needle in (view["title"] + " " + preview).casefold():
                    found.append({**row, "title": view["title"], "last_message_preview": preview, "access": view["access"]})
            if len(rows) < 50:
                break
            offset += len(rows)
        return found[:limit]

    def update_session(session_id: str, request: SessionUpdateRequest) -> dict:
        try:
            if employee(deps()["current_principal"]()):
                require_session(session_id)
            return deps()["rename_session"](session_id, request.title)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def delete_session(session_id: str) -> dict:
        try:
            return deps()["archive_session"](session_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def restore_archived_session(session_id: str) -> dict:
        try:
            return deps()["restore_session"](session_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def permanently_delete_session(session_id: str) -> dict:
        try:
            return deps()["delete_session_permanently"](session_id)
        except SessionResultCleanupPending as exc:
            raise HTTPException(status_code=503, detail={"code":"SESSION_RESULT_CLEANUP_PENDING", "message":str(exc)}) from None
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def bulk_delete_sessions(request: BulkSessionDeleteRequest) -> dict:
        result = deps()["delete_sessions_permanently"](request.session_ids)
        if result.get("failed_session_ids"):
            raise HTTPException(status_code=503, detail={"code":"SESSION_RESULT_CLEANUP_PENDING", "message":"部分会话结果尚未清理完成，请稍后重试。", **result})
        return result

    def read_session(session_id: str) -> dict:
        runtime = deps()
        try:
            result = runtime["get_session"](session_id)
            if employee(runtime["current_principal"]()) or retired_reference(result["messages"]):
                return present(result, runtime["current_principal"]())
            result["messages"] = filter_saved_history(runtime["current_principal"](), result["messages"])
            return result
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def read_agent_run_audit(run_id: str) -> dict:
        runtime = deps()
        try:
            audit = runtime["get_run_audit"](run_id)
            principal = runtime["current_principal"]()
            if retired_reference(audit):
                raise ValueError("Agent Run 不存在")
            if getattr(principal, "authentication_scheme", None) == "verified":
                run = audit["run"]
                session = runtime["get_session"](run["session_id"])
                if employee(principal):
                    session = present(session, principal)
                response = next(
                    (item for item in session["messages"] if item["message_id"] == run["assistant_message_id"]),
                    None,
                )
                if not response or (response.get("metadata") or {}).get("restricted") or not saved_answer_allowed(principal, response.get("metadata") or {}):
                    raise ValueError("Agent Run 不存在")
            return audit
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    router = APIRouter()
    router.add_api_route("/api/sessions", start_session, methods=["POST"])
    router.add_api_route("/api/sessions", session_list, methods=["GET"])
    router.add_api_route(
        "/api/sessions/bulk-delete", bulk_delete_sessions, methods=["POST"]
    )
    router.add_api_route(
        "/api/sessions/{session_id}", update_session, methods=["PATCH"]
    )
    router.add_api_route(
        "/api/sessions/{session_id}", delete_session, methods=["DELETE"]
    )
    router.add_api_route(
        "/api/sessions/{session_id}/restore", restore_archived_session, methods=["POST"]
    )
    router.add_api_route(
        "/api/sessions/{session_id}/permanent",
        permanently_delete_session,
        methods=["DELETE"],
    )
    router.add_api_route("/api/sessions/{session_id}", read_session, methods=["GET"])
    router.add_api_route(
        "/api/agent-runs/{run_id}/audit", read_agent_run_audit, methods=["GET"]
    )
    return RouterBundle(
        router,
        {
            "start_session": start_session,
            "session_list": session_list,
            "update_session": update_session,
            "delete_session": delete_session,
            "restore_archived_session": restore_archived_session,
            "permanently_delete_session": permanently_delete_session,
            "bulk_delete_sessions": bulk_delete_sessions,
            "read_session": read_session,
            "read_agent_run_audit": read_agent_run_audit,
        },
    )
