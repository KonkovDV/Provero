"""Deterministic construction estimate firewall (Provero.Stroy).

Handles the real Russian construction data zoo using exact Decimal arithmetic (0 LLM calls):
- Formats: Compact MVK .gge XML, official Minstroy hierarchical .gge XML (Order 783/pr:
  LocalEstimateResourceIndexMethod / LocalEstimateBaseIndexMethod / QuantityTakeoff),
  Grand-Smeta XML (<Document><Chapters><Chapter><Position .../>), and Excel .xlsx / cp1251 CSV
  via provero.tabular_io.
- Multi-section estimates: composite keys `section::code` isolate KS-6a accumulators per section
  when multiple sections share a GESN/FER code. A rate repeated in one section is one item with the
  volumes added, or, at different prices, several items told apart by the position number an act cites.
- Russian unit normalization & exact scaling (`100 м3` <-> `м³`, `1000 шт` <-> `шт.`, `кг` <-> `тн`)
  with strict rejection of non-positive unit scales.
- Price indices (`PriceIndex > 0`) and VAT (`0 <= VatRate <= 100`) reconciliation.
- Hardened corrective / storno acts (`actType="STORNO" refActId="..."`):
  * Requires verified `refActId` (present in `known_prior_act_ids` or earlier verified acts).
  * Forbids positive rows inside STORNO and blocks a repeated `act_id`: twice in the package, or
    already among the accepted acts.
  * Enforces unit price and material grade equality on STORNO lines (prevents price arbitrage).
  * Enforces non-negative cumulative floor (`cumulative >= 0`).
- Duplicate `lineNo` rejection + sequential-index overpayment deduplication + explicit separation
  of `confirmed_overpayment_rub` vs `estimated_material_risk_rub`.
"""

from __future__ import annotations

import codecs
import dataclasses
import functools
import hashlib
import re
import time
import unicodedata
import xml.etree.ElementTree as ET  # nosec B405
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from provero.unit_normalizer import conversion_factor, parse_unit, short_text_cache

MAX_XML_BYTES = 10 * 1024 * 1024  # 10 MiB hard DoS limit
MAX_XML_ELEMENTS = 50_000
# Estimates and acts nest a dozen levels at most. The estimate is walked level by level and written
# back by the anonymizer recursively: a file nested thousands of levels deep, within the two limits
# above, would stop them with RecursionError instead of an input error.
MAX_XML_DEPTH = 64
# A line's total may differ from quantity x price (rounded to the kopeck) by this much.
LINE_ARITHMETIC_TOLERANCE_RUB = Decimal("0.02")
# Prices in an act and in an estimate are kept to the kopeck. A price may exceed the estimate's by
# one kopeck of each side's rounding, carried into estimate units, and no more: a share of a
# percent allowed on every line would let a contractor add it to every line and still be paid.
PRICE_ROUNDING_RUB = Decimal("0.01")
# No act, estimate or journal holds a figure of ten trillion. A bigger one, or an exponent that
# would overflow the arithmetic, is an input error, not a crash.
MAX_FIGURE = Decimal("1e13")

# Every name the parser reads money from, as an attribute or an element (matched without case).
# The anonymizer scales exactly these, so an anonymized package gives the same findings with every
# amount scaled (tests/test_anonymizer_invariance.py); a new alias added here is scaled there too.
ESTIMATE_PRICE_FIELDS = ("unitPrice", "priceCurr", "pricePerUnit", "price")
ESTIMATE_BASE_PRICE_FIELDS = ("basePrice", "priceBase", "pz")
ESTIMATE_COST_FIELDS = ("Total", "Current", "Cost")
# Money elements of the Minstroy local estimate schema (LocalEstimateBaseIndexMethod 1.09 and later).
OFFICIAL_MONEY_FIELDS = (
    "Base",
    "PricePerUnitCur",
    "PriceTotalCur",
    "PricePerUnitBase",
    "PriceTotalBase",
    "PriceBase",
    "PriceCurrent",
)
# An official estimate item is a rate (Cost) or a resource priced on its own.
_OFFICIAL_RESOURCES = ("material", "machine", "equipment", "transport")
ACT_QTY_FIELDS = ("qty", "quantity")
ACT_PRICE_FIELDS = ("unitPrice", "price")
ACT_TOTAL_FIELDS = ("total", "sum")
ACT_VAT_FIELDS = ("vatTotal", "ndsTotal")
# The totals an act prints under its lines: «Итого» and «Всего по акту». Payment follows them, so
# each must agree with the lines it sums.
ACT_SUM_FIELDS = ("actTotal",)
ACT_GROSS_FIELDS = ("actTotalWithVat",)
ACT_DATE_FIELDS = ("date", "actDate", "docDate")
# How an act says that it corrects an earlier one; any other type is an ordinary act.
STORNO_ACT_TYPES = frozenset({"STORNO", "CORRECTIVE", "СТОРНО", "КОРРЕКТИРОВКА", "КОРРЕКТИРОВОЧНЫЙ"})

# Decimal constants of the hot loops: a Decimal is immutable, and building one from text each time
# costs more than the arithmetic it takes part in. Each keeps the exponent of the literal it replaces.
_ZERO = Decimal("0")
_ZERO_00 = Decimal("0.00")
_CENT = Decimal("0.01")
_HALF_CENT = Decimal("0.005")

# 425-FZ: works accepted from this day bear VAT at 22 %; earlier works and corrections of them, 20 %.
VAT_22_FROM = date(2026, 1, 1)
_GENERAL_VAT_RATES = (Decimal("20"), Decimal("22"))
_ACT_DATE_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ACT_DATE_RU = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


def parse_act_date(raw: str, act_id: str) -> date:
    """An act date written as 2026-01-31 or 31.01.2026."""
    text = raw.strip()
    try:
        if m := _ACT_DATE_ISO.match(text):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _ACT_DATE_RU.match(text):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        pass
    raise ValueError(f"Invalid date of KS-2 act {act_id}: {raw!r}")


# Cyrillic letters that look like Latin ones: «В25» and «B25», «А500С» and «A500C» are one grade.
_GRADE_LOOKALIKES = str.maketrans("АВСЕКМНОРТХУД", "ABCEKMHOPTXYD")
# A grade named in a work's name: concrete class B25 or B7,5, rebar A500C, density D500, mark M300.
_GRADE_IN_NAME = re.compile(r"(?<![\wА-Яа-яЁё])[ABDMFWАВДМ] ?\d{1,4}(?:[,.]\d)?(?: ?[CС])?(?![\wА-Яа-яЁё])")


# The normalizers below are pure functions of a string, and an act repeats the same few codes, grades
# and units on every line: each is computed once and then looked up. The caches are bounded in the
# number of answers and keep only short strings (short_text_cache).
@short_text_cache(maxsize=65536)
def code_key(code: str) -> str:
    """A rate code as the checker matches it: «ГЭСН 06-01-001-01» and «гэсн06-01-001-01» are one code,
    and so are the full-width or composed forms of the same characters (NFKC)."""
    return "".join(unicodedata.normalize("NFKC", code).split()).upper().replace("Ё", "Е")


@short_text_cache(maxsize=65536)
def position_key(number: str) -> str:
    """«Номер позиции по смете» as the checker matches it: «1.», « 1» and «1» are one number."""
    return "".join(unicodedata.normalize("NFKC", number).split()).upper().rstrip(".")


@dataclass(frozen=True)
class Ks6aJournal:
    """The KS-6a journal as the check reads it: volumes accepted before this package.

    A key of the journal is «[section::]code[#position number]». `by_code` holds, for each rate code
    of the estimate, what the journal states for a section and a position number, with "" where a key
    names none. `strangers` are the keys that name nothing in the estimate, as the journal writes them:
    their volume takes no part in the check, and the report names them. `nameless` is the volume of
    those of them that name no rate either («--», «дог. цена»).
    """

    by_code: dict[str, dict[tuple[str, str], Decimal]]
    strangers: tuple[str, ...] = ()
    nameless: Decimal = _ZERO


def read_journal(volumes: Mapping[str, Decimal], index: EstimateIndex) -> Ks6aJournal:
    """Sort the journal's volumes by the estimate's rate codes.

    Two keys that name one place, «1::ГЭСН06-01-001-01» and «1::ГЭСН 06-01-001-01», are two entries of
    it, and their volumes add up: keeping only the last one would forget work already paid for.
    """
    by_code: dict[str, dict[tuple[str, str], Decimal]] = {}
    strangers: list[str] = []
    nameless = _ZERO
    for raw_key, qty in volumes.items():
        section, _, tail = raw_key.rpartition("::")
        section, code, number = section.strip(), tail, ""
        if code_key(tail) not in index.by_code and "#" in tail:
            code, _, raw_number = tail.rpartition("#")
            number = position_key(raw_number)
        key = code_key(code)
        placed = key in index.by_code
        if not is_rate_code(code):
            # «--» or «дог. цена» names no rate: the estimate position number says whose volume it is.
            item = index.find(code, section, number)
            if item is not None:
                key, section = code_key(item.code), item.section
            placed = item is not None or (placed and not number)
            nameless += _ZERO if placed else qty
        if not placed:
            strangers.append(raw_key)
            continue
        places = by_code.setdefault(key, {})
        places[(section, number)] = places.get((section, number), _ZERO) + qty
    return Ks6aJournal(by_code, tuple(strangers), nameless)


def prior_volumes(
    items: list[EstimateItem], stated: Mapping[tuple[str, str], Decimal]
) -> tuple[dict[str, Decimal], Decimal]:
    """The volume every estimate position of one rate code had before this package, and the volume of
    that code no position takes (R-21).

    `items` are all positions with the code, `stated` what the journal says of it. A position takes
    the volume the journal gives its section; where the estimate has the code several times in that
    section, the volume of its own position numbers; a code in a single position takes everything
    said without a section. The journal may say more: a bare code while the estimate holds it in
    several places, or a section the estimate does not have. That volume would be left out of the
    check without a word, and work already paid for could be billed again unseen. The official KS-6a
    form writes positions, sections and their sums side by side, so a sum counts once, and only what
    exceeds the volume the positions take is unplaced.
    """
    sums: dict[str, Decimal] = {}  # section -> the volume stated for it, by itself or by its positions
    numbered: dict[str, Decimal] = {}
    for (section, number), qty in stated.items():
        if number:
            numbered[section] = numbered.get(section, _ZERO) + qty
        else:
            sums[section] = qty
    for section, qty in numbered.items():
        sums[section] = max(sums.get(section, _ZERO), qty)
    whole = sums.pop("", _ZERO)
    total = max(whole, sum(sums.values(), _ZERO))

    in_section = Counter(item.section for item in items)
    # A number two positions share says nothing about either.
    owners = Counter((item.section, n) for item in items for n in item.numbers)
    owners_anywhere = Counter(n for item in items for n in item.numbers)
    taken: dict[str, Decimal] = {}
    for item in items:
        if item.section and item.section in sums:
            if in_section[item.section] == 1:
                taken[item.key] = sums[item.section]
            else:
                own = (n for n in item.numbers if owners[(item.section, n)] == 1)
                taken[item.key] = sum((stated.get((item.section, n), _ZERO) for n in own), _ZERO)
        elif len(items) == 1 or (not item.section and in_section[""] == 1):
            taken[item.key] = whole
        else:
            own = (n for n in item.numbers if owners_anywhere[n] == 1)
            taken[item.key] = sum((stated.get(("", n), _ZERO) for n in own), _ZERO)
    return taken, max(total - sum(taken.values(), _ZERO), _ZERO)


