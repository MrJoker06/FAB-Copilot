"""The native business-tool contract exposed by the default composition."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from app.agent_runtime.tools.definition import ToolBinding, ToolDefinition
from app.tools.capability_trend.tool import (
    CAPABILITY_TREND_DEFINITION,
    create_capability_trend_binding,
)
from app.tools.enterprise_data.binding import (
    ENTERPRISE_MANIFEST_DEFINITION,
    ENTERPRISE_SAMPLE_DEFINITION,
    ENTERPRISE_SUMMARY_DEFINITION,
    create_enterprise_manifest_binding,
    create_enterprise_sample_binding,
    create_enterprise_summary_binding,
)
from app.tools.enterprise_data.contracts import EnterpriseWindow
from app.tools.equipment_health.binding import (
    EQUIPMENT_HEALTH_DEFINITION,
    create_equipment_health_binding,
)
from app.tools.knowledge_search.binding import (
    KNOWLEDGE_SEARCH_DEFINITION,
    create_knowledge_search_binding,
)
from app.tools.lot_commonality.binding import LOT_COMMONALITY_DEFINITIONS
from app.tools.named_queries.binding import (
    NAMED_QUERY_DEFINITIONS,
    create_named_query_binding,
)
from app.tools.operational_reports.binding import (
    DEFECT_PARETO_DEFINITION,
    EQUIPMENT_PRODUCTIVITY_DEFINITION,
    RECENT_EXCURSIONS_DEFINITION,
    create_defect_pareto_binding,
    create_equipment_productivity_binding,
    create_recent_excursions_binding,
)
from app.tools.process_diagnostics.binding import (
    PROCESS_CAPABILITY_DEFINITION,
    SENSOR_SUMMARY_DEFINITION,
    create_process_capability_binding,
    create_sensor_summary_binding,
)
from app.tools.production_reports.binding import (
    FAB_OVERVIEW_DEFINITION,
    PROCESS_PASS_RATE_DEFINITION,
    YIELD_TREND_DEFINITION,
    create_fab_overview_binding,
    create_process_pass_rate_binding,
    create_yield_trend_binding,
)

if TYPE_CHECKING:
    from app.tools.capability_trend.contracts import CapabilityTrendPort

    from .tool_sources import ToolSources


@dataclass(frozen=True, slots=True)
class RunToolSources:
    ports: ToolSources
    as_of: date
    tenant: str
    trend: CapabilityTrendPort
    lot_bindings: Callable[[], dict[str, ToolBinding]]

    def today(self) -> date:
        return self.as_of


@dataclass(frozen=True, slots=True)
class BuiltinTool:
    definition: ToolDefinition
    bind: Callable[[RunToolSources], ToolBinding]
    default_enabled: bool = True
    routes: frozenset[str] = frozenset()


DEFAULT_CAPABILITY_VERSION = "2.0.0"

_BUSINESS = (
    BuiltinTool(
        EQUIPMENT_HEALTH_DEFINITION,
        lambda s: create_equipment_health_binding(
            s.ports.equipment_health, today=s.today
        ),
    ),
    BuiltinTool(
        PROCESS_CAPABILITY_DEFINITION,
        lambda s: create_process_capability_binding(
            s.ports.process_diagnostics, today=s.today
        ),
    ),
    BuiltinTool(
        SENSOR_SUMMARY_DEFINITION,
        lambda s: create_sensor_summary_binding(
            s.ports.process_diagnostics, today=s.today
        ),
    ),
    BuiltinTool(
        FAB_OVERVIEW_DEFINITION,
        lambda s: create_fab_overview_binding(
            s.ports.production_reports, today=s.today
        ),
    ),
    BuiltinTool(
        YIELD_TREND_DEFINITION,
        lambda s: create_yield_trend_binding(s.ports.production_reports, today=s.today),
    ),
    BuiltinTool(
        PROCESS_PASS_RATE_DEFINITION,
        lambda s: create_process_pass_rate_binding(
            s.ports.production_reports, today=s.today
        ),
    ),
    BuiltinTool(
        EQUIPMENT_PRODUCTIVITY_DEFINITION,
        lambda s: create_equipment_productivity_binding(
            s.ports.operational_reports, today=s.today
        ),
    ),
    BuiltinTool(
        DEFECT_PARETO_DEFINITION,
        lambda s: create_defect_pareto_binding(
            s.ports.operational_reports, today=s.today
        ),
    ),
    BuiltinTool(
        RECENT_EXCURSIONS_DEFINITION,
        lambda s: create_recent_excursions_binding(
            s.ports.operational_reports, today=s.today
        ),
    ),
    BuiltinTool(
        ENTERPRISE_MANIFEST_DEFINITION,
        lambda s: create_enterprise_manifest_binding(
            s.ports.enterprise_data, window=EnterpriseWindow(s.as_of)
        ),
    ),
    BuiltinTool(
        ENTERPRISE_SUMMARY_DEFINITION,
        lambda s: create_enterprise_summary_binding(
            s.ports.enterprise_data, window=EnterpriseWindow(s.as_of)
        ),
    ),
    BuiltinTool(
        ENTERPRISE_SAMPLE_DEFINITION,
        lambda s: create_enterprise_sample_binding(
            s.ports.enterprise_data, window=EnterpriseWindow(s.as_of)
        ),
    ),
    BuiltinTool(
        KNOWLEDGE_SEARCH_DEFINITION,
        lambda s: create_knowledge_search_binding(
            s.ports.knowledge_search, default_tenant_id=s.tenant
        ),
    ),
    *(
        BuiltinTool(
            definition,
            lambda s, name=name: create_named_query_binding(
                name, s.ports.named_queries, as_of=s.as_of
            ),
        )
        for name, definition in NAMED_QUERY_DEFINITIONS.items()
    ),
)
BUSINESS_TOOL_DEFINITIONS = tuple(item.definition for item in _BUSINESS)
_LOT = tuple(
    BuiltinTool(definition, lambda s, name=name: s.lot_bindings()[name])
    for name, definition in LOT_COMMONALITY_DEFINITIONS.items()
)
_TREND = BuiltinTool(
    CAPABILITY_TREND_DEFINITION,
    lambda s: create_capability_trend_binding(s.trend, today=s.today),
    default_enabled=False,
    routes=frozenset({"capability_excursion"}),
)
BUILTIN_TOOLS = {tool.definition.name: tool for tool in (*_BUSINESS, *_LOT, _TREND)}
if len(_BUSINESS) != 21 or len(BUILTIN_TOOLS) != len(_BUSINESS) + len(_LOT) + 1:
    raise RuntimeError("built-in tool definitions must be unique and complete")

__all__ = [
    "BUILTIN_TOOLS",
    "BUSINESS_TOOL_DEFINITIONS",
    "DEFAULT_CAPABILITY_VERSION",
    "RunToolSources",
]
