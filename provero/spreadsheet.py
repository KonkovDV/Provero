"""An .xlsx, CSV or TSV file as rows of text, the way a person sees them. Standard library only.

What the rows mean (an act, a journal, an estimate) is the business of `provero.table_layout` and of
the modules that use it. This one answers for two things: a file from outside cannot harm the machine,
and the program reads the same figures that the screen and the print show.

- A workbook is unpacked as a stream under a cap on the bytes that really come out: the sizes a ZIP
  states about itself are not trusted. Rows, columns and archive entries have caps of their own.
- DOCTYPE and ENTITY are refused in every XML part.
- What a person does not see is not read: hidden sheets, rows and columns, and values left under a
  merged cell, which shows only its first one. A workbook that says two things about one place (two
  parts of one name, two rows of one number, two cells of one address, merged cells one over
  another) is refused: Excel shows one of them, and the check could read the other. A reader that must
  not miss a hidden row (the journal) asks for them, and each table says which of its rows are hidden.
- A number is read with the fifteen digits Excel keeps, so 36.9 stored as 36.900000000000006 is 36.9.
- A day number under a date format is the date it shows: 46053 is 2026-01-31, or «январь 2026» where
  the format shows no day.
- A cell whose figure on the screen may differ from the one in the file is marked (`DoubtfulCell`):
  Excel recalculates a formula on opening, and a number format may print digits of its own. A formula
  without a saved value is refused.
"""

from __future__ import annotations

import io
import itertools
import posixpath
import re
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Context, Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from provero.strict_xml import MAX_XML_DEPTH, xml_depth_exceeds

if TYPE_CHECKING:
    import zipfile

# csv, zipfile and zlib are imported where a table is read: an act in XML, the usual case from 1C,
# does not load them.

Rows = Sequence[list[str]]

MAX_TABULAR_BYTES = 15 * 1024 * 1024  # 15 MiB compressed file size cap
MAX_XLSX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024  # 25 MiB actual streamed byte cap
MAX_XLSX_ENTRIES = 200
MAX_ROWS = 50_000
MAX_COLS = 256
_STREAM_CHUNK_BYTES = 64 * 1024


class SheetRow(list[str]):
    """A row of a table that remembers its number in the file: hidden and empty rows are left out, and
    a message has to name the row a person will find."""

    number: int = 0


class Sheet(list[SheetRow]):
    """The rows of one table, with its name in the workbook and what of it a person does not see: the
    sheet itself, row numbers of the file and columns from 0. They say so only where hidden cells were
    asked for."""

    name: str = ""
    hidden: bool = False
    hidden_rows: frozenset[int] = frozenset()
    hidden_columns: frozenset[int] = frozenset()


def row_number(rows: Rows, index: int) -> int:
    """The number of a row for a message, as the file counts its rows (from 1)."""
    return getattr(rows[index], "number", 0) or index + 1


