"""Per-tenant personal administrators and time-bounded business support."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from ..core.employee_directory import (
    OPEN_DEPARTMENTS,
    LoginProblem,
    ManagementScope,
    access_departments,
    require_department_access,
)
from .database import db_session


def _grant(row, now):
    grant = dict(row)
    if grant["revoked_at"] is not None:
        status = "revoked"
    elif grant["ends_at"] is not None and grant["ends_at"] <= now:
        status = "expired"
    elif grant["starts_at"] > now:
        status = "scheduled"
    else:
        status = "active"
    grant["status"] = status
    return grant


_GRANT_FIELDS = (
    "grant_id, department, starts_at, ends_at, granted_by, revoked_at, revoked_by"
)


@dataclass(frozen=True)
class ResourceAdministration:
    """A personal administrator. Resource stores check and audit their own writes."""

    actor: str
    tenant: str
    scope: ManagementScope

    def allows(self, access):
        return self.scope.covers(access_departments(access))

    def require(self, access):
        self.scope.require(access_departments(access))

    def validate_new(self, access):
        self.require(access)
        if not access_departments(access).issubset(OPEN_DEPARTMENTS):
            raise LoginProblem(422, "DEPARTMENT_NOT_OPEN", "请选择已开放的部门")

    def event(self, subject, before, after):
        return dict(
            actor=self.actor,
            tenant=self.tenant,
            occurred_at=time.time(),
            subject=subject,
            before=before,
            after=after,
        )

    def record(self, db, subject, before, after):
        if before != after:
            db.execute(
                "CREATE TABLE IF NOT EXISTS resource_access_audit "
                "(event_id INTEGER PRIMARY KEY, event_json TEXT NOT NULL)"
            )
            db.execute(
                "INSERT INTO resource_access_audit(event_json) VALUES (?)",
                (json.dumps(self.event(subject, before, after), ensure_ascii=False),),
            )


@dataclass(frozen=True)
class EmployeeAccess:
    path: Path
    tenant: str

    def _scope(self, db, employee):
        row = db.execute(
            "SELECT role, departments FROM employee_admin_roles WHERE tenant=? AND id_no=?",
            (self.tenant, employee),
        ).fetchone()
        if not row:
            return ManagementScope()
        departments = (
            sorted(OPEN_DEPARTMENTS)
            if row["role"] == "super_admin"
            else json.loads(row["departments"])
        )
        return ManagementScope(row["role"], tuple(departments))

    def _audit(self, db, actor, action, subject, before, after, now):
        db.execute(
            "INSERT INTO employee_access_audit (tenant,occurred_at,actor,action,subject,before_json,after_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (
                self.tenant,
                now,
                actor,
                action,
                subject,
                json.dumps(before),
                json.dumps(after),
            ),
        )

    def admit_login(self, employee, department, configured_id):
        # Both the employee ID and department have been verified by their sources.
        with db_session(self.path) as db, db:
            if configured_id and employee == configured_id:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute(
                    "SELECT 1 FROM employee_admin_roles WHERE tenant=? AND role='super_admin'",
                    (self.tenant,),
                ).fetchone():
                    db.execute(
                        "INSERT INTO employee_admin_roles VALUES (?,?,'super_admin','[]')",
                        (self.tenant, employee),
                    )
                    self._audit(
                        db, employee, "bootstrap", employee, None,
                        asdict(self._scope(db, employee)), time.time(),
                    )
            require_department_access(department, self._scope(db, employee).role)

    def rights(self, employee):
        with db_session(self.path) as db, db:
            db.execute("BEGIN")
            now = time.time()
            rows = db.execute(
                "SELECT DISTINCT department FROM employee_support_grants WHERE tenant=? AND id_no=? "
                "AND revoked_at IS NULL AND starts_at<=? AND (ends_at IS NULL OR ends_at>?) ORDER BY department",
                (self.tenant, employee, now, now),
            )
            return self._scope(db, employee), tuple(row[0] for row in rows)

    def set_role(self, actor, employee, role, departments):
        with db_session(self.path) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._scope(db, actor).require_super()
            before = self._scope(db, employee)
            if role == "admin":
                if departments is None:
                    departments = (
                        before.departments
                        if before.role == "admin"
                        else OPEN_DEPARTMENTS
                    )
                if not set(departments).issubset(OPEN_DEPARTMENTS):
                    raise LoginProblem(422, "DEPARTMENT_NOT_OPEN", "请选择已开放的部门")
                scope = ManagementScope(role, tuple(sorted(set(departments))))
            elif role == "super_admin":
                scope = ManagementScope(role, tuple(sorted(OPEN_DEPARTMENTS)))
            else:
                scope = ManagementScope()
            if scope == before:
                return scope
            if (
                before.role == "super_admin"
                and db.execute(
                    "SELECT COUNT(*) FROM employee_admin_roles WHERE tenant=? AND role='super_admin'",
                    (self.tenant,),
                ).fetchone()[0]
                == 1
            ):
                raise LoginProblem(409, "LAST_SUPER_ADMIN", "请先任命另一位超级管理员")
            if role == "engineer":
                db.execute(
                    "DELETE FROM employee_admin_roles WHERE tenant=? AND id_no=?",
                    (self.tenant, employee),
                )
            else:
                db.execute(
                    "INSERT INTO employee_admin_roles VALUES (?,?,?,?) ON CONFLICT(tenant,id_no) "
                    "DO UPDATE SET role=excluded.role, departments=excluded.departments",
                    (self.tenant, employee, role, json.dumps(scope.departments)),
                )
            self._audit(
                db, actor, "role", employee, asdict(before), asdict(scope), time.time()
            )
            return scope

    def grant(self, actor, employee, department, starts_at, ends_at):
        with db_session(self.path) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._scope(db, actor).require({department})
            now = time.time()
            start = now if starts_at is None else starts_at
            if department not in OPEN_DEPARTMENTS or (
                ends_at is not None and ends_at <= max(now, start)
            ):
                raise LoginProblem(
                    422, "SUPPORT_PERIOD_INVALID", "请选择开放部门及有效支援时段"
                )
            overlap = db.execute(
                f"SELECT {_GRANT_FIELDS} FROM employee_support_grants WHERE tenant=? AND id_no=? AND department=? "
                "AND revoked_at IS NULL AND (ends_at IS NULL OR ends_at>?) AND (? IS NULL OR starts_at<?)",
                (self.tenant, employee, department, start, ends_at, ends_at),
            ).fetchone()
            if overlap:
                if overlap["ends_at"] == ends_at and (
                    overlap["starts_at"] == start
                    or starts_at is None
                    and overlap["starts_at"] <= now
                ):
                    return _grant(overlap, now)
                raise LoginProblem(
                    409,
                    "SUPPORT_PERIOD_OVERLAP",
                    "该部门已有重叠的支援时段，请核对现有记录",
                )
            cursor = db.execute(
                "INSERT INTO employee_support_grants(tenant,id_no,department,starts_at,ends_at,granted_by) "
                "VALUES (?,?,?,?,?,?)",
                (self.tenant, employee, department, start, ends_at, actor),
            )
            added = _grant(
                db.execute(
                    f"SELECT {_GRANT_FIELDS} FROM employee_support_grants WHERE grant_id=?",
                    (cursor.lastrowid,),
                ).fetchone(),
                now,
            )
            self._audit(db, actor, "grant", employee, None, added, now)
            return added

    def revoke(self, actor, employee, grant_id):
        with db_session(self.path) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                f"SELECT {_GRANT_FIELDS} FROM employee_support_grants WHERE tenant=? AND id_no=? AND grant_id=?",
                (self.tenant, employee, grant_id),
            ).fetchone()
            if row is None:
                raise LoginProblem(404, "SUPPORT_NOT_FOUND", "未找到该工号的支援记录")
            self._scope(db, actor).require({row["department"]})
            now = time.time()
            before = _grant(row, now)
            if before["status"] in {"expired", "revoked"}:
                return before
            after = dict(before, revoked_at=now, revoked_by=actor, status="revoked")
            db.execute(
                "UPDATE employee_support_grants SET revoked_at=?,revoked_by=? WHERE grant_id=?",
                (now, actor, grant_id),
            )
            self._audit(db, actor, "revoke", employee, before, after, now)
            return after

    def profile(self, employee, department, *, manager=None):
        with db_session(self.path) as db, db:
            db.execute("BEGIN")
            scope = self._scope(db, employee)
            now = time.time()
            visible = self._scope(db, manager) if manager is not None else None
            if visible is not None:
                visible.require(())
                require_department_access(department, visible.role)
            rows = db.execute(
                f"SELECT {_GRANT_FIELDS} FROM employee_support_grants WHERE tenant=? AND id_no=? "
                "ORDER BY starts_at DESC, grant_id DESC",
                (self.tenant, employee),
            )
            grants = [
                _grant(row, now)
                for row in rows
                if visible is None or visible.covers({row["department"]})
            ]
            recent = [g for g in grants if g["status"] in {"revoked", "expired"}]
            recent.sort(
                key=lambda g: (
                    g["revoked_at"] if g["revoked_at"] is not None else g["ends_at"]
                ),
                reverse=True,
            )
            result = {
                "id_no": employee,
                "main_department": department,
                "as_of": now,
                "open_departments": sorted(OPEN_DEPARTMENTS),
                "support": [
                    g for g in grants if g["status"] in {"active", "scheduled"}
                ],
                "recent": recent[:20],
            }
            if visible is None or visible.role == "super_admin":
                result["management"] = asdict(scope)
            if visible is not None and visible.role == "super_admin":
                rows = db.execute(
                    "SELECT occurred_at,actor,before_json,after_json FROM employee_access_audit "
                    "WHERE tenant=? AND subject=? AND action IN ('role','bootstrap') ORDER BY event_id DESC LIMIT 20",
                    (self.tenant, employee),
                )
                result["role_history"] = [
                    {
                        "at": row["occurred_at"],
                        "actor": row["actor"],
                        "before": json.loads(row["before_json"]),
                        "after": json.loads(row["after_json"]),
                    }
                    for row in rows
                ]
            return result
