"""Russian construction unit-of-measure normalizer and exact Decimal scale converter.

Handles the spellings of estimates by the GESN/FER/TER collections, of contract estimates and of KS-2
acts from 1C:
- Cyrillic / Unicode / Latin variants: м3 == м³ == куб. м == кубический метр == m3; м2 == м² == кв.м ==
  m2; т == тн == тонна == t; шт == шт. == штука == ед. == pcs; м == m == п.м == м.п. == погонный метр.
- Distinct kit/set dimension: `компл` / `комплект` (COUNT_SET) is strictly separated from
  individual pieces `шт` (COUNT_PCS) so kit substitution cannot pass silently.
- Scaled GESN/FER base units (`100 м3` <-> `м³`, `тыс. шт` <-> `шт.`, `кг` <-> `тн`), also with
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
        limit = CACHED_TEXT_LIMIT
        _len = len

        @functools.wraps(fn)
        def call(text: str) -> _T:
            if text and _len(text) > limit:
                return fn(text)
            return cached(text)

        return call

    return decorate


def short_text_pair_cache(maxsize: int) -> Callable[[Callable[[str, str], _T]], Callable[[str, str], _T]]:
    """short_text_cache for a function of two strings: cached only when both are short."""

    def decorate(fn: Callable[[str, str], _T]) -> Callable[[str, str], _T]:
        cached = functools.lru_cache(maxsize=maxsize)(fn)
        limit = CACHED_TEXT_LIMIT
        _len = len

        @functools.wraps(fn)
        def call(first: str, second: str) -> _T:
            if (first and _len(first) > limit) or (second and _len(second) > limit):
                return fn(first, second)
            return cached(first, second)

        return call

    return decorate


@dataclass(frozen=True)
class CanonicalUnit:
    """Canonical physical base unit plus strictly positive Decimal multiplier to base unit."""

    dimension: str  # VOLUME_M3 | AREA_M2 | MASS_T | LENGTH_M | COUNT_PCS | COUNT_SET | RAW:*
    base_unit: str
    scale_to_base: Decimal  # 1 unit == scale_to_base * base_unit (> 0)
    raw: str


_ONE = Decimal(1)
# A measure, its base unit, the size in it and the signs of the unit, written without the dots, hyphens
# and spaces between their parts: «куб. м» is «кубм», «чел.-ч» is «челч». Kits stay apart from pieces;
# labour, machines, heat, power and haulage are measures of their own.
_SIGNS: tuple[tuple[str, str, Decimal, str], ...] = (
    ("VOLUME_M3", "м3", _ONE, "м3 м^3 кубм мкуб m3"),
    ("VOLUME_M3", "м3", Decimal("0.001"), "л"),
    ("AREA_M2", "м2", _ONE, "м2 м^2 квм мкв m2"),
    ("AREA_M2", "м2", Decimal(10000), "га"),
    ("MASS_T", "т", _ONE, "т тн t"),
    ("MASS_T", "т", Decimal("0.001"), "кг kg"),
    ("LENGTH_M", "м", _ONE, "м m пм мп погм мпог"),
    ("LENGTH_M", "м", Decimal(1000), "км km"),
    ("COUNT_PCS", "шт", _ONE, "шт ед pcs"),
    ("COUNT_SET", "компл", _ONE, "компл кт set"),
    ("LABOUR_HOURS", "чел-ч", _ONE, "челч"),
    ("MACHINE_HOURS", "маш-ч", _ONE, "машч"),
    ("HEAT_GCAL", "гкал", _ONE, "гкал"),
    ("ENERGY_KWH", "квт-ч", _ONE, "квтч"),
    ("FREIGHT_TKM", "т-км", _ONE, "ткм"),
    ("PERCENT", "%", _ONE, "%"),
)
_UNITS = {sign: (measure, base, size) for measure, base, size, signs in _SIGNS for sign in signs.split()}

# The words that stand for the signs: a contract estimate and a hand-made act write units in full.
_WORDS = {
    "куб": "кубический кубического кубических",
    "кв": "квадратный квадратного квадратных",
    "пог": "погонный погонного погонных",
    "м": "метр метра метров",
    "км": "километр километра километров",
    "м3": "кубометр кубометра кубометров",
    "га": "гектар гектара гектаров",
    "л": "литр литра литров",
    "т": "тонна тонны тонн",
    "кг": "килограмм килограмма килограммов",
    "шт": "штука штуки штук",
    "ед": "единица единицы единиц",
    "компл": "комплект комплекта комплектов",
    "чел": "человеко",
    "маш": "машино",
    "ч": "час часа часов",
    "мес": "месяц месяца месяцев",
}
_SIGN_OF = {form: sign for sign, forms in _WORDS.items() for form in forms.split()}
_BETWEEN_PARTS = re.compile(r"[.·*-]+")


def _sign(word: str) -> str:
    """«куб.», «кубических» → «куб»; «чел.-час» → «челч»."""
    return "".join(_SIGN_OF.get(part, part) for part in _BETWEEN_PARTS.split(word))


# «1 000 м3»: a multiplier with its thousands set apart by spaces, as 1C and Excel print it.
_GROUPED_PREFIX = re.compile(r"^\d{1,3}(?: \d{3})+(?!\d)")

_SCALE_PREFIX_RE = re.compile(r"^([+-]?\d+(?:[.,]\d+)?)\s*(.+)$")
# «тыс. м3», «10 тысяч штук».
_THOUSANDS = re.compile(r"(?:тыс(?:\.|(?![а-я]))|тысяч[аи]?(?![а-я]))\s*(?=\S)")


# Both functions are pure, and a package names the same few units on thousands of lines: each answer
# is computed once. An invalid unit raises again on every call: exceptions are not cached.
@short_text_cache(maxsize=4096)
@exact
def parse_unit(raw_unit: str) -> CanonicalUnit:
    """Parse a Russian construction unit (with optional positive numeric multiplier like '100 м3')."""
    # NFKC first: «㎥», a superscript «³» and full-width digits are the characters they stand for.
    cleaned = " ".join(unicodedata.normalize("NFKC", raw_unit or "").lower().split())
    if not cleaned:
        return CanonicalUnit("RAW", "", _ONE, raw_unit or "")
    cleaned = _GROUPED_PREFIX.sub(lambda m: m.group(0).replace(" ", ""), cleaned)

    multiplier = _ONE
    if match := _SCALE_PREFIX_RE.match(cleaned):
        number, cleaned = match.groups()
        if len(number) > MAX_UNIT_DIGITS:
            raise ValueError(f"Unit scale multiplier out of range in {raw_unit!r}")
        multiplier = Decimal(number.replace(",", "."))
        if multiplier <= 0:
            raise ValueError(f"Unit scale multiplier must be strictly positive, got {raw_unit!r}")
    if thousands := _THOUSANDS.match(cleaned):
        multiplier, cleaned = multiplier * 1000, cleaned[thousands.end() :]
    if not MIN_UNIT_PREFIX <= multiplier <= MAX_UNIT_PREFIX:
        raise ValueError(f"Unit scale multiplier out of range in {raw_unit!r}")

    words = cleaned.split()
    signs = [_sign(word) for word in words]
    for n in range(min(len(words), 3), 0, -1):
        # A GESN unit names what it measures: «1000 м3 грунта», «100 м3 бетона», «1 т конструкций».
        # «м3 / сут» goes on with a sign and is another unit.
        known = _UNITS.get("".join(signs[:n]))
        if known and (n == len(words) or words[n][0].isalnum() or words[n][0] == "("):
            measure, base, size = known
            return CanonicalUnit(measure, base, multiplier * size, raw_unit)
    unknown = "".join(signs) or cleaned
    return CanonicalUnit(f"RAW:{unknown}", unknown, multiplier, raw_unit)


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