def act_key(act_id: str) -> str:
    """An act number as the checker compares it: a space, the case or a Cyrillic letter that looks
    like a Latin one does not make a repeated act a new one («КС-2» typed in either alphabet)."""
    return code_key(act_id.strip().removeprefix("№")).translate(_GRADE_LOOKALIKES)


_ActEntry = tuple[int, str, "ParsedKS2Act | Exception"]


def corrections_after_their_acts(entries: list[_ActEntry]) -> list[_ActEntry]:
    """The acts of a package in the order given, except that a correction whose act comes later in
    the package moves to just after that act.

    The order of files in an archive is not the order of events: met before its act, a correction
    would be refused as naming an unknown act (R-12), and the answer would hang on the file order.
    Each entry is (place in the package from 1, text, parsed act or the error that stopped parsing).
    """
    first_place: dict[str, int] = {}
    for i, (_, _, act) in enumerate(entries):
        if isinstance(act, ParsedKS2Act) and not act.is_storno:
            first_place.setdefault(act_key(act.act_id), i)
    waiting: dict[str, list[_ActEntry]] = {}
    ordered: list[_ActEntry] = []
    for i, entry in enumerate(entries):
        act = entry[2]
        if isinstance(act, ParsedKS2Act) and act.is_storno:
            ref = act_key(act.ref_act_id)
            if first_place.get(ref, -1) > i:
                waiting.setdefault(ref, []).append(entry)
                continue
        ordered.append(entry)
        if isinstance(act, ParsedKS2Act) and not act.is_storno:
            number = act_key(act.act_id)
            if first_place.get(number) == i:
                ordered.extend(waiting.pop(number, []))
    return ordered


def has_no_rate_code(code: str) -> bool:
    """«--», «—» or nothing where the rate code should be: a hand-made act."""
    return code.strip(" -\u2013\u2014") == ""


def is_rate_code(code: str) -> bool:
    """Whether the text names a rate: every code of a rate base has a digit («ГЭСН06-01-001-01»).
    «дог. цена», «КП», «по расчёту» stand in the code column of many works at once."""
    return any(ch.isdigit() for ch in code)


@short_text_cache(maxsize=4096)
def grade_key(grade: str) -> str:
    """A grade as the checker compares it: upper case, no spaces, Cyrillic look-alikes as Latin."""
    return (
        "".join(unicodedata.normalize("NFKC", grade).upper().split())
        .translate(_GRADE_LOOKALIKES)
        .replace(",", ".")
    )


def billed_grade(line: KS2Line, approved: str) -> str | None:
    """The grade an act line states, or None if the act does not say.

    The unified KS-2 form has no grade column, so the work name is read for a grade of the approved
    kind: B25, A500C, D500. A grade column, even an empty one, is a claim too: a contractor cannot
    escape the check by blanking it. When the column gives the approved grade but the name gives
    only another one («Бетон В15» with B25 in the column), the line is not B25 and the name wins.
    """
    kind = grade_key(approved)[:1]
    named = [m.group(0) for m in _GRADE_IN_NAME.finditer(line.name) if grade_key(m.group(0))[:1] == kind]
    from_name = (
        next((g for g in named if grade_key(g) == grade_key(approved)), named[0]) if kind and named else None
    )
    if line.material_grade or line.grade_stated:
        if grade_key(line.material_grade) == grade_key(approved) and from_name is not None:
            return from_name
        return line.material_grade
    return from_name


# Kinds of grade where a larger number is a better material: concrete class B, rebar class A, mark M,
# frost F and water W resistance. Density D (D500, D600) has no better direction.
_ORDERED_GRADE_KINDS = frozenset("BAMFW")
# A letter, its number and suffix letters that start no part of their own: «A400C», «B30» of «B30W8».
_GRADE_PART = re.compile(r"([A-Z])(\d+(?:\.\d+)?)((?:[A-Z](?![0-9]))*)")


def _grade_parts(grade: str) -> list[tuple[str, Decimal, str]] | None:
    """«B30W8F200» -> [(B, 30, ""), (W, 8, ""), (F, 200, "")]; «A500C» -> [(A, 500, "C")]; None when
    the grade has any part this reading does not know."""
    key = grade_key(grade)
    parts = list(_GRADE_PART.finditer(key))
    if not parts or "".join(m.group(0) for m in parts) != key:
        return None
    return [(m.group(1), Decimal(m.group(2)), m.group(3)) for m in parts]


def grade_above(billed: str, approved: str) -> bool:
    """True when the billed grade is better than the approved one in every respect the estimate names:
    B30 for B25, A500C for A400, B30W8F200 for B25W6F150. Its first part is the same ordered kind with
    a larger number; every other part of the approved grade (W, F...) is there and not lower; no letter
    the approved grade carries is lost (A400C is weldable, A500 is not). Anything else is no upgrade."""
    b, a = _grade_parts(billed), _grade_parts(approved)
    if not b or not a or b[0][0] != a[0][0] or a[0][0] not in _ORDERED_GRADE_KINDS or b[0][1] <= a[0][1]:
        return False
    billed_by_letter = {letter: (number, suffix) for letter, number, suffix in b}
    for letter, number, suffix in a:
        if letter not in billed_by_letter:
            return False
        got, got_suffix = billed_by_letter[letter]
        if got < number or not set(suffix) <= set(got_suffix):
            return False
    return True


def price_rounding_slack(scale: Decimal) -> Decimal:
    """How far a price, in estimate units, may exceed the estimate's price: a kopeck of the
    estimate's rounding plus a kopeck of the act's, carried into estimate units (an act priced
    per kilogram against an estimate per tonne may round by up to ten roubles a tonne)."""
    return PRICE_ROUNDING_RUB + PRICE_ROUNDING_RUB / scale


def price_gap(price: Decimal, reference: Decimal, qty: Decimal, slack: Decimal) -> Decimal:
    """What `qty` at `price` costs above the same quantity at `reference`; zero while it is rounding.

    Rounding is a kopeck of each side a unit (`slack`), or two kopecks on the whole line. The second
    counts for a small volume of a dear rate: the price of 0,0523 of «100 м3» in an official estimate
    is its total, kept to the kopeck, divided by the volume, and may miss the true price by ten kopecks.
    """
    gap = (price - reference) * qty
    if (price - reference).copy_abs() <= slack or gap.copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB:
        return _ZERO_00
    return gap.quantize(_CENT)


def vat_rate_on(estimate_rate: Decimal | None, act_date: date | None) -> Decimal | None:
    """The VAT rate an act is checked at.

    An estimate at the general rate (20 or 22 %) was priced before or after 425-FZ; what counts is
    when the works were accepted: 22 % from 1 January 2026, 20 % before. Without a date, and for
    a reduced or zero rate, the estimate's rate stands.
    """
    if estimate_rate is None or act_date is None or estimate_rate not in _GENERAL_VAT_RATES:
        return estimate_rate
    return Decimal("22") if act_date >= VAT_22_FROM else Decimal("20")


MONEY_FIELDS = frozenset(
    name.lower()
    for name in (
        *ESTIMATE_PRICE_FIELDS,
        *ESTIMATE_BASE_PRICE_FIELDS,
        *ESTIMATE_COST_FIELDS,
        *OFFICIAL_MONEY_FIELDS,
        *ACT_PRICE_FIELDS,
        *ACT_TOTAL_FIELDS,
        *ACT_VAT_FIELDS,
        *ACT_SUM_FIELDS,
        *ACT_GROSS_FIELDS,
    )
)


@dataclass(frozen=True)
class EstimateItem:
    """Single approved line item from a Minstroy/GGE or Grand-Smeta estimate."""

    code: str
    name: str
    unit: str
    material_grade: str
    approved_qty: Decimal
    unit_price: Decimal
    section: str = ""
    price_index: Decimal = Decimal("1")
    # «Номер позиции по смете»: Cost/Num of the official schema, Number of Grand-Smeta.
    position: str = ""
    # The numbers of the other positions this item stands for: one rate given several times in a
    # section at one price (`one_item_per_price`).
    more_positions: tuple[str, ...] = ()
    # What tells the item apart from another one of the same rate and section: its position number,
    # or its place among them, «(2)», when the estimate gives them no numbers of their own.
    variant: str = ""

    @property
    def key(self) -> str:
        place = f"{self.section}::{self.code}" if self.section else self.code
        return f"{place}#{self.variant}" if self.variant else place

    @functools.cached_property
    def numbers(self) -> frozenset[str]:
        """The position numbers an act line or a journal row may cite this item by."""
        return frozenset(filter(None, map(position_key, (self.position, *self.more_positions))))


@dataclass(frozen=True)
class ParsedEstimate:
    """Parsed estimate with composite section::code items and optional VAT/index metadata."""

    object_id: str
    items: dict[str, EstimateItem]
    vat_rate_pct: Decimal | None = None
    source_format: str = "gge"


@dataclass(frozen=True)
class KS2Line:
    """Single billed (or storno) work line from a contractor KS-2 act."""

    act_id: str
    line_no: int
    code: str
    unit: str
    material_grade: str
    billed_qty: Decimal
    unit_price: Decimal
    claimed_total: Decimal
    section: str = ""
    is_storno: bool = False
    name: str = ""
    # False when the line carries no grade attribute at all (the unified form has no grade column).
    grade_stated: bool = True
    # «Номер позиции по смете» of the act: the fallback when the line has no rate code.
    estimate_position: str = ""


@dataclass(frozen=True)
class ParsedKS2Act:
    act_id: str
    lines: list[KS2Line]
    is_storno: bool = False
    ref_act_id: str = ""
    declared_vat_rub: Decimal | None = None
    act_date: date | None = None
    printed_total: Decimal | None = None  # «Итого» under the lines
    printed_gross: Decimal | None = None  # «Всего по акту»


@dataclass(frozen=True)
class AuditFinding:
    """Concrete, citable discrepancy found during deterministic audit."""

    finding_type: str
    act_id: str
    line_no: int
    gge_code: str
    overpayment_rub: Decimal
    detail: str
    val_level: str = "VAL-2"


