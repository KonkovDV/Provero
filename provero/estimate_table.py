"""An estimate laid out as a table, in Excel or CSV: the contract estimate of a public contract (Order
841/pr of the Minstroy), or a list of works with their volumes, prices and costs.

The layout comes from `provero.table_layout`. A row read wrongly would approve a volume or a price that
nobody approved, and nothing further on would notice. So the table is held to what it says of itself:

- the volume of a position by its price is its cost;
- the positions come to the total without VAT. More than that is refused: a row counted twice would let
  a work be paid for twice, and a price with VAT in it would let the tax be paid on every line. Less is
  named in the answer: the total holds costs that no position has.

A row that others continue by their numbers (1, then 1.1 and 1.2) and that costs what they come to is
their heading: acts bill the rows under it.

Of two editions in one table, «Первоначальный» and «С учётом корректировки», the corrected one is in
force. Where it leaves a cell empty the initial figure stands: by the Order the price per unit is stated
again only when the works under it have changed.

A draft of a contract estimate holds the prices before the purchase, an act and a journal hold what was
done, and a printed local estimate takes ten rows for a position: these are refused by their names.
"""

from __future__ import annotations

import functools
import itertools
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import PurePath
from typing import NamedTuple, NoReturn

from provero.estimate import comes_to, total_doubt
from provero.figures import ZERO, exact, figure_or_none
from provero.grades import GRADE_IN_NAME
from provero.spreadsheet import DoubtfulCell, Rows, Sheet, row_number
from provero.strict_xml import xml_attributes
from provero.table_layout import (
    NO_VOLUME,
    WITHOUT_VAT,
    Caption,
    Header,
    asks_for_money,
    caption_key,
    cell_at,
    document_kinds,
    figure_cell,
    find_header,
    has_digits,
    is_column_number_row,
    is_figure,
    one_column,
    section_number,
    total_kind,
    unfit_money,
)

# ---- The columns ---------------------------------------------------------------------------------------

_CORRECTED = re.compile(r"\bс учетом (?:корректиров|изменени)|\bскорректирован|\bизмененн")
_INITIAL = re.compile(r"\bперво ?начальн|\bдо (?:корректиров|изменени)")
# Work done, a remainder, a part of another column, a price before the purchase, a difference of two.
_NOT_APPROVED = re.compile(
    r"\bвыполнен|\bпринят|\bфакт|\bпредъявлен|\bк оплате|\bостат|\bостал|\bотклонен|\bразниц"
    r"|\bв том числе\b|\bв т\. ?ч|\bпроект|\bнмцк\b|\bначальн\w* \(?максим|\bдо (?:снижен|торг|аукцион)"
)
_DIFFERENCE = re.compile(r"изменени[ея]\b|корректировка\b|\+ ?/ ?-")


def _edition(caption: Caption) -> int | None:
    """0 for a figure of the corrected edition, 1 where the caption names no edition, 2 for one of the
    initial edition; None for a figure that nobody approved."""
    if _NOT_APPROVED.search(caption.full) or _DIFFERENCE.match(caption.own):
        return None
    if _CORRECTED.search(caption.full):
        return 0
    return 2 if _INITIAL.search(caption.full) else 1


def _of_a_volume(caption: Caption) -> int | None:
    return None if NO_VOLUME.search(caption.full) else _edition(caption)


def _of_money(caption: Caption) -> int | None:
    return None if unfit_money(caption) else _edition(caption)


_COLUMNS: dict[str, tuple[Callable[[Caption], int | None], str]] = {
    "qty": (_of_a_volume, "volume"),
    "price": (_of_money, "price per unit"),
    "total": (_of_money, "cost"),
}


def _editions(header: Header, kind: str, file: str) -> tuple[int, ...]:
    """The columns of a figure: the one in force, and in a corrected estimate those it was corrected from."""
    edition, what = _COLUMNS[kind]
    table = f"Estimate table {file}"

    def the_one(wanted: int) -> int | None:
        return one_column(header, kind, lambda c: 0 if edition(c) == wanted else None, what, table)

    corrected, *others = map(the_one, range(3))
    stated = [column for column in others if column is not None]
    return (corrected, *stated) if corrected is not None else tuple(stated[:1])


