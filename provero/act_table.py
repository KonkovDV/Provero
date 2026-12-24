"""A KS-2 act laid out as a table, in Excel or CSV: which row is what, and the act it states.

The layout comes from `provero.table_layout`. Here every row under the header gets its kind once
(`ActTable`), the check reads the act by these kinds (`act_xml`), and the anonymizer hides and scales
the cells by the same ones.

- A row with a quantity, a price and a cost is a work line whatever its text says, and a row with one
  or two of them is not passed over in silence: a line that dropped out would be paid unchecked.
- The act's totals are the ones under its last line. An «Итого» of a page or a section sums only its
  own lines and does not stand for the act's.
- Money that is neither in a line nor in a total of the act stops the file, and so does a sum «к
  оплате» above the act's own total: no rule would look at it.
- A sheet states one act: a second heading or a second table under the lines stops the file.
- What decides the payment must be a figure that a person sees: a formula or a number format that
  shows other digits is refused.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import PurePath

from provero.act import works_begin_by
from provero.figures import HALF_KOPECK, LINE_ARITHMETIC_TOLERANCE_RUB, ZERO, figure_or_none
from provero.keys import act_key
from provero.spreadsheet import DoubtfulCell, Rows, Sheet, row_number
from provero.strict_xml import xml_attributes
from provero.table_layout import (
    Caption,
    Header,
    asks_for_money,
    caption_key,
    cell_at,
    column_kinds,
    cost_rank,
    document_kinds,
    figure_cell,
    find_header,
    has_digits,
    is_amount,
    is_column_number_row,
    is_signature_row,
    one_column,
    order_cites_the_estimate,
    parse_form_date,
    price_rank,
    quantity_rank,
    row_total_kind,
    section_number,
    unfit_money,
)

# How an act row says that it corrects an earlier act.
_CORRECTION_WORDS = frozenset({"STORNO", "СТОРНО", "КОРРЕКТИРОВКА"})
# What ends the act: its sum, the tax and the sum with the tax.
_ACT_TOTALS = ("sum", "vat", "gross")
# Rows under the total that ask for nothing on top of it: its parts, and what is held back from it.
_WITHIN_THE_TOTAL = re.compile(
    r"\bв том числе\b|\bв т\. ?ч|\bиз них\b|\bсправочно\b|\bза вычетом\b|\bминус\b"
    r"|\bзач[её]т|\bаванс|\bудерж|\bвозврат|\bдавальч|\bматериал\w* заказчика"
)
_TO_PAY = re.compile(r"\bк (?:оплате|перечислению|выплате)\b")
# A total that a person rounds to whole roubles is the same total.
_ROUNDED = Decimal(1)


def has_act_columns(kinds: set[str]) -> bool:
    """A quantity, a price and something that names the work. The cost is asked for by name later."""
    return {"qty", "price"} <= kinds and bool(kinds & {"code", "position", "name"})


def _speaks_of_payment(text: str) -> bool:
    return _TO_PAY.search(text) is not None or _WITHIN_THE_TOTAL.search(text) is not None


def _asks_nothing(figure: str) -> bool:
    """An empty figure cell, or a zero."""
    return not has_digits(figure) or figure_or_none(figure) == ZERO


@dataclass(frozen=True)
class ActTable:
    """The table of a KS-2 act: its rows, its header and the columns its lines are counted by."""

    rows: Rows
    header: Header
    qty: int
    price: int
    total: int

    @functools.cached_property
    def kinds(self) -> dict[int, str]:
        """What each row under the header is, by its index:

        «line», a work line; «unfinished», a line without one of its figures; «labelled», a line that
        calls itself a total; «sum», «vat», «gross», «reduced», «part», totals of the act, of a part of
        it or after a coefficient; «loose», money of no line; «section», the heading of a section;
        «layout», what the form prints again on every page; «signature»; «note», a row that asks for
        nothing.
        """
        return {i: self._kind(self.rows[i]) for i in range(self.header.last + 1, len(self.rows))}

    def _kind(self, row: Sequence[str]) -> str:
        if is_column_number_row(row) or self.header.is_repeated_by(row):
            return "layout"
        qty, price, total = figures = [figure_cell(row, c) for c in (self.qty, self.price, self.total)]
        stated = sum(map(has_digits, figures))
        amounts = sum(map(is_amount, figures))
        label = row_total_kind(row)
        if label is not None:
            if amounts and stated == 3 and not (_asks_nothing(qty) or _asks_nothing(price)):
                return "labelled"
            return label if asks_for_money(total) else "note"
        if _asks_nothing(qty) and _asks_nothing(total):
            return self._heading(row)
        if amounts and stated == 3:
            return "line"
        if amounts < 2 and (heading := self._heading(row)) != "note":
            return heading
        if amounts > 1 or (stated and self._names_a_work(row)):
            return "unfinished"
        return "loose" if asks_for_money(total) else "note"

    def _heading(self, row: Sequence[str]) -> str:
        if is_signature_row(row):
            return "signature"
        opens = section_number(row) is not None and not cell_at(row, self.header.only("unit"))
        return "section" if opens and self.header.only("section") is None else "note"

    def _names_a_work(self, row: Sequence[str]) -> bool:
        """A row that states a rate code or, in a table without codes, the unit of its work. The label
        of a sum may stand in the first column of the table, where its lines have their codes."""
        code = self.header.only("code")
        text = figure_cell(row, self.header.only("unit") if code is None else code)
        return bool(text) and not _speaks_of_payment(caption_key(text))

    @functools.cached_property
    def lines(self) -> list[int]:
        return [i for i, kind in self.kinds.items() if kind == "line"]

    @functools.cached_property
    def page_sums(self) -> dict[int, list[int]]:
        """«Итого» rows that sum a page or a section each, with the lines of each; empty when «Итого»
        is the sum of the act.

        The official blank prints «Итого» on every page and «Всего по акту» once. Such rows add up
        exactly the lines since the «Итого» before them, every one of them.
        """
        parts: dict[int, list[int]] = {}
        own: list[int] = []
        for i, kind in self.kinds.items():
            if kind == "line":
                own.append(i)
            elif kind == "sum":
                parts[i], own = own, []
        alone = len(parts) < 2 or bool(own)
        return {} if alone or not all(ls and self._adds_up(i, ls) for i, ls in parts.items()) else parts

    def _adds_up(self, at: int, lines: Sequence[int]) -> bool:
        printed, summed = self.amount(at), self.sum_of(lines)
        allowance = max(LINE_ARITHMETIC_TOLERANCE_RUB, HALF_KOPECK * len(lines))
        return printed is not None and summed is not None and abs(printed - summed) <= allowance

    def amount(self, at: int) -> Decimal | None:
        """The figure in the cost column of a row."""
        return figure_or_none(figure_cell(self.rows[at], self.total))

    def sum_of(self, lines: Iterable[int]) -> Decimal | None:
        total = ZERO
        for i in lines:
            cost = self.amount(i)
            if cost is None:
                return None
            total += cost
        return total

    @functools.cached_property
    def totals(self) -> dict[str, int]:
        """Where the act states its totals: the last «Итого» («sum») and «Всего по акту» («gross»)
        under its last line, and the first VAT row there («vat»)."""
        last_line = self.lines[-1] if self.lines else self.header.last
        found: dict[str, int] = {}
        for i, kind in self.kinds.items():
            if i > last_line and kind in _ACT_TOTALS and not (kind == "vat" and "vat" in found):
                found[kind] = i
        if found.get("sum") in self.page_sums:
            del found["sum"]
        return found

    @functools.cached_property
    def heading(self) -> ActHeading:
        """The number and the date of the act: the block of the unified form, and what it leaves empty
        from the title or from the name of the form."""
        above = self.rows[: self.header.first]
        heading = _block_heading(above)
        for further in (_title_heading, _form_heading):
            if heading.number and heading.day:
                break
            heading = heading.or_else(further(above))
        return heading

    def another_act_begins(self, i: int) -> bool:
        """Whether a row between the lines is the title of an act and does not give this act's number.
        A form may print its own title on every page."""
        row = self.rows[i : i + 1]
        title = _title_heading(row, _TITLE_OF_KS2).or_else(_form_heading(row))
        own = bool(title.number) and act_key(title.number) == act_key(self.heading.number)
        return bool(title.cells) and not own


def find_act_table(sheets: Iterable[Sheet], file: str) -> ActTable:
    """The one table of a KS-2 act among the sheets of a file."""
    found = [(sheet, header) for sheet in sheets if (header := find_header(sheet, has_act_columns))]
    if not found:
        raise ValueError(f"Could not locate KS-2 header row (Код/Шифр, Кол-во, Цена) in {file}")
    called = [document_kinds(sheet, header) for sheet, header in found]
    acts = [table for table, kinds in zip(found, called, strict=True) if not kinds or "act" in kinds]
    if not acts:
        raise ValueError(f"{file} is not a KS-2 act: it calls itself {', '.join(sorted(called[0]))}")
    if len(acts) > 1:
        # Checking the first and passing over the rest would let an act on another sheet go unchecked.
        raise ValueError(f"{file} has {len(acts)} sheets with a KS-2 table: save each act as its own file")
    rows, header = acts[0]
    return ActTable(
        rows,
        header,
        qty=_act_column(header, "qty", file),
        price=_act_column(header, "price", file),
        total=_act_column(header, "total", file),
    )


_WHAT = {
    "qty": (quantity_rank, "quantity of the work"),
    "price": (price_rank, "unit price"),
    "total": (cost_rank, "cost of the work"),
}


def _act_column(header: Header, kind: str, file: str) -> int:
    """The column an act is counted by, or the input error that says why there is none."""
    rank, what = _WHAT[kind]
    column = one_column(header, kind, rank, what, f"KS-2 table {file}")
    if column is not None:
        return column
    others = [header.captions[k] for k in header.columns(kind)]
    if not others:
        raise ValueError(
            f"KS-2 table {file} is missing mandatory 'Сумма' / 'Total' column "
            f"(refusing to fabricate totals silently)"
        )
    raise ValueError(f"KS-2 table {file} does not state the {what}: {_unfit(others)}")


def _unfit(captions: Sequence[Caption]) -> str:
    """The captions of columns that will not do, each with the reason."""
    why = {
        "vat": "with VAT",
        "thousands": "not in roubles",
        "base prices": "in base prices",
        "": "not of this act",
    }
    return ", ".join(f"{c.shown!r} is {why[unfit_money(c)]}" for c in captions)


# ---- The heading of an act -----------------------------------------------------------------------------


@dataclass(frozen=True)
class ActHeading:
    """The number and the date of an act as its heading writes them, «» where it has none, and the
    cells they were read from; the day its reporting period begins, when the form states one."""

    number: str = ""
    day: str = ""
    cells: tuple[tuple[int, int], ...] = ()
    period_from: date | None = None

    def or_else(self, other: ActHeading) -> ActHeading:
        """This heading, and what it leaves empty out of another."""
        cells = (*self.cells, *other.cells)
        since = self.period_from or other.period_from
        return ActHeading(self.number or other.number, self.day or other.day, cells, since)


_ACT_TITLE = re.compile(r"^\W*акт\b|\bакт о приемке")
# The title of a KS-2 act and of no other: an act of hidden works or of a survey may be named in a note.
_TITLE_OF_KS2 = re.compile(
    r"^\W*акт\W*(?:n\b|\d|(?:по )?форм|кс-?2|выполненных|(?:о |сдачи\W*)?приемки?е? (?!матер|оборуд|груз))"
    r"|\bакт о приемке выполненных работ"
)
_SECOND_TITLE = re.compile(r"\bакт\w* о приемке выполненных работ")
# The heading goes on with the contract, the site and the parties, each with a number and a date.
_ANOTHER_SUBJECT = re.compile(
    r"\b(?:договор|контракт|смет|объект|стройк|заказчик|подрядчик|инвестор|приложени|доп(?:\.|олнит))",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"(?:№|\bN(?=\s*\d)|^\W*акт(?=\s+\d\S*\s+от\b))\s*([0-9A-Za-zА-Яа-яЁё][^\s,;]*)", re.I)
_FORM_NAME = re.compile(r"кс-?2", re.IGNORECASE)  # an act «№ КС-2/14» has a number of its own
_WITHOUT_NUMBER = re.compile(r"б/?н\b", re.IGNORECASE)
_DATE = re.compile(
    r"\bот\s+([«\"]?\d{1,2}[»\"]?(?:\.\d{1,2}\.|\s+[а-яё]{3,8}\s+)\d{4}|\d{4}-\d{2}-\d{2})", re.I
)
# «Форма КС-2 № 7 от 31.01.2026»: the row is the name of the form, and the number stands right behind it.
# That of the order which approved the form does not: «Унифицированная форма № КС-2, утверждена
# постановлением Госкомстата России от 11.11.1999 № 100». Nor is the act that «к КС-2 № 3» speaks of.
_FORM_HEADING = re.compile(
    r"^\W*(?:[а-я]+ая\s+)?(?:форма\W+(?:№\W*|N\W+)?)?кс-?2\W{0,3}(?:№|\bN(?=\s*\d))\s*"
    r"([0-9A-Za-zА-Яа-яЁё][^\s,;]*)",
    re.IGNORECASE,
)
_BLOCK = ("номер документа", "дата составления")
_PERIOD = "отчетный период"  # over «с» and «по»
# «01.01.2026 – 31.01.2026» in one cell; the dashes of 2026-01-01 part no days.
_TO_ANOTHER_DAY = re.compile(r"\s(?:-|–|—|по)\s|(?<=\.\d{4})\s*[-–—]")


def _block_heading(rows: Rows) -> ActHeading:
    """The block «Номер документа | Дата составления» of the unified form, values below the captions."""
    for i, row in enumerate(rows):
        labels = [caption_key(cell) for cell in row]
        if not set(_BLOCK) <= set(labels):
            continue
        columns = [labels.index(label) for label in _BLOCK]
        for r in range(i + 1, min(i + 4, len(rows))):
            number, day = (cell_at(rows[r], c) for c in columns)
            if number or day:
                cells = tuple((r, c) for c in columns if cell_at(rows[r], c))
                since = _period_from(rows[r], labels, [caption_key(cell) for cell in rows[i + 1]])
                return ActHeading("" if _WITHOUT_NUMBER.match(number) else number, day, cells, since)
    return ActHeading()


def _period_from(row: Sequence[str], labels: Sequence[str], below: Sequence[str]) -> date | None:
    """The first day of «Отчетный период» out of a row of the block: under «с», else under the caption."""
    if _PERIOD not in labels:
        return None
    column = labels.index(_PERIOD)
    column = below.index("с", column) if "с" in below[column:] else column
    try:
        return parse_form_date(_TO_ANOTHER_DAY.split(cell_at(row, column).strip(), maxsplit=1)[0], _PERIOD)
    except ValueError:  # «январь 2026»: the date of the act tells the month
        return None


def _title_heading(rows: Rows, title_words: re.Pattern[str] = _ACT_TITLE) -> ActHeading:
    """The title «Акт № 14-03 о приемке выполненных работ от 31.03.2026», two rows at most, up to where
    it begins to speak of the contract."""
    for i, row in enumerate(rows):
        filled = [(i, c) for c, cell in enumerate(row) if cell.strip()]
        at = next((k for k, (_, c) in enumerate(filled) if title_words.search(caption_key(row[c]))), None)
        if at is None:
            continue
        cells = filled[at:]
        if i + 1 < len(rows):
            cells += [(i + 1, c) for c, cell in enumerate(rows[i + 1]) if cell.strip()]
        text = " ".join(" ".join(rows[r][c].split()) for r, c in cells)
        title = _ANOTHER_SUBJECT.split(text, maxsplit=1)[0]
        names = (m.group(1).rstrip(".)") for m in _NUMBER.finditer(title))
        number = next((n for n in names if not (_FORM_NAME.fullmatch(n) or _WITHOUT_NUMBER.match(n))), "")
        dated = _DATE.search(title)
        return ActHeading(number, dated.group(1) if dated else "", tuple(cells))
    return ActHeading()


def _form_heading(rows: Rows) -> ActHeading:
    """The number and the date behind the name of the form, where no title gives them."""
    for i, row in enumerate(rows):
        filled = [(i, c) for c, cell in enumerate(row) if cell.strip()]
        text = " ".join(" ".join(row[c].split()) for _, c in filled)
        if named := _FORM_HEADING.match(text):
            dated = _DATE.search(_ANOTHER_SUBJECT.split(text[named.end() :], maxsplit=1)[0])
            number = "" if _WITHOUT_NUMBER.match(named.group(1)) else named.group(1).rstrip(".)")
            return ActHeading(number, dated.group(1) if dated else "", tuple(filled))
    return ActHeading()


# ---- The act -------------------------------------------------------------------------------------------


def act_xml(table: ActTable, file: str, number: str = "") -> str:
    """The act of a table as the XML the core reads. Its number is `number` when given, else the one in
    its heading, else the name of the file."""
    _refuse_what_cannot_be_read(table, file)
    day: date | None = parse_form_date(table.heading.day, file)
    since = table.heading.period_from
    if since and day and since == works_begin_by(day):  # the date says it already
        since = None
    lines, is_correction, corrected = _act_lines(table, file)
    total = {kind: figure_cell(table.rows[i], table.total) for kind, i in table.totals.items()}
    own = number or table.heading.number
    act = xml_attributes(
        actId=own or PurePath(file).stem,
        numberFrom=None if own else "file",
        actType="STORNO" if is_correction else None,
        refActId=corrected if is_correction and corrected else None,
        date=day.isoformat() if day is not None else None,
        periodFrom=since.isoformat() if since else None,
        vatTotal=total.get("vat"),
        actTotal=total.get("sum"),
        actTotalWithVat=total.get("gross"),
    )
    body = "\n".join(f"  <Line{line}/>" for line in lines)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<KS2Act{act}>\n{body}\n</KS2Act>\n'


def _refuse_what_cannot_be_read(table: ActTable, file: str) -> None:
    """Every row whose money or volume the act would lose without a word."""
    for i, kind in table.kinds.items():
        where = f"KS-2 table {file}, row {row_number(table.rows, i)}"
        if kind == "unfinished":
            row, header = table.rows[i], table.header
            work = cell_at(row, header.only("code")) or cell_at(row, header.only("name"))
            qty, price, total = (figure_cell(row, c) for c in (table.qty, table.price, table.total))
            raise ValueError(
                f"Incomplete KS-2 work row {row_number(table.rows, i)} ({work[:80]!r}) in {file}: "
                f"qty={qty!r}, price={price!r}, total={total!r}"
            )
        if kind == "labelled":
            raise ValueError(f"{where} calls itself a total and has a quantity and a price of its own")
        if kind == "reduced":
            raise ValueError(
                f"{where} brings the total down by a coefficient: lines must hold contract prices"
            )
    if not table.lines:
        raise ValueError(f"Tabular KS-2 file {file} contained zero valid work lines")
    _refuse_another_document(table, file)
    _refuse_money_outside_the_act(table, file)
    _refuse_doubtful(table, file)


def _refuse_another_document(table: ActTable, file: str) -> None:
    """A second act or a second table under the lines: its rows would be read by the first header."""
    for i, kind in table.kinds.items():
        if i < table.lines[0] or kind in ("line", "layout"):
            continue
        texts = {caption_key(cell) for cell in table.rows[i] if cell.strip()}
        if (
            set(_BLOCK) <= texts
            or (i < table.lines[-1] and table.another_act_begins(i))
            or (i > table.lines[-1] and any(map(_SECOND_TITLE.search, texts)))
            or len(column_kinds(texts) & {"code", "name", "unit", "qty", "price", "total"}) > 2
        ):
            raise ValueError(
                f"KS-2 table {file}, row {row_number(table.rows, i)} begins another act or table: "
                f"save each act as its own file"
            )


def _refuse_money_outside_the_act(table: ActTable, file: str) -> None:
    """Rows after the act's last total that ask for more than it: «Доплата», «К оплате»."""
    totals = [i for i, kind in table.kinds.items() if kind in ("sum", "gross")]
    lines = table.sum_of(table.lines)
    vat = table.amount(table.totals["vat"]) if "vat" in table.totals else None
    stated = [table.amount(i) for kind, i in table.totals.items() if kind != "vat"]
    stated.append(lines + (vat or ZERO) if lines is not None else None)
    limit = max((amount for amount in stated if amount is not None), default=None)
    for i, amount, label in _under_the_lines(table):
        pays = table.kinds[i] == "part" or _TO_PAY.search(label) is not None
        if pays and limit is not None and amount is not None and amount <= limit + _ROUNDED:
            continue
        if not pays and (_WITHIN_THE_TOTAL.search(label) or (totals and i < totals[-1])):
            continue
        raise ValueError(
            f"KS-2 table {file}, row {row_number(table.rows, i)} asks for "
            f"{figure_cell(table.rows[i], table.total)} outside the work lines and the act's total"
        )