@dataclass
class ConstructionAuditResult:
    """Structured deterministic audit output for a construction package."""

    object_id: str
    verdict: str  # VERIFIED | BLOCKED_OVERPAYMENT | BLOCKED_MALFORMED
    acts_checked: int
    acts_clean: int
    findings: list[AuditFinding] = field(default_factory=list)
    total_overpayment_rub: Decimal = Decimal("0.00")
    confirmed_overpayment_rub: Decimal = Decimal("0.00")
    estimated_material_risk_rub: Decimal = Decimal("0.00")
    total_claimed_rub: Decimal = Decimal("0.00")
    vat_rate_pct: Decimal | None = None
    total_claimed_vat_rub: Decimal | None = None
    total_claimed_gross_rub: Decimal | None = None
    storno_adjustments_applied: int = 0
    estimate_format: str = "gge"
    # False when no KS-6a journal was given: the volumes of earlier acts are unknown, so a repeated
    # bill for work already paid could not be checked (an empty journal says «no earlier acts»).
    prior_volumes_known: bool = True
    # Journal rows that name nothing in the estimate: works of another estimate, or a slip in a code.
    # Their volumes take no part in the check, and the report says so.
    ks6a_not_in_estimate: list[str] = field(default_factory=list)
    # Lines whose own code found nothing and which were checked against an estimate position a model
    # proposed and a person confirmed (provero_ai, version 0.2; see provero/model_matches.py).
    model_matches: list[dict[str, object]] = field(default_factory=list)
    # The documents the verdict is about, so a protocol cannot be carried over to another act:
    # SHA-256 of the estimate text, and for every act checked its number, date, sums and SHA-256.
    estimate_sha256: str = ""
    checked_acts: list[dict[str, object]] = field(default_factory=list)
    llm_calls: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        out: dict = {
            "object_id": self.object_id,
            "estimate_format": self.estimate_format,
            "verdict": self.verdict,
            "acts_checked": self.acts_checked,
            "acts_clean": self.acts_clean,
            "total_claimed_rub": str(self.total_claimed_rub),
            "total_overpayment_rub": str(self.total_overpayment_rub),
            "confirmed_overpayment_rub": str(self.confirmed_overpayment_rub),
            "estimated_material_risk_rub": str(self.estimated_material_risk_rub),
            "storno_adjustments_applied": self.storno_adjustments_applied,
            "prior_volumes_known": self.prior_volumes_known,
            "ks6a_not_in_estimate": list(self.ks6a_not_in_estimate),
            "model_matches": list(self.model_matches),
            "estimate_sha256": self.estimate_sha256,
            "checked_acts": list(self.checked_acts),
            "llm_calls": self.llm_calls,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "findings": [
                {
                    "finding_type": f.finding_type,
                    "act_id": f.act_id,
                    "line_no": f.line_no,
                    "gge_code": f.gge_code,
                    "overpayment_rub": str(f.overpayment_rub),
                    "detail": f.detail,
                    "val_level": f.val_level,
                }
                for f in self.findings
            ],
        }
        if self.vat_rate_pct is not None:
            out["vat_rate_pct"] = str(self.vat_rate_pct)
            out["total_claimed_vat_rub"] = str(self.total_claimed_vat_rub)
            out["total_claimed_gross_rub"] = str(self.total_claimed_gross_rub)
        return out


