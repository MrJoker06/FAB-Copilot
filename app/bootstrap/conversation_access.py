"""Continuous authorization for employee conversations, using server-recorded evidence."""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace

from ..conversation import sessions
from ..core.employee_directory import LoginProblem
from ..core.identity import current_principal, refresh_principal
from ..core.manufacturing_directory import directory_mode, manufacturing_directory
from . import capability_catalog as catalog
from .result_access_assembly import _access_claims, _sources_allowed, retired_reference

UNKNOWN = {"unverifiable": True}
PLACEHOLDER = "此条内容需要原查询权限，当前已隐藏。"
_turn = ContextVar("employee_chat_turn", default=None)


def employee(principal):
    if getattr(principal, "management", None) is not None:
        return True
    mode = directory_mode()
    # A configured directory also protects existing sessions when no verified departments are supplied.
    return mode not in {"demo", "off"} or (
        mode == "off" and getattr(principal, "authentication_scheme", "") == "verified"
    )


@contextmanager
def employee_request():
    token = _turn.set(None)
    try:
        yield
    finally:
        _turn.reset(token)


def unique(claims):
    return list({json.dumps(c, sort_keys=True): c for c in claims}.values())


def scoped_principal(principal, departments):
    return replace(principal, modules=tuple(departments), support_departments=())


def result_claims(metadata):
    """Only successful use contributes evidence. In old results require a provable data scope."""
    if retired_reference(metadata):
        return [UNKNOWN]
    basis = metadata.get("access_basis")
    if basis is not None:
        if (
            isinstance(basis, dict)
            and basis.get("version") == 1
            and isinstance(basis.get("claims"), list)
        ):
            return basis["claims"]
        return [UNKNOWN]
    if not any(
        metadata.get(k)
        for k in (
            "tool_trace",
            "sources",
            "context_access",
            "duty_check_ref",
            "skill_execution",
            "tool_result_page",
        )
    ):
        return [UNKNOWN]
    claims = list(_access_claims(metadata))
    for item in metadata.get("tool_trace") or ():
        if not isinstance(item, dict):
            return [UNKNOWN]
        if not item.get("tool_status", item.get("status")):
            return [UNKNOWN]
        if item.get("tool") == "search_knowledge" or not successful(item):
            continue
        # Older typed receipts contain validated source scopes; request arguments alone are insufficient.
        sources = item.get("sources") or ()
        if not sources:
            return [*claims, UNKNOWN]
        for source in sources:
            scope = source.get("scope", {}) if isinstance(source, dict) else {}
            steps = scope.get("process_steps") or ()
            directory = manufacturing_directory()
            # Historic receipts have no directory revision. Only the fixed local fixture can attest them.
            owners = [directory.department(directory.lookup(step, "process")) for step in steps]
            if not directory.demo or not owners or not all(owners):
                return [*claims, UNKNOWN]
            claims.extend(
                {
                    "department": owner,
                    "tool": item["tool"],
                    **(
                        {"version": item["tool_version"]}
                        if item.get("tool_version")
                        else {}
                    ),
                }
                for owner in owners
            )
    if (
        metadata.get("analysis_refs")
        or metadata.get("tool_result_page")
        and not metadata.get("context_access")
    ):
        claims.append(UNKNOWN)
    if not claims and metadata.get("tool_trace") and not metadata.get("sources"):
        return []  # Only fully identified, unsuccessful calls remain.
    return unique(claims or [UNKNOWN])


def successful(entry):
    return entry.get("tool_status", entry.get("status")) in (
        "succeeded",
        "success",
        "ok",
    )


def message_claims(messages):
    claims = []
    for i, item in enumerate(messages):
        meta = item.get("metadata") or {}
        if retired_reference(item):
            claims.append([UNKNOWN])
            continue
        if item["role"] == "user" and "access_basis" not in meta:
            # A legacy question can inherit its immediately paired reply's evidence.
            nxt = messages[i + 1] if i + 1 < len(messages) else {}
            meta = nxt.get("metadata") or {} if nxt.get("role") == "assistant" else {}
        try:
            claims.append(result_claims(meta))
        except (TypeError, ValueError, KeyError, AttributeError):
            claims.append([UNKNOWN])
    return claims


def allowed(principal, claim, rules):
    try:
        if not isinstance(claim, dict):
            return False
        dept = claim.get("department")
        if dept and dept not in catalog.capability_departments(principal):
            return False
        subject = scoped_principal(principal, [dept]) if dept else principal
        if "tool" in claim:
            if claim["tool"] in catalog.BOARD_TOOLS and dept != principal.main_department:
                return False
            return (
                "analyst" in subject.roles
                and catalog.tool_allowed(claim["tool"], subject, rules)
                and (
                    not claim.get("version")
                    or catalog.tool_version(claim["tool"]) == claim["version"]
                )
            )
        if "skill" in claim:
            from .duty_chat_skill import _installed

            skill = _installed(subject, claim["skill"], required=False, rules=rules)
            return bool(
                skill
                and (
                    not claim.get("version")
                    or claim["version"] == skill.manifest.version
                )
            )
        if "source" in claim:
            source = claim["source"]
            if not isinstance(source, dict) or not any(
                source.get(key) for key in ("chunk_id", "case_id", "reference_id")
            ):
                return False
            return _sources_allowed(principal, [claim["source"]])
        if "analysis" in claim:
            from datetime import datetime, timezone

            from ..conversation.result_lifecycle import session_results_permitted
            from .storage_identity_assembly import configured_result_store

            stored = configured_result_store().read_analysis(
                kind="lot_commonality",
                tenant_id=principal.tenant_id,
                owner_id=principal.user_id,
                analysis_ref=claim["analysis"],
                now=datetime.now(timezone.utc),
                permit=lambda sid: (
                    sid is None
                    or session_results_permitted(
                        sid, principal.tenant_id, principal.user_id
                    )
                ),
            )
            content = stored.get("content", {})
            if "_chat_access" in content:
                return bool(content["_chat_access"])
            # Existing owner-bound Lot snapshots predate employee department receipts.
            return getattr(principal, "management", None) is None
        if "duty_check" in claim:
            from .shift_checklist import read_check

            return bool(read_check(principal, claim["duty_check"]))
        return set(claim) == {"department"} and bool(dept)
    except Exception:  # noqa: BLE001 - an unavailable authority cannot attest to a saved source.
        return False


