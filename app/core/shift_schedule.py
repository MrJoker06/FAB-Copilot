"""Shift identity and windows used by the checklist and shift data sources."""

from datetime import datetime, time, timedelta, timezone

ROLES = ("PE", "EE")
SHIFT_TZ = timezone(timedelta(hours=8))
CHECK_REFERENCE_PATTERN = (r"^(PE|EE)/20[0-9]{2}-[0-9]{2}-[0-9]{2}/(day|night)/[a-z-]{1,24}"
                           r"(?:/gan/[0-9]{8}T[0-9]{6}/(?:all|[A-Z]{2,3}(?:-[A-Z]{2,3}){0,6}))?$")


class ChecklistError(ValueError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def allowed_roles(principal):
    if getattr(principal, "duty_lookup_failed", False):
        raise ChecklistError(503, "DUTY_ROLE_UNAVAILABLE", "岗位查询暂不可用，请稍后重试")
    if getattr(principal, "authentication_scheme", "") != "verified":
        return ROLES
    roles = {role.upper() for role in principal.roles}
    return tuple(role for role in ROLES if role in roles)


def shift_window(work_date, shift):
    start = datetime.combine(work_date, time(8 if shift == "day" else 20), SHIFT_TZ)
    end = start + timedelta(hours=12)
    return start, end