def has_estimate_columns(kinds: set[str]) -> bool:
    """A volume, a cost and something that names the work. The price may be left to be worked out."""
    return {"qty", "total"} <= kinds and bool(kinds & {"code", "name"})


# ---- The rows ------------------------------------------------------------------------------------------

# The number of a position, «5» or «2.1.3»; the rows under it have numbers that begin with it.
_NUMBER = re.compile(r"\d{1,6}(?:\.\d{1,6}){0,8}")
# «1 000 000,00 (1 220 000,00)»: equipment has its cost without VAT and, in brackets, with it.
_WITH_VAT_IN_BRACKETS = re.compile(r"([^()]{1,40})\(([^()]{1,40})\)")
# Costs that are no work have these for a unit: «Непредвиденные затраты, руб.», «2 %».
_NO_MEASURE = re.compile(r"(?:тыс\.? ?)?руб\w*\.?|%|")
_SUMS = ("sum", "gross", "part", "reduced")


def _amount(text: str) -> Decimal | None:
    if pair := _WITH_VAT_IN_BRACKETS.fullmatch(text):
        net, gross = map(figure_or_none, pair.groups())
        return net if net is not None and gross is not None and net <= gross else None
    return figure_or_none(text)


class Figures(NamedTuple):
    """The cells of a row that hold its volume, its price and its cost, "" where it has none."""

    qty: str
    price: str
    cost: str


class Position(NamedTuple):
    """An approved position of the table."""

    row: int
    section: str
    qty: Decimal
    price: Decimal | None  # None where the table leaves it to be worked out
    cost: Decimal


@dataclass(frozen=True)
class EstimateTable:
    """The table of an estimate: its rows, its header and the columns of its figures, each with the
    edition in force first."""

    rows: Rows
    header: Header
    qty: tuple[int, ...]
    price: tuple[int, ...]
    cost: tuple[int, ...]
    file: str

    def figures(self, at: int) -> Figures:
        row = self.rows[at]
        return Figures(
            _in_force(row, self.qty, "0"), _in_force(row, self.price, ""), _in_force(row, self.cost, "0")
        )

    @functools.cached_property
    def kinds(self) -> dict[int, str]:
        """What each row under the header is, by its index: «position», a row with a volume and a cost;
        «unfinished», one that lacks either and has a price or a unit; «outside», a cost of no volume;
        «sum», «gross», «part», «reduced», «vat», totals and the tax; «section», a heading; «layout», what
        the form prints for itself; «note», a row that states no money."""
        return {i: self._kind(i) for i in range(self.header.last + 1, len(self.rows))}

    def _kind(self, at: int) -> str:
        row = self.rows[at]
        if is_column_number_row(row) or self.header.is_repeated_by(row):
            return "layout"
        figures = self.figures(at)
        qty, price, cost = map(has_digits, figures)
        if (label := total_kind(self.label(at))) is not None and not (qty and price):
            return label if cost else "note"
        if qty and cost:
            return "position"
        unit = caption_key(cell_at(row, self.header.only("unit")))
        if (price and (qty or cost)) or ((price or cost) and not _NO_MEASURE.fullmatch(unit)):
            return "unfinished"
        if not (qty or unit) and self.header.only("section") is None and section_number(row) is not None:
            return "section"
        return "outside" if asks_for_money(figures.cost) else "note"

    def label(self, at: int) -> str:
        """What a row says it is: the first of its cells that has words."""
        return caption_key(next((cell for cell in self.rows[at] if any(map(str.isalpha, cell))), ""))

    def number(self, at: int) -> str:
        """The number of a position: «№ п/п» of the estimate, which acts cite."""
        order = self.header.only("order")
        column = order if order is not None else self.header.only("position")
        return cell_at(self.rows[at], column).rstrip(".")

    def cost_of(self, at: int) -> Decimal | None:
        return _amount(self.figures(at).cost)

    @functools.cached_property
    def headings(self) -> frozenset[int]:
        """The rows that others continue by their numbers and that cost what those right under them come
        to: 1 with 1.1 and 1.2 under it."""
        under: dict[int, list[Decimal]] = {}
        above: list[tuple[str, int]] = []
        for i, kind in self.kinds.items():
            number, cost = self.number(i), self.cost_of(i)
            if kind not in ("position", "unfinished", "outside") or not _NUMBER.fullmatch(number):
                continue
            while above and not number.startswith(f"{above[-1][0]}."):
                above.pop()
            if above and cost is not None:
                under.setdefault(above[-1][1], []).append(cost)
            above.append((number, i))
        wholes = ((i, self.cost_of(i), parts) for i, parts in under.items())
        return frozenset(
            i
            for i, whole, parts in wholes
            if whole is not None and (whole - sum(parts, ZERO)).copy_abs() <= total_doubt(parts)
        )

    @functools.cached_property
    def positions(self) -> list[Position]:
        """The approved positions in the order of the table."""
        found: list[Position] = []
        section = ""
        for i, kind in self.kinds.items():
            if kind == "section":
                section = section_number(self.rows[i]) or section
            if kind == "position" and i not in self.headings:
                own = cell_at(self.rows[i], self.header.only("section"))
                found.append(self._position(i, own or section))
        return found

    def _position(self, at: int, section: str) -> Position:
        where, texts = self.where(at), self.figures(at)
        qty, price, cost = figure_or_none(texts.qty), figure_or_none(texts.price), _amount(texts.cost)
        for text, value in zip(texts, (qty, price, cost), strict=True):
            if text and value is None:
                raise ValueError(f"{where}: {text[:40]!r} is no figure")
        assert qty is not None and cost is not None  # nosec B101  # what makes the row a position
        if min(qty, cost, price or ZERO) < 0:
            raise ValueError(f"{where} has a volume, a price or a cost below zero")
        if qty == 0:  # none of it may be billed, at any price
            price = price or ZERO
        if price is not None and not comes_to(cost, qty, price):
            raise ValueError(f"{where}: {texts.qty} by {texts.price or 0} is not {texts.cost}")
        if not any(cell_at(self.rows[at], self.header.only(kind)) for kind in ("code", "name")):
            raise ValueError(f"{where} has a cost of no named work")
        return Position(at, section, qty, price, cost)

    def where(self, at: int) -> str:
        return f"Estimate table {self.file}, row {row_number(self.rows, at)}"


