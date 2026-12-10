"""Per-run assembly of the bounded default business-tool capability set."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cache
from typing import Any

from ..agent_runtime.execution.loop_dispatch import LoopDispatchBinding
from ..agent_runtime.execution.ready_dispatch import ReadyDispatchBinding
from ..agent_runtime.execution.ready_result_policy import ReadyResultPolicy
from ..agent_runtime.execution.runtime_contracts import RuntimeContext
from ..agent_runtime.execution.tool_budget import LoopGuardToolBudget
from ..agent_runtime.tools.contracts import (
    ToolExecutionLimits,
    ToolScope,
    ToolSourceKind,
)
from ..agent_runtime.tools.definition import ToolBinding
from ..agent_runtime.tools.dispatch_contracts import PolicyDecision
from ..agent_runtime.tools.dispatcher import ToolDispatcher
from ..agent_runtime.tools.projection import model_function_view
from ..agent_runtime.tools.tool_registry import (
    LegacyBindingAdapter,
    LegacyToolDefinition,
    ToolRegistry,
)
from app.bootstrap.enterprise_data_assembly import get_enterprise_provider
from app.tools.lot_commonality.binding import LOT_COMMONALITY_DEFINITIONS, create_lot_commonality_bindings
from ..planning_runtime.contracts import ExecutionPlan
from .loop_assembly import bind_loop_dispatcher
from .ready_assembly import bind_ready_dispatcher
from .tool_definitions import BUILTIN_TOOLS, BUSINESS_TOOL_DEFINITIONS, RunToolSources
from .tool_sources import ToolSources

_DECLARED_DEFINITIONS = {
    definition.name: definition for definition in BUSINESS_TOOL_DEFINITIONS
}
_NATIVE_CATALOG_JSON = json.dumps(
    [model_function_view(definition) for definition in BUSINESS_TOOL_DEFINITIONS],
    ensure_ascii=False,
    separators=(",", ":"),
)

_ALL_CAPABILITIES = frozenset(_DECLARED_DEFINITIONS)
_KNOWLEDGE_CAPABILITIES = frozenset({"search_knowledge"})
# Ordinary Lot questions use their own model profile. An explicitly bound Skill
# gets only its declared dependencies, regardless of the ordinary business profile.
_LOT_COMMONALITY_CAPABILITIES = frozenset(LOT_COMMONALITY_DEFINITIONS)
_PROFILE_DEFINITIONS = {name: tool.definition for name, tool in BUILTIN_TOOLS.items()}
_LOT_COMMONALITY_CATALOG_JSON = json.dumps(
    [model_function_view(definition) for definition in LOT_COMMONALITY_DEFINITIONS.values()],
    ensure_ascii=False,
    separators=(",", ":"),
)
_KNOWLEDGE_CATALOG_JSON = json.dumps(
    [
        item
        for item in json.loads(_NATIVE_CATALOG_JSON)
        if item["function"]["name"] == "search_knowledge"
    ],
    ensure_ascii=False,
    separators=(",", ":"),
)

_COMPATIBLE = frozenset(
    (
        "get_enterprise_data_manifest",
        "get_enterprise_fab_summary",
        "query_enterprise_data",
        "get_fab_overview",
        "get_yield_trend",
        "get_process_pass_rate",
        "get_equipment_health",
        "get_equipment_productivity",
        "get_process_capability",
        "get_defect_pareto",
        "get_recent_excursions",
        "get_sensor_summary",
        "search_knowledge",
    )
)
_ENTERPRISE_OR_KNOWLEDGE = frozenset(
    (
        "get_enterprise_data_manifest",
        "get_enterprise_fab_summary",
        "query_enterprise_data",
        "search_knowledge",
    )
)


class _LazyPort:
    def __init__(self, factory: Callable[[], object]) -> None:
        self._factory = factory
        self._value: object | None = None

    def __getattr__(self, name: str) -> object:
        if self._value is None:
            self._value = self._factory()
        return getattr(self._value, name)


class _RunRegistry(ToolRegistry):
    def __init__(
        self,
        handlers: Mapping[str, Callable[..., Any]],
        baseline: Mapping[str, Callable[..., Any]],
    ) -> None:
        self._catalog_json: str | None = None
        self._installed_capabilities: frozenset[str] | None = None
        self._catalog_exposed = False
        super().__init__()
        self._handlers, self._baseline = handlers, baseline

    @property
    def model_tools(self) -> list[dict[str, object]]:
        """Materialize the mutable compatibility view only when it is observed."""
        if self._catalog_json is not None and not self._catalog_exposed:
            self._model_tools = json.loads(self._catalog_json)
        self._catalog_exposed = True
        return self._model_tools

    @model_tools.setter
    def model_tools(self, value: list[dict[str, object]]) -> None:
        initialized = hasattr(self, "_model_tools")
        self._model_tools = value
        if initialized:
            self._catalog_exposed = True

    def install_declared_bindings(self, bindings, capabilities=None) -> None:
        """Install only canonical definitions with a fresh versioned schema snapshot.

        Sources and dependencies remain per-run.  The shared schema is immutable
        JSON; a caller cannot mutate a later run through this registry's catalog.
        """
        if self._native_bindings or self._model_tools or self.legacy_handlers:
            raise RuntimeError("run registry is already initialized")
        capabilities = _ALL_CAPABILITIES if capabilities is None else capabilities
        catalogs = {
            _ALL_CAPABILITIES: _NATIVE_CATALOG_JSON,
            _KNOWLEDGE_CAPABILITIES: _KNOWLEDGE_CATALOG_JSON,
            _LOT_COMMONALITY_CAPABILITIES: _LOT_COMMONALITY_CATALOG_JSON,
        }
        if capabilities not in catalogs:
            raise ValueError("unsupported default capability profile")
        native = {}
        for binding in bindings:
            if not isinstance(binding, ToolBinding):
                raise TypeError("default native binding is invalid")
            name = binding.definition.name
            if name in native or binding.definition is not _PROFILE_DEFINITIONS.get(
                name
            ):
                raise ValueError("default binding must use its declared definition")
            native[name] = binding
        if native.keys() != capabilities:
            raise ValueError("default native binding set is incomplete")
        catalog_json = catalogs[capabilities]
        catalog = json.loads(catalog_json) if self._catalog_exposed else None
        self._native_bindings.update(native)
        self._catalog_json = catalog_json
        self._installed_capabilities = capabilities
        if catalog is None:
            self._model_tools = []
        else:
            self._model_tools.extend(catalog)

    def try_model_tools_json(
        self, allowed_tools: frozenset[str], legacy_tools: frozenset[str]
    ) -> str | None:
        """Return the immutable catalog only while its mutable view is untouched."""
        if (
            self._catalog_exposed
            or self._catalog_json is None
            or allowed_tools != self._installed_capabilities
        ):
            return None
        for definition in BUSINESS_TOOL_DEFINITIONS:
            if definition.name not in allowed_tools:
                continue
            binding = self.resolve(definition.name)
            if isinstance(binding, LegacyBindingAdapter) and definition.name not in legacy_tools:
                return None
        return self._catalog_json

    def resolve(self, name: str):  # type: ignore[override]
        if name in _COMPATIBLE and self._handlers.get(name) is not self._baseline.get(
            name
        ):
            if not callable(self._handlers.get(name)):
                raise ValueError(f"unknown tool: {name}")
            return LegacyBindingAdapter(name, self._handlers)
        return super().resolve(name)

    def legacy_definition(self, name: str) -> LegacyToolDefinition:
        if name not in _COMPATIBLE or self._handlers.get(name) is self._baseline.get(
            name
        ):
            raise ValueError(f"unknown tool: {name}")
        for cell in self.model_tools:
            function = cell.get("function") if isinstance(cell, dict) else None
            if isinstance(function, dict) and function.get("name") == name:
                return LegacyToolDefinition(name, cell)
        raise ValueError(f"unknown tool: {name}")


class _DefaultToolPolicy:
    def __init__(
        self, declared: frozenset[str], principal: object, manufacturing_tenant: str, management=None, skill=None
    ) -> None:
        self.management = management
        self.skill = skill
        self._declared, self._principal, self._manufacturing_tenant = (
            declared,
            principal,
            manufacturing_tenant,
        )

    def authorize(
        self, principal: object, name: str, scope: ToolScope
    ) -> PolicyDecision:
        from ..core.manufacturing_directory import (
            directory_mode,
            manufacturing_directory,
        )
        from ..tools.named_queries.contracts import LOT_QUERY_TOOLS
        from .conversation_access import current_turn

        lot_scoped = name in _LOT_COMMONALITY_CAPABILITIES or (name in LOT_QUERY_TOOLS and bool(scope.lot_ids))
        guard = current_turn()
        if (
            guard is None
            and directory_mode() != "demo"
            and name not in _KNOWLEDGE_CAPABILITIES
            and not lot_scoped
        ):
            return PolicyDecision(False, "SCOPE_DENIED", "缺少已经核实的本轮查询范围。")
        if guard is not None:
            current = guard.subject(guard.check())
            if not self.management.tool_allowed(name, current):
                return PolicyDecision(
                    False, "CAPABILITY_DENIED", "This tool is not authorized."
                )
            native_lot_scope = (
                lot_scoped
                and not guard.departments
                and getattr(current, "management", None) is None
            )
            if name != "search_knowledge" and not native_lot_scope:
                directory = manufacturing_directory()
                owners = [
                    directory.department(directory.lookup(step, "process"))
                    for step in scope.process_steps
                ]
                owners += [
                    directory.department(directory.lookup(item, "equipment"))
                    for item in scope.equipment_ids
                ]
                if (
                    not owners
                    or not set(owners) <= set(guard.departments)
                    or guard.equipment_ids
                    and set(scope.equipment_ids) != set(guard.equipment_ids)
                    or not set(scope.process_steps) <= set(guard.process_steps)
                    or not set(scope.equipment_ids) <= set(guard.equipment_ids)
                ):
                    return PolicyDecision(
                        False, "SCOPE_DENIED", "来源不能限定本轮部门或对象。"
                    )
        if (
            name not in self._declared
            or (self.management and not self.management.tool_allowed(name, principal))
            or (self.skill is not None and not self.skill.authorized())
        ):
            return PolicyDecision(
                False, "CAPABILITY_DENIED", "This tool is not authorized."
            )
        if principal is not self._principal or scope.tenant_id != getattr(
            principal, "tenant_id", None
        ):
            return PolicyDecision(
                False, "SCOPE_DENIED", "This scope is not authorized."
            )
        if "analyst" not in getattr(principal, "roles", ()):
            return PolicyDecision(
                False, "ROLE_DENIED", "This principal is not authorized."
            )
        if (
            name not in _ENTERPRISE_OR_KNOWLEDGE
            and scope.tenant_id != self._manufacturing_tenant
        ):
            return PolicyDecision(
                False, "SCOPE_DENIED", "This scope is not authorized."
            )
        return PolicyDecision(True)


class _EmployeeDispatcher(ToolDispatcher):
    async def dispatch(self, name, raw_arguments, context):
        from .conversation_access import current_turn
        from .duty_chat_skill import current_chat_skill

        guard = current_turn()
        guard.check()
        result = await super().dispatch(name, raw_arguments, context)
        if result.status.value == "succeeded":
            claims = [{"tool": name, "version": result.tool_version, **({"department": d} if d else {})}
                      for d in ((None,) if name == "search_knowledge" else guard.departments or (None,))]
            if skill := current_chat_skill():
                claims.extend({"skill": skill.package.manifest.skill_id, "version": skill.package.manifest.version,
                               **({"department": d} if d else {})} for d in guard.departments or (None,))
            if name == "search_knowledge" and isinstance(result.data, list):
                from .result_access_assembly import _access_claims
                claims.extend(_access_claims({"sources": result.data}))
            guard.used(*claims)
        return result


@dataclass(frozen=True, slots=True)
class DefaultRunTools:
    ready: ReadyDispatchBinding | None
    loop: LoopDispatchBinding
    context: RuntimeContext
    dispatcher: ToolDispatcher

    def capabilities_for_turn(self):
        from .capability_catalog import installed_tools

        installed = installed_tools()
        principal = self.context.principal
        scope = ToolScope(tenant_id=principal.tenant_id)
        return {
            name: installed[name].definition.title or name
            for name in sorted(self.dispatcher.allowed_tools)
            if name in installed and self.dispatcher.policy.authorize(principal, name, scope).allowed
        }


def build_default_run_tools(
    *,
    settings: object,
    principal: object,
    plan: ExecutionPlan,
    guard: object,
    run_id: str,
    usable_knowledge_result: Callable[[str, dict[str, object]], bool],
    handlers: Mapping[str, Callable[..., Any]] | None = None,
    baseline_handlers: Mapping[str, Callable[..., Any]] | None = None,
    session_id: str | None = None,
    management=None,
    skill=None,
) -> DefaultRunTools:
    """Build native bindings lazily; legacy functions are an explicit live-patch bridge."""
    from ..agent_runtime.tools.tool_registry import DEFAULT_TOOL_REGISTRY
    from app.tools.knowledge_search.runtime_search import create_runtime_knowledge_port
    from app.tools.enterprise_data.data_source import (
        ProviderEnterpriseToolsAdapter,
    )
    from app.tools.equipment_health.data_source import (
        SQLiteEquipmentHealthAdapter,
    )
    from app.tools.named_queries.data_source import (
        SQLiteNamedQueryAdapter,
    )
    from app.tools.operational_reports.data_source import (
        SQLiteOperationalReportsAdapter,
    )
    from app.tools.process_diagnostics.data_source import (
        SQLiteProcessDiagnosticsAdapter,
    )
    from app.tools.production_reports.data_source import (
        SQLiteProductionReportsAdapter,
    )
    from . import tool_bindings

    live = DEFAULT_TOOL_REGISTRY.legacy_handlers if handlers is None else handlers
    baseline = (
        tool_bindings._LEGACY_BINDINGS
        if baseline_handlers is None
        else baseline_handlers
    )
    registry = _RunRegistry({}, {}) if skill is not None else _RunRegistry(live, baseline)
    today = datetime.now(timezone.utc).date()
    tenant = getattr(settings, "enterprise_default_tenant_id", principal.tenant_id)
    manufacturing = getattr(settings, "manufacturing_database_path", None)
    equipment = getattr(settings, "equipment_database_path", None)
    quality = getattr(settings, "quality_database_path", None)
    production = _LazyPort(
        lambda: SQLiteProductionReportsAdapter(manufacturing, demo_tenant_id=tenant)
    )
    diagnostics = _LazyPort(
        lambda: SQLiteProcessDiagnosticsAdapter(
            manufacturing, equipment, demo_tenant_id=tenant
        )
    )
    operational = _LazyPort(
        lambda: SQLiteOperationalReportsAdapter(
            manufacturing_path=manufacturing,
            equipment_path=equipment,
            quality_path=quality,
            demo_tenant_id=tenant,
        )
    )
    named = _LazyPort(
        lambda: SQLiteNamedQueryAdapter(
            manufacturing_path=manufacturing,
            equipment_path=equipment,
            quality_path=quality,
            demo_tenant_id=tenant,
        )
    )
    health = _LazyPort(
        lambda: SQLiteEquipmentHealthAdapter(
            manufacturing, equipment, demo_tenant_id=tenant
        )
    )

    def _enterprise_port():
        provider = get_enterprise_provider(settings=settings, today=today)
        configured = getattr(settings, "enterprise_data_provider", "synthetic")
        if configured == "synthetic":
            source_kind = ToolSourceKind.FAKE
        else:
            source_kind = getattr(provider, "tool_source_kind", None)
            if not isinstance(source_kind, ToolSourceKind):
                raise ValueError(
                    "custom enterprise provider must declare tool_source_kind"
                )
        return ProviderEnterpriseToolsAdapter(
            provider,
            demo_tenant_id=principal.tenant_id,
            expected_provider_id=provider.provider_id,
            source_kind=source_kind,
        )

    enterprise = _LazyPort(_enterprise_port)
    knowledge = _LazyPort(
        lambda: create_runtime_knowledge_port(settings=settings, principal=principal)
    )
    from app.tools.capability_trend.sqlite_source import SQLiteCapabilityTrendSource

    @cache
    def lot_bindings():
        from .lot_commonality_assembly import lot_commonality_service

        bindings = create_lot_commonality_bindings(lot_commonality_service(), session_id=session_id)
        return {binding.definition.name: binding for binding in bindings}

    sources = RunToolSources(
        ports=ToolSources(
            equipment_health=health, process_diagnostics=diagnostics, production_reports=production,
            operational_reports=operational, enterprise_data=enterprise, knowledge_search=knowledge, named_queries=named,
        ),
        as_of=today, tenant=tenant,
        trend=_LazyPort(lambda: SQLiteCapabilityTrendSource(manufacturing, demo_tenant_id=tenant)),
        lot_bindings=lot_bindings,
    )
    if plan.route_intent in {"general_knowledge", "sop_lookup"}:
        declared = _KNOWLEDGE_CAPABILITIES
    elif plan.route_intent == "lot_commonality":
        declared = _LOT_COMMONALITY_CAPABILITIES
    else:
        declared = _ALL_CAPABILITIES
    installed = management.installed_tools() if management is not None else BUILTIN_TOOLS
    route_tools = set(declared)
    if management is not None:
        route_tools.update(name for name, tool in installed.items() if plan.route_intent in tool.routes)
    if skill is not None:
        skill.require_current()
        # A trusted business workflow may explicitly bind another profile's built-ins.
        # Knowledge-only turns and route restrictions on individually installed tools still apply.
        if declared != _KNOWLEDGE_CAPABILITIES:
            route_tools.update(name for name in skill.tools if name in BUILTIN_TOOLS and not BUILTIN_TOOLS[name].routes)
        route_tools.intersection_update(skill.tools)
    if management is not None:
        rules = management.policies()
        allowed = frozenset(name for name in route_tools if management.tool_allowed(name, principal, rules))
    else:
        allowed = frozenset(route_tools)
    context = RuntimeContext(
        principal,
        run_id,
        ToolExecutionLimits(plan.budget.max_tool_calls, plan.budget.max_rows_per_call),
    )
    projector = ReadyResultPolicy(
        frozenset({"search_knowledge"}), usable_knowledge_result
    )
    from .conversation_access import current_turn

    turn = current_turn()
    if turn is not None:
        subject = turn.subject(turn.check())
        needed = skill.tools if skill else {step.tool for step in plan.steps} | {"search_knowledge"}
        allowed = frozenset(name for name in allowed if name in turn.tools and name in needed and management.tool_allowed(name, subject))
    if skill is not None and not skill.tools <= allowed:
        from .duty_chat_skill import DutySkillError

        raise DutySkillError("SKILL_DEPENDENCY_UNAVAILABLE", "所选技能的运行依赖不可用。", 409)
    if any(step.tool not in route_tools for step in plan.steps):
        raise ValueError("plan contains an undeclared default capability")

    def bind_registered(name):
        tool = installed[name]
        binding = tool.bind(sources) if name in BUILTIN_TOOLS else tool.bind(settings, principal)
        if not isinstance(binding, ToolBinding) or binding.definition is not tool.definition:
            raise ValueError("binding differs from installed definition")
        return binding

    if skill is None:
        registry.install_declared_bindings(
            (bind_registered(name) for name in BUILTIN_TOOLS if name in declared), declared
        )
        additional = allowed - declared
    else:
        additional = allowed
    for name in sorted(additional):
        registry.register_native(bind_registered(name))
    if skill is not None:
        skill.bind(plan, registry)
    dispatcher_class = _EmployeeDispatcher if turn else ToolDispatcher
    dispatcher = dispatcher_class(
        run_id=run_id,
        registry=registry,
        policy=_DefaultToolPolicy(allowed, principal, tenant, management, skill),
        budget=LoopGuardToolBudget(guard),
        allowed_tools=allowed,
        legacy_tools=_COMPATIBLE & allowed,
        result_policy=projector,
    )
    ready = (
        bind_ready_dispatcher(plan, guard, context, dispatcher, projector)
        if plan.status == "ready"
        else None
    )
    return DefaultRunTools(
        ready,
        bind_loop_dispatcher(plan, guard, context, dispatcher, projector),
        context,
        dispatcher,
    )


__all__ = ["DefaultRunTools", "build_default_run_tools"]
