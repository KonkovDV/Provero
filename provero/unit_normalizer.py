"""Russian construction unit-of-measure normalizer and exact Decimal scale converter.

Handles the real format zoo found across Minstroy .gge (GESN/FER/TER), Grand-Smeta,
Smeta.ru, and 1C:USO KS-2 exports:
- Cyrillic / Unicode / Latin variants: м3 == м³ == куб.м == m3; м2 == м² == кв.м == m2;
  т == тн == тонн == t; шт == шт. == ед. == pcs; м == m == п.м == м.п. == пог.м.
- Distinct kit/set dimension: `компл` / `комплект` (COUNT_SET) is strictly separated from
  individual pieces `шт` (COUNT_PCS) so kit substitution cannot pass silently.
- Scaled GESN/FER base units (`100 м3` <-> `м³`, `1000 шт` <-> `шт.`, `кг` <-> `тн`), also with
  the words a rate adds after the unit (`1000 м3 грунта`, `1 т конструкций`), with
  strict rejection of non-positive multipliers (prevents DivisionByZero on `0 м3`).
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import TypeVar

from provero.figures import exact

_T = TypeVar("_T")

# A longer string is computed each time and not kept: a cache then holds at most its number of
# answers times this many characters, however long the strings a file brings.
CACHED_TEXT_LIMIT = 256

# A rate measures «100 м3», «1000 шт», «0,1 т». A multiplier beyond a million either way, or one of
# more than twenty digits, is no unit of an estimate, and it would carry the products of the check
# past the digits they are exact in (provero/figures.py).
MIN_UNIT_PREFIX = Decimal("0.000001")
MAX_UNIT_PREFIX = Decimal("1000000")
MAX_UNIT_DIGITS = 20


def short_text_cache(maxsize: int) -> Callable[[Callable[[str], _T]], Callable[[str], _T]]:
    """`functools.lru_cache` for a pure function of one string that keeps only short strings.

    A package repeats the same few codes, grades and tags on every line: each short one is computed
    once and then looked up. A string longer than CACHED_TEXT_LIMIT is computed every time. The
    wrapper is one comparison: the functions it wraps run on every line of an act.
    """

    def decorate(fn: Callable[[str], _T]) -> Callable[[str], _T]:
        cached = functools.lru_cache(maxsize=maxsize)(fn)

        @functools.wraps(fn)
        def call(text: str) -> _T:
            return cached(text) if len(text or "") <= CACHED_TEXT_LIMIT else fn(text)

        return call

    return decorate


def short_text_pair_cache(maxsize: int) -> Callable[[Callable[[str, str], _T]], Callable[[str, str], _T]]:
    """short_text_cache for a function of two strings: cached only when both are short."""

    def decorate(fn: Callable[[str, str], _T]) -> Callable[[str, str], _T]:
        cached = functools.lru_cache(maxsize=maxsize)(fn)

        @functools.wraps(fn)
        def call(first: str, second: str) -> _T:
            if len(first or "") <= CACHED_TEXT_LIMIT and len(second or "") <= CACHED_TEXT_LIMIT:
                return cached(first, second)
            return fn(first, second)

        return call

    return decorate


@dataclass(frozen=True)
class CanonicalUnit:
    """Canonical physical base unit plus strictly positive Decimal multiplier to base unit."""

    dimension: str  # VOLUME_M3 | AREA_M2 | MASS_T | LENGTH_M | COUNT_PCS | COUNT_SET | RAW:*
    base_unit: str
    scale_to_base: Decimal  # 1 unit == scale_to_base * base_unit (> 0)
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
    # Length (base: м) — both Cyrillic м and Latin m supported
    "м": ("LENGTH_M", "м", Decimal("1")),
    "м.": ("LENGTH_M", "м", Decimal("1")),
    "m": ("LENGTH_M", "м", Decimal("1")),
    "m.": ("LENGTH_M", "м", Decimal("1")),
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
    "km": ("LENGTH_M", "м", Decimal("1000")),
    # Individual pieces (base: шт)
    "шт": ("COUNT_PCS", "шт", Decimal("1")),
    "шт.": ("COUNT_PCS", "шт", Decimal("1")),
    "штук": ("COUNT_PCS", "шт", Decimal("1")),
    "ед": ("COUNT_PCS", "шт", Decimal("1")),
    "ед.": ("COUNT_PCS", "шт", Decimal("1")),
    "pcs": ("COUNT_PCS", "шт", Decimal("1")),
    # Kits / sets (strictly separate from individual pieces COUNT_PCS)
    "компл": ("COUNT_SET", "компл", Decimal("1")),
    "компл.": ("COUNT_SET", "компл", Decimal("1")),
    "комплект": ("COUNT_SET", "компл", Decimal("1")),
    "комплектов": ("COUNT_SET", "компл", Decimal("1")),
    "set": ("COUNT_SET", "компл", Decimal("1")),
    # Units of ГЭСН resource lines and of utilities: labour, machines, heat, power, haulage. Each is a
    # measure of its own; before they were compared letter by letter, and «маш.-ч» did not meet «маш-ч».
    "чел-ч": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "чел.-ч": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "чел.ч": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "чел.ч.": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "чел-час": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "чел.-час": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "чел.час": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "человеко-час": ("LABOUR_HOURS", "чел-ч", Decimal("1")),
    "маш-ч": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "маш.-ч": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "маш.ч": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "маш.ч.": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "маш-час": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "маш.-час": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "маш.час": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "машино-час": ("MACHINE_HOURS", "маш-ч", Decimal("1")),
    "гкал": ("HEAT_GCAL", "гкал", Decimal("1")),
    "квт-ч": ("ENERGY_KWH", "квт-ч", Decimal("1")),
    "квт.ч": ("ENERGY_KWH", "квт-ч", Decimal("1")),
    "квт·ч": ("ENERGY_KWH", "квт-ч", Decimal("1")),
    "квт*ч": ("ENERGY_KWH", "квт-ч", Decimal("1")),
    "квтч": ("ENERGY_KWH", "квт-ч", Decimal("1")),
    "т-км": ("FREIGHT_TKM", "т-км", Decimal("1")),
    "т.км": ("FREIGHT_TKM", "т-км", Decimal("1")),
    "т·км": ("FREIGHT_TKM", "т-км", Decimal("1")),
    "т*км": ("FREIGHT_TKM", "т-км", Decimal("1")),
    "ткм": ("FREIGHT_TKM", "т-км", Decimal("1")),
    "%": ("PERCENT", "%", Decimal("1")),
    # A litre is a thousandth of a cubic metre, a hectare ten thousand square metres.
    "л": ("VOLUME_M3", "м3", Decimal("0.001")),
    "л.": ("VOLUME_M3", "м3", Decimal("0.001")),
    "литр": ("VOLUME_M3", "м3", Decimal("0.001")),
    "га": ("AREA_M2", "м2", Decimal("10000")),
}

# «1 000 м3»: a multiplier with its thousands set apart by spaces, as 1C and Excel print it.
_GROUPED_PREFIX = re.compile(r"^\d{1,3}(?: \d{3})+(?!\d)")

_SCALE_PREFIX_RE = re.compile(r"^([+-]?\d+(?:[.,]\d+)?)\s*(.+)$")


# Both functions are pure, and a package names the same few units on thousands of lines: each answer
# is computed once. An invalid unit raises again on every call: exceptions are not cached.
@short_text_cache(maxsize=4096)
@exact
def parse_unit(raw_unit: str) -> CanonicalUnit:
    """Parse a Russian construction unit (with optional positive numeric multiplier like '100 м3')."""
    # NFKC first: «㎥», a superscript «³» and full-width digits are the characters they stand for.
    cleaned = (
        " ".join(unicodedata.normalize("NFKC", raw_unit or "").strip().lower().split())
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
    cleaned = _GROUPED_PREFIX.sub(lambda m: m.group(0).replace(" ", ""), cleaned)

    prefix_mult = Decimal("1")
    token = cleaned
    match = _SCALE_PREFIX_RE.match(cleaned)
    if match:
        num_str, rest = match.group(1), match.group(2).strip()
        if rest:
            if len(num_str) > MAX_UNIT_DIGITS:
                raise ValueError(f"Unit scale multiplier out of range in {raw_unit!r}")
            prefix_mult = Decimal(num_str.replace(",", "."))
            if prefix_mult <= Decimal("0"):
                raise ValueError(f"Unit scale multiplier must be strictly positive, got {raw_unit!r}")
            if not MIN_UNIT_PREFIX <= prefix_mult <= MAX_UNIT_PREFIX:
                raise ValueError(f"Unit scale multiplier out of range in {raw_unit!r}")
            token = rest

    compact = token.replace(" ", "")
    if compact not in _BASE_ALIASES and token.split() and token.split()[0] in _BASE_ALIASES:
        # A GESN unit names what it measures: «1000 м3 грунта», «100 м3 бетона», «1 т конструкций».
        compact = token.split()[0]
    if compact in _BASE_ALIASES:
        dim, base, unit_mult = _BASE_ALIASES[compact]
        scale = prefix_mult * unit_mult
        if scale <= Decimal("0"):
            raise ValueError(f"Computed non-positive unit scale for {raw_unit!r}")
        return CanonicalUnit(
            dimension=dim,
            base_unit=base,
            scale_to_base=scale,
            raw=raw_unit,
        )

    return CanonicalUnit(
        dimension=f"RAW:{compact}",
        base_unit=compact,
        scale_to_base=prefix_mult,
        raw=raw_unit,
    )


@short_text_pair_cache(maxsize=4096)
def common_base(first: str, second: str) -> tuple[Decimal, Decimal] | None:
    """The sizes of two units in the base unit of the measure they share: «100 м3» and «м3» are 100
    and 1 cubic metre. None when they measure different things or one is no unit («0 м3»)."""
    try:
        one, other = parse_unit(first), parse_unit(second)
    except ValueError:
        return None
    if one.dimension != other.dimension:
        return None
    return one.scale_to_base, other.scale_to_base


@exact
def conversion_factor(from_unit: str, to_unit: str) -> Decimal | None:
    """Return strictly positive factor k such that `1 from_unit == k * to_unit`, or None."""
    sizes = common_base(from_unit, to_unit)
    return None if sizes is None else sizes[0] / sizes[1]
