"""Employee-initiated handover reads. Never send board text to another retrieval or model provider."""
import json
import re
import time
from datetime import timedelta
from uuid import uuid4

from ..agent_runtime.tools.contracts import ToolExecutionContext, ToolExecutionLimits, ToolStatus
from ..agent_runtime.tools.dispatch_contracts import BudgetDecision, PolicyDecision
from ..agent_runtime.tools.dispatcher import ToolDispatcher
from ..agent_runtime.tools.tool_registry import ToolRegistry
from ..conversation import shift_messages as board
from ..core.employee_directory import LoginProblem
from ..tools.shift_messages import LIST, GET
from . import capability_catalog as catalog


def board_question(text):
    return bool(re.search(r"留言|交接事项|交班记录|部门通知|msg_[a-f0-9]{32}|(?:夜班|白班|上一班).{0,12}(?:没处理|未结|未完成|待跟进)", text))


def read_board(subject, name, **args):
    board.scope(subject, assistant=True)
    if name == GET:
        result = board.detail(subject, assistant=True, limit=8, **args)
        for event in result["events"]:
            event.pop("image_id", None)
        return result
    if args.pop("previous", False):
        boundary = board.current_boundary()
        if boundary is None:
            raise LoginProblem(409, "UNKNOWN_SHIFT", "部门未配置班次，无法确定上一班。")
        args.update(before=boundary, status="active")
    if args.get("kind") == "notice" and args.get("status") != "archived":
        args["current_only"] = True
    return board.list_messages(subject, assistant=True, limit=10, **args)


class BoardRead:
    """One read per turn with fresh authorization at dispatch."""
    def __init__(self, guard, department):
        self.guard, self.department, self.consumed = guard, department, False

    def authorize(self, principal, name, scope):
        current = self.guard.check()
        if (current.tenant_id == scope.tenant_id == principal.tenant_id
                and current.user_id == principal.user_id and current.main_department == self.department
                and name in self.guard.tools and catalog.tool_allowed(name, current)):
            return PolicyDecision(True)
        return PolicyDecision(False, "SCOPE_DENIED", "留言查询权限已失效。")

    def claim(self, name, decoded_arguments):
        if self.consumed:
            return BudgetDecision(False, "BUDGET_EXHAUSTED", "每次只读取一页。")
        self.consumed = True
        return BudgetDecision(True)

    def record_result(self, name, data, success):
        return True


def _query(text):
    key = re.search(r"msg_[a-f0-9]{32}", text)
    cursor = re.search(r"(?:游标|从第)\s*(\d{1,6})", text)
    args = {"cursor": int(cursor[1])} if cursor else {}
    if key:
        return GET, {**args, "key": key[0]}
    if "上一班" in text or "上个班" in text:
        args["previous"] = True
    if "昨天" in text or "昨晚" in text or "今天" in text:
        day = board.now().date() - timedelta(days=0 if "今天" in text else 1)
        args["start"] = args["end"] = day.isoformat()
    for token, field, value in (
        ("夜班","shift","night"), ("昨晚","shift","night"), ("白班","shift","day"),
        ("通知","kind","notice"), ("异常跟进","kind","incident"), ("交接事项","kind","handover"),
        ("已解决","status","resolved"), ("我接手","status","mine"), ("未读","status","unread"),
    ):
        if token in text:
            args[field] = value
    if re.search("没处理|未处理|待跟进|未结|未解决|未完成", text):
        args["status"] = "active"
    for field, pattern in (("equipment", r"(?:设备|机台)\s*[:：]?\s*([A-Za-z][\w.-]{0,79})"),
                           ("lot", r"Lot\s*[:：]?\s*([A-Za-z0-9][\w.-]{0,79})"),
                           ("q", r"[“「]([^”」]{1,120})[”」]")):
        match = re.search(pattern, text, re.I|re.ASCII)
        if match:
            args[field] = match[1]
    return LIST, args


async def answer_board(guard, principal, question, mentioned, progress, decision):
    dept = board.scope(principal, assistant=True)
    if mentioned - {dept}:
        raise LoginProblem(403, "BOARD_DENIED", "只能在助手中查询主部门的值班留言。")
    name, args = _query(question)
    if re.search(r"(?:帮我|请|代我|直接)?(?:发布|发送|删除|改写|接手|关闭|解决|置顶|归档|回复)(?:一下|这条|一条|一则)?(?:留言|交接事项|通知|msg_)", question):
        return decision("请在值班留言板确认操作，助手不会更改留言。", [dept], topic="shift_board")
    if (args.get("previous") or args.get("shift")) and board.current_boundary() is None:
        return decision("未配置班次，请按日期或关键词查询留言。", [dept], topic="shift_board")
    tool = catalog.installed_tools()[name]
    guard.departments = (dept,)
    guard.tools = frozenset({name})
    receipt = {"tool": name, "version": tool.definition.version, "department": dept}
    guard.pending = [receipt]
    subject = guard.subject(guard.check())
    registry = ToolRegistry()
    registry.register_native(tool.bind(catalog.get_settings(), subject))
    result = decision("", [dept], topic="shift_board", status="executed")
    policy = BoardRead(guard, dept)
    dispatcher = ToolDispatcher(run_id=result["run_id"], registry=registry, policy=policy,
                                budget=policy, allowed_tools=guard.tools)
    context = ToolExecutionContext(subject, result["run_id"], uuid4().hex, None,
                                   limits=ToolExecutionLimits(1, 10, time.monotonic()+5))
    observed = await dispatcher.dispatch(name, json.dumps(args), context)
    guard.check()
    if observed.status is not ToolStatus.SUCCEEDED:
        raise LoginProblem(503, "BOARD_READ_FAILED", "留言不存在或读取失败，请在留言板核实。")
    guard.used(receipt)
    data = observed.data
    rows = data["items"] if name == LIST else [data]
    status = {"pending":"待跟进", "claimed":"跟进中", "resolved":"已解决", "archived":"已归档", "open":"已发布"}
    labels = [dept+" 部门值班留言板", args.get("start", ""), {"day":"白班","night":"夜班"}.get(args.get("shift"),"")]
    if args.get("previous"):
        labels.append("上一班待跟进（含更早未结）")
    lines = [" · ".join(filter(None, labels)) + f" · 本页 {len(rows)} 条"]
    if not rows:
        lines.append("当前筛选范围未找到留言。")
    for row in rows:
        lines.extend([f"- {row['title']} · {status[row['status']]} · {row['author']} · {row['observed'][:16]}",
                      row["body"][:600]])
        if row["next_step"]:
            lines.append("下一步 · "+row["next_step"])
        lines.append(f"来源 · {row['id']} · v{row['version']}")
        for event in row.get("events", ()):
            if event["action"] != "create":
                lines.append(f"{event['actor']} · {event['created'][:16]} · {event['action']} · {event['body'][:240]}")
    if data["next_cursor"] is not None:
        lines.append(f"仍有后续记录，保留查询条件并附上“游标 {data['next_cursor']}”可继续。")
    if re.search("现场|恢复|设备状态|实时|报警|SOP|规程|依据|历史案例", question, re.I):
        lines.extend(["现场数据 · 未核实。留言状态不能证明设备已恢复。",
                      "正式依据 · 本次未查询。请单独检索 SOP 或历史案例。"])
    result["answer"] = "\n".join(lines)
    result["tool_trace"] = [{"tool":name, "tool_version":observed.tool_version, "status":"ok",
                             "call_id":observed.call_id, "row_count":observed.row_count}]
    if progress:
        await progress({"event":"tool_finished","tool":name,"status":"ok","row_count":observed.row_count})
    return result
