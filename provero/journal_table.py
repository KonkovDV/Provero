"""The KS-6a journal laid out as a table: what was done of every work before the checked package.

The unified form (Goskomstat order No. 100) gives a work seven columns of the estimate and then the
volume done month by month, with a column for each year; a table kept by hand may have a month a
column, or one volume since the start. All of them come to one number a row.

- Years add up. A year is its own column or the sum of its quarters or months, whichever is larger: a
  journal in the middle of a year has the months filled and the year not yet.
- A volume since the start of the construction is taken when it is not less than the periods.
- The volume of the estimate is not work done, and the volume of one period is not all of it: a
  journal that says no more is refused, and so is one where two columns could be the volume.

A volume that is lost here lets the same work be paid for twice. So a row that has a volume and names
no work, and a hidden row with a volume, stop the file.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from provero.figures import MAX_FIGURE, ZERO
from provero.journal import JournalRow
from provero.spreadsheet import Sheet, row_number
from provero.table_layout import (
    MONTH,
    Caption,
    Header,
    cell_at,
    document_kinds,
    figure_cell,
    find_header,
    has_digits,
    is_column_number_row,
    is_of_the_estimate,
    is_signature_row,
    order_cites_the_estimate,
    row_total_kind,
    section_number,
)


def has_journal_columns(kinds: set[str]) -> bool:
    return "qty" in kinds and bool(kinds & {"code", "position", "name"})


_DAY = r"(?:\d{1,2}\.\d{1,2}\.(?:\d\d){1,2}|\d{4}-\d\d-\d\d)"
# What a volume column of a journal is of, by its caption; the first match decides.
_SPANS = tuple(
    (span, re.compile(pattern))
    for span, pattern in (
        ("", r"\bплан|\bостат|\bостал|\bотклонен|%|\bпроцент|\bкоэф|\bна (?:1 |одну )?ед(?:иниц|\.)"),
        ("before", r"\bранее|\bпредыдущ|\bпрошл|\bна начало|\bдо начала"),
        ("year to date", r"\bс начала (?:\d{4} )?г"),
        ("whole", r"\bс начала|\bнакоп|\bнараст"),
        ("on a day", rf"\bна {_DAY}|\bпо состоянию на\b"),
        ("month", rf"{MONTH}|\b{_DAY}|\b\d{{1,2}}\.\d{{4}}\b"),
        ("quarter", r"\bкварт|\b(?:[1-4]|i{1,3}|iv) кв\b(?!\.? ?м)"),
        ("year", r"\b(?:19|20)\d\d\b|\bгод"),
        ("act", r"\bакт"),
        ("period", r"\bпериод|\bмесяц|\bтекущ|\bотчетн"),
        ("whole", r"^(?:всего|итого)\b|\bвсего\b.*\bвыполнен|\bвыполнен.*\bвсего\b"),
        ("done", r"\bвыполнен|\bпринят|\bфакт"),
        ("plain", r""),
    )
)
# A caption that names only a time («2025 год», «С начала года», «Всего») heads a volume too: the
# volume of a year left out would let its works be paid for again.
_NAMES_A_TIME = frozenset(
    {"before", "year to date", "whole", "on a day", "month", "quarter", "year", "period"}
)
# Unless it speaks of money or says what the row is of: «Период», «Месяц».
_NO_VOLUME = re.compile(
    r"\bстоимост|\bсумм|\bцен|\bруб|^(?:отчетный |учетный )?(?:период|месяц|год|квартал|день)\D{0,20}$"
)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")


def _span(caption: Caption, kind: str) -> str:
    """What the volume of a column is of; «» for a column without a volume of work done."""
    if kind not in ("qty", "total", "") or not caption.full or is_of_the_estimate(caption):
        return ""
    span = next(name for name, pattern in _SPANS if pattern.search(caption.full))
    if kind != "qty" and (span not in _NAMES_A_TIME or _NO_VOLUME.search(caption.full)):
        return ""
    return span


@dataclass(frozen=True)
class Volumes:
    """The columns that make up the volume of a row."""

    whole: Sequence[int]  # since the start of the construction
    years: Sequence[Mapping[str, Sequence[int]]]  # of each year: its own columns, its quarters, its months
    parts: Sequence[int]  # periods that follow one another

    def of(self, volumes: Mapping[int, Decimal]) -> Decimal:
        """The volume of a row out of its cells; an empty cell is not in the mapping."""

        def total(columns: Iterable[int]) -> Decimal | None:
            stated = [volumes[k] for k in columns if k in volumes]
            return sum(stated, ZERO) if stated else None

        def largest(totals: Iterable[Decimal | None]) -> Decimal | None:
            return max((t for t in totals if t is not None), default=None)

        years = (largest(map(total, year.values())) for year in self.years)
        periods = [t for t in (total(self.parts), *years) if t is not None]
        since_the_start = (volumes.get(k) for k in self.whole)
        return largest((sum(periods, ZERO) if periods else None, *since_the_start)) or ZERO

    @functools.cached_property
    def columns(self) -> list[int]:
        by_year = [k for year in self.years for columns in year.values() for k in columns]
        return sorted({*self.whole, *self.parts, *by_year})


def _volume_columns(header: Header, hidden: frozenset[int], file: str) -> Volumes:
    """What each volume column of the journal is of, and how they add up."""
    captions = header.captions
    if all(is_of_the_estimate(captions[k]) for k in header.columns("qty")):
        raise ValueError(
            f"KS-6a journal {file} states only the quantity of the estimate, not the quantity done"
        )
    by_span: dict[str, list[int]] = {}
    for k, (caption, kind) in enumerate(zip(captions, header.kinds, strict=True)):
        span = _span(caption, kind)
        # A person collapses the months and leaves the year: what is hidden there still counts. A hidden
        # column that does not say what it is of does not.
        if span and not (k in hidden and span in ("done", "plain")):
            by_span.setdefault(span, []).append(k)

    def of(*spans: str) -> list[int]:
        return sorted(k for span in spans for k in by_span.get(span, ()))

    def shown(columns: Sequence[int]) -> str:
        return ", ".join(repr(captions[k].shown) for k in columns)

    def several(columns: Sequence[int]) -> ValueError:
        return ValueError(f"KS-6a journal {file} has several columns for the volume done: {shown(columns)}")

    months = of("month", "quarter", "year")
    timed = sorted(months + of("year to date"))
    for k in of("on a day"):  # before the months it is the volume they add to, after them the whole
        by_span.setdefault("before" if timed and k < timed[0] else "whole", []).append(k)
    before, single, done, plain = of("before"), of("act") or of("period"), of("done"), of("plain")
    whole = [*of("whole"), *done]
    if not whole and not timed and not before and len(single) < 2:
        if single and single == of("period"):
            raise ValueError(f"KS-6a journal {file} states only the volume of one period: {shown(single)}")
        whole, single = single or plain, []
        if not whole:
            raise ValueError(
                f"KS-6a journal {file} has no column of the volume done: {shown(header.columns('qty'))}"
            )
        if len(whole) > 1:
            raise several(whole)
        return Volumes(whole, (), ())
    if not whole and (unsure := sorted(plain + (single if months else []))):
        raise several(sorted({*unsure, *timed, *before, *single}))
    if len(done) > 1 and len(done) == len(whole) and not timed and not before and not single:
        raise several(done)
    return Volumes(whole, _years(header, by_span), before + ([] if timed else single))


def _years(header: Header, by_span: Mapping[str, Sequence[int]]) -> list[dict[str, list[int]]]:
    """The year, quarter and month columns, year by year. A month belongs to the year its caption names,
    else to the next year column on its right, else to the current year: the one that «с начала года»
    totals, or a year of its own."""
    to_date = sorted(by_span.get("year to date", ()))
    totals = sorted([*by_span.get("year", ()), *to_date])

    def year_of(k: int, closed_by: int | None) -> str:
        found = _YEAR.search(header.captions[k].full)
        if found or closed_by is None:
            return found.group() if found else ""
        return year_of(closed_by, None) or f"column {closed_by}"

    years: dict[str, dict[str, list[int]]] = {}
    for span in ("year", "year to date", "quarter", "month"):
        for k in sorted(by_span.get(span, ())):
            closed_by = k if span.startswith("year") else next((t for t in totals if t > k), None)
            if closed_by is None and to_date:
                closed_by = to_date[-1]
            years.setdefault(year_of(k, closed_by), {}).setdefault(span, []).append(k)
    return list(years.values())


# The fields of a row that name its work.
_OF_A_WORK = ("code", "name", "unit", "position", "section")


@dataclass(frozen=True)
class JournalTable:
    """The table of a KS-6a journal: its rows, its header and the columns of its volumes."""

    rows: Sheet
    header: Header
    volumes: Volumes

    @functools.cached_property
    def works(self) -> frozenset[int]:
        """The rows with a volume that are not the form's own: a total, a header printed again, the
        signatures."""
        return frozenset(
            i for i in range(self.header.last + 1, len(self.rows)) if self._is_work(self.rows[i])
        )

    def _is_work(self, row: Sequence[str]) -> bool:
        stated = [text for k in self.volumes.columns if (text := self.volume(row, k))]
        if not stated or is_column_number_row(row) or self.header.is_repeated_by(row):
            return False
        return row_total_kind(row) is None and (any(map(has_digits, stated)) or not is_signature_row(row))

    @functools.cached_property
    def columns_of_a_work(self) -> dict[str, int]:
        """Where a row names its work: the columns of the fields it has."""
        found = {kind: k for kind in _OF_A_WORK if (k := self.header.only(kind)) is not None}
        order = self.header.only("order")
        if order is not None and order_cites_the_estimate(self.rows, self.header, sorted(self.works)):
            found["position"] = order
        return found

    @staticmethod
    def volume(row: Sequence[str], column: int) -> str:
        """The text of a volume cell; «95 %» of the overheads is no volume."""
        text = figure_cell(row, column)
        return "" if "%" in text else text


def find_journal_table(sheets: Iterable[Sheet], file: str) -> JournalTable:
    """The one table of a KS-6a journal among the sheets of a file, read with its hidden rows."""
    found = [(sheet, header) for sheet in sheets if (header := find_header(sheet, has_journal_columns))]
    if not found:
        raise ValueError(f"Could not locate KS-6a columns (Код, Накопленный объём) in {file}")
    called = [document_kinds(sheet, header) for sheet, header in found]
    journals = [table for table, kinds in zip(found, called, strict=True) if not kinds or "journal" in kinds]
    if not journals:
        raise ValueError(f"{file} is not a KS-6a journal: it calls itself {', '.join(sorted(called[0]))}")
    if len(journals) > 1:
        raise ValueError(
            f"{file} has {len(journals)} sheets with a KS-6a table: save the whole journal as one sheet"
        )
    sheet, header = journals[0]
    table = JournalTable(sheet, header, _volume_columns(header, sheet.hidden_columns, file))
    unseen = sorted({row_number(sheet, i) for i in table.works} & sheet.hidden_rows)
    if unseen:
        raise ValueError(
            f"KS-6a journal {file} has hidden rows with volumes ({_ranges(unseen)}): show or delete them"
        )
    return table


def journal_rows(table: JournalTable, file: str) -> list[JournalRow]:
    """The rows of a journal: each work with its volume, in the unit the row states."""
    volumes, column = table.volumes, table.columns_of_a_work
    rows: list[JournalRow] = []
    section = ""
    for i in range(table.header.last + 1, len(table.rows)):
        row = table.rows[i]
        if i not in table.works:
            if "section" not in column and not cell_at(row, column.get("unit")):
                section = section_number(row) or section
            continue
        text = {kind: cell_at(row, column.get(kind)) for kind in _OF_A_WORK}
        work = text["code"] or text["position"] or text["name"]
        if not work:
            raise ValueError(
                f"KS-6a journal {file}, row {row_number(table.rows, i)}: a volume of no named work"
            )
        qty = volumes.of(
            {k: _quantity(cell, work) for k in volumes.columns if (cell := table.volume(row, k))}
        )
        if qty < ZERO:
            raise ValueError(f"Negative or non-finite KS-6a quantity for {work!r}: {qty}")
        rows.append(JournalRow(**{**text, "section": text["section"] or section}, qty=qty))
    return rows


def _quantity(raw: str, work: str) -> Decimal:
    try:
        value = Decimal(raw.replace("\u00a0", "").replace(" ", "").replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid KS-6a quantity for {work!r}: {raw!r}") from exc
    if not value.is_finite():
        raise ValueError(f"Negative or non-finite KS-6a quantity for {work!r}: {value}")
    if abs(value) >= MAX_FIGURE:
        raise ValueError(f"Value out of range for KS-6a quantity of {work!r}: {raw!r}")
    return value


def _ranges(numbers: Sequence[int]) -> str:
    """Row numbers for a message: «12-18, 25»."""
    spans: list[list[int]] = []
    for n in numbers:
        if spans and n == spans[-1][1] + 1:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    shown = [f"{a}" if a == b else f"{a}-{b}" for a, b in spans[:8]]
    return ", ".join(shown) + (f" and {len(spans) - 8} more" if len(spans) > 8 else "")
