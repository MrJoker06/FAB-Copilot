"""Explicit adapter for governed factory knowledge and historical cases."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy

from app.agent_runtime.tools.contracts import ToolPrincipal, ToolSource, ToolSourceKind
from app.knowledge.search_contracts import (
    FactorySearchBackend,
    authorized_candidates,
    validate_factory_candidates,
)
from app.tools.knowledge_search.contracts import (
    KnowledgeSearchDataError,
    KnowledgeSearchDenied,
    KnowledgeSearchQuery,
    KnowledgeSearchSnapshot,
    KnowledgeSearchTimeoutError,
    knowledge_scope,
    prepare_search,
)


def _non_empty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _validate_aliases(value: object) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, Mapping):
        raise KnowledgeSearchDataError("knowledge-search source is unavailable")
    aliases: dict[str, tuple[str, ...]] = {}
    for name, entries in value.items():
        if (
            not isinstance(name, str)
            or not name.strip()
            or isinstance(entries, (str, bytes))
            or not isinstance(entries, Sequence)
        ):
            raise KnowledgeSearchDataError("knowledge-search source is unavailable")
        copied = tuple(entries)
        if not copied or any(
            not isinstance(item, str) or not item.strip() for item in copied
        ):
            raise KnowledgeSearchDataError("knowledge-search source is unavailable")
        aliases[name] = copied
    return aliases


class BackendKnowledgeSearchAdapter:
    """Compose injected governed sources without global backend selection or fallback."""

    def __init__(
        self,
        factory: FactorySearchBackend,
        *,
        demo_tenant_id: str,
        default_tenant_id: str,
        source_kind: ToolSourceKind = ToolSourceKind.FAKE,
        source_ref: str = "backend:knowledge-search",
        adapter_id: str = "knowledge-backend",
        check_catalog_access: bool = False,
    ) -> None:
        self.demo_tenant_id = _non_empty_string(demo_tenant_id, "demo_tenant_id")
        self.default_tenant_id = _non_empty_string(
            default_tenant_id, "default_tenant_id"
        )
        self.source_ref = _non_empty_string(source_ref, "source_ref")
        self.adapter_id = _non_empty_string(adapter_id, "adapter_id")
        if not isinstance(source_kind, ToolSourceKind):
            raise TypeError("source_kind must be a ToolSourceKind")
        if not all(
            callable(getattr(factory, method, None))
            for method in ("defect_aliases", "search")
        ):
            raise ValueError("factory backend must implement defect_aliases and search")
        self.factory = factory
        self.check_catalog_access = check_catalog_access
        self.source_kind = source_kind

    def _factory_source(self, principal: ToolPrincipal) -> ToolSource:
        return ToolSource(
            f"{self.source_ref}/factory",
            self.adapter_id,
            self.source_kind,
            knowledge_scope(principal),
        )

    def fetch(
        self, query: KnowledgeSearchQuery, principal: ToolPrincipal
    ) -> KnowledgeSearchSnapshot:
        if principal.tenant_id != self.demo_tenant_id:
            raise KnowledgeSearchDataError("knowledge-search source is unavailable")
        try:
            aliases = _validate_aliases(self.factory.defect_aliases(principal))
            _, request, _ = prepare_search(query, aliases)
            factory_rows = validate_factory_candidates(
                self.factory.search(principal, request)
            )
            if any(
                row["source_type"] not in request.source_types for row in factory_rows
            ):
                raise KnowledgeSearchDataError("knowledge-search source is unavailable")
            if self.check_catalog_access:
                factory_rows = authorized_candidates(self.factory, principal, factory_rows)
            return KnowledgeSearchSnapshot(
                query,
                principal.tenant_id,
                principal.user_id,
                None,
                deepcopy(aliases),
                tuple(deepcopy(factory_rows)),
                (self._factory_source(principal),),
            )
        except KnowledgeSearchDenied:
            raise
        except (TimeoutError, KnowledgeSearchTimeoutError):
            raise KnowledgeSearchTimeoutError(
                "knowledge-search source timed out"
            ) from None
        except Exception:  # noqa: BLE001 - source details are never public.
            raise KnowledgeSearchDataError(
                "knowledge-search source is unavailable"
            ) from None