def _in_force(row: Sequence[str], columns: Sequence[int], struck_out: str) -> str:
    """The figure of the latest edition that states one. An empty cell of the corrected edition says that
    nothing has changed, and a dash in its volume or its cost that nothing is left (`struck_out`)."""
    for column in columns[:-1]:
        if text := figure_cell(row, column) or (struck_out if cell_at(row, column) else ""):
            return text
    return figure_cell(row, columns[-1]) if columns else ""


def find_estimate_table(sheets: Iterable[Sheet], file: str) -> EstimateTable:
    """The one table of an approved estimate among the sheets of a file."""
    found = [(sheet, header) for sheet in sheets if (header := find_header(sheet, has_estimate_columns))]
    if not found:
        raise ValueError(f"Could not locate the columns of an estimate (work, volume, cost) in {file}")
    called = [document_kinds(sheet, header) for sheet, header in found]
    named = [table for table, kinds in zip(found, called, strict=True) if "contract estimate" in kinds]
    tables = named or [table for table, kinds in zip(found, called, strict=True) if not kinds]
    if not tables:
        _refuse_another_document(called[0], file)
    if len(tables) > 1:
        raise ValueError(
            f"{file} has {len(tables)} sheets with an estimate: save the one in force on its own"
        )
    rows, header = tables[0]
    qty, price, cost = (_editions(header, kind, file) for kind in _COLUMNS)
    for columns, kind in ((qty, "qty"), (cost, "total")):
        if not columns:
            shown = ", ".join(repr(header.captions[k].shown) for k in header.columns(kind))
            raise ValueError(f"Estimate table {file} does not state the {_COLUMNS[kind][1]}: {shown}")
    return EstimateTable(rows, header, qty, price, cost, file)


