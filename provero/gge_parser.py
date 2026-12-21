"""Deterministic construction estimate firewall (Provero.Stroy).

Handles the real Russian construction data zoo using exact Decimal arithmetic (0 LLM calls):
- Formats: Compact MVK .gge XML, official Minstroy hierarchical .gge XML (Order 783/pr:
  LocalEstimateResourceIndexMethod / LocalEstimateBaseIndexMethod / QuantityTakeoff),
  Grand-Smeta XML (<Document><Chapters><Chapter><Position .../>), and Excel .xlsx / cp1251 CSV
  via provero.tabular_io.
- Multi-section estimates: composite keys `section::code` isolate KS-6a accumulators per section
  when multiple sections share a GESN/FER code.
- Russian unit normalization & exact scaling (`100 м3` <-> `м³`, `1000 шт` <-> `шт.`, `кг` <-> `тн`)
  with strict rejection of non-positive unit scales.
- Price indices (`PriceIndex > 0`) and VAT (`0 <= VatRate <= 100`) reconciliation.
- Hardened corrective / storno acts (`actType="STORNO" refActId="..."`):
  * Requires verified `refActId` (present in `known_prior_act_ids` or earlier verified acts).
  * Forbids positive rows inside STORNO and blocks duplicate `act_id` replay.
  * Enforces unit price and material grade equality on STORNO lines (prevents price arbitrage).
  * Enforces non-negative cumulative floor (`cumulative >= 0`).
- Duplicate `lineNo` rejection + sequential-index overpayment deduplication + explicit separation
  of `confirmed_overpayment_rub` vs `estimated_material_risk_rub`.
"""

from __future__ import annotations

import codecs
import dataclasses
import hashlib
import re
import time
import unicodedata
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from provero.unit_normalizer import conversion_factor, short_text_cache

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

# Decimal constants of the hot loops: a Decimal is immutable, and building one from text each time
# costs more than the arithmetic it takes part in. Each keeps the exponent of the literal it replaces.
_ZERO = Decimal("0")
_ZERO_00 = Decimal("0.00")
_CENT = Decimal("0.01")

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


def _ks6a_key(key: str) -> str:
    """A KS-6a key («code» or «section::code») with its code part matched like any other code."""
    section, sep, code = key.rpartition("::")
    return f"{section}::{code_key(code)}" if sep else code_key(key)


def unplaced_ks6a_volume(code: str, items: list[EstimateItem], journal: dict[str, Decimal]) -> Decimal:
    """The KS-6a volume of a code that no estimate position of it takes (R-21).

    `code` is a `code_key`, `items` the estimate positions with that code, `journal` the KS-6a keys as
    `_ks6a_key` writes them. The check reads the volume of a position from its «section::code» key; a
    code in a single position also falls back to the bare code. The journal may say more: a bare code
    while the estimate holds the code in several sections, or a section the estimate does not have.
    That volume would be left out of the check without a word, and work already paid for could be
    billed again unseen. The official KS-6a form writes both the sections and their sum by code, so
    only what exceeds the volume the positions take counts.
    """
    keys = [_ks6a_key(item.key) for item in items]
    whole = journal.get(code)
    by_section = sum(
        (qty for key, qty in journal.items() if "::" in key and key.rpartition("::")[2] == code), _ZERO
    )
    if len(keys) == 1:
        taken = journal[keys[0]] if keys[0] in journal else (whole if whole is not None else _ZERO)
    else:
        taken = sum((journal.get(key, _ZERO) for key in keys), _ZERO)
    return max(max(whole or _ZERO, by_section) - taken, _ZERO)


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
            first_place.setdefault(act.act_id, i)
    waiting: dict[str, list[_ActEntry]] = {}
    ordered: list[_ActEntry] = []
    for i, entry in enumerate(entries):
        act = entry[2]
        if isinstance(act, ParsedKS2Act) and act.is_storno and first_place.get(act.ref_act_id, -1) > i:
            waiting.setdefault(act.ref_act_id, []).append(entry)
            continue
        ordered.append(entry)
        if isinstance(act, ParsedKS2Act) and not act.is_storno and first_place.get(act.act_id) == i:
            ordered.extend(waiting.pop(act.act_id, []))
    return ordered


