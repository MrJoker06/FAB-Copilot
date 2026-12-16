"""Read personnel data through Oracle-compatible, named-bind queries."""

from __future__ import annotations

import re
from contextlib import closing

from ..core.employee_directory import LoginProblem, personnel_department


class PersonnelQuery:
    def __init__(
        self, connection_factory, table: str, department_column: str, *, name_column: str | None = None
    ):
        names = table.split(".")
        columns = [department_column] if name_column is None else [department_column, name_column]
        if len(names) > 2 or not all(
            re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)
            for name in [*names, *columns]
        ):
            raise ValueError("Invalid personnel table or department column")
        self.connection_factory = connection_factory
        self.statement = f"SELECT {department_column} FROM {table} WHERE ID_NO = :id_no"

        self.name_statement = (
            f"SELECT {name_column} FROM {table} WHERE ID_NO = :id_no"
            if name_column is not None
            else None
        )

    def _rows(self, statement: str, employee_id: str):
        with (
            self.connection_factory() as connection,
            closing(connection.cursor()) as cursor,
        ):
            cursor.execute(statement, {"id_no": employee_id})
            return cursor.fetchmany(2)

    def display_name(self, employee_id: str) -> str | None:
        if self.name_statement is None:
            return None
        rows = self._rows(self.name_statement, employee_id)
        if len(rows) != 1 or not isinstance(rows[0][0], str):
            return None
        return rows[0][0].strip() or None

    def __call__(self, employee_id: str) -> str:
        try:
            rows = self._rows(self.statement, employee_id)
        except Exception:
            raise LoginProblem(
                503, "PERSONNEL_UNAVAILABLE", "人员查询暂不可用，请稍后重试"
            ) from None
        return personnel_department(rows)



class DutyRoleQuery:
    """Read the employee's home-department assignment from a deployment-owned view."""

    def __init__(self, connection_factory):
        self.connection_factory = connection_factory

    def __call__(self, employee_id: str, department: str) -> tuple[str, ...]:
        with self.connection_factory() as connection, closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT DISTINCT ID_NO, DEPARTMENT, DUTY_ROLE FROM DUTY_ROLES "
                "WHERE ID_NO = :id_no AND DEPARTMENT = :department",
                {"id_no": employee_id, "department": department},
            )
            rows = cursor.fetchmany(2)
        if not rows:
            return ()
        # A conflicting view must not silently grant both jobs or a different department.
        (row,) = rows
        if row[0] != employee_id or row[1] != department:
            raise ValueError("Inconsistent duty assignment")
        role = row[2]
        if role is None or (isinstance(role, str) and not role.strip()):
            return ()
        if role not in ("PE", "EE"):
            raise ValueError("Invalid duty assignment")
        return (role,)