def _refuse_another_document(kinds: set[str], file: str) -> NoReturn:
    if "draft contract estimate" in kinds:
        raise ValueError(
            f"{file} is a draft of a contract estimate: its prices are those before the purchase"
        )
    if "local estimate" in kinds:
        raise ValueError(f"{file} is a printed local estimate: the check reads one from its .gge file")
    raise ValueError(f"{file} is not an estimate: it calls itself {', '.join(sorted(kinds))}")


# ---- The totals ----------------------------------------------------------------------------------------

# «Всего с НДС», «Итого, включая НДС», «в том числе НДС»: the tax is a part of the amount.
_VAT_INSIDE = re.compile(r"\b(?:с|с учетом|включая|в том числе|в т\. ?ч\.?),? (?:сумм[аыу] )?ндс\b")
_PERCENT = re.compile(r"(\d{1,2}(?:[.,]\d{1,2})?) ?%")
_HUNDRED = Decimal(100)


class _Sum(NamedTuple):
    """A row under the positions that sums them, or the tax on them."""

    kind: str
    amount: Decimal
    label: str

    @property
    def says_with_vat(self) -> bool:
        return _VAT_INSIDE.search(self.label) is not None


def _sums(table: EstimateTable) -> list[_Sum]:
    last = table.positions[-1].row
    return [
        _Sum(kind, amount, caption_key(" ".join(cell for cell in table.rows[i] if not is_figure(cell))))
        for i, kind in table.kinds.items()
        if i > last and kind in (*_SUMS, "vat") and (amount := table.cost_of(i)) is not None
    ]


def _own_total(table: EstimateTable) -> Decimal:
    """What the estimate comes to without VAT: the largest of its own totals, for one of a section or one
    before overheads is a part of it."""
    summed = sum((position.cost for position in table.positions), ZERO)
    doubt = total_doubt(table.positions)
    without, with_vat = _totals(_sums(table), doubt)
    whole = max(without, default=None)
    if whole is not None and summed <= whole + doubt:
        return whole
    if any((total - summed).copy_abs() <= doubt for total in with_vat):
        raise ValueError(
            f"Estimate table {table.file}: the prices hold VAT, for the costs come to {summed:f}"
        )
    if whole is None:
        raise ValueError(f"Estimate table {table.file} states no total without VAT under its positions")
    raise ValueError(
        f"Estimate table {table.file}: the costs of the positions come to {summed:f}, above its own total "
        f"{whole:f}"
    )


def _totals(sums: Sequence[_Sum], doubt: Decimal) -> tuple[list[Decimal], list[Decimal]]:
    """What the totals come to without VAT, as far as they tell, and the totals that hold it."""
    without: list[Decimal] = []
    with_vat: list[Decimal] = []
    above: Decimal | None = None
    taxes_over: list[_Sum] = []
    rows: list[tuple[_Sum, list[_Sum]]] = []  # each total and the tax right under it
    for row in sums:
        if row.kind != "vat":
            rows.append((row, []))
        else:
            (rows[-1][1] if rows else taxes_over).append(row)
    for total, under in rows:
        if total.kind == "reduced":  # what stands above it is not what the contract costs
            without.clear()
            with_vat.clear()
        over, taxes_over = taxes_over, under
        part = any(row.says_with_vat for row in under)  # «в том числе НДС» right under it
        taxes = under if part or not over else over
        tax = sum((row.amount for row in taxes), ZERO)
        added = bool(over) and above is not None and (above + tax - total.amount).copy_abs() <= doubt
        above = total.amount
        if WITHOUT_VAT.search(total.label) or not (
            part or total.says_with_vat or added or _is_a_part(tax, total.amount, _rate(taxes), doubt)
        ):
            without.append(total.amount)
            continue
        with_vat.append(total.amount)
        if taxes:
            without.append(total.amount - tax)
    return without, with_vat


def _is_a_part(tax: Decimal, total: Decimal, rate: Decimal | None, doubt: Decimal) -> bool:
    """Whether the tax is in the total, by the amounts: 20 of 120 are, 20 of 100 come on top."""
    if not (tax and rate):
        return False
    inside, on_top = total * rate / (_HUNDRED + rate), total * rate / _HUNDRED
    return (tax - inside).copy_abs() <= min(doubt, (tax - on_top).copy_abs())


