"""Offline credentials and a separate, synthetic personnel table for P1."""

from __future__ import annotations

import os
import secrets
import sqlite3
from contextlib import closing, contextmanager

from ..core.employee_directory import EmployeeSources
from ..persistence.personnel_directory import PersonnelQuery


# PE and EE fixtures for the enabled business departments.
EMPLOYEES = (
    ("EPI", "MOCK001", "MOCK002"),
    ("PH", "MOCK003", "MOCK004"),
    ("ET", "MOCK005", "MOCK006"),
    ("TF", "MOCK007", "MOCK008"),
    ("DF", "MOCK009", "MOCK010"),
    ("WET", "MOCK011", "MOCK012"),
    ("CP", "MOCK015", "MOCK016"),
)
_CREDENTIAL_IDS = frozenset(f"MOCK{number:03}" for number in range(1, 19)) | {
    "000042",
    "MOCK-CONFLICT",
    "MOCK-BLANK",
}


def verify_mock_credentials(employee_id: str, password: str) -> str | None:
    configured = os.environ.get("FAB_MOCK_EMPLOYEE_PASSWORD")
    if not configured:
        raise RuntimeError("Mock credential verifier is not configured")
    matches = secrets.compare_digest(password.encode(), configured.encode())
    return employee_id if matches and employee_id in _CREDENTIAL_IDS else None


@contextmanager
def mock_personnel_table():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE employees (ID_NO TEXT, department TEXT)")
        rows = [(employee, dept) for dept, pe, ee in EMPLOYEES for employee in (pe, ee)]
        # MOCK013 authenticates but has no personnel row. This is not a termination record.
        rows.extend(
            [
                ("000042", "PH"),
                ("MOCK014", "MFG"),
                ("MOCK017", "MFG"),
                ("MOCK018", "IT"),
                ("MOCK-BLANK", None),
                ("MOCK-CONFLICT", "ET"),
                ("MOCK-CONFLICT", "WET"),
            ]
        )
        connection.executemany("INSERT INTO employees VALUES (?, ?)", rows)
        connection.execute("PRAGMA query_only=ON")
        yield connection


def mock_employee_sources() -> EmployeeSources:
    return EmployeeSources(
        verify_mock_credentials,
        PersonnelQuery(mock_personnel_table, "employees", "department"),
    )
