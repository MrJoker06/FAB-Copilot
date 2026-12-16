"""Revocable local employee logins in the instance's application state database."""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..core.employee_directory import LoginProblem, login_required
from .database import db_session


SESSION_SECONDS = 8 * 60 * 60
DIRECTORY_FRESH_SECONDS = 5 * 60
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def _token_key(token: str, realm: str) -> str:
    if not _TOKEN.fullmatch(token):
        raise login_required()
    return hashlib.blake2s((realm + token).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class EmployeeSessions:
    path: Path
    tenant: str
    clock: Callable[[], float] = time.time
    realm: str = ""

    def issue(
        self, employee_id: str, department: str, checked_at: float, previous: str
    ) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with db_session(self.path) as db:
            db.execute(
                "DELETE FROM employee_login_sessions WHERE expires_at <= ?", (now,)
            )
            if _TOKEN.fullmatch(previous):
                db.execute(
                    "DELETE FROM employee_login_sessions WHERE token_key=? AND tenant=?",
                    (_token_key(previous, self.realm), self.tenant),
                )
            db.execute(
                "INSERT INTO employee_login_sessions (token_key, tenant, id_no, department, checked_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    _token_key(token, self.realm),
                    self.tenant,
                    employee_id,
                    department,
                    checked_at,
                    now + SESSION_SECONDS,
                ),
            )
            db.commit()
        return token

    def resolve(
        self, token: str, department_for: Callable[[str], str]
    ) -> tuple[str, str]:
        key = _token_key(token, self.realm)
        now = self.clock()
        with db_session(self.path) as db:
            row = db.execute(
                "SELECT id_no, department, checked_at FROM employee_login_sessions "
                "WHERE token_key=? AND tenant=? AND expires_at>?",
                (key, self.tenant, now),
            ).fetchone()
            if row is None:
                raise login_required()
            if 0 <= now - row["checked_at"] < DIRECTORY_FRESH_SECONDS:
                return row["id_no"], row["department"]
            # No write lock while waiting on the directory. An outage leaves the
            # stale record suspended; concurrent logout must win over a refresh.
            try:
                department = department_for(row["id_no"])
            except LoginProblem as problem:
                if problem.status == 403:
                    self.revoke(token)
                raise
            db.execute(
                "UPDATE employee_login_sessions SET department=?, checked_at=? "
                "WHERE token_key=? AND tenant=? AND checked_at=?",
                (department, now, key, self.tenant, row["checked_at"]),
            )
            finished_at = self.clock()
            current = db.execute(
                "SELECT id_no, department FROM employee_login_sessions "
                "WHERE token_key=? AND tenant=? AND expires_at>? AND checked_at>?",
                (key, self.tenant, finished_at, finished_at - DIRECTORY_FRESH_SECONDS),
            ).fetchone()
            db.commit()
            if current is None:
                raise login_required()
            return current["id_no"], current["department"]

    def revoke(self, token: str) -> None:
        if _TOKEN.fullmatch(token):
            with db_session(self.path) as db:
                db.execute(
                    "DELETE FROM employee_login_sessions WHERE token_key=? AND tenant=?",
                    (_token_key(token, self.realm), self.tenant),
                )
                db.commit()
