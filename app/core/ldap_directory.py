"""Optional, read-only LDAPS employee provider. Never creates application roles."""

from __future__ import annotations

import os
import re
import ssl
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from ldap3 import BASE, NONE, SIMPLE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import parse_dn

from .identity_contracts import valid_identifier


def _attribute(name: str, default: str) -> str:
    value = os.getenv("FAB_LDAP_" + name + "_ATTRIBUTE", default).strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", value):
        raise ValueError("Invalid LDAP attribute")
    return value


class Directory:
    """Use separate TLS connections for read-only lookup and employee bind."""

    def __init__(self):
        endpoint = urlsplit(os.environ["FAB_LDAP_URI"])
        if (endpoint.scheme != "ldaps" or not endpoint.hostname or endpoint.username is not None
                or endpoint.path not in ("", "/") or endpoint.query or endpoint.fragment
                or endpoint.port == 0):
            raise ValueError("Expected LDAPS server URI")
        ca = Path(os.environ["FAB_LDAP_CA_FILE"])
        if not ca.is_absolute() or not ca.is_file():
            raise ValueError("Missing LDAP trust bundle")
        self.server = Server(
            endpoint.hostname, port=endpoint.port or 636, use_ssl=True,
            tls=Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=str(ca), sni=endpoint.hostname),
            connect_timeout=4, get_info=NONE,
        )
        self.base = os.environ["FAB_LDAP_BASE_DN"].strip()
        self.reader = os.environ["FAB_LDAP_BIND_DN"].strip()
        self._password = os.environ["FAB_LDAP_BIND_PASSWORD"]
        if not self._password or not parse_dn(self.reader) or not parse_dn(self.base):
            raise ValueError("Missing directory configuration")
        self.login = _attribute("LOGIN", "uid")
        self.id_no = _attribute("ID", "employeeNumber")
        self.name = _attribute("NAME", "displayName")
        self.home = _attribute("DEPARTMENT", "ou")
        self.job = _attribute("DUTY", "") if os.getenv("FAB_LDAP_DUTY_ATTRIBUTE") else None

    def _connection(self, dn, password):
        return Connection(
            self.server, user=dn, password=password, authentication=SIMPLE,
            auto_referrals=False, read_only=True, receive_timeout=5, check_names=False,
        )

    @contextmanager
    def _read(self):
        connection = self._connection(self.reader, self._password)
        try:
            if not connection.bind():
                raise ConnectionError("Directory reader unavailable")
            yield connection
        finally:
            connection.unbind()

    def ready(self):
        with self._read() as reader:
            return bool(reader.search(self.base, "(objectClass=*)", BASE, attributes=["1.1"]))

    @staticmethod
    def _single(entry, attribute, *, optional=False):
        values = entry.entry_raw_attributes.get(attribute, [])
        if not values and optional:
            return ""
        if len(values) != 1:
            raise ValueError("Missing or ambiguous directory attribute")
        return values[0].decode("utf-8").strip()

    def _lookup(self, attribute, value, fields):
        with self._read() as reader:
            reader.search(
                self.base, f"({attribute}={escape_filter_chars(value)})",
                attributes=list(dict.fromkeys([self.id_no, *fields])), size_limit=2, time_limit=4,
            )
            if reader.result["result"] != 0 or any(r["type"] != "searchResEntry" for r in reader.response):
                raise ConnectionError("Incomplete employee search")
            if not reader.entries:
                return None
            entry, = reader.entries
            return entry

    def verify(self, login, password):
        if not password:
            return None
        account = self._lookup(self.login, login, [])
        if account is None:
            return None
        connection = self._connection(account.entry_dn, password)
        try:
            if not connection.bind():
                if connection.result and connection.result["result"] == 49:
                    return None
                raise ConnectionError("Employee bind failed")
        finally:
            connection.unbind()
        employee = self._single(account, self.id_no)
        if not valid_identifier(employee):
            raise ValueError("Invalid employee number")
        # A duplicate or reassigned ID must not inherit another employee's grants.
        canonical = self._lookup(self.id_no, employee, [])
        if canonical is None or canonical.entry_dn != account.entry_dn:
            raise ValueError("Employee mapping changed")
        return employee

    def _employee(self, employee, fields):
        from .employee_directory import LoginProblem

        try:
            entry = self._lookup(self.id_no, employee, fields)
            if entry is None:
                raise LoginProblem(403, "EMPLOYEE_NOT_LISTED", "未找到有效员工记录")
            if self._single(entry, self.id_no) != employee:
                raise ValueError("Inconsistent directory result")
            return entry
        except (LDAPException, OSError, ValueError, TypeError, KeyError):
            raise LoginProblem(503, "PERSONNEL_UNAVAILABLE", "人员目录暂不可用") from None

    def department(self, employee):
        from .employee_directory import LoginProblem, personnel_department

        entry = self._employee(employee, [self.home])
        try:
            return personnel_department([(self._single(entry, self.home),)])
        except ValueError:
            raise LoginProblem(403, "EMPLOYEE_DIRECTORY_CONFLICT", "无法确认唯一主部门") from None

    def display_name(self, employee):
        return self._single(self._employee(employee, [self.name]), self.name, optional=True)

    def duties(self, employee, department):
        if not self.job:
            return ()
        entry = self._employee(employee, [self.home, self.job])
        if self._single(entry, self.home).upper() != department:
            raise ValueError("Department changed")
        duty = self._single(entry, self.job, optional=True).upper()
        if duty and duty not in ("PE", "EE"):
            raise ValueError("Unknown duty")
        return (duty,) if duty else ()