def _rate(taxes: Iterable[_Sum]) -> Decimal | None:
    """The VAT rate, when there is one for all the positions."""
    rates = {figure_or_none(rate) for row in taxes for rate in _PERCENT.findall(row.label)}
    return rates.pop() if len(rates) == 1 else None


# ---- The estimate --------------------------------------------------------------------------------------


@exact
def estimate_xml(table: EstimateTable) -> str:
    """The estimate of a table as the plain XML the core reads (`provero.estimate`)."""
    _refuse_what_cannot_be_read(table)
    rate = _rate(row for row in _sums(table) if row.kind == "vat")
    root = xml_attributes(
        objectId=_object_name(table) or PurePath(table.file).stem,
        layout="table",
        VatRate=None if rate is None else f"{rate:f}",
        Total=f"{_own_total(table):f}",
    )
    body: list[str] = []
    for section, members in itertools.groupby(table.positions, key=lambda position: position.section):
        items = [f"  <Item{_item(table, position)}/>" for position in members]
        if section:
            items = [
                f"  <Section{xml_attributes(Number=section)}>",
                *(f"  {i}" for i in items),
                "  </Section>",
            ]
        body += items
    return "\n".join(
        ['<?xml version="1.0" encoding="UTF-8"?>', f"<Estimate{root}>", *body, "</Estimate>", ""]
    )


def _item(table: EstimateTable, position: Position) -> str:
    row, header = table.rows[position.row], table.header
    name = " ".join(cell_at(row, header.only("name")).split())
    grade = cell_at(row, header.only("grade"))
    if not grade and (in_name := GRADE_IN_NAME.search(name)):
        grade = in_name.group(0)
    return xml_attributes(
        Number=table.number(position.row) or None,
        Code=cell_at(row, header.only("code")) or None,
        Name=name or None,
        Unit=cell_at(row, header.only("unit")),
        Grade=grade or None,
        Quantity=f"{position.qty:f}",
        UnitPrice=None if position.price is None else f"{position.price:f}",
        Total=f"{position.cost:f}",
    )


def _refuse_what_cannot_be_read(table: EstimateTable) -> None:
    """Rows that lack a figure, and figures that a person sees otherwise."""
    end = max((i for i, kind in table.kinds.items() if kind in _SUMS), default=len(table.rows))
    for i, kind in table.kinds.items():
        if kind == "unfinished" and i < end and i not in table.headings:
            qty, price, cost = table.figures(i)
            raise ValueError(
                f"{table.where(i)} is not filled in: volume={qty!r}, price={price!r}, cost={cost!r}"
            )
    if not table.positions:
        raise ValueError(f"Estimate table {table.file} has no position with a volume and a cost")
    figures = [*table.qty, *table.price, *table.cost]
    read = [position.row for position in table.positions]
    read += [i for i, kind in table.kinds.items() if kind in (*_SUMS, "vat") and i > read[-1]]
    cells = [table.rows[i][k] for i in read for k in figures if k < len(table.rows[i])]
    # A formula is the way a customer counts, and its saved value is what the estimate showed. Digits
    # that a number format puts in place of the value are not.
    if other := [cell.ref for cell in cells if isinstance(cell, DoubtfulCell) and cell.why != "formula"]:
        raise ValueError(
            f"Estimate cells {', '.join(other[:8])} in {table.file} show other digits than they hold "
            f"(a number format): save the sheet as values and load it again"
        )


def _object_name(table: EstimateTable) -> str:
    """The object as the form has it: on the line above «(наименование объекта)», or after «Объект:»."""
    above = table.rows[: table.header.first]
    for i, row in enumerate(above):
        for k, cell in enumerate(row):
            text = caption_key(cell)
            if i and re.match(r"\(наименование .*объект", text):
                line = [cell_at(above[i - 1], k), *above[i - 1]]
            elif re.match(r"(?:наименование )?объект\w*(?: строительства)? ?:", text):
                line = [cell.split(":", 1)[1], *row[k + 1 :]]
            else:
                continue
            return next((" ".join(name.split()) for name in line if name.strip("_ ")), "")
    return ""
