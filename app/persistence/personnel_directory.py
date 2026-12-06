"""Read the one department column via an Oracle-compatible, named-bind query."""

from __future__ import annotations

import re
from contextlib import closing

from ..core.employee_directory import LoginProblem, personnel_department


class PersonnelQuery:
    def __init__(self, connection_factory, table: str, department_column: str):
        names = table.split(".")
        if len(names) > 2 or not all(
            re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)
            for name in [*names, department_column]
        ):
            raise ValueError("Invalid personnel table or department column")
        self.connection_factory = connection_factory
        self.statement = f"SELECT {department_column} FROM {table} WHERE ID_NO = :id_no"

    def __call__(self, employee_id: str) -> str:
        try:
            with (
                self.connection_factory() as connection,
                closing(connection.cursor()) as cursor,
            ):
                cursor.execute(self.statement, {"id_no": employee_id})
                rows = cursor.fetchmany(2)
        except Exception:
            raise LoginProblem(
                503, "PERSONNEL_UNAVAILABLE", "人员查询暂不可用，请稍后重试"
            ) from None
        return personnel_department(rows)