def has_no_rate_code(code: str) -> bool:
    """«--», «—» or nothing where the rate code should be: a hand-made act."""
    return code.strip(" -\u2013\u2014") == ""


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

    @property
    def key(self) -> str:
        return f"{self.section}::{self.code}" if self.section else self.code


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
        return (current / base) if base > 0 else None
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
        unit_price = _dec(current_total, f"{code}.Totals.Current") / qty
    elif per_unit_current is not None:
        unit_price = _dec(per_unit_current, f"{code}.PerUnit.Current")
    elif base_total is not None and ratio is not None and qty > 0:
        unit_price = _dec(base_total, f"{code}.Totals.Base") * ratio / qty
    else:
        raise ValueError(f"Missing price or Cost for estimate item {code}")
    named = _GRADE_IN_NAME.search(name)
    return EstimateItem(
        code=code,
        name=name,
        unit=_path_text(body, "Unit") or "",
        material_grade=named.group(0) if named else "",
        approved_qty=qty,
        unit_price=unit_price.quantize(Decimal("0.01")),
        section=section,
        price_index=ratio or Decimal("1"),
        position=_path_text(body, "Num") or "",
    )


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

    items: dict[str, EstimateItem] = {}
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
            if official.key in items:
                raise ValueError(
                    f"Duplicate estimate item code {official.code!r} in section {sec or '<root>'!r}"
                )
            items[official.key] = official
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
                unit_price = (total_cost / approved_qty).quantize(Decimal("0.01"))

            item = EstimateItem(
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
            if item.key in items:
                raise ValueError(f"Duplicate estimate item code {code!r} in section {sec or '<root>'!r}")
            items[item.key] = item
            return

        for child in node:
            _walk(child, sec, idx)

    _walk(root, "", doc_index)

    if not items:
        raise ValueError("Estimate XML contains zero <Item>/<Position> records")
    return ParsedEstimate(
        object_id=object_id,
        items=items,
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
    is_storno = act_type in {"STORNO", "CORRECTIVE", "КОРРЕКТИРОВКА"}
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
    for idx, node in enumerate(root.findall(".//Line"), start=1):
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


def estimate_code_index(items: dict[str, EstimateItem]) -> dict[str, list[EstimateItem]]:
    """Estimate positions by normalised rate code, as the audit looks them up."""
    by_code: dict[str, list[EstimateItem]] = {}
    for item in items.values():
        by_code.setdefault(code_key(item.code), []).append(item)
    return by_code


def estimate_position_index(items: dict[str, EstimateItem]) -> dict[str, list[EstimateItem]]:
    """Estimate positions by the number an act cites, in estimate order.

    A hand-made act with «--» for the rate code links a line by this number alone. Looking it up here
    costs one dict read per line; scanning the estimate for it cost a pass over every position for
    every line, O(lines x positions): minutes for a crafted act of 50 000 such lines.
    """
    by_position: dict[str, list[EstimateItem]] = {}
    for item in items.values():
        by_position.setdefault(item.position, []).append(item)
    return by_position


def find_estimate_item(
    items: dict[str, EstimateItem],
    by_code: dict[str, list[EstimateItem]],
    line: KS2Line,
    by_position: dict[str, list[EstimateItem]] | None = None,
) -> EstimateItem | None:
    """The estimate position an act line links to by its own code, section or cited position."""
    return _resolve_estimate_item(
        items, by_code, line.code, line.section, line.estimate_position, by_position=by_position
    )


def _resolve_estimate_item(
    estimate_items: dict[str, EstimateItem],
    by_code: dict[str, list[EstimateItem]],
    code: str,
    section: str,
    position: str = "",
    *,
    by_position: dict[str, list[EstimateItem]] | None = None,
) -> EstimateItem | None:
    """Resolve an estimate item by section and code, by code alone if it is unambiguous (codes
    compared without spaces and case), or, for a line with no rate code, by the position it cites.

    `by_position` is `estimate_position_index(estimate_items)`; without it the estimate is scanned.
    """
    if section:
        composite = f"{section}::{code}"
        if composite in estimate_items:
            return estimate_items[composite]
    if code in estimate_items:
        return estimate_items[code]
    matches = by_code.get(code_key(code), [])
    if section:
        in_section = [m for m in matches if m.section == section]
        if len(in_section) == 1:
            return in_section[0]
    if len(matches) == 1:
        return matches[0]
    if position and has_no_rate_code(code):
        # No rate code in the act: the estimate position number it cites is the only link left.
        candidates = by_position.get(position, ()) if by_position is not None else estimate_items.values()
        cited = [m for m in candidates if m.position == position and m.section in ("", section or m.section)]
        if len(cited) == 1:
            return cited[0]
    return None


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
    cumulative: dict[str, Decimal] = {}
    try:
        for k, v in (prior_ks6a_cumulative or {}).items():
            cumulative[_ks6a_key(str(k))] = _dec(v, f"ks6a.{k}")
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
    by_code = estimate_code_index(estimate)
    by_position = estimate_position_index(estimate)
    # The journal as given, before the acts of this package add to it: R-21 reads it.
    journal = dict(cumulative)
    unplaced_checked: set[str] = set()
    # Computed once per pair of units and once per estimate position, not once per line: an act
    # repeats a few units and bills the same positions month after month.
    unit_scales: dict[tuple[str, str], tuple[Decimal | None, Decimal]] = {}
    ks6a_keys: dict[str, tuple[bool, str, str]] = {}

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

    verified_act_ids: set[str] = set(known_prior_act_ids or ())
    seen_act_ids: set[str] = set()
    acts_clean = 0
    act_dates: dict[str, date] = {}
    # (claimed sum, VAT rate) of every act that reached the line checks, for the package totals
    act_vat_bases: list[tuple[Decimal, Decimal | None]] = []
    # What each act of this package billed per estimate position, in estimate units, and what the
    # corrections naming it have reversed so far: a correction undoes lines of the act it names.
    billed_by_act: dict[str, dict[str, Decimal]] = {}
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
        # Block act_id replay (including replay of a STORNO act!)
        if act_id in seen_act_ids:
            _record_finding(
                AuditFinding(
                    finding_type="DUPLICATE_ACT_ID",
                    act_id=act_id,
                    line_no=0,
                    gge_code="ACT-ID",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Duplicate actId {act_id!r} detected in package (replay blocked)",
                    val_level="VAL-2",
                ),
                seq_idx=0,
            )
            continue
        seen_act_ids.add(act_id)
        # The day the VAT rate is taken on: the day of acceptance when 1C gives it, else the act's.
        vat_day = act.act_date
        if accepted_on is not None:
            vat_day = accepted_on if vat_day is None else max(vat_day, accepted_on)
        if vat_day is not None:
            act_dates[act_id] = vat_day
        # A correction is taxed as the works it corrects: an act of 2025 keeps 20 % in 2026.
        rate_date = act_dates.get(act.ref_act_id) if act.is_storno else vat_day
        act_rate = vat_rate_on(parsed_est.vat_rate_pct, rate_date)

        # Verify refActId exists before allowing STORNO to touch KS-6a cumulative (N-01)
        if act.is_storno and act.ref_act_id not in verified_act_ids:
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
        # What this act bills per estimate position. Every act of the package bounds the corrections
        # naming it, also one whose lines all stopped: it billed nothing a correction could take back.
        act_billed: dict[str, Decimal] = {}
        if not act.is_storno:
            billed_by_act[act_id] = act_billed

        for seq_idx, line in enumerate(act.lines, start=1):
            total_claimed += line.claimed_total
            act_claimed_sum += line.claimed_total
            expected_line_total = (line.billed_qty * line.unit_price).quantize(_CENT)
            act_expected_sum += expected_line_total
            line_cap = max(line.claimed_total.copy_abs(), expected_line_total.copy_abs())

            ref = _resolve_estimate_item(
                estimate, by_code, line.code, line.section, line.estimate_position, by_position=by_position
            )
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
                if len(by_code.get(code_key(line.code), [])) > 1 and not line.section:
                    detail = (
                        f"Work code {line.code!r} exists in multiple estimate sections; "
                        f"KS-2 line must specify explicit section attribute"
                    )
                    ftype = "AMBIGUOUS_SECTION_CODE"
                elif line.code.strip(" -\u2013\u2014") == "":
                    # A hand-made act writes «--» where the rate code should be: nothing to match by.
                    detail = f"KS-2 line has no rate code ({line.code!r}) to match the approved estimate"
                    ftype = "UNKNOWN_CODE"
                else:
                    detail = f"Work code {line.code!r} is absent from approved estimate"
                    ftype = "UNKNOWN_CODE"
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

            # Strict per-section KS-6a key isolation when multiple sections share a code (N-11)
            if ref.key not in ks6a_keys:
                ks6a_keys[ref.key] = (
                    len(by_code.get(code_key(ref.code), [])) > 1,
                    _ks6a_key(ref.key),
                    code_key(ref.code),
                )
            multi_section_code, ref_key, ref_code = ks6a_keys[ref.key]
            if multi_section_code:
                cum_key = ref_key
            else:
                cum_key = (
                    ref_key if ref_key in cumulative else (ref_code if ref_code in cumulative else ref_key)
                )
            prev_qty = cumulative.get(cum_key, _ZERO)

            # R-21: journal volume of this code that no estimate position of it takes is not in
            # prev_qty. Billing the code then cannot be checked against what was paid: stop and ask
            # for a journal by the estimate's sections. Once per code and package.
            if ref_code not in unplaced_checked:
                unplaced_checked.add(ref_code)
                positions = by_code.get(ref_code, [ref])
                unplaced = unplaced_ks6a_volume(ref_code, positions, journal)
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
                                f"({', '.join(item.key for item in positions)})"
                            ),
                            val_level="VAL-2",
                        ),
                        seq_idx=0,
                        cap=_ZERO_00,
                    )

            # Hardened STORNO line verification (N-01: checks price, material, and floor)
            if line.is_storno:
                price_delta = (price_per_ref_unit - ref.unit_price).copy_abs()
                if price_delta > price_slack:
                    arbitrage_gap = (
                        (ref.unit_price - price_per_ref_unit).copy_abs() * qty_in_ref_units.copy_abs()
                    ).quantize(Decimal("0.01"))
                    _record_finding(
                        AuditFinding(
                            finding_type="STORNO_PRICE_MISMATCH",
                            act_id=act_id,
                            line_no=line.line_no,
                            gge_code=line.code,
                            overpayment_rub=arbitrage_gap,
                            detail=(
                                f"Storno price {price_per_ref_unit.quantize(Decimal('0.01'))} / {ref.unit} "
                                f"does not match approved estimate price {ref.unit_price} / {ref.unit} "
                                f"(price arbitrage blocked)"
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
                if act.ref_act_id in billed_by_act:
                    reversed_key = (act.ref_act_id, ref.key)
                    billed = billed_by_act[act.ref_act_id].get(ref.key, _ZERO)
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
                    cumulative[cum_key] = new_qty
                    storno_count += 1
                    if act.ref_act_id in billed_by_act:
                        reversed_by_storno[(act.ref_act_id, ref.key)] = (
                            reversed_by_storno.get((act.ref_act_id, ref.key), _ZERO) - qty_in_ref_units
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
            if price_per_ref_unit > ref.unit_price + price_slack:
                price_overpay = ((price_per_ref_unit - ref.unit_price) * qty_in_ref_units).quantize(
                    Decimal("0.01")
                )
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
            cumulative[cum_key] = new_qty
            act_billed[ref.key] = act_billed.get(ref.key, _ZERO) + qty_in_ref_units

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
                verified_act_ids.add(act_id)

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
        model_matches=model_matches,
        estimate_sha256=estimate_sha256,
        checked_acts=checked_acts,
        llm_calls=0,
        elapsed_ms=elapsed,
    )
