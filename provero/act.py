"""The KS-2 act: its lines, the sums printed under them, and the order acts are checked in."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from provero.figures import ZERO, exact, read_figure
from provero.keys import act_key
from provero.strict_xml import attribute, attribute_fields, field_map, parse_xml, tag_key

ACT_QTY_FIELDS = ("qty", "quantity")
ACT_PRICE_FIELDS = ("unitPrice", "price")
ACT_TOTAL_FIELDS = ("total", "sum")
ACT_VAT_FIELDS = ("vatTotal", "ndsTotal")
# The totals an act prints under its lines: «Итого» and «Всего по акту». Payment follows them, so
# each must agree with the lines it sums.
ACT_SUM_FIELDS = ("actTotal",)
ACT_GROSS_FIELDS = ("actTotalWithVat",)
ACT_DATE_FIELDS = ("date", "actDate", "docDate")
# The attributes of a KS-2 line and of a compact estimate item, by the field each fills.
LINE_FIELDS = field_map(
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
# How an act says that it corrects an earlier one; any other type is an ordinary act.
STORNO_ACT_TYPES = frozenset({"STORNO", "CORRECTIVE", "СТОРНО", "КОРРЕКТИРОВКА", "КОРРЕКТИРОВОЧНЫЙ"})
# An act's number is repeated in every finding and in every row of the protocol: a number of a million
# characters would turn a small file into a report of gigabytes. 1C keeps a number in far fewer.
MAX_ACT_NUMBER = 200
_LINE_NUMBER = re.compile(r"[0-9]{1,9}")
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


def _act_number(raw: str) -> str:
    number = raw.strip()
    if len(number) > MAX_ACT_NUMBER:
        raise ValueError(f"KS-2 act number is longer than {MAX_ACT_NUMBER} characters: {number[:40]!r}...")
    return number


def _line_number(raw: str, act_id: str) -> int:
    """A line's own number, from 1: zero stands for the act as a whole in a finding, and 1C takes no
    protocol with a line number below it."""
    if _LINE_NUMBER.fullmatch(raw) and (number := int(raw)) > 0:
        return number
    raise ValueError(f"Invalid lineNo {raw[:40]!r} in KS-2 act {act_id}: a whole number from 1 is needed")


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


@exact
def parse_ks2_act_full(ks2_xml: str) -> ParsedKS2Act:
    """Parse contractor KS-2 (ordinary or explicit STORNO) XML into canonical Decimal lines."""
    root = parse_xml(ks2_xml)
    act_id = _act_number(attribute(root, "actId", "id", "number") or "KS2-UNKNOWN")
    act_type = (attribute(root, "actType", "type") or "REGULAR").upper()
    ref_act_id = _act_number(attribute(root, "refActId", "refAct") or "")
    is_storno = act_type in STORNO_ACT_TYPES
    if is_storno and not ref_act_id:
        raise ValueError(f"Storno KS-2 act {act_id} requires non-empty refActId attribute")

    raw_vat = attribute(root, *ACT_VAT_FIELDS)
    declared_vat = (
        read_figure(raw_vat, f"{act_id}.vatTotal", allow_negative=is_storno) if raw_vat is not None else None
    )
    raw_date = attribute(root, *ACT_DATE_FIELDS)
    act_date = parse_act_date(raw_date, act_id) if raw_date and raw_date.strip() else None
    raw_sum, raw_gross = attribute(root, *ACT_SUM_FIELDS), attribute(root, *ACT_GROSS_FIELDS)
    printed_total = read_figure(raw_sum, f"{act_id}.actTotal", allow_negative=is_storno) if raw_sum else None
    printed_gross = (
        read_figure(raw_gross, f"{act_id}.actTotalWithVat", allow_negative=is_storno) if raw_gross else None
    )

    lines: list[KS2Line] = []
    seen_line_nos: set[int] = set()
    # <Line>, <line> or <x:Line>: a line the check left out would be paid without it.
    nodes = (node for node in root.iter() if node is not root and tag_key(node.tag) == "line")
    for idx, node in enumerate(nodes, start=1):
        attrs, present = attribute_fields(node, LINE_FIELDS)
        code = attrs.get("code", "")
        line_no = _line_number(attrs["line_no"], act_id) if "line_no" in attrs else idx
        if line_no in seen_line_nos:
            raise ValueError(f"Duplicate lineNo {line_no} detected in KS-2 act {act_id}")
        seen_line_nos.add(line_no)

        section = attrs.get("section", "")
        where = f"{act_id}:{line_no}"
        qty = read_figure(attrs.get("qty"), where + ".qty", allow_negative=is_storno)
        unit_price = read_figure(attrs.get("price"), where + ".unitPrice", allow_negative=False)
        claimed_total = read_figure(attrs.get("total"), where + ".total", allow_negative=is_storno)

        # In STORNO acts, every line must be a strictly negative adjustment (no hidden positive lines)
        if is_storno and (qty >= ZERO or claimed_total >= ZERO):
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


# An act of a package: its place among the files from 1, its text, and what parsing gave: the act or
# the error that stopped it.
ActEntry = tuple[int, str, "ParsedKS2Act | Exception"]
_DIGITS = re.compile(r"(\d+)")


def number_order(act_id: str) -> list[tuple[int, str]]:
    """The place of an act number among others, as a person counts them: «КС2-9» before «КС2-10»."""
    parts = _DIGITS.split(act_key(act_id))
    # Every other part is a run of digits: without leading zeros, the longer one is the larger.
    return [(len(p.lstrip("0")), p.lstrip("0")) if i % 2 else (0, p) for i, p in enumerate(parts)]


def _event_key(entry: ActEntry) -> tuple[date, list[tuple[int, str]], str]:
    """The place of a dated act among the others: its day, then its number, then its text."""
    _, text, act = entry
    if not isinstance(act, ParsedKS2Act) or act.act_date is None:
        raise TypeError("only a dated act has a place in the order of events")
    return act.act_date, number_order(act.act_id), text


def in_order_of_events(entries: list[ActEntry]) -> list[ActEntry]:
    """The acts of a package by their dates, a correction never before the act it corrects.

    When the approved volume runs out within a package, the act that comes last goes above it. The
    order of files in an archive must not decide which act that is, so where every act has a date the
    dates do; where one has none, the order given stands. A file that is no act keeps its place.
    """
    acts = [entry for entry in entries if isinstance(entry[2], ParsedKS2Act)]
    if all(act.act_date is not None for _, _, act in acts if isinstance(act, ParsedKS2Act)):
        by_date = iter(sorted(acts, key=_event_key))
        entries = [next(by_date) if isinstance(entry[2], ParsedKS2Act) else entry for entry in entries]
    return corrections_after_their_acts(entries)


def corrections_after_their_acts(entries: list[ActEntry]) -> list[ActEntry]:
    """The acts in the order given, except that a correction whose act comes later in the package
    moves to just after that act: met before it, the correction would name an unknown act (R-12)."""
    first_place: dict[str, int] = {}
    for i, (_, _, act) in enumerate(entries):
        if isinstance(act, ParsedKS2Act) and not act.is_storno:
            first_place.setdefault(act_key(act.act_id), i)
    waiting: dict[str, list[ActEntry]] = {}
    ordered: list[ActEntry] = []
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