_XML_DECLARED_ENCODING = re.compile(rb"""^\s*<\?xml[^>]*?encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")


def decode_xml_bytes(raw: bytes, name: str = "XML") -> str:
    """Text of an XML file by its byte-order mark or declared encoding, UTF-8 if it declares none.

    Grand-Smeta and many 1C configurations export XML in windows-1251 and say so in the
    declaration; reading such a file as UTF-8 would turn a valid estimate into an input error.
    """
    if raw.startswith(codecs.BOM_UTF8):
        raw, encoding = raw[len(codecs.BOM_UTF8) :], "utf-8"
    else:
        declared = _XML_DECLARED_ENCODING.match(raw[:256])
        encoding = declared.group(1).decode("ascii") if declared else "utf-8"
    try:
        codecs.lookup(encoding)
    except LookupError as exc:
        raise ValueError(f"{name}: unknown XML encoding {encoding!r}") from exc
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{name}: not readable as {encoding}") from exc


def _safe_parse_xml(xml_text: str) -> ET.Element:
    """Enforce size/element caps and reject DOCTYPE/ENTITY anywhere in the XML payload."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("Empty XML payload")
    raw_bytes = xml_text.encode("utf-8")
    if len(raw_bytes) > MAX_XML_BYTES:
        raise ValueError(f"XML payload exceeds safety limit ({MAX_XML_BYTES} bytes)")
    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Disallowed XML DOCTYPE/ENTITY declaration detected")
    # Full-payload DOCTYPE/ENTITY rejection and the size cap are enforced above. The expat
    # message is kept word for word: callers prefix it and messages_ru translates it.
    try:
        root = ET.fromstring(xml_text)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError(str(exc)) from exc
    check_xml_shape(root)
    return root


def xml_depth_exceeds(root: ET.Element, limit: int = MAX_XML_DEPTH) -> bool:
    """Whether elements nest deeper than `limit` (the root is level 1), found level by level."""
    level = [root]
    depth = 1
    while level:
        if depth > limit:
            return True
        level = [child for node in level for child in node]
        depth += 1
    return False


def check_xml_shape(root: ET.Element) -> None:
    """The element count and the nesting of a parsed document, against the safety limits."""
    count = 0
    for _ in root.iter():
        count += 1
        if count > MAX_XML_ELEMENTS:
            raise ValueError(f"XML element count exceeds safety limit ({MAX_XML_ELEMENTS})")
    if xml_depth_exceeds(root):
        raise ValueError(f"XML nesting exceeds safety limit ({MAX_XML_DEPTH} levels)")


def _local_tag(tag: str) -> str:
    """Strip XML namespace URI ({ns}Tag -> Tag) for schema-agnostic element lookup."""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


@short_text_cache(maxsize=1024)
def _tag_l(tag: str) -> str:
    """The local tag in lower case, as elements are matched: a document repeats a few dozen tags."""
    return _local_tag(tag).lower()


def _child_text(node: ET.Element, *names: str) -> str | None:
    """Find first direct or nested child element matching any local tag name."""
    if not len(node):  # an element with no children has nothing to find
        return None
    wanted = {n.lower() for n in names}
    for child in node:
        if _tag_l(child.tag) in wanted and child.text and child.text.strip():
            return child.text.strip()
    for desc in node.iter():
        if desc is node:
            continue
        if _tag_l(desc.tag) in wanted and desc.text and desc.text.strip():
            return desc.text.strip()
    return None


def _attr_ci(node: ET.Element, *names: str) -> str | None:
    """Case-insensitive XML attribute lookup."""
    wanted = {n.lower() for n in names}
    for k, v in node.attrib.items():
        if k.lower() in wanted and v.strip():
            return v.strip()
    return None


def _attr_fields(node: ET.Element, fields: dict[str, str]) -> tuple[dict[str, str], set[str]]:
    """Every field of an element in one pass over its attributes.

    `fields` maps an attribute name in lower case to the field it fills. Each field gets exactly what
    `_attr_ci(node, *its names)` gives: the first attribute in document order with one of its names,
    case ignored, and a value that is not blank, stripped. `present` holds each field that has an
    attribute at all, blank or not. One pass costs a dict read per attribute; asking `_attr_ci` for
    ten fields cost ten passes with a lower-case copy of every name in each.
    """
    values: dict[str, str] = {}
    present: set[str] = set()
    for key, value in node.attrib.items():
        slot = fields.get(key.lower())
        if slot is None:
            continue
        present.add(slot)
        if slot not in values:
            stripped = value.strip()
            if stripped:
                values[slot] = stripped
    return values, present


def _field_map(**aliases: tuple[str, ...]) -> dict[str, str]:
    """Attribute name in lower case -> the field it fills. A name fills one field only."""
    out: dict[str, str] = {}
    for slot, names in aliases.items():
        for name in names:
            if out.setdefault(name.lower(), slot) != slot:
                raise ValueError(f"Attribute {name!r} would fill two fields")
    return out


# The attributes of a KS-2 line and of a compact estimate item, by the field each fills.
_LINE_FIELDS = _field_map(
    code=("code", "justification"),
    line_no=("lineNo",),
    section=("section", "chapter"),
    qty=ACT_QTY_FIELDS,
    price=ACT_PRICE_FIELDS,
    total=ACT_TOTAL_FIELDS,
    unit=("unit", "units"),
    grade=("grade", "materialGrade"),
    position=("estimatePosition", "position"),
    name=("name", "caption"),
)
_ITEM_FIELDS = _field_map(
    code=("code", "justification", "cipher"),
    name=("name", "caption"),
    unit=("unit", "units", "measure"),
    grade=("grade", "materialGrade"),
    qty=("qty", "quantity", "volume"),
    index=("index", "priceIndex"),
    price=ESTIMATE_PRICE_FIELDS,
    base_price=ESTIMATE_BASE_PRICE_FIELDS,
    number=("number", "num"),
)


def _dec(
    raw: str | Decimal | int | float | None,
    field_name: str,
    *,
    allow_negative: bool = False,
) -> Decimal:
    if raw is None:
        raise ValueError(f"Missing decimal value for {field_name}")
    if isinstance(raw, Decimal):
        val = raw
    else:
        text = str(raw).strip()
        if not text:
            raise ValueError(f"Missing decimal value for {field_name}")
        cleaned = text.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value for {field_name}: {raw!r}") from exc
    if not val.is_finite():
        raise ValueError(f"Non-finite decimal value for {field_name}: {raw!r}")
    if val.copy_abs() >= MAX_FIGURE:
        raise ValueError(f"Value out of range for {field_name}: {raw!r}")
    if not allow_negative and val < _ZERO:
        raise ValueError(f"Negative value disallowed for {field_name}: {val}")
    return val


def _positive_index(raw: str | None, field_name: str, default: Decimal) -> Decimal:
    if raw is None:
        return default
    val = _dec(raw, field_name)
    if val <= Decimal("0"):
        raise ValueError(f"Price index must be strictly positive for {field_name}, got {val}")
    return val


def _child(node: ET.Element, name: str) -> ET.Element | None:
    """The first direct child with this local name, case ignored."""
    wanted = name.lower()
    return next((ch for ch in node if _tag_l(ch.tag) == wanted), None)


def _path_text(node: ET.Element, *path: str) -> str | None:
    """Text at a path of direct children (Totals/Current), or None."""
    cur: ET.Element | None = node
    for name in path:
        cur = _child(cur, name) if cur is not None else None
    if cur is None or cur.text is None or not cur.text.strip():
        return None
    return cur.text.strip()


def _quotient(total: Decimal, qty: Decimal, where: str) -> Decimal:
    """total / qty, or the input error of a figure that no estimate holds."""
    try:
        result = total / qty
    except ArithmeticError:  # a divisor so small that the result overflows
        result = MAX_FIGURE
    if result >= MAX_FIGURE:
        raise ValueError(f"Value out of range for {where}: {total} / {qty}")
    return result


def _estimate_price_ratio(root: ET.Element) -> Decimal | None:
    """Current to base price ratio of the whole estimate (EstimatePrice), for items priced in base only."""
    for estimate in root.iter():
        if _tag_l(estimate.tag) != "estimateprice":
            continue
        parts = (
            [_child(estimate, "Total")]
            if _child(estimate, "Total") is not None
            else [_child(estimate, name) for name in ("Building", "Mounting", "Restoration")]
        )
        base = current = Decimal("0")
        for part in parts:
            if part is None:
                continue
            raw_base, raw_current = _path_text(part, "PriceBase"), _path_text(part, "PriceCurrent")
            if raw_base is None or raw_current is None:
                return None
            base += _dec(raw_base, "EstimatePrice.PriceBase")
            current += _dec(raw_current, "EstimatePrice.PriceCurrent")
        return _quotient(current, base, "EstimatePrice") if base > 0 else None
    return None


def _official_item(item: ET.Element, section: str, ratio: Decimal | None) -> EstimateItem | None:
    """An estimate item of the Minstroy schema: a rate (Cost) or a resource (Material and others).

    The approved quantity is QuantityTotal, with coefficients. The unit price is what a KS-2 shows:
    the item's current total divided by that quantity. An estimate priced in base only is brought to
    current prices with its own current-to-base ratio.
    """
    if not len(item):  # a compact item keeps everything in attributes
        return None
    cost = _child(item, "Cost")
    resource = next((ch for ch in item if _tag_l(ch.tag) in _OFFICIAL_RESOURCES), None)
    body = cost if cost is not None else resource
    if body is None or _child(body, "Code") is None:
        # Not the official shape: the item's own code sits next to its Cost (older exports).
        return None
    raw_code = _path_text(body, "Code") or ""
    prefix = _path_text(body, "Prefix") or ""
    # Prefix «ГЭСН» and Code «06-01-001-01» print as one rate code; a Code may already carry it.
    code = raw_code if code_key(raw_code).startswith(code_key(prefix)) else f"{prefix}{raw_code}"
    if not code:
        raise ValueError("Estimate <Item> missing required code / <Code>")
    if cost is not None:
        raw_qty = _path_text(cost, "QuantityTotal") or _path_text(cost, "Quantity")
    else:
        raw_qty = _path_text(body, "ConsumptionTotal") or _path_text(body, "Consumption")
    qty = _dec(raw_qty, f"{code}.qty")
    name = _path_text(body, "Name") or ""

    current_total = _path_text(item, "Totals", "Current")
    per_unit_current = (
        _path_text(cost, "PerUnit", "Current", "Total")
        if cost is not None
        else _path_text(body, "PricePerUnitCur")
    )
    base_total = _path_text(item, "Totals", "Base")
    if current_total is not None and qty > 0:
        where = f"{code}.Totals.Current"
        unit_price = _quotient(_dec(current_total, where), qty, where)
    elif per_unit_current is not None:
        unit_price = _dec(per_unit_current, f"{code}.PerUnit.Current")
    elif base_total is not None and ratio is not None and qty > 0:
        where = f"{code}.Totals.Base"
        unit_price = _quotient(_dec(base_total, where) * ratio, qty, where)
    else:
        raise ValueError(f"Missing price or Cost for estimate item {code}")
    named = _GRADE_IN_NAME.search(name)
    return EstimateItem(
        code=code,
        name=name,
        unit=_path_text(body, "Unit") or "",
        material_grade=named.group(0) if named else "",
        approved_qty=qty,
        unit_price=unit_price.quantize(_CENT),
        section=section,
        price_index=ratio or Decimal("1"),
        position=_path_text(body, "Num") or "",
    )


def _price_doubt(item: EstimateItem) -> Decimal:
    """How far the item's price may stand from the true one: half a kopeck a unit, and half a kopeck
    on the item's whole volume when the price was divided out of a rounded total."""
    return _HALF_CENT + _HALF_CENT / max(item.approved_qty, _SMALLEST_VOLUME)


# A smaller volume is worth less than a kopeck at any price an estimate holds.
_SMALLEST_VOLUME = Decimal("1e-9")


def _same_work(item: EstimateItem, place: int) -> tuple[object, ...]:
    """What positions of one code and section must share to be one work: the unit with its scale and
    the grade. A «code» with no digit in it («дог. цена», «--») names no rate, so the name counts too."""
    try:
        unit = parse_unit(item.unit)
        measure: tuple[object, ...] = (unit.dimension, unit.scale_to_base)
    except ValueError:  # «0 м3»: the line's own check reports the unit
        measure = (item.unit,)
    name: object = ""
    if not is_rate_code(item.code):
        name = " ".join(unicodedata.normalize("NFKC", item.name).lower().split()) or place
    return (*measure, grade_key(item.material_grade), name)


def one_item_per_price(positions: Iterable[EstimateItem]) -> dict[str, EstimateItem]:
    """The estimate's positions by key, with a rate given several times in one section put together.

    A real estimate repeats a rate within a section: the same concrete under ten footings, the same
    material under every work that uses it. Positions of one code, unit, grade and price are one item
    here: their volumes add up, and the act is checked against the sum. Prices are one when they differ
    by rounding only (`_price_doubt`). Positions of one code that differ in price, unit or grade stay
    apart, with keys «section::code#position number»: the act line cites the number of the one it bills.

    The position numbers are what shows two positions and not one exported twice. Without a number of
    its own for each, nothing is added up: a limit doubled by a faulty export would let the same work
    be paid for twice.
    """
    groups: dict[tuple[str, str], list[EstimateItem]] = {}
    for item in positions:
        groups.setdefault((item.section, code_key(item.code)), []).append(item)
    items: dict[str, EstimateItem] = {}
    for members in groups.values():
        for item in members if len(members) == 1 else _priced_apart(members):
            if item.key in items:
                raise ValueError(
                    f"Duplicate estimate item code {item.code!r} in section {item.section or '<root>'!r}"
                )
            items[item.key] = item
    return items


def _priced_apart(members: list[EstimateItem]) -> list[EstimateItem]:
    """The positions of one code and section, those of one price put together, in estimate order."""
    numbers = {position_key(item.position) for item in members}
    if "" in numbers or len(numbers) < len(members):
        return [dataclasses.replace(item, variant=f"({n})") for n, item in enumerate(members, start=1)]
    works: dict[tuple[object, ...], list[tuple[Decimal, int]]] = {}
    for place, item in enumerate(members):
        works.setdefault(_same_work(item, place), []).append((item.unit_price - _price_doubt(item), place))
    together: list[list[int]] = []
    for lows in works.values():
        # Each price is an interval, the price give or take its doubt. Taken from the lowest up, an
        # interval joins the group while all of them still have a common point.
        high = None
        for low, place in sorted(lows):
            top = members[place].unit_price + _price_doubt(members[place])
            if high is not None and low <= high:
                together[-1].append(place)
                high = min(high, top)
            else:
                together.append([place])
                high = top
    out: list[EstimateItem] = []
    for places in sorted(sorted(p) for p in together):
        first = members[places[0]]
        # The largest volume has the price that rounding its total moved the least.
        largest = max(places, key=lambda p: (members[p].approved_qty, -p))
        out.append(
            dataclasses.replace(
                first,
                approved_qty=sum((members[p].approved_qty for p in places), _ZERO),
                unit_price=members[largest].unit_price,
                more_positions=tuple(members[p].position for p in places[1:]),
            )
        )
    return out if len(out) == 1 else [dataclasses.replace(item, variant=item.position) for item in out]


def parse_estimate_full(gge_xml: str) -> ParsedEstimate:
    """Parse Minstroy .gge (compact or hierarchical RIM/BIM/VOR) or Grand-Smeta XML."""
    root = _safe_parse_xml(gge_xml)
    root_tag = _local_tag(root.tag).lower()

    source_format = "grand-smeta" if root_tag in {"document", "grandsmeta"} else "gge"
    official_object = _child(root, "Object") if root_tag == "construction" else None
    object_id = (
        _attr_ci(root, "objectId", "ObjectCode", "Code", "Number", "Caption")
        or _child_text(root, "ObjectCode", "ObjectId", "Cipher", "ObjectName", "Caption")
        or (_path_text(official_object, "Estimate", "Num") if official_object is not None else None)
        or "UNKNOWN-OBJECT"
    ).strip()

    raw_vat = _attr_ci(root, "vatRate", "VatRate", "NdsRate") or _child_text(
        root, "VatRate", "NdsRate", "VAT"
    )
    vat_rate: Decimal | None = None
    if raw_vat is not None:
        vat_rate = _dec(raw_vat, "vatRate")
        if vat_rate > Decimal("100"):
            raise ValueError(f"VatRate must be in [0, 100], got {vat_rate}")

    raw_doc_idx = _attr_ci(root, "index", "PriceIndex") or _child_text(
        root, "PriceIndex", "BaseToCurrentIndex"
    )
    doc_index = _positive_index(raw_doc_idx, "docIndex", Decimal("1"))

    positions: list[EstimateItem] = []
    official_ratio = _estimate_price_ratio(root)

    def _walk(node: ET.Element, current_section: str, current_index: Decimal) -> None:
        tag = _local_tag(node.tag)
        tag_l = _tag_l(node.tag)

        sec = current_section
        idx = current_index
        if tag_l in {"section", "chapter", "razdel"}:
            sec_id = (
                _attr_ci(node, "number", "num", "id", "code", "caption", "title")
                or _child_text(node, "Number", "Code")
                or ""
            ).strip()
            if sec_id:
                sec = sec_id
            sec_idx_raw = _attr_ci(node, "index", "PriceIndex") or _child_text(
                node, "SectionIndex", "PriceIndex"
            )
            idx = _positive_index(sec_idx_raw, f"section.{sec}.index", idx)

        if tag_l == "item" and (official := _official_item(node, sec, official_ratio)) is not None:
            positions.append(official)
            return

        if tag_l in {"item", "position"}:
            attrs, _ = _attr_fields(node, _ITEM_FIELDS)
            code = (attrs.get("code") or _child_text(node, "Code", "Justification", "Cipher") or "").strip()
            if not code:
                raise ValueError(f"Estimate <{tag}> missing required code / <Code>")

            name = (attrs.get("name") or _child_text(node, "Name", "Caption") or "").strip()
            unit = (attrs.get("unit") or _child_text(node, "Unit", "Units", "Measure") or "").strip()
            grade = (
                attrs.get("grade") or _child_text(node, "MaterialGrade", "Grade", "MaterialSpec") or ""
            ).strip()

            raw_qty = attrs.get("qty") or _child_text(node, "Quantity", "Volume", "Qty")
            approved_qty = _dec(raw_qty, f"{code}.qty")

            raw_item_idx = attrs.get("index") or _child_text(node, "Index", "PriceIndex")
            item_index = _positive_index(raw_item_idx, f"{code}.index", idx)

            raw_curr_price = attrs.get("price") or _child_text(node, *ESTIMATE_PRICE_FIELDS)
            raw_base_price = attrs.get("base_price") or _child_text(node, *ESTIMATE_BASE_PRICE_FIELDS)

            if raw_curr_price is not None:
                unit_price = _dec(raw_curr_price, f"{code}.unitPrice")
            elif raw_base_price is not None:
                unit_price = (_dec(raw_base_price, f"{code}.basePrice") * item_index).quantize(
                    Decimal("0.01")
                )
            else:
                raw_total_cost = _child_text(node, *ESTIMATE_COST_FIELDS)
                if raw_total_cost is None:
                    raise ValueError(f"Missing price or Cost for estimate item {code}")
                total_cost = _dec(raw_total_cost, f"{code}.Cost")
                if approved_qty <= 0:
                    raise ValueError(f"Cannot derive unitPrice when quantity <= 0 for {code}")
                unit_price = _quotient(total_cost, approved_qty, f"{code}.Cost").quantize(_CENT)

            positions.append(
                EstimateItem(
                    code=code,
                    name=name,
                    unit=unit,
                    material_grade=grade,
                    approved_qty=approved_qty,
                    unit_price=unit_price,
                    section=sec,
                    price_index=item_index,
                    position=attrs.get("number", ""),
                )
            )
            return

        for child in node:
            _walk(child, sec, idx)

    _walk(root, "", doc_index)

    if not positions:
        raise ValueError("Estimate XML contains zero <Item>/<Position> records")
    return ParsedEstimate(
        object_id=object_id,
        items=one_item_per_price(positions),
        vat_rate_pct=vat_rate,
        source_format=source_format,
    )


def parse_gge_estimate(gge_xml: str) -> tuple[str, dict[str, EstimateItem]]:
    """Backward-compatible wrapper returning (object_id, items_by_key)."""
    parsed = parse_estimate_full(gge_xml)
    return parsed.object_id, parsed.items


def parse_ks2_act_full(ks2_xml: str) -> ParsedKS2Act:
    """Parse contractor KS-2 (ordinary or explicit STORNO) XML into canonical Decimal lines."""
    root = _safe_parse_xml(ks2_xml)
    act_id = (_attr_ci(root, "actId", "id", "number") or "KS2-UNKNOWN").strip()
    act_type = (_attr_ci(root, "actType", "type") or "REGULAR").upper()
    ref_act_id = (_attr_ci(root, "refActId", "refAct") or "").strip()
    is_storno = act_type in STORNO_ACT_TYPES
    if is_storno and not ref_act_id:
        raise ValueError(f"Storno KS-2 act {act_id} requires non-empty refActId attribute")

    raw_vat = _attr_ci(root, *ACT_VAT_FIELDS)
    declared_vat = (
        _dec(raw_vat, f"{act_id}.vatTotal", allow_negative=is_storno) if raw_vat is not None else None
    )
    raw_date = _attr_ci(root, *ACT_DATE_FIELDS)
    act_date = parse_act_date(raw_date, act_id) if raw_date and raw_date.strip() else None
    raw_sum, raw_gross = _attr_ci(root, *ACT_SUM_FIELDS), _attr_ci(root, *ACT_GROSS_FIELDS)
    printed_total = _dec(raw_sum, f"{act_id}.actTotal", allow_negative=is_storno) if raw_sum else None
    printed_gross = (
        _dec(raw_gross, f"{act_id}.actTotalWithVat", allow_negative=is_storno) if raw_gross else None
    )

    lines: list[KS2Line] = []
    seen_line_nos: set[int] = set()
    # <Line>, <line> or <x:Line>: a line the check left out would be paid without it.
    nodes = (node for node in root.iter() if node is not root and _tag_l(node.tag) == "line")
    for idx, node in enumerate(nodes, start=1):
        attrs, present = _attr_fields(node, _LINE_FIELDS)
        code = attrs.get("code", "")
        line_no = int(attrs.get("line_no") or idx)
        if line_no in seen_line_nos:
            raise ValueError(f"Duplicate lineNo {line_no} detected in KS-2 act {act_id}")
        seen_line_nos.add(line_no)

        section = attrs.get("section", "")
        where = f"{act_id}:{line_no}"
        qty = _dec(attrs.get("qty"), where + ".qty", allow_negative=is_storno)
        unit_price = _dec(attrs.get("price"), where + ".unitPrice", allow_negative=False)
        claimed_total = _dec(attrs.get("total"), where + ".total", allow_negative=is_storno)

        # In STORNO acts, every line must be a strictly negative adjustment (no hidden positive lines)
        if is_storno and (qty >= _ZERO or claimed_total >= _ZERO):
            raise ValueError(
                f"Storno KS-2 act {act_id} line {line_no} must have strictly negative qty and total"
            )

        lines.append(
            KS2Line(
                act_id=act_id,
                line_no=line_no,
                code=code,
                unit=attrs.get("unit", ""),
                material_grade=attrs.get("grade", ""),
                # A blank value is not read; a blank grade attribute still counts as stated.
                grade_stated="grade" in present,
                estimate_position=attrs.get("position", ""),
                billed_qty=qty,
                unit_price=unit_price,
                claimed_total=claimed_total,
                section=section,
                is_storno=is_storno,
                name=attrs.get("name", ""),
            )
        )
    if not lines:
        raise ValueError(f"KS-2 act {act_id} contains zero <Line> entries")
    return ParsedKS2Act(
        act_id=act_id,
        lines=lines,
        is_storno=is_storno,
        ref_act_id=ref_act_id,
        declared_vat_rub=declared_vat,
        act_date=act_date,
        printed_total=printed_total,
        printed_gross=printed_gross,
    )


def parse_ks2_act(ks2_xml: str) -> tuple[str, list[KS2Line]]:
    """Backward-compatible wrapper returning (act_id, lines)."""
    parsed = parse_ks2_act_full(ks2_xml)
    return parsed.act_id, parsed.lines


def text_sha256(text: str) -> str:
    """SHA-256 of a document's text as the core reads it: binds a model matches file to its act."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EstimateIndex:
    """The estimate as an act line finds its position in it.

    The rate code decides, within the section the line names; a section the estimate does not have
    says nothing. The position number the line cites tells apart positions of one rate, and is the only
    link of a line without a rate code. Each lookup reads dicts: a scan of the estimate would cost
    O(lines x positions), minutes for a crafted act of 50 000 lines.
    """

    def __init__(self, items: Mapping[str, EstimateItem]) -> None:
        self.items = items
        self._apart: dict[tuple[str, str | None], tuple[str, str]] = {}
        self.by_code: dict[str, list[EstimateItem]] = {}
        self.in_section: dict[tuple[str, str], list[EstimateItem]] = {}
        for item in items.values():
            key = code_key(item.code)
            self.by_code.setdefault(key, []).append(item)
            self.in_section.setdefault((key, item.section), []).append(item)

    @functools.cached_property
    def _sections(self) -> frozenset[str]:
        return frozenset(item.section for item in self.items.values())

    @functools.cached_property
    def _numbered(self) -> dict[tuple[str | None, str | None, str], list[EstimateItem]]:
        """Positions by (code, section, number); None stands for any code or any section. Two of
        each are enough to know that a number does not name one position."""
        found: dict[tuple[str | None, str | None, str], list[EstimateItem]] = {}
        for item in self.items.values():
            for number in item.numbers:
                for code in (code_key(item.code), None):
                    for section in (item.section, None):
                        same = found.setdefault((code, section, number), [])
                        if len(same) < 2:
                            same.append(item)
        return found

    def _by_number(self, section: str, number: str) -> list[EstimateItem]:
        """The positions with this number in the section and outside any section."""
        if section in self._sections and section:
            return self._numbered.get((None, section, number), []) + self._numbered.get(
                (None, "", number), []
            )
        return self._numbered.get((None, None, number), [])

    def find(self, code: str, section: str = "", position: str = "") -> EstimateItem | None:
        """The one position that this code, section and position number name together, or None."""
        number = position_key(position)
        if has_no_rate_code(code):
            return _only(self._by_number(section, number)) if number else None
        key = code_key(code)
        in_section = self.in_section.get((key, section))
        here = in_section or self.by_code.get(key, [])
        if len(here) == 1 and (is_rate_code(code) or not number):
            return here[0]
        if not number:
            return None
        cited = _only(self._numbered.get((key, section if in_section else None, number), []))
        if cited is not None or is_rate_code(code):
            return cited
        # «дог. цена» in the code column: the number is the better witness, but never against the code.
        others = self._by_number(section, number)
        if not here:
            return _only(others)
        return here[0] if len(here) == 1 and not others else None

    def find_line(self, line: KS2Line) -> EstimateItem | None:
        """The estimate position an act line links to by its own code, section or cited position."""
        return self.find(line.code, line.section, line.estimate_position)

    def why_not_found(self, line: KS2Line) -> tuple[str, str]:
        """The finding type and its detail for a line `find_line` gives no position for."""
        code = line.code
        if has_no_rate_code(code):
            # A hand-made act writes «--» where the rate code should be: nothing to match by.
            return "UNKNOWN_CODE", f"KS-2 line has no rate code ({code!r}) to match the approved estimate"
        key = code_key(code)
        if key not in self.by_code:
            return "UNKNOWN_CODE", f"Work code {code!r} is absent from approved estimate"
        apart_by, names = self._told_apart(
            (key, line.section if (key, line.section) in self.in_section else None)
        )
        if apart_by == "section" and line.section:
            why = (
                f"is not in estimate section {line.section!r} but in sections {names}; "
                f"KS-2 line must name one of them"
            )
        elif apart_by == "section":
            why = "exists in multiple estimate sections; KS-2 line must specify explicit section attribute"
        elif apart_by == "number":
            why = (
                f"is in one estimate section at several prices, units or grades (positions {names}); "
                f"KS-2 line must cite the estimate position number"
            )
        elif apart_by == "nothing":
            why = (
                "is in one estimate section more than once, and not every position of it has a number "
                "of its own"
            )
        else:
            why = f"and position number {line.estimate_position!r} name two different estimate positions"
        return "AMBIGUOUS_SECTION_CODE", f"Work code {code!r} {why}"

    def _told_apart(self, place: tuple[str, str | None]) -> tuple[str, str]:
        """What tells apart the positions of a code, in one section or in all of them, and its values
        for a message: the «section», the position «number», «nothing», or "" for a single position.
        Found once, not for every line of an act that repeats one ambiguous code."""
        if place not in self._apart:
            code, section = place
            here = self.by_code[code] if section is None else self.in_section[(code, section)]
            sections = list(dict.fromkeys(item.section or "(no section)" for item in here))
            numbers = {position_key(item.position) for item in here} - {""}
            if len(here) == 1:
                self._apart[place] = ("", "")
            elif len(sections) > 1:
                self._apart[place] = ("section", listed(sections))
            elif len(numbers) < len(here):
                self._apart[place] = ("nothing", "")
            else:
                self._apart[place] = ("number", listed(item.position for item in here))
        return self._apart[place]


def _only(found: list[EstimateItem]) -> EstimateItem | None:
    return found[0] if len(found) == 1 else None


def listed(names: Iterable[str], limit: int = 8) -> str:
    """Names for a detail text, «1, 2, 5», the rest of a long list as a count."""
    shown = list(names)
    text = ", ".join(shown[:limit])
    return f"{text} and {len(shown) - limit} more" if len(shown) > limit else text


def audit_construction_package(
    gge_xml: str,
    ks2_acts_xml: list[str],
    prior_ks6a_cumulative: dict[str, Decimal] | None = None,
    material_substitution_risk_ratio: Decimal = Decimal("0.15"),
    known_prior_act_ids: set[str] | None = None,
    vat_rate_pct: Decimal | None = None,
    confirmed_matches: Mapping[str, Mapping[int, tuple[int, str]]] | None = None,
    accepted_on: date | None = None,
) -> ConstructionAuditResult:
    """Deterministically verify KS-2 acts against approved estimate (.gge / Grand-Smeta) & KS-6a.

    `accepted_on` is the day the customer accepts the acts, from 1C. VAT follows the day works are
    handed over and accepted (п. 1 ст. 167 НК РФ), and a check made before acceptance cannot read it
    from the act: an act drawn up on 30 December 2025 and signed on 20 January 2026 is taxed at
    22 %. Without it the act's own date stands; acceptance cannot come before it, so the later of
    the two counts.

    `vat_rate_pct` is the contractor's VAT rate for an estimate that states none: the Minstroy local
    estimate schema carries no VAT, and a contractor on the simplified system may charge 5 or 7 %.

    `confirmed_matches` holds the estimate positions a person confirmed for act lines whose rate code
    finds nothing: SHA-256 of the act text -> the line's place in the act (from 1) -> (its line
    number, the estimate key). A line whose own code finds its position ignores them. The file they
    come from is checked by `provero.model_matches.load_model_matches`.
    """
    t0 = time.perf_counter()
    estimate_sha256 = text_sha256(gge_xml)
    findings: list[AuditFinding] = []
    model_matches: list[dict[str, object]] = []
    checked_acts: list[dict[str, object]] = []
    # Deduplication keyed by unique (act_id, seq_idx) — immune to duplicate lineNo attacks (N-05)
    per_seq_confirmed_raw: dict[tuple[str, int], Decimal] = {}
    per_seq_risk_raw: dict[tuple[str, int], Decimal] = {}
    per_seq_cap: dict[tuple[str, int], Decimal] = {}
    total_claimed = Decimal("0.00")
    storno_count = 0

    def _record_finding(
        f: AuditFinding,
        seq_idx: int,
        cap: Decimal | None = None,
        *,
        is_risk_reserve: bool = False,
    ) -> None:
        safe_overpay = max(f.overpayment_rub, _ZERO_00).quantize(_CENT)
        fixed = AuditFinding(
            finding_type=f.finding_type,
            act_id=f.act_id,
            line_no=f.line_no,
            gge_code=f.gge_code,
            overpayment_rub=safe_overpay,
            detail=f.detail,
            val_level=f.val_level,
        )
        findings.append(fixed)
        key = (fixed.act_id, seq_idx)
        if is_risk_reserve:
            per_seq_risk_raw[key] = per_seq_risk_raw.get(key, _ZERO_00) + safe_overpay
        else:
            per_seq_confirmed_raw[key] = per_seq_confirmed_raw.get(key, _ZERO_00) + safe_overpay
        if cap is not None:
            per_seq_cap[key] = max(per_seq_cap.get(key, _ZERO_00), cap)

    # Validate KS-6a cumulative prior values strictly (non-negative finite Decimals)
    prior: dict[str, Decimal] = {}
    try:
        for k, v in (prior_ks6a_cumulative or {}).items():
            prior[str(k)] = _dec(v, f"ks6a.{k}")
    except ValueError as exc:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConstructionAuditResult(
            estimate_sha256=estimate_sha256,
            object_id="MALFORMED-KS6A",
            verdict="BLOCKED_MALFORMED",
            acts_checked=len(ks2_acts_xml),
            acts_clean=0,
            findings=[
                AuditFinding(
                    finding_type="MALFORMED_KS6A",
                    act_id="KS6A",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Invalid KS-6a ledger value: {exc}",
                    val_level="VAL-0",
                )
            ],
            elapsed_ms=elapsed,
        )

    try:
        parsed_est = parse_estimate_full(gge_xml)
    except (ET.ParseError, ValueError) as exc:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConstructionAuditResult(
            estimate_sha256=estimate_sha256,
            object_id="MALFORMED-ESTIMATE",
            verdict="BLOCKED_MALFORMED",
            acts_checked=len(ks2_acts_xml),
            acts_clean=0,
            findings=[
                AuditFinding(
                    finding_type="MALFORMED_XML",
                    act_id="ESTIMATE",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Invalid estimate XML: {exc}",
                    val_level="VAL-0",
                )
            ],
            elapsed_ms=elapsed,
        )

    if parsed_est.vat_rate_pct is None and vat_rate_pct is not None:
        if not Decimal("0") <= vat_rate_pct <= Decimal("100"):
            raise ValueError(f"VatRate must be in [0, 100], got {vat_rate_pct}")
        parsed_est = dataclasses.replace(parsed_est, vat_rate_pct=vat_rate_pct)
    estimate = parsed_est.items
    index = EstimateIndex(estimate)
    journal = read_journal(prior, index)
    # The volume of each estimate position so far: what the journal gives it, then the acts of this
    # package. The codes whose journal volumes are already sorted by position are in `placed_codes`.
    billed_volume: dict[str, Decimal] = {}
    placed_codes: set[str] = set()
    # Computed once per pair of units, not once per line: an act repeats a few units.
    unit_scales: dict[tuple[str, str], tuple[Decimal | None, Decimal]] = {}

    if not ks2_acts_xml:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConstructionAuditResult(
            estimate_sha256=estimate_sha256,
            object_id=parsed_est.object_id,
            estimate_format=parsed_est.source_format,
            verdict="BLOCKED_MALFORMED",
            acts_checked=0,
            acts_clean=0,
            findings=[
                AuditFinding(
                    finding_type="EMPTY_PACKAGE",
                    act_id="PACKAGE",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail="No KS-2 acts supplied; empty package cannot be marked VERIFIED",
                    val_level="VAL-0",
                )
            ],
            elapsed_ms=elapsed,
        )

    # Acts are told apart by `act_key`: a letter of the other alphabet makes no new act.
    accepted_act_keys = {act_key(number) for number in known_prior_act_ids or ()}
    verified_act_keys = set(accepted_act_keys)
    seen_act_keys: set[str] = set()
    acts_clean = 0
    act_dates: dict[str, date] = {}
    # (claimed sum, VAT rate) of every act that reached the line checks, for the package totals
    act_vat_bases: list[tuple[Decimal, Decimal | None]] = []
    # What each act of this package billed per estimate position, in estimate units, with the highest
    # price it billed it at, and what the corrections naming it have reversed so far: a correction
    # undoes lines of the act it names, at the price that act was paid by.
    billed_by_act: dict[str, dict[str, tuple[Decimal, Decimal]]] = {}
    reversed_by_storno: dict[tuple[str, str], Decimal] = {}

    entries: list[_ActEntry] = []
    for idx, act_xml in enumerate(ks2_acts_xml, start=1):
        try:
            entries.append((idx, act_xml, parse_ks2_act_full(act_xml)))
        except (ET.ParseError, ValueError) as exc:
            entries.append((idx, act_xml, exc))

    for idx, act_xml, parsed in corrections_after_their_acts(entries):
        act_sha256 = text_sha256(act_xml)
        act_matches = confirmed_matches.get(act_sha256, {}) if confirmed_matches else {}
        act_findings_before = len(findings)
        if isinstance(parsed, Exception):
            _record_finding(
                AuditFinding(
                    finding_type="MALFORMED_XML",
                    act_id=f"ACT-{idx}",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Invalid KS-2 XML: {parsed}",
                    val_level="VAL-0",
                ),
                seq_idx=0,
            )
            continue
        act = parsed

        act_id = act.act_id
        own_key, ref_act_key = act_key(act_id), act_key(act.ref_act_id)
        # Block a repeated act (a STORNO act too): one the customer has already accepted, or one that
        # is in this package twice. Its volume may still fit the estimate, so the number is the only
        # thing that tells a second payment for the same works from the next month's act.
        if own_key in accepted_act_keys or own_key in seen_act_keys:
            _record_finding(
                AuditFinding(
                    finding_type="DUPLICATE_ACT_ID",
                    act_id=act_id,
                    line_no=0,
                    gge_code="ACT-ID",
                    overpayment_rub=Decimal("0.00"),
                    detail=(
                        f"Act {act_id!r} is already among the accepted acts (replay blocked)"
                        if own_key in accepted_act_keys
                        else f"Duplicate actId {act_id!r} detected in package (replay blocked)"
                    ),
                    val_level="VAL-2",
                ),
                seq_idx=0,
            )
            continue
        seen_act_keys.add(own_key)
        # The day the VAT rate is taken on: the day of acceptance when 1C gives it, else the act's.
        vat_day = act.act_date
        if accepted_on is not None:
            vat_day = accepted_on if vat_day is None else max(vat_day, accepted_on)
        if vat_day is not None:
            act_dates[own_key] = vat_day
        # A correction is taxed as the works it corrects: an act of 2025 keeps 20 % in 2026.
        rate_date = act_dates.get(ref_act_key) if act.is_storno else vat_day
        act_rate = vat_rate_on(parsed_est.vat_rate_pct, rate_date)

        # Verify refActId exists before allowing STORNO to touch KS-6a cumulative (N-01)
        if act.is_storno and ref_act_key not in verified_act_keys:
            _record_finding(
                AuditFinding(
                    finding_type="UNVERIFIED_STORNO_REF",
                    act_id=act_id,
                    line_no=0,
                    gge_code="STORNO-REF",
                    overpayment_rub=Decimal("0.00"),
                    detail=(
                        f"Storno act {act_id!r} references unknown or unverified base act "
                        f"{act.ref_act_id!r} (not in known_prior_act_ids or prior verified acts)"
                    ),
                    val_level="VAL-2",
                ),
                seq_idx=0,
            )
            continue

        act_claimed_sum = Decimal("0.00")
        act_expected_sum = Decimal("0.00")
        # What this act bills per estimate position: it bounds the corrections that name it.
        act_billed: dict[str, tuple[Decimal, Decimal]] = {}
        if not act.is_storno:
            billed_by_act[own_key] = act_billed

        for seq_idx, line in enumerate(act.lines, start=1):
            total_claimed += line.claimed_total
            act_claimed_sum += line.claimed_total
            expected_line_total = (line.billed_qty * line.unit_price).quantize(_CENT)
            act_expected_sum += expected_line_total
            line_cap = max(line.claimed_total.copy_abs(), expected_line_total.copy_abs())

            ref = index.find_line(line)
            if ref is None and seq_idx in act_matches:
                # The act's own code links to nothing, and a person confirmed the position a model
                # proposed. Money is checked against it as against any other position.
                line_no_expected, match_key = act_matches[seq_idx]
                if line_no_expected != line.line_no or match_key not in estimate:
                    raise ValueError("The model matches file does not fit this act and estimate")
                ref = estimate[match_key]
                model_matches.append(
                    {
                        "act_id": act_id,
                        "line_no": line.line_no,
                        "code": line.code,
                        "estimate_key": ref.key,
                        "estimate_name": ref.name,
                    }
                )
            if ref is None:
                ftype, detail = index.why_not_found(line)
                _record_finding(
                    AuditFinding(
                        finding_type=ftype,
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=max(line.claimed_total, _ZERO_00),
                        detail=detail,
                        val_level="VAL-2",
                    ),
                    seq_idx=seq_idx,
                    cap=line_cap,
                )
                continue

            # 1. Exact arithmetic check (VAL-1, tight 0.02 RUB per-line rounding tolerance)
            if (line.claimed_total - expected_line_total).copy_abs() > LINE_ARITHMETIC_TOLERANCE_RUB:
                diff = max(line.claimed_total - expected_line_total, _ZERO_00)
                _record_finding(
                    AuditFinding(
                        finding_type="ARITHMETIC_MISMATCH",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=diff,
                        detail=(f"Claimed total {line.claimed_total} != qty*price {expected_line_total}"),
                        val_level="VAL-1",
                    ),
                    seq_idx=seq_idx,
                    cap=line_cap,
                )

            # 2. Unit of measure & scale conversion (strictly positive scale, prevents DivByZero)
            units = (line.unit, ref.unit)
            if units not in unit_scales:
                factor = conversion_factor(*units)
                unit_scales[units] = (
                    factor,
                    price_rounding_slack(factor) if factor is not None and factor > _ZERO else _ZERO,
                )
            scale, price_slack = unit_scales[units]
            if scale is None or scale <= _ZERO:
                _record_finding(
                    AuditFinding(
                        finding_type="UNIT_MISMATCH",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=max(line.claimed_total, _ZERO_00),
                        detail=f"Incompatible or invalid units: billed {line.unit!r} vs approved {ref.unit!r}",
                        val_level="VAL-2",
                    ),
                    seq_idx=seq_idx,
                    cap=line_cap,
                )
                continue

            qty_in_ref_units = line.billed_qty * scale
            price_per_ref_unit = line.unit_price / scale
            if qty_in_ref_units.copy_abs() >= MAX_FIGURE or price_per_ref_unit >= MAX_FIGURE:
                # Each figure is in range in the act's unit, not in the estimate's: ten trillion «1000 м3»
                # are ten quadrillion «м3». Money is counted to the kopeck only below MAX_FIGURE, so
                # such a line is not counted: it is stopped whole, like units that do not convert.
                _record_finding(
                    AuditFinding(
                        finding_type="UNIT_MISMATCH",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=max(line.claimed_total, _ZERO_00),
                        detail=f"Line out of range in approved units: billed {line.unit!r} vs approved {ref.unit!r}",
                        val_level="VAL-2",
                    ),
                    seq_idx=seq_idx,
                    cap=line_cap,
                )
                continue

            # The first line of a rate code sorts the journal's volume of it by estimate position
            # (N-11: each section, and each price of a repeated rate, has a volume of its own).
            # R-21: volume that no position takes would be missing from prev_qty, and work already
            # paid for could be billed again unseen: stop and ask for a journal the estimate can place.
            ref_code = code_key(ref.code)
            if ref_code not in placed_codes:
                placed_codes.add(ref_code)
                positions = index.by_code[ref_code]
                volumes, unplaced = prior_volumes(positions, journal.by_code.get(ref_code, {}))
                billed_volume.update(volumes)
                if unplaced > _ZERO:
                    _record_finding(
                        AuditFinding(
                            finding_type="KS6A_UNPLACED_VOLUME",
                            act_id="KS6A",
                            line_no=0,
                            gge_code=ref.code,
                            overpayment_rub=_ZERO_00,
                            detail=(
                                f"KS-6a volume {format(unplaced.normalize(), 'f')} of work code {ref.code!r} "
                                f"matches no estimate position of that code "
                                f"({listed(item.key for item in positions)})"
                            ),
                            val_level="VAL-2",
                        ),
                        seq_idx=0,
                        cap=_ZERO_00,
                    )
            # The same for a line that a position number alone links: journal rows without a code that
            # no position takes may be this very work.
            if journal.nameless > _ZERO and "" not in placed_codes and not is_rate_code(line.code):
                placed_codes.add("")
                _record_finding(
                    AuditFinding(
                        finding_type="KS6A_UNPLACED_VOLUME",
                        act_id="KS6A",
                        line_no=0,
                        gge_code="--",
                        overpayment_rub=_ZERO_00,
                        detail=(
                            f"KS-6a volume {format(journal.nameless.normalize(), 'f')} of rows without a "
                            f"rate code matches no estimate position"
                        ),
                        val_level="VAL-2",
                    ),
                    seq_idx=0,
                    cap=_ZERO_00,
                )
            prev_qty = billed_volume[ref.key]

            # Hardened STORNO line verification (N-01: checks price, material, and floor)
            if line.is_storno:
                # The volume goes back at the price it was paid by: the act of this package that the
                # correction names knows it, for an act of an earlier package the estimate's price
                # stands. An act that billed the position at several prices gives the highest one:
                # at a lower one it would return less than was paid.
                corrected = billed_by_act.get(ref_act_key, {}).get(ref.key)
                paid_price = ref.unit_price if corrected is None else corrected[1]
                arbitrage_gap = price_gap(
                    price_per_ref_unit, paid_price, qty_in_ref_units, price_slack
                ).copy_abs()
                if arbitrage_gap:
                    source = (
                        f"does not match approved estimate price {ref.unit_price} / {ref.unit}"
                        if corrected is None
                        else f"does not match price {paid_price.quantize(_CENT)} / {ref.unit} "
                        f"of act {act.ref_act_id!r}"
                    )
                    _record_finding(
                        AuditFinding(
                            finding_type="STORNO_PRICE_MISMATCH",
                            act_id=act_id,
                            line_no=line.line_no,
                            gge_code=line.code,
                            overpayment_rub=arbitrage_gap,
                            detail=(
                                f"Storno price {price_per_ref_unit.quantize(_CENT)} / {ref.unit} "
                                f"{source} (price arbitrage blocked)"
                            ),
                            val_level="VAL-2",
                        ),
                        seq_idx=seq_idx,
                        cap=max(arbitrage_gap, line_cap),
                    )
                    continue
                stated = billed_grade(line, ref.material_grade) if ref.material_grade else None
                if stated is not None and grade_key(stated) != grade_key(ref.material_grade):
                    _record_finding(
                        AuditFinding(
                            finding_type="STORNO_MATERIAL_MISMATCH",
                            act_id=act_id,
                            line_no=line.line_no,
                            gge_code=line.code,
                            overpayment_rub=Decimal("0.00"),
                            detail=(
                                f"Storno material grade {stated!r} does not match "
                                f"approved {ref.material_grade!r}"
                            ),
                            val_level="VAL-2",
                        ),
                        seq_idx=seq_idx,
                        cap=Decimal("0.00"),
                    )
                    continue

                # A correction names the act it corrects, and its VAT follows that act's date. It may
                # reverse only what that act billed: a position the act did not bill, or more of it,
                # is another act's volume, and reversing it at this act's rate moves money between
                # VAT rates (a 2025 act at 20 % against works billed in 2026 at 22 %). An act from an
                # earlier package is checked against the KS-6a journal below, as before.
                if ref_act_key in billed_by_act:
                    reversed_key = (ref_act_key, ref.key)
                    billed = corrected[0] if corrected is not None else _ZERO
                    reversed_qty = reversed_by_storno.get(reversed_key, _ZERO) - qty_in_ref_units
                    if reversed_qty > billed:
                        _record_finding(
                            AuditFinding(
                                finding_type="STORNO_EXCEEDS_REF_ACT",
                                act_id=act_id,
                                line_no=line.line_no,
                                gge_code=line.code,
                                overpayment_rub=_ZERO_00,
                                detail=(
                                    f"Storno reverses {format(reversed_qty.normalize(), 'f')} {ref.unit} "
                                    f"of position {ref.key!r}, act {act.ref_act_id!r} billed "
                                    f"{format(billed.normalize(), 'f')} {ref.unit}"
                                ),
                                val_level="VAL-2",
                            ),
                            seq_idx=seq_idx,
                            cap=_ZERO_00,
                        )
                        continue

                new_qty = prev_qty + qty_in_ref_units
                if new_qty < Decimal("0"):
                    _record_finding(
                        AuditFinding(
                            finding_type="EXCESSIVE_STORNO",
                            act_id=act_id,
                            line_no=line.line_no,
                            gge_code=line.code,
                            overpayment_rub=Decimal("0.00"),
                            detail=(
                                f"Storno adjustment {qty_in_ref_units} {ref.unit} (ref {act.ref_act_id}) "
                                f"exceeds previously billed cumulative {prev_qty} {ref.unit}"
                            ),
                            val_level="VAL-2",
                        ),
                        seq_idx=seq_idx,
                        cap=Decimal("0.00"),
                    )
                else:
                    billed_volume[ref.key] = new_qty
                    storno_count += 1
                    if ref_act_key in billed_by_act:
                        reversed_by_storno[(ref_act_key, ref.key)] = (
                            reversed_by_storno.get((ref_act_key, ref.key), _ZERO) - qty_in_ref_units
                        )
                continue

            # 3. Material grade substitution check (VAL-2; tracked transparently as risk reserve)
            stated = billed_grade(line, ref.material_grade) if ref.material_grade else None
            # The grade the act bills when it is not the approved one, else None.
            other = (
                stated if stated is not None and grade_key(stated) != grade_key(ref.material_grade) else None
            )
            if other is not None and grade_above(other, ref.material_grade):
                # A better grade of the same kind at the estimate's price costs the customer nothing,
                # but it is not what the design says: the designer agrees to the change before payment.
                _record_finding(
                    AuditFinding(
                        finding_type="GRADE_ABOVE_ESTIMATE",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=Decimal("0.00"),
                        detail=(
                            f"Material grade above the estimate: billed {stated!r} vs approved .gge "
                            f"{ref.material_grade!r} (no overpayment; the designer approves the change)"
                        ),
                        val_level="VAL-2",
                    ),
                    seq_idx=seq_idx,
                    cap=Decimal("0.00"),
                )
            elif other is not None:
                sub_impact = (qty_in_ref_units * ref.unit_price * material_substitution_risk_ratio).quantize(
                    _CENT
                )
                _record_finding(
                    AuditFinding(
                        finding_type="MATERIAL_SUBSTITUTION",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=sub_impact,
                        detail=(
                            f"Material grade substituted: billed {stated!r} "
                            f"vs approved .gge {ref.material_grade!r} "
                            f"(estimated {int(material_substitution_risk_ratio * 100)}% risk reserve)"
                        ),
                        val_level="VAL-2",
                    ),
                    seq_idx=seq_idx,
                    cap=line_cap,
                    is_risk_reserve=True,
                )

            # 4. Unit price overcharge check (VAL-2, scaled into reference estimate units)
            price_overpay = price_gap(price_per_ref_unit, ref.unit_price, qty_in_ref_units, price_slack)
            if price_overpay > _ZERO:
                _record_finding(
                    AuditFinding(
                        finding_type="PRICE_OVERCHARGE",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=price_overpay,
                        detail=(
                            f"Scaled unit price {price_per_ref_unit.quantize(Decimal('0.01'))} / {ref.unit} "
                            f"exceeds approved estimate {ref.unit_price} / {ref.unit}"
                        ),
                        val_level="VAL-2",
                    ),
                    seq_idx=seq_idx,
                    cap=line_cap,
                )

            # 5. Cumulative volume / double billing check against KS-6a + prior acts (VAL-2)
            new_qty = prev_qty + qty_in_ref_units
            if new_qty > ref.approved_qty:
                excess_qty = new_qty - max(prev_qty, ref.approved_qty)
                if excess_qty > 0:
                    double_pay = (excess_qty * ref.unit_price).quantize(Decimal("0.01"))
                    _record_finding(
                        AuditFinding(
                            finding_type="DOUBLE_BILLING",
                            act_id=act_id,
                            line_no=line.line_no,
                            gge_code=line.code,
                            overpayment_rub=double_pay,
                            detail=(
                                f"Cumulative billed {format(new_qty.normalize(), 'f')} {ref.unit} exceeds approved "
                                f"estimate limit {format(ref.approved_qty.normalize(), 'f')} {ref.unit} by +{format(excess_qty.normalize(), 'f')}"
                            ),
                            val_level="VAL-2",
                        ),
                        seq_idx=seq_idx,
                        cap=line_cap,
                    )
            billed_volume[ref.key] = new_qty
            volume, top_price = act_billed.get(ref.key, (_ZERO, _ZERO))
            act_billed[ref.key] = (volume + qty_in_ref_units, max(top_price, price_per_ref_unit))

        # Act-level cumulative arithmetic drift check (anti-salami-slicing)
        act_drift = (act_claimed_sum - act_expected_sum).copy_abs()
        if act_drift > Decimal("1.00") and not any(
            f.act_id == act_id and f.finding_type == "ARITHMETIC_MISMATCH" for f in findings
        ):
            _record_finding(
                AuditFinding(
                    finding_type="ACT_ARITHMETIC_DRIFT",
                    act_id=act_id,
                    line_no=0,
                    gge_code="ACT-TOTAL",
                    overpayment_rub=max(act_claimed_sum - act_expected_sum, Decimal("0.00")),
                    detail=(
                        f"Cumulative act arithmetic drift {act_drift} RUB exceeds 1.00 RUB "
                        f"(claimed {act_claimed_sum} vs expected {act_expected_sum})"
                    ),
                    val_level="VAL-1",
                ),
                seq_idx=0,
                cap=act_drift,
            )

        # VAT reconciliation if estimate declares vatRate and act provides vatTotal
        act_vat_bases.append((act_claimed_sum, act_rate))
        act_vat = (
            (act_claimed_sum * act_rate / Decimal("100")).quantize(Decimal("0.01"))
            if act_rate is not None
            else None
        )
        checked_acts.append(
            {
                "act_id": act_id,
                "act_date": act.act_date.isoformat() if act.act_date is not None else "",
                "is_storno": act.is_storno,
                "claimed_rub": str(act_claimed_sum.quantize(Decimal("0.01"))),
                "vat_rub": "" if act_vat is None else str(act_vat),
                "gross_rub": ""
                if act_vat is None
                else str((act_claimed_sum + act_vat).quantize(Decimal("0.01"))),
                "sha256": act_sha256,
            }
        )
        if act_rate is not None and act.declared_vat_rub is not None:
            expected_vat = (act_claimed_sum * act_rate / Decimal("100")).quantize(Decimal("0.01"))
            vat_diff = (act.declared_vat_rub - expected_vat).copy_abs()
            if vat_diff > Decimal("1.00"):
                _record_finding(
                    AuditFinding(
                        finding_type="VAT_MISMATCH",
                        act_id=act_id,
                        line_no=0,
                        gge_code="ACT-VAT",
                        overpayment_rub=max(act.declared_vat_rub - expected_vat, Decimal("0.00")),
                        detail=(
                            f"Declared VAT {act.declared_vat_rub} RUB != expected "
                            f"{expected_vat} RUB at {act_rate}%"
                            + (f" for works of {rate_date.isoformat()}" if rate_date is not None else "")
                        ),
                        val_level="VAL-1",
                    ),
                    seq_idx=-1,
                    cap=vat_diff,
                )

        # The totals the act prints: payment follows them, not the lines (an «Итого» a million above
        # its lines would otherwise be paid with every line in order). Each line is kept to the
        # kopeck, so the sum may differ by half a kopeck of rounding a line.
        cent = Decimal("0.01")
        sum_slack = max(LINE_ARITHMETIC_TOLERANCE_RUB, Decimal("0.005") * len(act.lines))
        if act.printed_total is not None and (act.printed_total - act_claimed_sum).copy_abs() > sum_slack:
            _record_finding(
                AuditFinding(
                    finding_type="ACT_TOTAL_MISMATCH",
                    act_id=act_id,
                    line_no=0,
                    gge_code="ACT-TOTAL",
                    overpayment_rub=max(act.printed_total - act_claimed_sum, Decimal("0.00")),
                    detail=f"Act total {act.printed_total} RUB != sum of its lines {act_claimed_sum} RUB",
                    val_level="VAL-1",
                ),
                seq_idx=-2,
            )
        if act.printed_gross is not None:
            base = act.printed_total if act.printed_total is not None else act_claimed_sum
            if act.declared_vat_rub is not None:
                accepted = [base + act.declared_vat_rub]
            else:  # no VAT row: the total holds no VAT, or the VAT at the act's rate
                accepted = [base] + (
                    [base + (base * act_rate / 100).quantize(cent)] if act_rate is not None else []
                )
            if all((act.printed_gross - a).copy_abs() > LINE_ARITHMETIC_TOLERANCE_RUB for a in accepted):
                _record_finding(
                    AuditFinding(
                        finding_type="ACT_TOTAL_MISMATCH",
                        act_id=act_id,
                        line_no=0,
                        gge_code="ACT-GROSS",
                        overpayment_rub=max(act.printed_gross - max(accepted), Decimal("0.00")),
                        detail=(
                            f"Act total with VAT {act.printed_gross} RUB != "
                            f"{' or '.join(str(a) for a in accepted)} RUB"
                        ),
                        val_level="VAL-1",
                    ),
                    seq_idx=-3,
                )

        # Clean means no finding of this act. A finding about the journal (R-21, «KS6A») is recorded
        # while the first act that bills the code is read, but it is not that act's fault.
        if not any(f.act_id == act_id for f in findings[act_findings_before:]):
            acts_clean += 1
            if not act.is_storno:
                verified_act_keys.add(own_key)

    # Deduplicated totals per unique sequential line key (confirmed vs material risk reserve)
    all_keys = set(per_seq_confirmed_raw) | set(per_seq_risk_raw)
    confirmed_total = Decimal("0.00")
    risk_total = Decimal("0.00")
    combined_total = Decimal("0.00")
    for key in all_keys:
        c_val = per_seq_confirmed_raw.get(key, Decimal("0.00"))
        r_val = per_seq_risk_raw.get(key, Decimal("0.00"))
        cap = per_seq_cap.get(key)
        c_capped = min(c_val, cap) if cap is not None else c_val
        rem_cap = max(Decimal("0.00"), cap - c_capped) if cap is not None else r_val
        r_capped = min(r_val, rem_cap)
        confirmed_total += c_capped
        risk_total += r_capped
        combined_total += c_capped + r_capped

    malformed_types = {"MALFORMED_XML", "MALFORMED_KS6A", "EMPTY_PACKAGE"}
    if any(f.finding_type in malformed_types for f in findings):
        verdict = "BLOCKED_MALFORMED"
    elif findings:
        verdict = "BLOCKED_OVERPAYMENT"
    else:
        verdict = "VERIFIED"

    # One VAT rate for the package, unless its acts fall on both sides of 1 January 2026.
    package_rates = {rate for _, rate in act_vat_bases} or {parsed_est.vat_rate_pct}
    package_rate = package_rates.pop() if len(package_rates) == 1 else None
    vat_rub = None
    gross_rub = None
    if package_rate is not None:
        vat_rub = (total_claimed * package_rate / Decimal("100")).quantize(Decimal("0.01"))
        gross_rub = (total_claimed + vat_rub).quantize(Decimal("0.01"))

    elapsed = (time.perf_counter() - t0) * 1000.0
    return ConstructionAuditResult(
        object_id=parsed_est.object_id,
        estimate_format=parsed_est.source_format,
        verdict=verdict,
        acts_checked=len(ks2_acts_xml),
        acts_clean=acts_clean,
        findings=findings,
        total_overpayment_rub=combined_total.quantize(Decimal("0.01")),
        confirmed_overpayment_rub=confirmed_total.quantize(Decimal("0.01")),
        estimated_material_risk_rub=risk_total.quantize(Decimal("0.01")),
        total_claimed_rub=total_claimed.quantize(Decimal("0.01")),
        vat_rate_pct=package_rate,
        total_claimed_vat_rub=vat_rub,
        total_claimed_gross_rub=gross_rub,
        storno_adjustments_applied=storno_count,
        prior_volumes_known=prior_ks6a_cumulative is not None,
        ks6a_not_in_estimate=list(journal.strangers),
        model_matches=model_matches,
        estimate_sha256=estimate_sha256,
        checked_acts=checked_acts,
        llm_calls=0,
        elapsed_ms=elapsed,
    )
