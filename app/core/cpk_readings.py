"""Manufacturing Cpk reading checks shared by evidence collection and claim review."""
import math
import re

_CPK_READING_PATTERN = re.compile(
    r"\bcpk\s*(?:值\s*)?(?:约为|为|是|[:：=])?\s*([+-]?\d+(?:\.\d+)?)(\s*[%％]|\s*(?:nm|mm|μm)\b)?",
    re.IGNORECASE,
)
_EQUIPMENT_LABEL_PATTERN = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{2,}\b")
_ISO_DAY_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def verified_cpk_readings(matched, rows):
    return {
        observation.source_ref: tuple(
            (str(row.get("equipment_id") or ""), row["cpk"])
            for row in rows(observation.result)
            if type(row.get("cpk")) in {int, float} and math.isfinite(row["cpk"])
        )
        for observation, _ in matched
        if observation.tool == "get_process_capability" and observation.source_ref
    }


def check_cpk_reading(claim, contract):
    if claim.semantic_id != "process_capability_cpk" or not contract.evidence_policy_ref:
        return False, None
    values = _CPK_READING_PATTERN.findall(claim.statement)
    observations = contract.capability_values or {}
    equipment_ids = set(_EQUIPMENT_LABEL_PATTERN.findall(claim.statement.upper()))
    dates = set(_ISO_DAY_PATTERN.findall(claim.statement))
    window = claim.time_range or {}
    if values and not all(
        not unit and dates <= {window.get("start"), window.get("end")} and any(
            value == float(reported) and (not equipment_ids or equipment_ids == {equipment})
            for ref in claim.evidence_refs for equipment, value in observations.get(ref, ())
        )
        for reported, unit in values
    ):
        return False, "声明中的 Cpk 数值与所引用的结果不一致。"
    scoped_capability_reading = bool(values) and bool(equipment_ids) and (
        equipment_ids == set(contract.primary_scope_ids)
    )
    return scoped_capability_reading, None
