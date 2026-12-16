"""Bind a real Session and independent result store to one runtime invocation."""

from __future__ import annotations

import json
import re
import threading
import weakref

from ..agent_runtime.result_access_run import ResultAccessRun
from ..conversation.result_lifecycle import session_results_permitted
from ..core.storage_identity_ports import storage_identity_bindings

def _verified(principal):
    return getattr(principal, "authentication_scheme", None) == "verified"


# The retired service emitted PERSONAL-<chunk UUID>. Keep short legacy IDs in
# structured references and citations, without matching ordinary hyphenated text.
_PRIVATE_CITATION = re.compile(
    r"(?:PERSONAL-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|"
    r"[\[【]\s*(?:来源\s*[:：]?\s*)?PERSONAL-)",
    re.IGNORECASE,
)


def retired_reference(value):
    """Legacy personal locators override even a previously valid saved receipt."""
    if isinstance(value, dict):
        if value.get("source_type") == "personal":
            return True
        for name, item in value.items():
            if name in {"reference_id", "reference_ids", "source_ref", "selected_reference_ids"}:
                ids = item if isinstance(item, (list, tuple)) else (item,)
                if any(isinstance(ref, str) and ref.strip().upper().startswith("PERSONAL-") for ref in ids):
                    return True
            if retired_reference(item):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(retired_reference(item) for item in value)
    return isinstance(value, str) and bool(_PRIVATE_CITATION.search(value))


def _sources_allowed(principal, sources):
    from ..core.settings import get_settings
    from ..knowledge.search_contracts import factory_reference_allowed
    from ..knowledge.search_registry import get_factory_catalog_backend

    if not isinstance(sources, list) or retired_reference(sources):
        return False
    name = get_settings().factory_search_backend
    backend = None
    for source in sources:
        if not isinstance(source, dict):
            return False
        source_type = source.get("source_type")
        if source_type == "personal":
            return False  # Retained historical references cannot be reauthorized.
        elif source_type in {"knowledge", "case"} and name == "sqlite" and source.get("knowledge_source_id"):
            return False
        elif source_type in {"knowledge", "case"} and name != "sqlite":
            if not _tool_allowed(principal, "search_knowledge"):
                return False
            if backend is None:
                backend = get_factory_catalog_backend(name)
            if not factory_reference_allowed(backend, principal, source):
                return False
    return True


def _tool_allowed(principal, tool):
    from .capability_catalog import tool_allowed

    return (
        isinstance(tool, str)
        and "analyst" in principal.roles
        and tool_allowed(tool, principal)
    )


def _access_claims(result):
    for entry in result.get("tool_trace") or ():
        if entry.get("tool_status", entry.get("status")) in (None, "succeeded", "ok", "success"):
            yield {"tool": entry.get("tool")}
    if check := result.get("duty_check_ref"):
        yield {"duty_check": check}
    if (skill := result.get("skill_execution")) and skill.get("status") not in ("clarification", "not_executed"):
        yield {"skill": skill["id"]}
    sources = list(result.get("sources") or ())
    if page := result.get("tool_result_page"):
        tool = page.get("tool")
        yield {"tool": tool}
        if tool == "search_knowledge":
            if page.get("format") != "units":
                yield {"unverifiable": True}
            else:
                sources.extend(page.get("units") or ())
    for source in sources:
        if source.get("source_type") in {"knowledge", "case", "personal"}:
            yield {"source": {
                key: source[key]
                for key in ("source_type", "reference_id", "chunk_id", "case_id", "knowledge_source_id", "version")
                if key in source
            }}
    yield from result.get("context_access") or ()


def history_access_claims(principal, messages):
    """Carry reference identity forward when a new answer can use old evidence."""
    if not _verified(principal):
        return []
    if getattr(principal, "management", None) is not None:
        from .conversation_access import message_claims, unique

        return unique(c for basis in message_claims(messages) for c in basis)
    claims = {}
    for message in messages:
        if message.get("role") == "assistant":
            for claim in _access_claims(message.get("metadata") or {}):
                claims[json.dumps(claim, sort_keys=True)] = claim
                if len(claims) > 100:
                    return [{"unverifiable": True}]
    return list(claims.values())