def column_letters(index: int) -> str:
    """The name of a column as Excel shows it: 0 is «A», 26 is «AA»."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


class DoubtfulCell(str):
    """The value of a cell that may show another figure than the file holds, with the cell's address
    («H12») and the reason: it is a «formula», or its number «format» prints other digits.

    An act is checked only on figures that a person sees as they are.
    """

    ref: str
    why: str

    def __new__(cls, value: str, ref: str, why: str = "formula") -> DoubtfulCell:
        cell = super().__new__(cls, value)
        cell.ref = ref
        cell.why = why
        return cell


def values_only(sheet: Sheet) -> Sheet:
    """The same rows with the values of their cells alone, as a copy of the sheet «as values» has them."""
    copy = Sheet()
    for row in sheet:
        copy.append(SheetRow(map(str, row)))
        copy[-1].number = row.number
    copy.name, copy.hidden = sheet.name, sheet.hidden
    copy.hidden_rows, copy.hidden_columns = sheet.hidden_rows, sheet.hidden_columns
    return copy


# ---- CSV and TSV -----------------------------------------------------------------------------------------


def decode_table(raw: bytes) -> str:
    """Decode UTF-8 (with or without BOM) or Windows-1251 (standard 1C CSV export encoding)."""
    if len(raw) > MAX_TABULAR_BYTES:
        raise ValueError(f"Tabular file exceeds size limit ({MAX_TABULAR_BYTES} bytes)")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unable to decode CSV/TSV file as UTF-8 or Windows-1251")


# «sep=;» in the first line of a CSV file tells Excel its separator and is not shown.
_SEPARATOR_LINE = re.compile(r"\A(?:sep|разд)=(.)\r?\n?", re.IGNORECASE)
_SEPARATORS = (";", "\t", ",")
_SAMPLE_ROWS = 50


def _separator(text: str) -> str:
    """The separator that gives a table: the most of the first rows with three cells or more.

    Excel with Russian settings splits by a semicolon, so of two equal readings the semicolon wins: a
    file that makes one table with it and another with a comma is read as the customer sees it.
    """
    import csv

    def tabular(separator: str) -> int:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
        try:
            return sum(len(row) >= 3 for row in itertools.islice(reader, _SAMPLE_ROWS))
        except csv.Error:
            return 0

    return max(_SEPARATORS, key=tabular)


def parse_csv(raw: bytes) -> tuple[Sheet, str]:
    """The rows of a CSV or TSV file that are not empty, and the separator it uses."""
    import csv

    text = decode_table(raw)
    stated = _SEPARATOR_LINE.match(text)
    separator = stated.group(1) if stated else _separator(text)
    if separator != "\t" and (separator == '"' or separator.isalnum() or not separator.isprintable()):
        # Whether the csv module takes a quote or a line end depends on the version of Python.
        raise ValueError(f"CSV file names {separator!r} as its separator")
    rows = Sheet()
    # newline="" leaves line ends to the csv module: a bare carriage return is one of them.
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
    try:
        if stated:
            next(reader, None)
        number = reader.line_num + 1
        for cells in reader:
            # A cell may hold line breaks: the row is where it starts in a text editor.
            started, number = number, reader.line_num + 1
            if not any(cell.strip() for cell in cells):
                continue
            row = SheetRow(cell.strip() for cell in cells)
            row.number = started
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise ValueError(f"CSV file exceeds row limit ({MAX_ROWS})")
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV file: {exc}") from exc
    return rows, separator


def read_csv_rows(path: Path) -> Sheet:
    """The rows of a CSV or TSV file that are not empty (`;`, `,` or a tab; UTF-8 or cp1251)."""
    return parse_csv(path.read_bytes())[0]


def read_sheets(path: Path, *, hidden: bool = False) -> list[Sheet]:
    """The tables of a file: every visible sheet of a workbook, or the one table of a CSV or TSV file."""
    if path.suffix.lower() == ".xlsx":
        return read_xlsx_sheets(path, hidden=hidden)
    return [read_csv_rows(path)]


# ---- The archive of a workbook -------------------------------------------------------------------------


def _read_zip_member_limited(zf: zipfile.ZipFile, member_name: str, budget: list[int]) -> bytes:
    """Stream-read a ZIP member while enforcing the actual decompressed byte budget."""
    chunks: list[bytes] = []
    with zf.open(member_name, "r") as stream:
        while True:
            chunk = stream.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            budget[0] -= len(chunk)
            if budget[0] < 0:
                raise ValueError(
                    f"XLSX decompressed stream exceeded zip-bomb limit ({MAX_XLSX_UNCOMPRESSED_BYTES} bytes)"
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _safe_xml_from_bytes(data: bytes) -> ET.Element:
    text = data.decode("utf-8", errors="strict")
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Disallowed DOCTYPE/ENTITY inside XLSX XML part")
    # DOCTYPE/ENTITY were rejected above after the streaming byte cap.
    try:
        root = ET.fromstring(text)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML inside XLSX: {exc}") from exc
    if xml_depth_exceeds(root):
        raise ValueError(f"XML nesting exceeds safety limit ({MAX_XML_DEPTH} levels)")
    return root


def _local(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


@dataclass(frozen=True)
class _Book:
    """What the cells of every sheet refer to: the shared texts and, by style, the number formats."""

    strings: list[str] = field(default_factory=list)
    formats: Mapping[int, str] = field(default_factory=dict)
    day_zero: date = date(1899, 12, 30)


def read_xlsx_sheets(source: Path | bytes, *, hidden: bool = False) -> list[Sheet]:
    """The visible worksheets of an .xlsx workbook (a path or its bytes), read under streaming byte
    limits. Hidden rows and columns are left out, or with `hidden` kept and named by the sheet."""
    raw = source if isinstance(source, bytes) else source.read_bytes()
    name = "workbook" if isinstance(source, bytes) else source.name
    if len(raw) > MAX_TABULAR_BYTES:
        raise ValueError(f"XLSX file exceeds size limit ({MAX_TABULAR_BYTES} bytes)")

    import zipfile
    import zlib

    try:
        return _read_xlsx_archive(raw, hidden)
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
    ) as exc:
        # A damaged file, a password-protected workbook (an OLE container, not a ZIP) or an encrypted part.
        raise ValueError(
            f"{name} is not a readable .xlsx workbook (damaged or password-protected): {exc}"
        ) from exc


def _read_xlsx_archive(raw: bytes, hidden: bool) -> list[Sheet]:
    import zipfile

    budget = [MAX_XLSX_UNCOMPRESSED_BYTES]
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_ENTRIES:
            raise ValueError(f"XLSX archive exceeds entry count limit ({MAX_XLSX_ENTRIES})")
        # Two parts of one name (Office compares part names without case): Excel may show one and
        # the check would read the other, the last one in the archive.
        parts_by_lower: dict[str, str] = {}
        for info in infos:
            part = info.filename.lower()
            if part in parts_by_lower:
                raise ValueError(f"XLSX workbook holds two parts named {info.filename!r}")
            parts_by_lower[part] = info.filename

        def part_root(part: str) -> ET.Element | None:
            actual = parts_by_lower.get(part.lower())
            return _safe_xml_from_bytes(_read_zip_member_limited(zf, actual, budget)) if actual else None

        strings = part_root("xl/sharedStrings.xml")
        styles = part_root("xl/styles.xml")
        workbook = part_root("xl/workbook.xml")
        book = _Book(
            [
                "".join(t.text or "" for t in si.iter() if _local(t) == "t")
                for si in (strings if strings is not None else ())
                if _local(si) == "si"
            ],
            _number_formats(styles) if styles is not None else {},
            _day_zero(workbook),
        )
        listed = _listed_sheets(workbook, part_root("xl/_rels/workbook.xml.rels"), parts_by_lower)
        if listed is not None and all(unseen for _, _, unseen in listed):
            raise ValueError("XLSX workbook has no visible worksheet")
        found = [sheet for sheet in listed or () if hidden or not sheet[2]] or [
            ("", actual, False)
            for low, actual in sorted(
                (
                    (low, actual)
                    for low, actual in parts_by_lower.items()
                    if low.startswith("xl/worksheets/sheet") and low.endswith(".xml")
                ),
                key=lambda item: (len(item[0]), item[0]),  # sheet2 before sheet10
            )
        ]
        if not found:
            raise ValueError("XLSX workbook contains no worksheet XML")
        sheets = []
        for title, part, unseen in found:
            root = part_root(part)
            sheet = _parse_sheet_xml(root, book, hidden) if root is not None else Sheet()
            sheet.name, sheet.hidden = title, unseen
            sheets.append(sheet)
        return sheets


def _day_zero(workbook: ET.Element | None) -> date:
    """The day a workbook counts its dates from: Excel for Mac used to count from 1904."""
    for node in workbook if workbook is not None else ():
        if _local(node) == "workbookPr" and node.attrib.get("date1904", "") in {"1", "true"}:
            return date(1904, 1, 1)
    return date(1899, 12, 30)


def _listed_sheets(
    book: ET.Element | None, rels: ET.Element | None, parts_by_lower: Mapping[str, str]
) -> list[tuple[str, str, bool]] | None:
    """The names and parts of the worksheets in the workbook's tab order, each with whether it is hidden;
    None if the file has no workbook part to say (then every worksheet is read, by its number)."""
    if book is None or rels is None:
        return None
    targets: dict[str, str] = {}
    for rel in rels.iter():
        if _local(rel) == "Relationship":
            target = rel.attrib.get("Target", "")
            part = target[1:] if target.startswith("/") else "xl/" + target
            targets[rel.attrib.get("Id", "")] = posixpath.normpath(part)
    sheets: list[tuple[str, str, bool]] = []
    for sheet in book.iter():
        if _local(sheet) != "sheet":
            continue
        rel_id = next((v for k, v in sheet.attrib.items() if k.rsplit("}", 1)[-1] == "id"), "")
        actual = parts_by_lower.get(targets.get(rel_id, "").lower())
        if actual is not None:
            unseen = sheet.attrib.get("state", "visible") != "visible"
            sheets.append((sheet.attrib.get("name", ""), actual, unseen))
    return sheets


# ---- A worksheet ---------------------------------------------------------------------------------------


def _cell_place(ref: str, *, clamp: bool = False) -> tuple[int, int | None]:
    """«C12» as (2, 12): the column from 0 and the row number if given. A column past MAX_COLS is
    refused, or with `clamp` counted as the last one: a title merged over a whole row ends at XFD."""
    col = 0
    letters = 0
    for ch in ref:
        if "A" <= ch <= "Z":
            col = col * 26 + (ord(ch) - ord("A") + 1)
        elif "a" <= ch <= "z":
            col = col * 26 + (ord(ch) - ord("a") + 1)
        else:
            break
        letters += 1
        if col > MAX_COLS:
            if not clamp:
                raise ValueError(f"XLSX cell reference {ref!r} exceeds column safety limit ({MAX_COLS})")
            col = MAX_COLS
    digits = ref[letters:]
    if not letters or (digits and not (digits.isascii() and digits.isdigit())) or len(digits) > 9:
        raise ValueError(f"Malformed XLSX cell reference: {ref!r}")
    return col - 1, int(digits) if digits else None


def _whole(node: ET.Element, name: str, default: int, what: str) -> int:
    """A whole-number attribute of a sheet element, or the input error that shows it."""
    raw = node.attrib.get(name, "")
    if not raw:
        return default
    if not (raw.isascii() and raw.isdigit()) or len(raw) > 9:
        raise ValueError(f"Malformed XLSX {what}: {raw!r}")
    return int(raw)


def _parts(sheet_root: ET.Element, name: str) -> Iterator[ET.Element]:
    """The elements inside each part of a worksheet: its «cols», «sheetData» or «mergeCells»."""
    for part in sheet_root:
        if _local(part) == name:
            yield from part


def _hidden(node: ET.Element, size: str) -> bool:
    """A row or a column a person does not see: hidden, or of zero height or width."""
    if node.attrib.get("hidden", "") in {"1", "true"}:
        return True
    try:
        return float(node.attrib.get(size, "1")) == 0
    except ValueError:
        return False


def _hidden_columns(sheet_root: ET.Element) -> set[int]:
    columns: set[int] = set()
    for col in _parts(sheet_root, "cols"):
        if _hidden(col, "width"):
            first = _whole(col, "min", 0, "column range")
            last = _whole(col, "max", 0, "column range")
            columns.update(range(max(first, 1) - 1, min(last, MAX_COLS)))
    return columns


class _MergedCells:
    """The merged ranges of a sheet, asked row by row from the top."""

    def __init__(self, sheet_root: ET.Element) -> None:
        ranges: list[tuple[int, int, int, int]] = []  # first row, last row, first column, last column
        for node in _parts(sheet_root, "mergeCells"):
            ref = node.attrib.get("ref", "").replace("$", "")
            first, _, last = ref.partition(":")
            (c1, r1), (c2, r2) = _cell_place(first, clamp=True), _cell_place(last or first, clamp=True)
            if r1 is None or r2 is None:
                raise ValueError(f"Malformed XLSX merged range: {ref!r}")
            ranges.append((min(r1, r2), max(r1, r2), min(c1, c2), max(c1, c2)))
        self._waiting = sorted(ranges, reverse=True)
        self._open: list[tuple[int, int, int, int]] = []

    def covered(self, row: int) -> set[int]:
        """Columns of this row that lie under a merged cell and are not its first cell. Merged cells
        do not overlap, so a row never has more of them than the sheet has columns."""
        while self._waiting and self._waiting[-1][0] <= row:
            self._open.append(self._waiting.pop())
        self._open = [m for m in self._open if m[1] >= row]
        columns: set[int] = set()
        width = 0
        for _, _, first_col, last_col in self._open:
            columns.update(range(first_col, last_col + 1))
            width += last_col + 1 - first_col
            if width > len(columns):
                raise ValueError(f"XLSX worksheet has merged cells one over another in row {row}")
        return columns - {m[2] for m in self._open if m[0] == row}


def _parse_sheet_xml(sheet_root: ET.Element, book: _Book, hidden: bool) -> Sheet:
    hidden_cols = _hidden_columns(sheet_root)
    hidden_rows: set[int] = set()
    merged = _MergedCells(sheet_root)
    rows = Sheet()
    row_no = 0
    for elem in _parts(sheet_root, "sheetData"):
        if _local(elem) != "row":
            continue
        number = _whole(elem, "r", row_no + 1, "row number")
        if number <= row_no:
            raise ValueError(f"XLSX worksheet has row {number} twice or out of order")
        row_no = number
        unseen = merged.covered(row_no)
        if not hidden:
            unseen |= hidden_cols
        if _hidden(elem, "ht"):
            if not hidden:
                continue
            hidden_rows.add(row_no)
        row_map: dict[int, str] = {}
        seen: set[int] = set()
        max_col = -1
        for cell in elem:
            if _local(cell) != "c":
                continue
            ref = cell.attrib.get("r", "")
            col_idx, stated_row = _cell_place(ref) if ref else (max_col + 1, None)
            if col_idx >= MAX_COLS:
                raise ValueError(f"XLSX column index {col_idx} exceeds safety limit ({MAX_COLS})")
            if col_idx in seen or stated_row not in (None, row_no):
                raise ValueError(f"XLSX worksheet has cell {ref!r} twice or out of its row {row_no}")
            seen.add(col_idx)
            max_col = max(max_col, col_idx)
            value = _cell_value(cell, ref or f"col:{col_idx}", book)
            if col_idx not in unseen:
                row_map[col_idx] = value

        if any(row_map.values()):
            row = SheetRow(row_map.get(c, "") for c in range(max_col + 1))
            row.number = row_no
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise ValueError(f"XLSX worksheet exceeds row limit ({MAX_ROWS})")
    if hidden:
        rows.hidden_rows, rows.hidden_columns = frozenset(hidden_rows), frozenset(hidden_cols)
    return rows


# ---- A cell --------------------------------------------------------------------------------------------


def _cell_value(cell: ET.Element, where: str, book: _Book) -> str:
    cell_type = cell.attrib.get("t", "")
    has_formula = any(_local(c) == "f" for c in cell)
    v_node = next((c for c in cell if _local(c) == "v"), None)
    val = ""
    if cell_type == "inlineStr":
        val = "".join(t.text or "" for t in cell.iter() if _local(t) == "t")
    elif v_node is not None and v_node.text is not None:
        if cell_type == "s":
            index = v_node.text.strip()
            known = index.isascii() and index.isdigit() and len(index) < 10
            val = book.strings[int(index)] if known and int(index) < len(book.strings) else ""
        elif cell_type in ("", "n"):
            val = _plain_number(v_node.text.strip())
        else:
            val = v_node.text
    elif has_formula:
        raise ValueError(
            f"Uncached Excel formula cell {where} has no <v> value; "
            f"re-save workbook with calculated values before verification"
        )
    val = val.strip()
    style = cell.attrib.get("s", "")
    if val and cell_type in ("", "n") and style.isascii() and style.isdigit() and len(style) < 10:
        number_format = book.formats.get(int(style))
        if number_format is not None:
            shown = _shown_date(number_format, val, book.day_zero)
            if shown is None and not has_formula and _prints_other_digits(number_format, val):
                return DoubtfulCell(val, cell.attrib.get("r", ""), "format")
            val = shown or val
    return DoubtfulCell(val, cell.attrib.get("r", "")) if has_formula else val


_PLAIN_FIGURE = re.compile(r"-?\d{1,12}(?:\.\d{1,3})?")
_FIFTEEN_DIGITS = Context(prec=15)


def _plain_number(raw: str) -> str:
    """The value of a number cell as Excel keeps it: at most fifteen digits, without an exponent.

    The file holds a binary double: 36.9 may be written as 36.900000000000006, and 10 as 1E1."""
    if _PLAIN_FIGURE.fullmatch(raw):
        return raw
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return raw
    if not value.is_finite() or abs(value.adjusted()) > 30:
        return raw  # no figure of an act: the check refuses it as it stands
    return format(value.normalize(_FIFTEEN_DIGITS), "f")


# The dates among the formats Excel knows by number; the workbook does not write them out.
_KNOWN_DATE_FORMATS = {
    **dict.fromkeys((14, 15, 16, 22, 27, 28, 29, 30, 31, 36, 50, 51, 52, 53, 54, 57, 58), "yyyy-mm-dd"),
    17: "mmm-yy",
}


def _number_formats(styles: ET.Element) -> dict[int, str]:
    """The number formats that may change what a cell shows, by the style index the cell states: the
    ones that the workbook defines and the dates that Excel knows."""
    codes = {str(number): code for number, code in _KNOWN_DATE_FORMATS.items()}
    for node in styles.iter():
        if _local(node) == "numFmt":
            codes[node.attrib.get("numFmtId", "")] = node.attrib.get("formatCode", "")
    found: dict[int, str] = {}
    for part in styles:
        if _local(part) == "cellXfs":
            for index, style in enumerate(part):
                number_format = codes.get(style.attrib.get("numFmtId", ""))
                if number_format:
                    found[index] = number_format
    return found


# A number format in pieces: a "text", an escaped character, a [colour, currency or condition], a space
# as wide as a character, a filling character, the end of a section, and anything else.
_FORMAT_PIECE = re.compile(r'"[^"]*"|\\.|\[[^\]]*\]|_.|\*.|;|[^"\\\[_*;]+|.', re.DOTALL)
# A digit typed into the format. One that belongs to a unit is part of a word: «0.00" м3"».
_TYPED_DIGIT = re.compile(r"(?<![^\W\d_])(?<![^\W\d_]\d)\d")
# Digits that stand for themselves among the signs that show the value; «# ?/16» counts in sixteenths.
_LIVE_DIGIT = re.compile(r"(?<![/\d])[1-9]")
_IN_THOUSANDS = re.compile(r"[0#?],+(?![0#?])")
_SHOWS_VALUE = re.compile(r"[0#?@]|general|основной|[dmyhsдмгчс]", re.IGNORECASE)


_MONTH_NAMES = (
    *("январь", "февраль", "март", "апрель", "май", "июнь"),
    *("июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"),
)


def _format_sections(number_format: str) -> list[tuple[str, str]]:
    """The sections of a number format: what is typed into each and what in it shows the value."""
    sections: list[tuple[str, str]] = [("", "")]
    for piece in _FORMAT_PIECE.findall(number_format):
        typed, live = sections[-1]
        if piece == ";":
            sections.append(("", ""))
        elif piece[0] in '"\\':
            sections[-1] = (typed + (piece.strip('"') if piece[0] == '"' else piece[1:]), live)
        elif piece.startswith("[$"):  # a currency, «[$₽-419]»
            sections[-1] = (f"{typed} {piece[2:-1].rsplit('-', 1)[0]} ", live)
        elif piece[0] not in "[_*" or not piece.lower().strip("[]hms"):  # «[h]:mm» is a lapse of time
            sections[-1] = (typed + " ", live + piece)
    return sections


def _shown_date(number_format: str, value: str, day_zero: date) -> str | None:
    """The date that a day number shows under a format, None if the format shows no date. A header may
    hold its months as dates that show the month and the year only."""
    live = _format_sections(number_format)[0][1].lower()
    parts = set(live.replace("general", "")) & set("dmy")
    if not parts & set("dy") and (parts != {"m"} or set(live) & set("hs")):
        return None
    if set(live) & set("0#?") and "s" not in live:
        return None
    try:
        day = day_zero + timedelta(days=int(Decimal(value)))
    except (InvalidOperation, OverflowError, ValueError):
        return None
    if "d" in parts:
        return day.isoformat()
    month = _MONTH_NAMES[day.month - 1] if "m" in parts else ""
    return f"{month} {day.year}".strip() if "y" in parts else month


def _prints_other_digits(number_format: str, value: str) -> bool:
    """Whether a cell with this format shows a figure other than its value: digits typed into the
    format, a value divided by a thousand, or nothing at all in place of a number that is not zero."""
    sections = _format_sections(number_format)
    if any(
        _TYPED_DIGIT.search(typed) or _LIVE_DIGIT.search(live) or _IN_THOUSANDS.search(live)
        for typed, live in sections
    ):
        return True
    if "[" in number_format and re.search(r"\[[<>=]", number_format):
        return False  # sections by condition: which one shows this value is Excel's business
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    if not number:
        return False
    section = sections[1] if number < 0 and len(sections) > 1 else sections[0]
    return not _SHOWS_VALUE.search(section[1])


def read_xlsx_rows(source: Path | bytes) -> Sheet:
    """Read first non-empty worksheet of an .xlsx workbook (a path or its bytes)."""
    sheets = read_xlsx_sheets(source)
    return sheets[0] if sheets else Sheet()
