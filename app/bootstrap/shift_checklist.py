"""Resolve the deployment-selected checklist reader on the server."""
from dataclasses import replace
from datetime import date, datetime
from importlib.metadata import entry_points
import os

from ..core.shift_schedule import SHIFT_TZ, ChecklistError, allowed_roles


def checklist(principal, role, work_date, shift, *, as_of=None, selection=None):
    jobs = allowed_roles(principal)
    if not jobs and getattr(principal, "main_department", None):
        raise ChecklistError(403, "DUTY_ROLE_UNASSIGNED", "主部门尚未分配开班岗位")
    if role not in jobs:
        raise ChecklistError(403, "CAPABILITY_DENIED", "当前身份无权查看该岗位的开班检查")
    if shift not in {"day", "night"} or not 2000 <= work_date.year < 2100:
        raise ChecklistError(422, "VALIDATION_ERROR", "无效的班次或日期")
    department = getattr(principal, "duty_department", None)
    if department:
        if (department not in principal.modules
                or (department != principal.main_department and not principal.isolated_preview)):
            raise ChecklistError(403, "CAPABILITY_DENIED", "当前岗位不适用于该部门")
        # A support grant or administrator scope does not confer a second duty assignment.
        principal = replace(principal, modules=(department,), support_departments=())
    name = os.getenv("FAB_DUTY_CHECKLIST_SOURCE", "").strip()
    if not name:
        raise ChecklistError(503, "SOURCE_UNAVAILABLE", "尚未配置开班检查来源。")
    if name == "gan":
        from ..demo_data.gan_shift import checklist as gan

        try:
            return gan(principal, role, work_date, shift, as_of=as_of, selection=selection)
        except ChecklistError:
            raise
        except Exception:
            raise ChecklistError(503, "SOURCE_UNAVAILABLE", "GaN 合成班次来源读取失败。") from None
    if selection is not None or as_of is not None:
        raise ChecklistError(409, "SOURCE_UNAVAILABLE", "当前来源无法复核这份合成回放。")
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
    try:
        role, work_date, shift, check_id, *suffix = reference.split("/")
        day = date.fromisoformat(work_date)
        options = {}
        if suffix:
            kind, stamp, scope = suffix
            if kind != "gan":
                raise ValueError("invalid source")
            options = {"as_of": datetime.strptime(stamp, "%Y%m%dT%H%M%S").replace(tzinfo=SHIFT_TZ), "selection": scope}
    except ValueError:
        raise ChecklistError(422, "VALIDATION_ERROR", "无效的班次引用") from None
    result = checklist(principal, role, day, shift, **options)
    for check in result["checks"]:
        if check["id"] == check_id and check["reference"] == reference:
            return check
    raise ChecklistError(404, "RESULT_UNAVAILABLE", "开班检查项不存在")
