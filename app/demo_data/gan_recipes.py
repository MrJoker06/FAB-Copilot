"""Fictional GaN HEMT route and qualified recipes for offline duty-workspace data."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Operation:
    layer: str
    step: str
    module: str
    metric: str
    unit: str
    target: float
    tolerance: float
    minutes: int
    temperature_c: int


# Durations are per simulated lot. No process settings are site-qualified.
ROUTE = (
    Operation("EPI", "EPI", "EPI", "Epi thickness", "um", 3.2, 0.24, 85, 980),
    Operation("MESA", "LITHO", "PH", "Resist CD", "nm", 950, 45, 14, 22),
    Operation("MESA", "ETCH", "ET", "Mesa depth", "nm", 260, 18, 17, 55),
    Operation("MESA_STRIP", "CLEAN", "WET", "Particle adders", "count", 2, 2, 12, 42),
    Operation("OHMIC", "LITHO", "PH", "Contact CD", "nm", 1200, 60, 18, 22),
    Operation("OHMIC_PRE", "CLEAN", "WET", "Contact angle", "deg", 23, 4, 9, 35),
    Operation("OHMIC", "PVD", "TF", "Metal thickness", "nm", 150, 9, 21, 75),
    Operation("OHMIC_LIFT", "CLEAN", "WET", "Particle adders", "count", 2, 2, 14, 44),
    Operation(
        "OHMIC", "DIFFUSION", "DF", "Contact resistance", "ohm.mm", 0.58, 0.12, 18, 820
    ),
    Operation("GATE", "LITHO", "PH", "Gate CD", "nm", 500, 28, 23, 22),
    Operation("GATE", "PVD", "TF", "Gate metal thickness", "nm", 95, 8, 16, 65),
    Operation("GATE_LIFT", "CLEAN", "WET", "Particle adders", "count", 2, 2, 11, 44),
    Operation(
        "PASSIVATION", "CVD", "TF", "Dielectric thickness", "nm", 120, 8, 35, 295
    ),
    Operation("OPEN", "LITHO", "PH", "Opening CD", "nm", 740, 35, 15, 22),
    Operation("OPEN", "ETCH", "ET", "Opening CD", "nm", 720, 34, 20, 62),
    Operation(
        "OPEN_STRIP", "CLEAN", "WET", "Residue index", "index", 1.2, 0.45, 12, 42
    ),
    Operation("PAD", "LITHO", "PH", "Pad opening", "um", 55, 3, 16, 22),
    Operation("PAD", "PVD", "TF", "Pad metal thickness", "nm", 510, 32, 25, 75),
    Operation("PAD_LIFT", "CLEAN", "WET", "Particle adders", "count", 2, 2, 12, 44),
    Operation("PROBE", "CP", "CP", "On-resistance", "ohm", 1.8, 0.35, 34, 25),
)
REWORK_STRIP = Operation(
    "MESA_REWORK", "CLEAN", "WET", "Particle adders", "count", 2, 2, 12, 42
)
FILM_CHECK = Operation(
    "FILM_CHECK", "METROLOGY", "TF", "Dielectric thickness", "nm", 138, 9, 13, 22
)
PRODUCTS = ("GAN-HEMT-S", "GAN-HEMT-H")


def route(product: str) -> tuple[Operation, ...]:
    if product not in PRODUCTS:
        raise ValueError("unknown synthetic product")
    return ROUTE if product == PRODUCTS[0] else ROUTE[:13] + (FILM_CHECK,) + ROUTE[13:]


@dataclass(frozen=True)
class Recipe:
    name: str
    equipment: tuple[str, ...]
    minutes: int
    temp: int
    target: float
    tolerance: float


def recipe_for(op: Operation, product: str, revision: int) -> Recipe:
    special = (op.layer, op.step) == ("OPEN", "ETCH")
    if product not in PRODUCTS or revision not in (
        (1, 2) if special or op.step == "EPI" else (1,)
    ):
        raise ValueError("unqualified synthetic recipe")
    heavy = product == PRODUCTS[1]
    equipment = (
        (op.step + "-01",)
        if op.step in {"EPI", "CP"}
        else (op.step + "-01", op.step + "-02")
    )
    if special:
        equipment = ("ETCH-01", "ETCH-07") if revision == 1 else ("ETCH-07",)
    target = op.target
    if heavy and op.unit in {"nm", "um"}:
        target = (
            800 if (op.layer, op.step) == ("GATE", "LITHO") else round(target * 1.15, 4)
        )
    # OPEN v2 has the same product specification but an alternative qualified
    # process window: a longer run at a lower setpoint, restricted to ETCH-07.
    return Recipe(
        f"{product}.{op.layer}.{op.step}.v{revision}",
        equipment,
        op.minutes + (3 if heavy else 0) + (6 if special and revision == 2 else 0),
        op.temperature_c - ((5 if special else 2) if revision == 2 else 0),
        target,
        op.tolerance,
    )
