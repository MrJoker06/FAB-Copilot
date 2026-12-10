"""Department-bound alarm source for the explicit local employee fixture."""

from datetime import datetime, time, timedelta
from typing import ClassVar

from ..agent_runtime.tools.contracts import ToolSource, ToolSourceKind
from ..tools.named_queries.contracts import NamedQuerySnapshot, named_query_scope
from ..core.shift_schedule import SHIFT_TZ


def last_night():
    now = datetime.now(SHIFT_TZ)
    end = datetime.combine(now.date(), time(8), SHIFT_TZ)
    if now < end:
        end -= timedelta(days=1)
    return end - timedelta(hours=12), end


class DepartmentAlarms:
    equipment: ClassVar[dict[str, tuple[str, ...]]] = {"ET": ("ET-A1",), "WET": ("WET-B1", "WET-B2")}

    @classmethod
    def supports(cls, department):
        return department in cls.equipment

    def __init__(self, department, window):
        self.department = department
        self.window = window

    def fetch(self, query, principal):
        if (
            query.kind != "equipment_events"
            or principal.modules != (self.department,)
            or principal.support_departments
        ):
            raise PermissionError("报警查询范围不符")
        if (
            query.equipment_id
            and query.equipment_id not in self.equipment[self.department]
        ):
            raise PermissionError("机台不属于所选部门")
        anchor, _ = last_night()
        records = []
        for index, machine in enumerate(self.equipment[self.department]):
            observed = anchor + timedelta(hours=index + 1)
            if self.window[0] <= observed < self.window[1] and (
                not query.equipment_id or query.equipment_id == machine
            ):
                records.append(
                    {
                        "equipment_id": machine,
                        "event_time": observed.isoformat(),
                        "event_type": "alarm",
                        "duration_minutes": 5,
                        "severity": "warning",
                        "reason": "本地合成设备报警",
                    }
                )
        source = ToolSource(
            "mock:department-alarms/" + self.department,
            "local-department-alarms",
            ToolSourceKind.FAKE,
            named_query_scope(query, principal),
        )
        return NamedQuerySnapshot(query, tuple(records), source)
