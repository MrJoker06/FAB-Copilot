"""Pure inference rules shared by legacy and native knowledge retrieval."""

from __future__ import annotations

import re
from collections.abc import Mapping

from app.core.manufacturing_directory import manufacturing_directory
from app.core.manufacturing_terms import ANALYSIS_SCOPES

PROCESS_STEPS = ANALYSIS_SCOPES

PROCESS_SEARCH_EXPANSIONS = {
    "LITHO": "photolithography lithography introduction intro overview purpose principle fundamentals basics process photoresist exposure reticle mask",
    "ETCH": "etch etching plasma dry etch wet etch reactive ion RIE",
    "CVD": "chemical vapor deposition CVD film thickness deposition",
    "PVD": "physical vapor deposition PVD sputter sputtering metal deposition",
    "DIFFUSION": "diffusion furnace oxidation anneal thermal process",
    "IMPLANT": "ion implantation implant dopant dose energy",
    "CMP": "chemical mechanical polishing planarization slurry pad conditioner",
    "CLEAN": "wet clean cleaning rinse scrubber chemical bath",
    "METROLOGY": "metrology measurement inspection CD SEM overlay thickness",
}


def infer_filters_from_aliases(
    query: str,
    process_step: str | None,
    equipment_id: str | None,
    defect_type: str | None,
    defect_aliases: Mapping[str, object],
) -> dict[str, str | None]:
    """Preserve the legacy server-side focus inference without source access."""
    upper = query.upper()
    directory = manufacturing_directory()
    names = directory.recognize(query)
    asset = directory.lookup(equipment_id, "equipment") if equipment_id else (
        names.equipment[0] if len(names.equipment) == 1 and not names.unresolved else None
    )
    inferred_equipment = asset.id if asset else equipment_id
    explicit_step = directory.lookup(process_step, "process") if process_step else None
    inferred_step = explicit_step.id if explicit_step else process_step.upper() if process_step else None
    if inferred_step is None and asset:
        inferred_step = asset.process
    if inferred_step is None and not names.unresolved:
        inferred_step = next(iter(names.processes), None)
    if inferred_step is None:
        inferred_step = next((step for step in ("WIP", "YIELD", "EQUIPMENT") if re.search(rf"\b{step}\b", upper)), None)
    lower = query.lower().replace(" ", "")
    inferred_defect = defect_type or next(
        (
            name
            for name, aliases in defect_aliases.items()
            if any(alias.lower().replace(" ", "") in lower for alias in aliases)
        ),
        None,
    )
    # A confirmed defect alias may start with a short identifier after “设备”
    # (e.g. CD 偏移). Only remove whole aliases for process inference. This
    # never grants equipment access or supplies a missing asset owner.
    if not inferred_step and inferred_defect and names.unresolved and len(names.processes) == 1:
        remaining = query
        for alias in defect_aliases.get(inferred_defect, ()):
            pattern = r"\s*".join(re.escape(c) for c in alias if not c.isspace())
            if pattern:
                remaining = re.sub(pattern, " ", remaining, flags=re.I)
        if remaining != query and not directory.recognize(remaining).unresolved:
            inferred_step = names.processes[0]
    return {
        "process_step": inferred_step,
        "equipment_id": inferred_equipment,
        "defect_type": inferred_defect,
    }
