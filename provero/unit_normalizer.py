"""Russian construction unit-of-measure normalizer and exact Decimal scale converter.

Handles the real format zoo found across Minstroy .gge (GESN/FER/TER), Grand-Smeta,
Smeta.ru, and 1C:USO KS-2 exports:
- Cyrillic / Unicode variants: м3 == м³ == куб.м == куб. м; м2 == м² == кв.м; т == тн == тонн;
  шт == шт. == ед.; м == пог.м == п.м == м.п.
- Scaled GESN/FER base units: `100 м3`, `1000 м2`, `100 м2`, `1000 шт`, `10 т`, `100 п.м`, `кг` <-> `т`.
- Exact Decimal conversion factor between compatible units while rejecting incompatible dimensions
  (e.g., м3 vs т -> incompatible -> UNIT_MISMATCH).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re


@dataclass(frozen=True)
class CanonicalUnit:
    """Canonical physical base unit plus exact Decimal multiplier to base unit."""

    dimension: str  # VOLUME_M3 | AREA_M2 | MASS_T | LENGTH_M | COUNT_PCS | RAW
    base_unit: str
    scale_to_base: Decimal  # 1 unit == scale_to_base * base_unit
    raw: str


_BASE_ALIASES: dict[str, tuple[str, str, Decimal]] = {
    # Volume (base: м3)
    "м3": ("VOLUME_M3", "м3", Decimal("1")),
    "м^3": ("VOLUME_M3", "м3", Decimal("1")),
    "куб.м": ("VOLUME_M3", "м3", Decimal("1")),
    "куб.м.": ("VOLUME_M3", "м3", Decimal("1")),
    "кубм": ("VOLUME_M3", "м3", Decimal("1")),
    "m3": ("VOLUME_M3", "м3", Decimal("1")),
    # Area (base: м2)
    "м2": ("AREA_M2", "м2", Decimal("1")),
    "м^2": ("AREA_M2", "м2", Decimal("1")),
    "кв.м": ("AREA_M2", "м2", Decimal("1")),
    "кв.м.": ("AREA_M2", "м2", Decimal("1")),
    "квм": ("AREA_M2", "м2", Decimal("1")),
    "m2": ("AREA_M2", "м2", Decimal("1")),
    # Mass (base: т)
    "т": ("MASS_T", "т", Decimal("1")),
    "т.": ("MASS_T", "т", Decimal("1")),
    "тн": ("MASS_T", "т", Decimal("1")),
    "тн.": ("MASS_T", "т", Decimal("1")),
    "тонн": ("MASS_T", "т", Decimal("1")),
    "тонна": ("MASS_T", "т", Decimal("1")),
    "t": ("MASS_T", "т", Decimal("1")),
    "кг": ("MASS_T", "т", Decimal("0.001")),
    "кг.": ("MASS_T", "т", Decimal("0.001")),
    "kg": ("MASS_T", "т", Decimal("0.001")),
    # Length (base: м)
    "м": ("LENGTH_M", "м", Decimal("1")),
    "м.": ("LENGTH_M", "м", Decimal("1")),
    "п.м": ("LENGTH_M", "м", Decimal("1")),
    "п.м.": ("LENGTH_M", "м", Decimal("1")),
    "м.п": ("LENGTH_M", "м", Decimal("1")),
    "м.п.": ("LENGTH_M", "м", Decimal("1")),
    "пог.м": ("LENGTH_M", "м", Decimal("1")),
    "пог.м.": ("LENGTH_M", "м", Decimal("1")),
    "пм": ("LENGTH_M", "м", Decimal("1")),
    "мп": ("LENGTH_M", "м", Decimal("1")),
    "км": ("LENGTH_M", "м", Decimal("1000")),
    "км.": ("LENGTH_M", "м", Decimal("1000")),
    # Count (base: шт)
    "шт": ("COUNT_PCS", "шт", Decimal("1")),
    "шт.": ("COUNT_PCS", "шт", Decimal("1")),
    "штук": ("COUNT_PCS", "шт", Decimal("1")),
    "ед": ("COUNT_PCS", "шт", Decimal("1")),
    "ед.": ("COUNT_PCS", "шт", Decimal("1")),
    "компл": ("COUNT_PCS", "шт", Decimal("1")),
    "компл.": ("COUNT_PCS", "шт", Decimal("1")),
    "pcs": ("COUNT_PCS", "шт", Decimal("1")),
}

_SCALE_PREFIX_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(.+)$")


def parse_unit(raw_unit: str) -> CanonicalUnit:
    """Parse a Russian construction unit (with optional numeric GESN multiplier like '100 м3')."""
    cleaned = (
        " ".join((raw_unit or "").strip().lower().split())
        .replace("³", "3")
        .replace("²", "2")
        .replace("куб. м", "куб.м")
        .replace("кв. м", "кв.м")
        .replace("пог. м", "пог.м")
        .replace("п. м", "п.м")
        .replace("м. п", "м.п")
    )
    if not cleaned:
        return CanonicalUnit("RAW", "", Decimal("1"), raw_unit or "")

    prefix_mult = Decimal("1")
    token = cleaned
    match = _SCALE_PREFIX_RE.match(cleaned)
    if match:
        num_str, rest = match.group(1), match.group(2).strip()
        # Avoid stripping '100' if rest is empty
        if rest:
            prefix_mult = Decimal(num_str.replace(",", "."))
            token = rest

    compact = token.replace(" ", "")
    if compact in _BASE_ALIASES:
        dim, base, unit_mult = _BASE_ALIASES[compact]
        return CanonicalUnit(
            dimension=dim,
            base_unit=base,
            scale_to_base=prefix_mult * unit_mult,
            raw=raw_unit,
        )

    return CanonicalUnit(
        dimension=f"RAW:{compact}",
        base_unit=compact,
        scale_to_base=prefix_mult,
        raw=raw_unit,
    )


def conversion_factor(from_unit: str, to_unit: str) -> Decimal | None:
    """Return exact Decimal factor k such that `1 from_unit == k * to_unit`, or None if incompatible."""
    u_from = parse_unit(from_unit)
    u_to = parse_unit(to_unit)
    if u_from.dimension != u_to.dimension:
        return None
    if u_to.scale_to_base == 0:
        return None
    return u_from.scale_to_base / u_to.scale_to_base
