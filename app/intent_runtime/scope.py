from __future__ import annotations

import re

from .contracts import ManufacturingScopeResolution
from .rules import _FAB_SCOPE_PATTERN

_SCOPE_NOUN_PATTERN = re.compile(
    r"(?:生产|制造|产线|生产线|机台|设备|制程|站点|运营|运行|良率|缺陷|能力|状况|情况|表现)",
    re.IGNORECASE,
)
_SCOPE_CODE_PATTERN = re.compile(r"(?<![a-z0-9_-])([a-z][a-z0-9_-]{1,31})(?![a-z0-9_-])", re.IGNORECASE)
_SCOPE_CODE_STOPWORDS = {
    "alarm", "cd", "cpk", "defect", "e10", "fab", "hold", "lot", "oee", "pareto",
    "pm", "semi", "sop", "wafer", "wip", "yield",
}


def _scope_code_mentions(
    normalized: str,
    process_steps: tuple[str, ...],
    equipment_ids: tuple[str, ...],
    products: tuple[str, ...],
) -> tuple[str, ...]:
    known = {
        *(step.lower() for step in process_steps),
        *(equipment_id.lower() for equipment_id in equipment_ids),
        *(product.lower() for product in products),
    }
    mentions: list[str] = []
    for match in _SCOPE_CODE_PATTERN.finditer(normalized):
        token = match.group(1)
        lowered = token.lower()
        if lowered in known or lowered in _SCOPE_CODE_STOPWORDS:
            continue
        context = normalized[max(0, match.start() - 12):min(len(normalized), match.end() + 12)]
        if not _SCOPE_NOUN_PATTERN.search(context):
            continue
        if token not in mentions:
            mentions.append(token.upper())
    return tuple(mentions)


def _manufacturing_scope_resolution(
    normalized: str,
    intent: str,
    process_steps: tuple[str, ...],
    equipment_ids: tuple[str, ...],
    names,
) -> ManufacturingScopeResolution:
    manufacturing_intents = {
        "capability_excursion", "yield_decline", "equipment_fault", "lot_trace",
        "defect_analysis", "fab_diagnostic", "fab_overview", "enterprise_data",
    }
    if intent not in manufacturing_intents:
        return ManufacturingScopeResolution("not_applicable", (), (), "deterministic", 1.0, False)
    if names.unresolved:
        return ManufacturingScopeResolution("unknown", (), names.unresolved, "deterministic", 0.99, True)
    if equipment_ids:
        return ManufacturingScopeResolution("equipment", equipment_ids, (), "deterministic", 1.0, False)
    if process_steps:
        return ManufacturingScopeResolution("process", process_steps, (), "deterministic", 1.0, False)

    products = tuple(asset.id for asset in names.products)
    if products:
        return ManufacturingScopeResolution("product", products, (), "deterministic", 1.0, False)

    unresolved = _scope_code_mentions(normalized, process_steps, equipment_ids, products)
    if unresolved:
        return ManufacturingScopeResolution("unknown", (), unresolved, "deterministic", 0.99, True)
    if _FAB_SCOPE_PATTERN.search(normalized) or intent in {"fab_diagnostic", "fab_overview", "yield_decline"}:
        return ManufacturingScopeResolution("fab", ("FAB",), (), "deterministic", 0.9, False)
    return ManufacturingScopeResolution("not_applicable", (), (), "deterministic", 0.8, False)