def _under_the_lines(table: ActTable) -> Iterator[tuple[int, Decimal | None, str]]:
    """Rows with money that are neither lines nor the act's own totals: where, how much, what they say.
    Totals of a section or a page among the lines are left out: their lines are checked one by one."""
    for i, kind in table.kinds.items():
        if kind == "loose" or (kind == "section" and asks_for_money(figure_cell(table.rows[i], table.total))):
            pass
        elif kind != "part" or i < table.lines[-1]:
            continue
        words = (cell for cell in table.rows[i] if any(map(str.isalpha, cell)))
        yield i, table.amount(i), caption_key(" ".join(words))


def _refuse_doubtful(table: ActTable, file: str) -> None:
    """Figures that a person may see otherwise: Excel recalculates a formula when it opens the file."""
    header, rows = table.header, table.rows
    kinds = ("code", "name", "unit", "grade", "section", "position", "act_type", "ref_act")
    of_a_line = [
        table.qty,
        table.price,
        table.total,
        *(k for kind in kinds for k in header.columns(kind)[:1]),
    ]
    read = [*table.heading.cells, *((i, table.total) for i in {*table.totals.values(), *table.page_sums})]
    read += [(i, c) for i in table.lines for c in of_a_line]
    cells = [rows[i][c] for i, c in sorted(read) if c < len(rows[i])]
    doubtful = [cell for cell in cells if isinstance(cell, DoubtfulCell)]
    formulas = [cell.ref for cell in doubtful if cell.why == "formula"]
    if formulas:
        raise ValueError(
            f"KS-2 cells {_some(formulas)} in {file} hold Excel formulas: "
            f"save the sheet as values and load it again"
        )
    if doubtful:
        raise ValueError(
            f"KS-2 cells {_some([cell.ref for cell in doubtful])} in {file} show other digits than they "
            f"hold (a number format): save the sheet as values and load it again"
        )


