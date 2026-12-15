"""Manufacturing Cpk reading checks shared by evidence collection and claim review."""
import math
import re
from typing import NamedTuple

_CPK_READING_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])cpk\s*(?:值\s*)?(?:约为|为|是|[:：=])?\s*([+-]?\d+(?:\.\d+)?)(\s*[%％]|\s*(?:nm|mm|μm|um)\b)?",
    re.IGNORECASE,
)
_EQUIPMENT_LABEL_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{2,}\b")
_ISO_DAY_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_RECIPE_LABEL = re.compile(r"(?:\brecipe\b|配方)\s*[:：=]?\s*([A-Za-z0-9][A-Za-z0-9_.-]*)", re.I)


class CpkReading(NamedTuple):
    equipment: str
    process: str
    metric: str
    unit: str
    recipe: str
    product: str
    layer: str
    grain: str
    lower: float | None
    upper: float | None
    value: float


def cpk_reading(row):
    return CpkReading(
        str(row.get("equipment_id") or ""), str(row.get("process_step") or ""),
        str(row.get("metric_name") or ""),
        str(row.get("metric_unit") or ""), str(row.get("recipe") or ""),
        str(row.get("product") or ""), str(row.get("layer_name") or ""),
        str(row.get("sample_grain") or ""), row.get("spec_lsl"), row.get("spec_usl"), row["cpk"],
    )


def verified_cpk_readings(matched, rows):
    return {
        observation.source_ref: tuple(
            cpk_reading(row)
            for row in rows(observation.result)
            if type(row.get("cpk")) in {int, float} and math.isfinite(row["cpk"])
        )
        for observation, _ in matched
        if observation.tool == "get_process_capability" and observation.source_ref
    }


def _referenced_group(claim, observations, equipment_ids):
    # Resolve the cited group before looking at its value. A matching number
    # elsewhere on the same machine is not evidence for this recipe.
    readings = [
        reading for ref in claim.evidence_refs for reading in observations.get(ref, ())
        if not equipment_ids or equipment_ids == {reading.equipment}
    ]
    labels = {token.casefold() for token in _RECIPE_LABEL.findall(claim.statement)}
    if labels:
        readings = [row for row in readings if labels == {row.recipe.casefold()}]
    candidates = readings
    for attr in ("recipe", "metric", "product", "layer", "unit"):
        matches = [
            row for row in candidates if getattr(row, attr) and re.search(
                r"(?<![A-Za-z0-9_.-])" + re.escape(getattr(row, attr)) + r"(?![A-Za-z0-9_.-])",
                claim.statement, re.IGNORECASE,
            )
        ]
        if matches:
            readings = [row for row in readings if row in matches]
    for word, grain in (("片级", "wafer"), ("过站级", "run")):
        if word in claim.statement:
            readings = [row for row in readings if row.grain == grain]
    for name, attr in (("LSL", "lower"), ("USL", "upper")):
        limit = re.search(rf"{name}\s*[:：=]?\s*(-?\d+(?:\.\d+)?)", claim.statement, re.I)
        if limit:
            readings = [row for row in readings if getattr(row, attr) == float(limit[1])]
    return readings[0] if len(readings) == 1 else None


def check_cpk_reading(claim, contract):
    if claim.semantic_id != "process_capability_cpk" or not contract.evidence_policy_ref:
        return False, None
    values = _CPK_READING_PATTERN.findall(claim.statement)
    observations = contract.capability_values or {}
    equipment_ids = set(_EQUIPMENT_LABEL_PATTERN.findall(claim.statement.upper()))
    dates = set(_ISO_DAY_PATTERN.findall(claim.statement))
    window = claim.time_range or {}
    group = _referenced_group(claim, observations, equipment_ids) if values else None
    if values and (
        group is None or not dates <= {window.get("start"), window.get("end")}
        or not all(not unit and float(reported) == group.value for reported, unit in values)
    ):
        return False, "声明中的 Cpk 数值与所引用的结果不一致。"
    scoped_capability_reading = bool(values) and bool(equipment_ids) and (
        equipment_ids == set(contract.primary_scope_ids)
    )
    return scoped_capability_reading, None
