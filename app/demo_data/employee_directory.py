"""Local LDAP simulation (bind and directory lookup), with an independent read-only duty source."""

from __future__ import annotations

import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path

from ..core.employee_directory import EmployeeSources
from ..persistence.personnel_directory import DutyRoleQuery, PersonnelQuery


# Directory identities. Membership alone grants no duty role.
EMPLOYEES = (
    ("EPI", "MOCK001", "MOCK002"),
    ("PH", "MOCK003", "MOCK004"),
    ("ET", "MOCK005", "MOCK006"),
    ("TF", "MOCK007", "MOCK008"),
    ("DF", "MOCK009", "MOCK010"),
    ("WET", "MOCK011", "MOCK012"),
    ("CP", "MOCK015", "MOCK016"),
)
# Separate synthetic SQL view. No inferred role from ID, directory order or admin grants.
_DUTY_ROWS = (
    ("MOCK001", "EPI", "PE"), ("MOCK002", "EPI", "EE"),
    ("MOCK003", "PH", "PE"), ("MOCK004", "PH", "EE"),
    ("MOCK005", "ET", "PE"), ("MOCK006", "ET", "EE"),
    ("MOCK007", "TF", "PE"), ("MOCK008", "TF", "EE"),
    ("MOCK009", "DF", "PE"), ("MOCK010", "DF", "EE"),
    ("MOCK011", "WET", "PE"), ("MOCK012", "WET", "EE"),
    ("MOCK015", "CP", "PE"), ("MOCK016", "CP", "EE"),
)
# Seed display names for the isolated local personnel database.
_DISPLAY_NAMES = {
    "MOCK001": "林知远", "MOCK002": "陈舒",
    "MOCK003": "郑嘉宁", "MOCK004": "何川",
    "MOCK005": "许言", "MOCK006": "周宁",
    "MOCK007": "方可", "MOCK008": "程立",
    "MOCK009": "陆文", "MOCK010": "姚晴",
    "MOCK011": "沈一航", "MOCK012": "杜衡",
    "MOCK014": "小满", "MOCK015": "梁安",
    "MOCK016": "宋乔", "MOCK017": "温凯",
    "MOCK018": "俞青", "000042": "黎安",
}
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
        connection.execute("CREATE TABLE employees (ID_NO TEXT, department TEXT, display_name TEXT)")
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
        connection.executemany(
            "INSERT INTO employees (ID_NO, department, display_name) VALUES (?, ?, ?)",
            [(employee, dept, _DISPLAY_NAMES.get(employee)) for employee, dept in rows],
        )
        connection.execute("PRAGMA query_only=ON")
        yield connection


@contextmanager
def mock_duty_table():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE DUTY_ROLES (ID_NO TEXT, DEPARTMENT TEXT, DUTY_ROLE TEXT)")
        connection.executemany("INSERT INTO DUTY_ROLES VALUES (?, ?, ?)", _DUTY_ROWS)
        connection.execute("PRAGMA query_only=ON")
        yield connection


@contextmanager
def configured_mock_personnel_database(path: str):
    database = Path(path)
    if not database.is_absolute():
        raise ValueError("The local personnel database path must be absolute")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        yield connection


def mock_employee_sources() -> EmployeeSources:
    database = os.environ.get("FAB_MOCK_PERSONNEL_DATABASE_PATH", "").strip()
    connection_factory = mock_personnel_table
    if database:
        connection_factory = partial(configured_mock_personnel_database, database)
    personnel = PersonnelQuery(
        connection_factory, "employees", "department", name_column="display_name"
    )
    duty_path = os.environ.get("FAB_MOCK_DUTY_DATABASE_PATH", "").strip()
    # Never attach the built-in assignments to a different local directory.
    jobs = None if database else DutyRoleQuery(mock_duty_table)
    if duty_path:
        jobs = DutyRoleQuery(partial(configured_mock_personnel_database, duty_path))
    return EmployeeSources(
        verify_mock_credentials, personnel, lookup_name=personnel.display_name, shift_roles=jobs
    )
