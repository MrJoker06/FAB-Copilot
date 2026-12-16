"""Bounded reads from the current employee's primary department. No write or attachment tool."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

from ..agent_runtime.tools.contracts import (
    ToolExecutionState, ToolResult, ToolScope, ToolSource, ToolSourceKind, ToolStatus,
)
from ..agent_runtime.tools.definition import ToolBinding, ToolDefinition, ToolPreparation

LIST = "list_shift_messages"
GET = "get_shift_message"
_PAGE = {"type": "integer", "minimum": 0, "maximum": 1000000}


@dataclass(frozen=True)
class Query:
    arguments: dict

    @classmethod
    def json_schema(cls):
        return {"type": "object", "properties": cls.fields, "additionalProperties": False,
                "required": ["key"] if "key" in cls.fields else []}

    @classmethod
    def from_arguments(cls, arguments):
        if set(arguments) - cls.fields.keys() or ("key" in cls.fields and "key" not in arguments):
            raise ValueError("Invalid query fields")
        for k, value in arguments.items():
            schema = cls.fields[k]
            if schema["type"] == "integer":
                if type(value) is not int or not schema["minimum"] <= value <= schema["maximum"]:
                    raise ValueError("Invalid page")
            elif schema["type"] == "boolean":
                if type(value) is not bool:
                    raise ValueError("Invalid flag")
            elif (not isinstance(value, str) or not value.strip() or len(value) > schema.get("maxLength", 120)
                  or ("enum" in schema and value not in schema["enum"])
                  or ("pattern" in schema and not re.fullmatch(schema["pattern"], value))):
                raise ValueError("Invalid filter")
            elif k in ("start", "end") and date.fromisoformat(value).isoformat() != value:
                raise ValueError("Invalid date")
        if arguments.get("start", "") > arguments.get("end", "9999-12-31"):
            raise ValueError("Invalid period")
        return cls(dict(arguments))


class ListQuery(Query):
    fields = {
        "start": {"type": "string", "format": "date"}, "end": {"type": "string", "format": "date"},
        "shift": {"type": "string", "enum": ["day", "night", "unknown"]},
        "status": {"type": "string", "enum": ["active","pending","claimed","mine","open","unread","resolved","archived"]},
        "kind": {"type": "string", "enum": ["handover","note","incident","notice"]},
        "equipment": {"type": "string", "maxLength": 80}, "lot": {"type": "string", "maxLength": 80},
        "q": {"type": "string", "maxLength": 120}, "cursor": _PAGE,
        "previous": {"type": "boolean"},
    }


class DetailQuery(Query):
    fields = {"key": {"type": "string", "pattern": "^msg_[a-f0-9]{32}$"}, "cursor": _PAGE}


def _validate(data):
    if not isinstance(data, dict) or not isinstance(data.get("department"), str):
        raise ValueError("Board response missing department")
    rows = data.get("items", [data])
    if not isinstance(rows, list) or len(rows) > 10 or any(
        not isinstance(row, dict) or row.get("department") != data["department"]
        or not all(row.get(field) for field in ("id", "version", "author", "observed", "status"))
        for row in rows
    ):
        raise ValueError("Invalid board rows")


DEFINITIONS = {
    LIST: ToolDefinition(LIST, "1.0.0", "按时间、班次、状态或设备列出本人主部门留言（每页 10 条）",
                         ListQuery, _validate, title="查询值班留言"),
    GET: ToolDefinition(GET, "1.0.0", "按本部门留言编号查看正文和分页处理记录，不改变已读状态",
                        DetailQuery, _validate, title="查看留言详情"),
}


def bind(name, read):
    definition = DEFINITIONS[name]

    def prepare(value, context):
        return ToolPreparation(value, ToolScope(context.principal.tenant_id, grain="shift_message"))

    def handler(value, context):
        data = read(context.principal, name, **value.arguments)
        _validate(data)
        rows = data.get("items", [data])
        scope = prepare(value, context).scope
        sources = tuple(ToolSource(row["id"]+"@"+str(row["version"]), "shift_board",
                                   ToolSourceKind.DATABASE, scope) for row in rows)
        return ToolResult(context.call_id, name, definition.version, ToolStatus.SUCCEEDED,
                          ToolExecutionState.COMPLETED, data=data, sources=sources, row_count=len(rows))

    return ToolBinding(definition, handler, None, prepare)