def evaluate(principal, claims, rules=None):
    rules = catalog.policies() if rules is None else rules
    missing = [
        claim for claim in unique(claims) if not allowed(principal, claim, rules)
    ]
    departments = list(dict.fromkeys(catalog.capability_departments(principal)))
    lost = sorted(
        {
            c["department"]
            for c in missing
            if isinstance(c, dict)
            and isinstance(c.get("department"), str)
            and c["department"] not in departments
        }
    )
    reason = ""
    if missing:
        if UNKNOWN in missing:
            reason = "旧记录的授权依据无法核实。"
        elif lost:
            reason = "当前缺少 " + "、".join(lost) + " 的数据权限。"
        else:
            reason = "原对话使用的技能、工具或资料权限当前不可用。"
        reason += " 当前可使用通用及 " + "、".join(departments) + " 能力。"
    return {
        "read_only": bool(missing),
        "reason": reason,
        "departments": departments,
        "missing_departments": lost,
    }


def display_claims(metadata):
    """Unexecuted selections can affect visibility without making the conversation read-only."""
    choice = metadata.get("department_query") or {}
    scope = metadata.get("requested_scope", {})
    if not isinstance(choice, dict) or not isinstance(scope, dict):
        return [UNKNOWN]
    skills = choice.get("skills", [])
    departments = scope.get("query_departments", [])
    if not isinstance(skills, list) or not isinstance(departments, list):
        return [UNKNOWN]
    claims = []
    for skill in skills:
        if not isinstance(skill, dict) or not (skill.get("id") and skill.get("version")):
            return [UNKNOWN]
        claims.append({"skill": skill["id"], "version": skill["version"]})
    if choice.get("selected_skill"):
        claims.append({"skill": choice["selected_skill"]})
    if metadata.get("requested_skill_id"):
        claims.append({"skill": metadata["requested_skill_id"]})
    claims.extend({"department": d} for d in departments)
    return claims


def visible_history(messages, principal):
    rules = catalog.policies()
    return [
        item
        for item, basis in zip(messages, message_claims(messages))
        if all(
            allowed(principal, c, rules)
            for c in [*basis, *display_claims(item.get("metadata") or {})]
        )
    ]


def present(session, principal):
    messages = session.get("messages", [])
    bases = message_claims(messages)
    rules = catalog.policies()
    access = evaluate(principal, (c for group in bases for c in group), rules)
    visible = []
    hidden = False
    for item, basis in zip(messages, bases):
        if all(
            allowed(principal, c, rules)
            for c in [*basis, *display_claims(item.get("metadata") or {})]
        ):
            visible.append(item)
        else:
            hidden = True
            visible.append(
                {
                    **{
                        k: item[k]
                        for k in ("message_id", "role", "created_at")
                        if k in item
                    },
                    "content": PLACEHOLDER,
                    "metadata": {"restricted": True},
                }
            )
    title = (
        "只读归档对话"
        if access["read_only"]
        else "值班对话"
        if hidden
        else session["title"]
    )
    return {**session, "title": title, "messages": visible, "access": access}


def require_session(session_id, principal=None):
    principal = principal or refresh_principal()
    if not employee(principal) or not session_id:
        return
    try:
        messages = sessions.access_history(session_id)
    except ValueError:
        raise LoginProblem(404, "SESSION_NOT_FOUND", "会话不存在或正在删除") from None
    require_claims(principal, (c for group in message_claims(messages) for c in group))


def require_claims(principal, claims):
    access = evaluate(principal, claims)
    if access["read_only"]:
        raise LoginProblem(
            403, "SESSION_READ_ONLY", "此对话已转为只读归档。" + access["reason"]
        )


@dataclass
class TurnAccess:
    session_id: str
    message_id: int
    claims: list = field(default_factory=list)
    departments: tuple = ()
    equipment_ids: tuple = ()
    process_steps: tuple = ()
    tools: frozenset = frozenset()
    question: str = ""
    pending: list = field(default_factory=list)

    def subject(self, principal):
        if not self.departments and getattr(principal, "management", None) is None:
            return principal
        return scoped_principal(principal, self.departments)

    def check(self):
        principal = refresh_principal()
        require_session(self.session_id, principal)
        require_claims(principal, self.claims)
        if (
            not set(self.departments) <= set(catalog.capability_departments(principal))
            or self.pending and evaluate(principal, self.pending)["read_only"]
        ):
            raise LoginProblem(
                403, "QUERY_SCOPE_DENIED", "当前权限已变化，本轮受限查询已停止。"
            )
        return principal

    def used(self, *claims):
        additional = [c for c in unique(claims) if c not in self.claims]
        if additional:
            sessions.record_message_access(self.session_id, self.message_id, additional)
            self.claims.extend(additional)
        self.check()


def current_turn():
    return _turn.get()


def start_turn(session_id, message):
    if employee(current_principal()):
        guard = TurnAccess(session_id, message["message_id"])
        _turn.set(guard)
        return guard
    return None
