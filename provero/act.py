"""The KS-2 act: its lines and the sums printed under them."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from provero.figures import ZERO, exact, read_figure
from provero.keys import has_no_rate_code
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
ACT_PERIOD_FIELDS = ("periodFrom",)  # the first day of «Отчетный период»
ACT_NUMBER_FIELDS = ("actId", "id", "number")
# «file»: the number is the name of the file, for the table gives none (provero/act_table.py).
ACT_NUMBER_FROM_FIELDS = ("numberFrom",)
ACT_TYPE_FIELDS = ("actType", "type")
ACT_REF_FIELDS = ("refActId", "refAct")
# The attributes of a KS-2 line, by the field each fills.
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
# Every name an act in XML has for the check: a figure under another one may be money.
ACT_FIELDS = frozenset(LINE_FIELDS) | {
    name.lower()
    for names in (
        *(ACT_NUMBER_FIELDS, ACT_NUMBER_FROM_FIELDS, ACT_TYPE_FIELDS, ACT_REF_FIELDS),
        *(ACT_DATE_FIELDS, ACT_PERIOD_FIELDS, ACT_VAT_FIELDS, ACT_SUM_FIELDS, ACT_GROSS_FIELDS),
    )
    for name in names
}
# How an act says that it corrects an earlier one; any other type is an ordinary act.
STORNO_ACT_TYPES = frozenset({"STORNO", "CORRECTIVE", "СТОРНО", "КОРРЕКТИРОВКА", "КОРРЕКТИРОВОЧНЫЙ"})
# An act's number is repeated in every finding and in every row of the protocol: a number of a million
# characters would turn a small file into a report of gigabytes. 1C keeps a number in far fewer.
MAX_ACT_NUMBER = 200
_LINE_NUMBER = re.compile(r"[0-9]{1,9}")
_ACT_DATE_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ACT_DATE_RU = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")


def parse_act_date(raw: str, whose: str) -> date:
    """A date written as 2026-01-31 or 31.01.2026. `whose` names it in the message: an act, an option."""
    text = raw.strip()
    try:
        if m := _ACT_DATE_ISO.match(text):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _ACT_DATE_RU.match(text):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        pass
    raise ValueError(f"Invalid date of {whose}: {raw!r}")


# The act for a month is often signed in the first days of the next one.
_FIRST_DAYS = 10


def works_begin_by(act_date: date) -> date:
    """The first day that the works of an act with this date and no reporting period may be of."""
    in_the_month = act_date.day > _FIRST_DAYS
    return (act_date if in_the_month else act_date - timedelta(days=act_date.day)).replace(day=1)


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

    @property
    def work(self) -> str:
        """What a finding calls the line's work: its rate code, or the position it cites instead."""
        by_number = has_no_rate_code(self.code) and self.estimate_position
        return f"№ {self.estimate_position}" if by_number else self.code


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
    numbered: bool = True  # False when the act has no number of its own and goes by its file's name
    period_from: date | None = None  # where its reporting period begins

    @property
    def works_since(self) -> date | None:
        """The first day its works may be of: that of the reporting period, or what the date tells."""
        if self.period_from is None or self.act_date is None:
            return self.period_from or (works_begin_by(self.act_date) if self.act_date else None)
        return min(self.period_from, self.act_date.replace(day=1))

    def says_the_same(self, other: ParsedKS2Act) -> bool:
        """Whether two acts of one number, however each spells it, are one document in two files."""
        mine, theirs = (
            replace(act, act_id="", lines=[replace(line, act_id="") for line in act.lines])
            for act in (self, other)
        )
        return mine == theirs


@exact
def parse_ks2_act_full(ks2_xml: str) -> ParsedKS2Act:
    """Parse contractor KS-2 (ordinary or explicit STORNO) XML into canonical Decimal lines."""
    root = parse_xml(ks2_xml)
    act_id = _act_number(attribute(root, *ACT_NUMBER_FIELDS) or "")
    if not act_id:
        # Without it nothing tells an act already accepted from a new one, nor a protocol of this act.
        raise ValueError("KS-2 act has no number: attribute actId is missing or empty")
    act_type = (attribute(root, *ACT_TYPE_FIELDS) or "REGULAR").upper()
    ref_act_id = _act_number(attribute(root, *ACT_REF_FIELDS) or "")
    is_storno = act_type in STORNO_ACT_TYPES
    if is_storno and not ref_act_id:
        raise ValueError(f"Storno KS-2 act {act_id} requires non-empty refActId attribute")

    raw_vat = attribute(root, *ACT_VAT_FIELDS)
    declared_vat = (
        read_figure(raw_vat, f"{act_id}.vatTotal", allow_negative=is_storno) if raw_vat is not None else None
    )
    raw_date = attribute(root, *ACT_DATE_FIELDS)
    act_date = parse_act_date(raw_date, f"KS-2 act {act_id}") if raw_date and raw_date.strip() else None
    raw_since = attribute(root, *ACT_PERIOD_FIELDS)
    period_from = parse_act_date(raw_since, f"KS-2 act {act_id}") if raw_since and raw_since.strip() else None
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
        numbered=attribute(root, *ACT_NUMBER_FROM_FIELDS) != "file",
        period_from=period_from,
    )


def parse_ks2_act(ks2_xml: str) -> tuple[str, list[KS2Line]]:
    """Backward-compatible wrapper returning (act_id, lines)."""
    parsed = parse_ks2_act_full(ks2_xml)
    return parsed.act_id, parsed.lines
