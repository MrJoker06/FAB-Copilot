"""Resolve the deployment-selected checklist reader on the server."""
from datetime import date
from importlib.metadata import entry_points
import os

from ..core.shift_schedule import ChecklistError, allowed_roles


def checklist(principal, role, work_date, shift):
    if role not in allowed_roles(principal):
        raise ChecklistError(403, "CAPABILITY_DENIED", "当前身份无权查看该岗位的开班检查")
    if shift not in {"day", "night"} or not 2000 <= work_date.year < 2100:
        raise ChecklistError(422, "VALIDATION_ERROR", "无效的班次或日期")
    name = os.getenv("FAB_DUTY_CHECKLIST_SOURCE", "").strip()
    if not name:
        raise ChecklistError(503, "SOURCE_UNAVAILABLE", "尚未配置开班检查来源。")
    if name == "demo":
        from ..demo_data.shift_checklist import checklist as reader
    else:
        providers = tuple(entry_points(group="fab_agent.shift_checklists", name=name))
        if len(providers) != 1:
            raise ChecklistError(503, "SOURCE_UNAVAILABLE", "开班检查来源不可用。")
    try:
        if name != "demo":
            reader = providers[0].load()
        result = reader(principal, role, work_date, shift)
        if (result["role"], result["work_date"], result["shift"]) != (role, work_date.isoformat(), shift):
            raise ValueError("source scope mismatch")
        checks = result["checks"]
        if not isinstance(checks, list) or any(
            check["reference"] != f"{role}/{work_date}/{shift}/{check['id']}" for check in checks
        ):
            raise ValueError("invalid source references")
        return result
    except ChecklistError:
        raise
    except Exception:
        raise ChecklistError(503, "SOURCE_UNAVAILABLE", "读取开班检查来源失败。") from None


def read_check(principal, reference):
    role, work_date, shift, check_id = reference.split("/")
    try:
        day = date.fromisoformat(work_date)
    except ValueError:
        raise ChecklistError(422, "VALIDATION_ERROR", "无效的班次日期") from None
    result = checklist(principal, role, day, shift)
    for check in result["checks"]:
        if check["id"] == check_id:
            return check
    raise ChecklistError(404, "RESULT_UNAVAILABLE", "开班检查项不存在")
