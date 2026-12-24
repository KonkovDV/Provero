"""The KS-6a journal laid out as a table: what was done of every work before the checked package.

The unified form (Goskomstat order No. 100) gives a work seven columns of the estimate and then the
volume done month by month, with a column for each year; a table kept by hand may have a column for a
month, a quarter or an act, «ранее» beside «за отчётный период», a volume up to a day, or one volume
since the start. All of them come to one number a row.

- Each volume column has a time (`provero.periods`). A column is worth its own figure or the sum of the
  columns inside it, whichever is larger: the months of a year may be filled and the year not yet. What
  no other column holds adds up.
- Two columns whose captions leave it open whether one volume is inside the other stop the file by their
  names, unless a third one that holds them both states the volume of the row.
- «Выполнено» that names no time is the whole when it stands alone or comes to what the others say.
- The volume of the estimate is not work done, and the volume of one period is not all of it: a journal
  that says no more is refused.
- A journal goes on month by month, and by the time an act is checked it may hold the volumes of that act.
  Then the caller names the day before which the volumes count.

A volume that is lost here lets the same work be paid for twice. So nothing is passed over in silence: a
row that has a volume and names no work, a hidden row with a volume, a column of figures whose caption
says nothing, a second table and a sheet that goes on with the journal all stop the file.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from provero.act import ParsedKS2Act
from provero.figures import MAX_FIGURE, ZERO
from provero.journal import JournalRow
from provero.journal_volumes import DONE, PLAIN, Cut, DoubtError, Stated, Volumes, host_of
from provero.keys import act_key, code_key
from provero.order import first_to_begin
from provero.periods import (
    BEFORE,
    PART,
    PAST,
    PERIOD,
    SINCE,
    SPAN,
    UNTIL,
    WHOLE,
    Period,
    is_a_part_of_another,
    names_a_place,
    period_of,
)
from provero.spreadsheet import Sheet, column_letters, row_number
from provero.table_layout import (
    Caption,
    Header,
    caption_key,
    cell_at,
    column_kinds,
    document_kinds,
    figure_cell,
    find_header,
    has_digits,
    is_caption_row,
    is_figure,
    is_signature_row,
    is_text_of_the_estimate,
    order_cites_the_estimate,
    row_total_kind,
    section_number,
    with_rows_below,
)
from provero.unit_normalizer import common_base, parse_unit


def has_journal_columns(kinds: set[str]) -> bool:
    return "qty" in kinds and bool(kinds & {"code", "position", "name"})


# ---- The time of each column ---------------------------------------------------------------------------

# A plan, a remainder, a share: no volume of work done, whatever else the caption says.
_NOT_DONE = re.compile(
    r"\bплан|\bостат|\bостал|\bотклонен|%|\bпроцент(?!овк)|\bкоэф|\bиндекс|\bна (?:1 |одну )?ед(?:иниц|\.)"
    r"|\bподлежащ|\bнеобходим|\bпотребн|\bрасход|\bнорм"
)
_WORK_DONE = re.compile(r"\bвыполнен|\bпринят|\bфакт|\bзакрыт|\bсдан|\bпредъявлен|\bосвоен")
_VOLUME = re.compile(r"\bоб[ъь]?ем|\bколич|\bк(?:ол)?во\b|\bнакоп")
_MONEY = re.compile(r"\bстоимост|\bсумм|\bцен|\bруб|\bндс\b")
# «Период», «Месяц»: the row says when, the column holds no volume.
_ONLY_A_TIME = re.compile(r"(?:отчетный |учетный )?(?:период|месяц|год|квартал|день)\D{0,20}")
# Columns that describe a work and may hold figures. A number in the caption («Корпус 2») would make it
# the volume of that place; the number of a form («№ КС-2») does not.
_ATTRIBUTE = re.compile(
    r"\bпримечан|\bкомментар|\bзамечан|\bдоговор|\bконтракт|\bакт|\bформ|\bномер|\bn\b|\bкод|\bокеи\b|\bдат[аы]"
    r"|\bдень|\bдни|\bдней|\bэтаж|\bкорпус|\bсекци|\bзахватк|\bос[ьи]\b|\bотметк|\bмасс|\bвес\b|\bдлин|\bширин"
    r"|\bвысот|\bтолщин|\bглубин|\bдиаметр|\bплощад|\bсечени|\bтрудо|\bчел|\bмаш|\bбригад|\bучаст|\bисполнит"
    r"|\bподрядч|\bзаказч|\bответств|\bчертеж|\bлист|\bid\b|\bартикул|\bноменклат|\bстатус|\bподпис|\bфио\b"
    r"|\bпериод|\bмесяц|\bгод\b|\bквартал|\bнедел|\bзапис"
)
_FORM = re.compile(r"\bкс ?-? ?\d+а?\b|\bф(?:орма)?\.? ?(?:n ?)?\d+")


def _time_of(caption: Caption, kind: str, priced: bool = False) -> Period | None:
    """The time of a column with a volume of work done; None for a column of anything else. In a table with
    a column of prices a bare «Всего» is money."""
    text = caption.full
    if kind not in ("qty", "total", "") or not text or _NOT_DONE.search(text):
        return None
    levels = [caption_key(part) for part in caption.parts]
    if _is_of_the_estimate(levels):
        return None
    if kind != "qty" and (_MONEY.search(text) or _ONLY_A_TIME.fullmatch(text)):
        return None
    if priced and kind == "total" and not (_WORK_DONE.search(text) or _VOLUME.search(text)):
        return None
    period = period_of(caption.parts)
    if not kind and period is not None and (_speaks_of_a_contract(text) or names_a_place(caption.parts)):
        return None
    if period is None and (kind == "qty" or _WORK_DONE.search(caption.own)):
        return Period(DONE if any(map(_WORK_DONE.search, levels)) else PLAIN)
    return period


def _is_of_the_estimate(levels: Sequence[str]) -> bool:
    """Whether the volume is the one of the estimate: the lowest caption that says either decides, and
    «Выполнено по договору» is work done."""
    for text in reversed(levels):
        if _WORK_DONE.search(text):
            return False
        if is_text_of_the_estimate(text):
            return True
    return False


def _speaks_of_a_contract(text: str) -> bool:
    return re.search(r"\bдоговор|\bконтракт|\bприложен|\bчертеж|\bлист", text) is not None


def _with_years(times: Mapping[int, Period]) -> tuple[dict[int, Period], dict[int, frozenset[int]]]:
    """The same times with a year given to the months and quarters that name none, and a day to «ранее».

    The columns run from left to right in time. A month without a year goes on from what stands before it
    («декабрь 2025», then «январь»), or gets the year from what stands after it («ноябрь», «декабрь»,
    «2025 год»). A month after a year that has no months of its own stays without one: it may be a part of
    that year or come after it. «С начала года» after some months ends with the last of them.

    The last months of a year before a column of a year are a guess: «декабрь | 2025 год» may be the month
    the works began and all of the next year. Such years come back too, each with the columns it dated: the
    figures of a row settle it.
    """
    dated = dict(times)
    guessed: dict[int, frozenset[int]] = {}
    waiting: list[int] = []  # the columns without a year since the last one that has it
    month: int | None = None  # the column of the last month or quarter
    closing: Period | None = None  # the day of «на 01.02.2026» or of a year's total that stands after it

    def settle(until: date) -> None:
        """Give the waiting columns the latest years in which the last month begins before a day."""
        if waiting:
            final = dated[waiting[-1] if month is None else month]
            shift = until.year - final.start.year - (final.in_year(until.year).start >= until)
            for k in waiting:
                dated[k] = dated[k].in_year(dated[k].start.year + shift)
            waiting.clear()

    def settle_in(column: int, year: int) -> None:
        """The same for the months before a year: a guess when they are the last of it and not all of it."""
        columns = frozenset(waiting)
        settle(date(year + 1, 1, 1))
        given = [dated[k] for k in columns if times[k].kind == SPAN]  # «с начала года» is no month
        if any(time.end == date(year + 1, 1, 1) for time in given) and all(
            time.start != date(year, 1, 1) for time in given
        ):
            before = max((k for k in times if k < min(columns)), default=min(columns))
            guessed[column] = columns | {before} if times[before].kind in (BEFORE, PAST) else columns

    for k, time in sorted(times.items()):
        before = closing or (None if month is None else dated[month])
        if time.kind == SPAN and not time.is_of_years:
            host = host_of(k, times) if time.inside else None
            if time.dated:
                settle(time.end if before is not None and time.days > before.days else time.start)
            elif host is not None and dated[host].dated and (year := dated[host].year):
                time = time.in_year(year)
            elif before is not None:
                time = before.followed_by(time)
            dated[k], month, closing = time, k, None
        elif time.kind == SINCE:
            if time.dated:
                settle_in(k, time.start.year)
            if month is not None and closing is None and (not time.dated or time.year == dated[month].year):
                time = Period(SPAN, date(dated[month].start.year, 1, 1), dated[month].end, total=True)
            elif closing is not None and not time.dated:
                time = Period(SINCE, date(closing.end.year, 1, 1))
            dated[k] = time
        elif time.kind == UNTIL and time.dated:
            settle(time.end)
            closing = Period(SPAN, time.end - timedelta(days=1), time.end)
        elif time.kind == SPAN and time.year is not None:
            closes = bool(waiting) or (month is not None and dated[month].start.year == time.year)
            next_year = date(time.year + 1, 1, 1)
            settle_in(k, time.year)
            month, closing = None, Period(SPAN, next_year, next_year) if closes else None
        if dated[k].kind in (SPAN, SINCE) and not dated[k].dated:
            waiting.append(k)
    return _with_the_day_of_before(dated), guessed


def _with_the_day_of_before(times: Mapping[int, Period]) -> dict[int, Period]:
    """«Ранее» beside months ends where the first of them begins, «в прошлые годы» with the year before."""
    dated = dict(times)
    for k, time in times.items():
        if time.kind in (BEFORE, PAST):
            after = next((times[other] for other in sorted(times) if other > k), None)
            if after is not None and after.kind == SPAN:
                start = after.start if time.kind == BEFORE else date(after.start.year, 1, 1)
                dated[k] = Period(UNTIL, end=start)
    return dated


# ---- The columns of the volumes ---------------------------------------------------------------------------


def _volume_columns(header: Header, hidden: frozenset[int], file: str) -> Volumes:
    """The volume columns of a journal with their times, or the input error that says what they lack."""
    captions = header.captions
    shown = {k: caption.shown for k, caption in enumerate(captions)}

    def names(columns: Iterable[int]) -> str:
        return ", ".join(repr(shown[k]) for k in sorted(columns))

    priced = "price" in header.kinds
    times = {
        k: time
        for k, (caption, kind) in enumerate(zip(captions, header.kinds, strict=True))
        # A person collapses the months and leaves the year: what is hidden there still counts. A hidden
        # column that does not say what it is of does not.
        if (time := _time_of(caption, kind, priced)) and not (k in hidden and time.kind == PLAIN)
    }
    for k, time in times.items():
        host = host_of(k, times) if time.inside else None
        if host is not None and times[host].kind in (DONE, PLAIN):  # «Выполнено», «в том числе январь»
            times[host] = Period(WHOLE)
    kinds = {time.kind for time in times.values()}
    if not times:
        quantities = header.columns("qty")
        if all(_is_of_the_estimate([caption_key(part) for part in captions[k].parts]) for k in quantities):
            raise ValueError(
                f"KS-6a journal {file} states only the quantity of the estimate, not the quantity done"
            )
        raise ValueError(f"KS-6a journal {file} has no column of the volume done: {names(quantities)}")
    if kinds & {WHOLE, DONE}:
        times = {k: time for k, time in times.items() if time.kind != PLAIN}
    unnamed = [k for k, time in times.items() if time.kind in (DONE, PLAIN)]
    if len(unnamed) > 1 and (kinds <= {DONE, PLAIN} or DONE in kinds):
        raise ValueError(f"KS-6a journal {file} has several columns for the volume done: {names(unnamed)}")
    if kinds <= {DONE, PLAIN}:
        return Volumes({k: Period(DONE) for k in unnamed}, shown)
    timed = [time for time in times.values() if time.kind != PLAIN]
    one_part = len(timed) == 1 and timed[0].kind == PART and timed[0].number != "1"
    if one_part or all(time.kind == PERIOD for time in timed):
        raise ValueError(f"KS-6a journal {file} states only the volume of one period: {names(times)}")
    dated, guessed = _with_years(times)
    return Volumes(dated, shown, guessed)


# ---- The table ---------------------------------------------------------------------------------------------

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
        if not stated or self.header.is_numbered_by(row) or self.header.is_repeated_by(row):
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

    def states_the_whole(self, row: Sequence[str]) -> bool:
        return any(has_digits(self.volume(row, k)) for k in self.volumes.whole)

    @staticmethod
    def volume(row: Sequence[str], column: int) -> str:
        """The text of a volume cell; «95 %» of the overheads is no volume."""
        text = figure_cell(row, column)
        return "" if "%" in text else text


def find_journal_table(sheets: Iterable[Sheet], file: str) -> JournalTable:
    """The one table of a KS-6a journal among the sheets of a file, read with its hidden rows and sheets."""
    book = list(sheets)
    found = [(sheet, header) for sheet in book if (header := find_header(sheet, has_journal_columns))]
    if not found:
        raise ValueError(f"Could not locate KS-6a columns (Код, Накопленный объём) in {file}")
    called = [document_kinds(sheet, header) for sheet, header in found]
    journals = [table for table, kinds in zip(found, called, strict=True) if not kinds or "journal" in kinds]
    if not journals:
        raise ValueError(f"{file} is not a KS-6a journal: it calls itself {', '.join(sorted(called[0]))}")
    if len(journals) > 1:
        raise _several_sheets([sheet for sheet, _ in journals], file)
    sheet, header = journals[0]
    header = with_rows_below(sheet, header, _splits_a_volume)
    table = JournalTable(sheet, header, _volume_columns(header, sheet.hidden_columns, file))
    unseen = sorted({row_number(sheet, i) for i in table.works} & sheet.hidden_rows)
    if unseen:
        raise ValueError(
            f"KS-6a journal {file} has hidden rows with volumes ({_ranges(unseen)}): show or delete them"
        )
    _refuse_another_table(table, file)
    _refuse_unread_columns(table, file)
    others = [other for other in book if all(other is not sheet for sheet, _ in found)]
    if more := [other for other in others if _goes_on_with(table, other)]:
        raise _several_sheets([sheet, *more], file)
    return table


# Groups that number their columns: «Выполнено по актам КС-2 №», «По месяцам».
_ASKS_FOR_NUMBERS = re.compile(
    r"(?:\bn|\bномер\w*|\bакт\w*|\bкс ?-? ?2|\bпроцентовк\w*|\bмесяц\w*|\bнедел\w*|\bэтап\w*|\bпериод\w*)$"
)
_A_NUMBER = re.compile(r"(?:№ ?|N ?)?\d{1,4}")


def _splits_a_volume(caption: Caption, kind: str) -> bool:
    """Whether the lowest caption of a column tells one of the volumes over it from the others: «2025 год»
    or «Акт № 1» under «Выполнено», 1 under «По актам КС-2 №»."""
    own = caption.parts[-1]
    if kind not in ("qty", "total", "") or not caption.group:
        return False
    if period_of([own]) is not None:
        return True
    return _A_NUMBER.fullmatch(own) is not None and _ASKS_FOR_NUMBERS.search(caption.group) is not None


def _several_sheets(sheets: Sequence[Sheet], file: str) -> ValueError:
    names = ", ".join(f"{sheet.name!r}{' (hidden)' if sheet.hidden else ''}" for sheet in sheets)
    return ValueError(
        f"{file} has {len(sheets)} sheets with a KS-6a table ({names}): save the whole journal as one sheet"
    )


def _refuse_another_table(table: JournalTable, file: str) -> None:
    """A second table under the first with a header of its own: its volumes would be read by the columns of
    the first one, or not at all."""
    for i in range(table.header.last + 1, len(table.rows)):
        row = table.rows[i]
        if not is_caption_row(row):  # a work has figures
            continue
        texts = [caption_key(cell) for cell in row if cell.strip()]
        if has_journal_columns(column_kinds(texts)) and not table.header.is_repeated_by(row):
            raise ValueError(
                f"KS-6a journal {file}, row {row_number(table.rows, i)} begins another table: "
                f"save the whole journal as one table"
            )


def _refuse_unread_columns(table: JournalTable, file: str) -> None:
    """Figures under a caption that does not say what they are: they may be the volume of some time. A row
    that states the volume since the start has nothing to add to it."""
    header, hidden = table.header, table.rows.hidden_columns
    works = [i for i in sorted(table.works) if not table.states_the_whole(table.rows[i])]
    width = max((len(table.rows[i]) for i in works), default=0)
    for k in range(width):
        if k in hidden or (k < len(header.captions) and _says_what_it_is(header, k)):
            continue
        figures = [text for i in works if is_figure(text := cell_at(table.rows[i], k))]
        if not figures or _count_the_rows(figures):
            continue
        letters = column_letters(k)
        caption = header.captions[k].shown if k < len(header.captions) else ""
        if not caption:
            raise ValueError(f"KS-6a journal {file}: column {letters} holds figures and has no caption")
        raise ValueError(
            f"KS-6a journal {file}: column {letters} ({caption!r}) holds figures and its caption does not "
            f"say what they are"
        )


def _says_what_it_is(header: Header, column: int) -> bool:
    caption, kind = header.captions[column], header.kinds[column]
    if kind or _time_of(caption, kind) is not None:
        return True
    text = caption.full
    if _NOT_DONE.search(text) or _MONEY.search(text) or is_text_of_the_estimate(text):
        return True
    if is_a_part_of_another(caption.parts):
        return True
    return _ATTRIBUTE.search(text) is not None and not has_digits(_FORM.sub("", caption.own))


def _count_the_rows(figures: Sequence[str]) -> bool:
    """Whether the figures number the rows: 1, 2, 3 ..."""
    if not all(text.isdigit() for text in figures):
        return False
    numbers = [int(text) for text in figures]
    return len(numbers) > 1 and all(b in (a + 1, 1) for a, b in zip(numbers, numbers[1:], strict=False))


def _goes_on_with(table: JournalTable, other: Sheet) -> bool:
    """Whether another sheet of the workbook has more of the journal: volumes under a header that lacks a
    column of quantities («Шифр», «2025 год»), or rows that go on without a header."""
    header = find_header(other, lambda kinds: len(kinds - {""}) > 1)
    if header is not None:
        works = {"code", "position", "name"} & set(header.kinds)
        times = [_time_of(c, kind) for c, kind in zip(header.captions, header.kinds, strict=True)]
        called = document_kinds(other, header)
        return bool(works) and any(times) and (not called or "journal" in called)
    code, name = table.header.only("code"), table.header.only("name")
    column = code if code is not None else name
    known = {code_key(cell_at(table.rows[i], column)) for i in table.works} - {""}
    return any(
        code_key(cell_at(row, column)) in known or _RATE.match(cell_at(row, code))
        for row in other
        if any(is_figure(table.volume(row, k)) for k in table.volumes.columns)
    )


# «ГЭСН06-01-001-01», «08.4.03.03-0033».
_RATE = re.compile(r"\D{0,8}\d\d(?:-\d\d-\d{3}-\d\d|\.\d+\.\d\d\.\d\d-\d{4})")


# ---- The rows ----------------------------------------------------------------------------------------------


def journal_rows(
    table: JournalTable, file: str, *, before: date | None = None, acts: Sequence[ParsedKS2Act] = ()
) -> list[JournalRow]:
    """The rows of a journal: each work with its volume, in the unit the row or the caption states.

    `before` leaves out what was done on that day and after it. Without it a journal that may have the
    volumes of `acts`, the ones under check, is refused: they would count twice."""
    volumes, of_the_caption = table.volumes, _unit_of_the_captions(table, file)
    works = list(_works(table, file))
    read = [stated for _, _, stated in works]
    done = volumes.of if before is None else Cut(volumes, before, read).of
    rows: list[JournalRow] = []
    for where, text, stated in works:
        try:
            qty = done(stated)
        except DoubtError as doubt:
            raise ValueError(f"{where}: {doubt}") from None
        if qty < ZERO:
            raise ValueError(f"Negative or non-finite KS-6a quantity for {_work(text)!r}: {qty}")
        if before and not qty:  # the work began on that day or after it
            continue
        if of_the_caption:
            if text["unit"] and not _is_one_unit(text["unit"], of_the_caption):
                raise ValueError(
                    f"{where} counts in {text['unit']!r} and the caption of the volume in {of_the_caption!r}"
                )
            text["unit"] = of_the_caption
        rows.append(JournalRow(**text, qty=qty))
    if before is None:
        _refuse_volumes_of_the_acts(table, read, acts, file)
    else:
        _refuse_lost_volumes(table, read, before, acts, file)
    return rows


def _works(table: JournalTable, file: str) -> Iterator[tuple[str, dict[str, str], dict[int, Decimal]]]:
    """Each row with a volume: its place for a message, the fields that name the work, and its figures by
    column. A row takes its section from the heading above unless a column gives it."""
    column, section = table.columns_of_a_work, ""
    for i in range(table.header.last + 1, len(table.rows)):
        row = table.rows[i]
        if i not in table.works:
            if "section" not in column and not cell_at(row, column.get("unit")):
                section = section_number(row) or section
            continue
        where = f"KS-6a journal {file}, row {row_number(table.rows, i)}"
        text = {kind: cell_at(row, column.get(kind)) for kind in _OF_A_WORK}
        work = _work(text)
        if not work:
            raise ValueError(f"{where}: a volume of no named work")
        cells = {k: cell for k in table.volumes.columns if (cell := table.volume(row, k))}
        text["section"] = text["section"] or section
        yield where, text, {k: _quantity(cell, work) for k, cell in cells.items()}


def _work(text: Mapping[str, str]) -> str:
    """How a message names the work of a row."""
    return text["code"] or text["position"] or text["name"]


# «Акт № 7», «КС-2 № 7», «Процентовка 7»: the number in the caption is that of an act.
_OF_AN_ACT = re.compile(r"\bакт|\bкс ?-? ?2|\bпроцентовк")


def _refuse_volumes_of_the_acts(
    table: JournalTable, read: Sequence[Stated], acts: Sequence[ParsedKS2Act], file: str
) -> None:
    """The acts are drawn up from the journal, so it may hold what they bill, and then the same work would
    count as done before and as billed now. The captions tell it by the month or by the number of the act."""
    volumes, first = table.volumes, first_to_begin(acts)
    begun = first.works_since if first else None
    if first and begun:
        cut = Cut(volumes, begun, read)
        if later := sorted(set().union(*map(cut.beyond, read))):
            # A period from the 26th of one month to the 25th of the next: the journal divides by months.
            opens = (
                begun if begun.day == 1 else min((volumes.times[k].start for k in cut.later), default=begun)
            )
            raise ValueError(
                f"KS-6a journal {file} goes on into the time of the acts under check: "
                f"{_some(volumes, later)}, and the works of act {first.act_id!r} begin on {begun}. Add "
                f"--ks6a-before {_month_or_day(opens)} to count only what was done earlier, or --ks6a-before "
                f"{_month_or_day(cut.after(later))} when these acts are not in the journal yet"
            )
    numbers = {act_key(act.act_id): act.act_id for act in acts}
    months = {day.month: act for act in reversed(acts) for day in (act.act_date, act.works_since) if day}
    no_year = volumes.without_a_year(read)
    for k in sorted({k for stated in read for k, qty in stated.items() if qty}):
        time, shown = volumes.times[k], volumes.shown[k]
        act_id = numbers.get(act_key(time.number)) if time.number else None
        if act_id and _OF_AN_ACT.search(table.header.captions[k].full):
            raise ValueError(
                f"KS-6a journal {file} has the volumes of act {act_id!r}, which is under check, in the column "
                f"{shown!r}: leave out the columns of the acts under check"
            )
        if k in no_year and time.kind == SPAN and (act := months.get(time.start.month)):
            raise ValueError(
                f"KS-6a journal {file}: the caption {shown!r} names no year, and the works of act "
                f"{act.act_id!r} begin on {act.works_since}: write the year into the captions of the months"
            )


def _refuse_lost_volumes(
    table: JournalTable, read: Sequence[Stated], before: date, acts: Sequence[ParsedKS2Act], file: str
) -> None:
    """Work done after the day of --ks6a-before and before the works of the acts under check would be
    neither among the earlier volumes nor in an act: a slip in the month would let it be paid for twice."""
    volumes, first = table.volumes, first_to_begin(acts)
    begun = first.works_since if first else None
    if first is None or begun is None or begun <= before:
        return
    after = [k for k in sorted(Cut(volumes, before, read).later) if volumes.times[k].start < begun]
    if lost := [k for k in after if any(stated.get(k) for stated in read)]:
        raise ValueError(
            f"KS-6a journal {file} has volumes later than --ks6a-before {_month_or_day(before)} and earlier "
            f"than the acts under check: {_some(volumes, lost)}, and the works of act {first.act_id!r} begin "
            f"on {begun}. Give --ks6a-before {_month_or_day(begun)}, or add the acts of that time"
        )


def _some(volumes: Volumes, columns: Sequence[int]) -> str:
    return ", ".join(repr(volumes.shown[k]) for k in columns[:4]) + ", ..." * (len(columns) > 4)


def _month_or_day(day: date) -> str:
    return f"{day:%Y-%m}" if day.day == 1 else day.isoformat()


# «Выполнено, 100 м3», «Объём (м2)», «Принято в тоннах», «Выполнено м3».
_UNIT_PLACES = (
    re.compile(r"\((?:в )?([^()]{1,30})\)\s*$"),
    re.compile(r"(?:,|\bв\b)\s*([^,()]{1,30})$"),
    re.compile(
        r"(?:^|\s)((?:\d[\d ]*)?(?:тыс\.? ?)?(?:м[23³²]|куб\.? ?м|кв\.? ?м|пог\.? ?м|п\.? ?м|шт|тн|кг)\.?)$"
    ),
)
_NO_UNIT = re.compile(r"т\.? ?ч|ед\b|%", re.IGNORECASE)
_MANY = re.compile(r"\d|тыс", re.IGNORECASE)


def _unit_in(caption: Caption) -> str:
    """The unit that a caption gives its column, the lowest one first; "" when it gives none."""
    for part in reversed(caption.parts):
        for place in _UNIT_PLACES:
            found = place.search(part)
            if found and not _NO_UNIT.match(found[1].strip()) and _is_a_unit(found[1]):
                return found[1].strip()
    return ""


def _is_a_unit(text: str) -> bool:
    try:
        return not parse_unit(text).dimension.startswith("RAW")
    except ValueError:
        return False


def _is_one_unit(one: str, other: str) -> bool:
    sizes = common_base(one, other)
    return sizes is not None and sizes[0] == sizes[1]


def _unit_of_the_captions(table: JournalTable, file: str) -> str:
    """The unit that the captions of the volumes state, "" when they state none. A caption without one goes
    along with «м3» beside it, not with «100 м3»."""
    units = {k: _unit_in(table.header.captions[k]) for k in table.volumes.columns}
    first = next(((k, unit) for k, unit in units.items() if unit), None)
    if first is None:
        return ""
    many = _MANY.match(first[1]) is not None
    for k, unit in units.items():
        if not (_is_one_unit(unit, first[1]) if unit else not many):
            shown = [table.header.captions[c].shown for c in (first[0], k)]
            raise ValueError(
                f"KS-6a journal {file} counts the volumes in several units: {shown[0]!r}, {shown[1]!r}"
            )
    return first[1]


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
