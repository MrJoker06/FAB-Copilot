"""One-time, loopback-only credentials for the isolated local preview."""

from __future__ import annotations

import os
import secrets
import threading
import time

from ..core.employee_directory import EmployeeSources
from .employee_directory import mock_employee_sources


PREVIEW_EMPLOYEE_ID = "MOCK014"


class PreviewCredential:
    """Allow the launcher's ticket exactly once without persisting it."""

    def __init__(self, ticket: str, expires_at: float):
        if len(ticket) < 32:
            raise ValueError("preview ticket is missing or too short")
        self._ticket = ticket
        self._expires_at = expires_at
        self._used = False
        self._lock = threading.Lock()

    def verify(self, employee_id: str, password: str) -> str | None:
        with self._lock:
            if self._used:
                return None
            if time.time() >= self._expires_at:
                return None
            if employee_id != PREVIEW_EMPLOYEE_ID:
                return None
            if not secrets.compare_digest(password, self._ticket):
                return None
            self._used = True
            return PREVIEW_EMPLOYEE_ID


def preview_employee_sources(
    ticket: str | None = None, expires_at: float | None = None
) -> EmployeeSources:
    """Return only the preview administrator identity and no reusable password."""
    raw_expiry = os.environ.get("FAB_PREVIEW_TICKET_EXPIRES_AT", "")
    try:
        expiry = float(raw_expiry) if expires_at is None else expires_at
    except ValueError as error:
        raise ValueError("preview ticket expiry is invalid") from error
    if expiry <= time.time():
        raise ValueError("preview ticket is expired")
    credential = PreviewCredential(ticket or os.environ.get("FAB_PREVIEW_TICKET", ""), expiry)
    base = mock_employee_sources()

    def preview_roles(employee_id: str, department: str) -> tuple[str, ...]:
        if employee_id == PREVIEW_EMPLOYEE_ID:
            # The employee's personnel department remains MFG.  The preview
            # request layer selects PH as its demo duty context.
            return ("PE", "EE")
        return base.duty_roles(employee_id, department) or ()

    return EmployeeSources(
        credential.verify,
        base.department,
        lookup_name=base.lookup_name,
        shift_roles=preview_roles,
        check_ready=lambda: True,
    )