def saved_answer_allowed(principal, result):
    """Recheck persisted capability and citation access for verified callers."""
    if retired_reference(result):
        return False
    if not _verified(principal):
        if reference := result.get("duty_check_ref"):
            from .shift_checklist import ChecklistError, read_check
            try:
                read_check(principal, reference)
            except (ChecklistError, ValueError, TypeError):
                return False
        return True
    if getattr(principal, "management", None) is not None:
        from .conversation_access import evaluate, result_claims

        return not evaluate(principal, result_claims(result))["read_only"]
    try:
        from .shift_checklist import read_check

        from .duty_chat_skill import require_skill

        claims = {
            json.dumps(claim, sort_keys=True): claim for claim in _access_claims(result)
        }.values()
        sources = []
        for claim in claims:
            if "tool" in claim:
                if not _tool_allowed(principal, claim["tool"]):
                    return False
            elif "skill" in claim:
                require_skill(principal, claim["skill"])
            elif "duty_check" in claim:
                read_check(principal, claim["duty_check"])
            elif "source" in claim:
                sources.append(claim["source"])
            else:
                return False
        return _sources_allowed(principal, sources)
    except Exception:  # noqa: BLE001 - missing sources and policy errors fail closed.
        return False


def filter_saved_history(principal, messages):
    return [
        item for item in messages
        if item.get("role") != "assistant" or saved_answer_allowed(principal, item.get("metadata") or {})
    ]


_active = weakref.WeakSet()
_active_lock = threading.Lock()


def cancel_session_result_runs(session_id, tenant_id, owner_id):
    # Cancellation improves local responsiveness; the durable intent and result
    # DB transaction remain the authority across processes and late callbacks.
    with _active_lock:
        runs = tuple(_active)
    for run in runs:
        if (
            run.session_id == session_id
            and run.principal.tenant_id == tenant_id
            and run.principal.user_id == owner_id
        ):
            run.cancel()


def make_result_access_run(session_id, run_id):
    from ..core.identity import refresh_principal
    from .conversation_access import (
        current_turn,
        employee,
        evaluate,
        require_session,
        result_claims,
    )

    bindings = storage_identity_bindings()
    principal = bindings.current_principal()
    guard = current_turn() if employee(principal) else None

    def authorize():
        current = bindings.current_principal()
        if employee(current):
            require_session(session_id)
        return (
            "analyst" in current.roles
            and current.tenant_id == principal.tenant_id
            and current.user_id == principal.user_id
            and session_results_permitted(
                session_id, principal.tenant_id, principal.user_id
            )
        )

    def authorize_snapshot(metadata, content):
        if retired_reference(metadata) or retired_reference(content):
            return False
        current = bindings.current_principal()
        tool = metadata.get("tool")
        try:
            if employee(current):
                current = refresh_principal()
                if evaluate(current, snapshot_claims(metadata))["read_only"]:
                    return False
            return _tool_allowed(current, tool) and (
                tool != "search_knowledge" or _sources_allowed(current, content)
            )
        except Exception:  # noqa: BLE001 - unverifiable stored data stays unavailable.
            return False

    def snapshot_claims(page):
        if "access_basis" in page:
            return result_claims(page)
        from ..conversation.sessions import get_session

        for item in get_session(session_id)["messages"]:
            if item["role"] != "assistant":
                continue
            meta = item.get("metadata") or {}
            if any(n.get("result_ref") == page.get("result_ref") and n.get("status") == "saved"
                   and n.get("tool") == page.get("tool") and n.get("source_ref") == page.get("source_ref")
                   for n in meta.get("tool_result_access") or ()):
                return result_claims(meta)
        return [{"unverifiable": True}]

    def adopt_snapshot(page):
        claims = snapshot_claims(page)
        guard.used(*claims, {"tool": page["tool"]})
        page.pop("access_basis", None)

    reason = "NO_SESSION"
    store, enabled = None, False
    if session_id:
        reason = "RESULT_UNAVAILABLE"
        try:
            if authorize() and bindings.result_store_factory is not None:
                store = bindings.result_store_factory()
                enabled = store.enabled()
                reason = ""  # False here is an explicit persisted switch value.
        except Exception:  # noqa: BLE001 - backend setup failure is an explicit unavailable state
            reason = "RESULT_STORE_UNAVAILABLE"
    run = ResultAccessRun(
        session_id=session_id,
        run_id=run_id,
        principal=principal,
        store=store,
        enabled=enabled,
        authorize=authorize,
        unavailable_reason=reason,
        authorize_snapshot=authorize_snapshot if _verified(principal) else None,
        before_model=guard.check if guard else None,
        snapshot_basis=(lambda: {"version": 1, "claims": list(guard.claims)}) if guard else None,
        adopt_snapshot=adopt_snapshot if guard else None,
    )
    with _active_lock:
        _active.add(run)
    return run