def _some(names: Sequence[str]) -> str:
    return ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")


def _act_lines(table: ActTable, file: str) -> tuple[list[str], bool, str]:
    """The work lines as attributes, whether the act is a correction, and the act it corrects."""
    header = table.header
    kinds = ("code", "name", "unit", "grade", "section", "position", "act_type", "ref_act", "order")
    column = {kind: header.only(kind) for kind in kinds}
    numbers = _line_numbers(table)
    cites_by_order = order_cites_the_estimate(table.rows, header, table.lines)
    section, corrected = "", ""
    corrections: list[bool] = []
    negative: list[bool] = []
    lines: list[str] = []
    for i, kind in table.kinds.items():
        row = table.rows[i]
        if kind == "section":
            section = section_number(row) or section
        if kind != "line":
            continue
        text = {name: cell_at(row, k) for name, k in column.items()}
        qty = figure_cell(row, table.qty)
        negative.append(qty.startswith("-"))
        corrections.append(text["act_type"].upper() in _CORRECTION_WORDS)
        corrected = corrected or (text["ref_act"] if corrections[-1] else "")
        position = text["position"] or (text["order"] if cites_by_order else "")
        lines.append(
            xml_attributes(
                lineNo=str(numbers[i]),
                code=text["code"],
                section=(text["section"] or section) or None,
                # The work name lets the checker find a grade the form has no column for («бетон В25»).
                name=text["name"] or None,
                estimatePosition=position or None,
                unit=text["unit"],
                # No grade column means the act does not state a grade; an empty cell in one does.
                grade=text["grade"] if column["grade"] is not None else None,
                qty=qty,
                unitPrice=figure_cell(row, table.price),
                total=figure_cell(row, table.total),
            )
        )
    if (any(corrections) and not all(corrections)) or (any(negative) and not all(negative)):
        raise ValueError(f"KS-2 file {file} mixes STORNO/negative and regular lines in a single act")
    return lines, all(corrections), corrected


def _line_numbers(table: ActTable) -> dict[int, int]:
    """The number of each line, by row: the one the act prints («№ п/п»), so that a finding names the
    line a person sees; its place among the lines when the numbers do not tell the lines apart."""
    order = table.header.only("order")
    printed = [cell_at(table.rows[i], order).rstrip(".") for i in table.lines]
    if len(set(printed)) == len(printed) and all(re.fullmatch(r"[1-9][0-9]{0,8}", n) for n in printed):
        return {i: int(n) for i, n in zip(table.lines, printed, strict=True)}
    return {i: n for n, i in enumerate(table.lines, start=1)}
