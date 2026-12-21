"""Zero-dependency Excel (.xlsx) and CSV/TSV (UTF-8 / Windows-1251) loader for KS-2 and KS-6a.

Built strictly on Python stdlib (`zipfile`, `xml.etree.ElementTree`, `csv`, `io`) so the
air-gapped on-premise container keeps `dependencies = []` while reading real exports from
1C:USO, 1C:ERP, Grand-Smeta, and contractor spreadsheets.

Security & integrity guarantees:
- True streaming zip-bomb protection for `.xlsx`: enforces actual decompressed byte caps while
  streaming chunks from `zf.open()` (never trusting attacker-controlled ZIP headers alone).
- Hard column cap (`MAX_COLS = 256`) prevents OOM DoS via sparse cell refs like `r="ZZZZZ1"`.
- Rejects XML DOCTYPE/ENTITY inside every read `.xlsx` XML part.
- Rejects Excel formula cells (`<f>`) lacking a cached value (`<v>`) rather than fabricating totals.
- Priority-ordered non-colliding Russian header mapping + multi-sheet workbook scanning.
- Forbids mixing `STORNO` and regular rows inside a single tabular KS-2 act.
- Reads the unified KS-2 form as 1C prints it: a header split over two rows, the row of column
  numbers under it, «Раздел N» rows, the act number and date above the table and the VAT row below.
"""

from __future__ import annotations

import io
import posixpath
import re
import xml.etree.ElementTree as ET  # nosec B405
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING

from provero.gge_parser import MAX_FIGURE, decode_xml_bytes

if TYPE_CHECKING:
    import zipfile

# csv, zipfile and zlib are imported where a table is read: an act in XML, the usual case from 1C,
# does not load them.

MAX_TABULAR_BYTES = 15 * 1024 * 1024  # 15 MiB compressed file size cap
MAX_XLSX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024  # 25 MiB actual streamed byte cap
MAX_XLSX_ENTRIES = 200
MAX_ROWS = 50_000
MAX_COLS = 256
_STREAM_CHUNK_BYTES = 64 * 1024


class FormulaCell(str):
    """The value Excel saved for a formula cell, with the cell's address («H12»).

    Excel recalculates a formula when the file is opened, so the figure a person sees and prints
    may differ from the one saved in the file; an act is checked only on figures that cannot.
    """

    ref: str

    def __new__(cls, value: str, ref: str) -> FormulaCell:
        cell = super().__new__(cls, value)
        cell.ref = ref
        return cell


def _decode_bytes(raw: bytes) -> str:
    """Decode UTF-8 (with or without BOM) or Windows-1251 (standard 1C CSV export encoding)."""
    if len(raw) > MAX_TABULAR_BYTES:
        raise ValueError(f"Tabular file exceeds size limit ({MAX_TABULAR_BYTES} bytes)")
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unable to decode CSV/TSV file as UTF-8 or Windows-1251")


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
        return ET.fromstring(text)  # nosec B314
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML inside XLSX: {exc}") from exc


def _col_ref_to_index(cell_ref: str) -> int:
    """Convert Excel cell reference ('C12' -> 2) with hard MAX_COLS OOM protection."""
    col = 0
    seen_letter = False
    for ch in cell_ref:
        if "A" <= ch <= "Z":
            seen_letter = True
            col = col * 26 + (ord(ch) - ord("A") + 1)
        elif "a" <= ch <= "z":
            seen_letter = True
            col = col * 26 + (ord(ch) - ord("a") + 1)
        else:
            break
        if col > MAX_COLS:
            raise ValueError(f"XLSX cell reference {cell_ref!r} exceeds column safety limit ({MAX_COLS})")
    if not seen_letter:
        raise ValueError(f"Malformed XLSX cell reference: {cell_ref!r}")
    return col - 1


def _hidden(node: ET.Element, size: str) -> bool:
    """A row or a column a person does not see: hidden, or of zero height or width."""
    if node.attrib.get("hidden", "") in {"1", "true"}:
        return True
    try:
        return float(node.attrib.get(size, "1")) == 0
    except ValueError:
        return False


def _parse_sheet_xml(sheet_root: ET.Element, shared_strings: list[str]) -> list[list[str]]:
    # A hidden row or column is left out: an act is checked as a person sees and prints it, so a
    # clean figure hidden behind the one on screen cannot pass for it.
    hidden_cols: set[int] = set()
    for col in sheet_root.iter():
        if col.tag.rsplit("}", 1)[-1] == "col" and _hidden(col, "width"):
            try:
                first, last = int(col.attrib.get("min", "0")), int(col.attrib.get("max", "0"))
            except ValueError as exc:
                raise ValueError(f"Malformed XLSX column range: {col.attrib!r}") from exc
            hidden_cols.update(range(max(first, 1) - 1, min(last, MAX_COLS)))
    rows: list[list[str]] = []
    for elem in sheet_root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "row" or _hidden(elem, "ht"):
            continue
        row_map: dict[int, str] = {}
        max_col = -1
        for cell in elem:
            if cell.tag.rsplit("}", 1)[-1] != "c":
                continue
            ref = cell.attrib.get("r", "")
            col_idx = _col_ref_to_index(ref) if ref else (max_col + 1)
            if col_idx >= MAX_COLS:
                raise ValueError(f"XLSX column index {col_idx} exceeds safety limit ({MAX_COLS})")
            max_col = max(max_col, col_idx)
            cell_type = cell.attrib.get("t", "")

            has_formula = any(c.tag.rsplit("}", 1)[-1] == "f" for c in cell)
            v_node = next((c for c in cell if c.tag.rsplit("}", 1)[-1] == "v"), None)

            val = ""
            if cell_type == "inlineStr":
                val = "".join(t.text or "" for t in cell.iter() if t.tag.rsplit("}", 1)[-1] == "t")
            elif v_node is not None and v_node.text is not None:
                if cell_type == "s":
                    idx = int(v_node.text)
                    val = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                else:
                    val = v_node.text
            elif has_formula:
                raise ValueError(
                    f"Uncached Excel formula cell {ref or f'col:{col_idx}'} has no <v> value; "
                    f"re-save workbook with calculated values before verification"
                )
            if col_idx in hidden_cols:
                continue
            row_map[col_idx] = FormulaCell(val.strip(), ref) if has_formula else val.strip()

        if max_col >= 0:
            rows.append([row_map.get(c, "") for c in range(max_col + 1)])
            if len(rows) > MAX_ROWS:
                raise ValueError(f"XLSX worksheet exceeds row limit ({MAX_ROWS})")
    return rows


def read_xlsx_sheets(source: Path | bytes) -> list[list[list[str]]]:
    """Read all worksheets of an .xlsx workbook (a path or its bytes) under streaming byte limits."""
    raw = source if isinstance(source, bytes) else source.read_bytes()
    name = "workbook" if isinstance(source, bytes) else source.name
    if len(raw) > MAX_TABULAR_BYTES:
        raise ValueError(f"XLSX file exceeds size limit ({MAX_TABULAR_BYTES} bytes)")

    budget = [MAX_XLSX_UNCOMPRESSED_BYTES]
    sheets_rows: list[list[list[str]]] = []

    import zipfile
    import zlib

    try:
        return _read_xlsx_archive(raw, budget, sheets_rows)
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


def _read_xlsx_archive(
    raw: bytes, budget: list[int], sheets_rows: list[list[list[str]]]
) -> list[list[list[str]]]:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_ENTRIES:
            raise ValueError(f"XLSX archive exceeds entry count limit ({MAX_XLSX_ENTRIES})")
        # Two parts of one name (Office compares part names without case): Excel may show one and
        # the check would read the other, the last one in the archive.
        seen_parts: set[str] = set()
        for info in infos:
            part = info.filename.lower()
            if part in seen_parts:
                raise ValueError(f"XLSX workbook holds two parts named {info.filename!r}")
            seen_parts.add(part)

        names = set(zf.namelist())
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_bytes = _read_zip_member_limited(zf, "xl/sharedStrings.xml", budget)
            ss_root = _safe_xml_from_bytes(ss_bytes)
            for si in ss_root.iter():
                if si.tag.rsplit("}", 1)[-1] == "si":
                    parts = [t.text or "" for t in si.iter() if t.tag.rsplit("}", 1)[-1] == "t"]
                    shared_strings.append("".join(parts))

        visible = _visible_sheet_parts(zf, names, budget)
        if visible is not None and not visible:
            raise ValueError("XLSX workbook has no visible worksheet")
        sheet_names = visible or sorted(
            (n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")),
            key=lambda n: (len(n), n),  # sheet2 before sheet10
        )
        if not sheet_names:
            raise ValueError("XLSX workbook contains no worksheet XML")

        for sname in sheet_names:
            s_bytes = _read_zip_member_limited(zf, sname, budget)
            s_root = _safe_xml_from_bytes(s_bytes)
            sheets_rows.append(_parse_sheet_xml(s_root, shared_strings))

    return sheets_rows


def _visible_sheet_parts(zf: zipfile.ZipFile, names: set[str], budget: list[int]) -> list[str] | None:
    """Worksheets in the workbook's tab order with hidden ones left out; None if the file has no
    workbook part to say (then every worksheet is read, by its number)."""
    if "xl/workbook.xml" not in names or "xl/_rels/workbook.xml.rels" not in names:
        return None
    book = _safe_xml_from_bytes(_read_zip_member_limited(zf, "xl/workbook.xml", budget))
    rels = _safe_xml_from_bytes(_read_zip_member_limited(zf, "xl/_rels/workbook.xml.rels", budget))
    targets: dict[str, str] = {}
    for rel in rels.iter():
        if rel.tag.rsplit("}", 1)[-1] == "Relationship":
            target = rel.attrib.get("Target", "")
            part = target[1:] if target.startswith("/") else "xl/" + target
            targets[rel.attrib.get("Id", "")] = posixpath.normpath(part)
    parts: list[str] = []
    for sheet in book.iter():
        if sheet.tag.rsplit("}", 1)[-1] != "sheet" or sheet.attrib.get("state", "visible") != "visible":
            continue
        rel_id = next((v for k, v in sheet.attrib.items() if k.rsplit("}", 1)[-1] == "id"), "")
        if targets.get(rel_id) in names:
            parts.append(targets[rel_id])
    return parts


def read_xlsx_rows(source: Path | bytes) -> list[list[str]]:
    """Read first non-empty worksheet of an .xlsx workbook (a path or its bytes)."""
    sheets = read_xlsx_sheets(source)
    return sheets[0] if sheets else []


def read_csv_rows(path: Path) -> list[list[str]]:
    """Read CSV or TSV rows (auto-detecting `;`, `,`, or tab delimiter; UTF-8 or cp1251)."""
    text = _decode_bytes(path.read_bytes())
    sample = "\n".join(text.splitlines()[:10])
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    if "\t" in sample and sample.count("\t") > max(sample.count(";"), sample.count(",")):
        delimiter = "\t"
    import csv

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    for row in reader:
        if any(cell.strip() for cell in row):
            rows.append([cell.strip() for cell in row])
            if len(rows) > MAX_ROWS:
                raise ValueError(f"CSV file exceeds row limit ({MAX_ROWS})")
    return rows


def _norm_header(cell: str) -> str:
    return " ".join(cell.strip().lower().replace("ё", "е").split())


def _claim_col(
    headers: list[str],
    used: set[int],
    exact: tuple[str, ...],
    contains: tuple[str, ...] = (),
) -> int | None:
    """Match an unclaimed column first by exact normalized header, then by safe substring."""
    normed = [_norm_header(h) for h in headers]
    for idx, nh in enumerate(normed):
        if idx in used:
            continue
        if nh in exact:
            used.add(idx)
            return idx
    for idx, nh in enumerate(normed):
        if idx in used:
            continue
        if any(alias in nh for alias in contains):
            used.add(idx)
            return idx
    return None


_RU_DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")
_EXCEL_DAY = re.compile(r"^(\d{5})(?:\.0+)?$")
# «Раздел 1. Фундаментная плита» from estimate programs, «1. Подготовка площадки» typed by hand.
_SECTION_ROW = re.compile(r"^(?:раздел\s+)?(\d+(?:\.\d+)*)\.?\s+\S")
_AMOUNT = re.compile(r"^-?\d[\d \u00a0]*(?:[.,]\d+)?$")
_VAT_ROW = re.compile(r"^(?:итого\s+|в том числе\s+|в т\. ?ч\.\s+)?(?:сумма\s+)?ндс\b")


def is_column_number_row(row: list[str]) -> bool:
    """The row of column numbers (1, 2, 3 ...) that the unified KS-2 form prints under its header."""
    values = [cell.strip() for cell in row if cell.strip()]
    if len(values) < 3 or not all(v.isdigit() for v in values):
        return False
    first = int(values[0])
    return [int(v) for v in values] == list(range(first, first + len(values)))


# The signatures under a unified form (КС-2, КС-6а): «Сдал» or «Принял», then a position, a signature
# and a name, with the captions «(должность)», «(подпись)», «(расшифровка подписи)», «М.П.» below.
SIGNER_LABEL = re.compile(r"^(?:сдал|принял)(?![а-яё])[\s:.,\u2013\u2014-]*", re.IGNORECASE)
_CAPTION = re.compile(r"^(?:\(.*\)|м\.\s?п\.?)$", re.IGNORECASE)


def signer_label_cell(row: list[str]) -> int | None:
    """Where a «Сдал» / «Принял» row has its label, or None for any other row."""
    first = next((c for c, cell in enumerate(row) if cell.strip()), None)
    return first if first is not None and SIGNER_LABEL.match(row[first].strip()) else None


def is_signature_row(row: list[str]) -> bool:
    """A row of the signatures under the form or of their captions: no work line, no journal entry."""
    cells = [cell.strip() for cell in row if cell.strip()]
    return signer_label_cell(row) is not None or (bool(cells) and all(_CAPTION.match(c) for c in cells))


def parse_form_date(raw: str, where: str) -> date | None:
    """A date as a 1C form writes it: 31.01.2026, 2026-01-31 or an Excel day number; None if empty."""
    text = raw.strip()
    if not text:
        return None
    try:
        if m := _RU_DATE.match(text):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if m := _ISO_DATE.match(text):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _EXCEL_DAY.match(text):
            return date(1899, 12, 30) + timedelta(days=int(m.group(1)))
    except ValueError:
        pass
    raise ValueError(f"Unreadable date {raw!r} in {where}")


# The totals under the lines: «Итого» (or «Итого по акту») and «Всего по акту» («Всего с НДС»).
# «Итого по разделу» and «Итого по странице» are not the act's total.
ACT_SUM_ROW = re.compile(r"^итого(?:\s+по\s+акту)?(?:\s+без\s+ндс)?\s*:?$")
ACT_GROSS_ROW = re.compile(r"^всего(?:\s+по\s+акту)?(?:\s*\(?с\s+(?:учетом\s+)?ндс\)?)?\s*:?$")


def act_total_kind(label: str) -> str | None:
    """«sum» for the act's «Итого», «gross» for «Всего по акту», «vat» for its VAT row, else None."""
    if ACT_SUM_ROW.match(label):
        return "sum"
    if ACT_GROSS_ROW.match(label):
        return "gross"
    return "vat" if _is_vat_label(label) else None


def act_total_rows(rows: list[list[str]], header_idx: int, col_map: dict[str, int | None]) -> dict[str, int]:
    """Where a KS-2 table keeps its totals, as the parser reads them: the last «Итого» («sum»), the
    first VAT row («vat») and the last «Всего по акту» («gross»), each with an amount in the total
    column. A row with a work code is a line, whatever it says."""
    code_col, name_col, total_col = col_map.get("code"), col_map.get("name"), col_map.get("total")
    found: dict[str, int] = {}
    if total_col is None:
        return found

    def at(r: list[str], c: int | None) -> str:
        return r[c].strip() if c is not None and c < len(r) else ""

    for i in range(header_idx + 1, len(rows)):
        r = rows[i]
        if is_column_number_row(r) or is_signature_row(r):
            continue
        code = _norm_header(at(r, code_col))
        if code and not code.startswith(("итого", "всего", "ндс")):
            continue
        label = code or _norm_header(at(r, name_col) or next((c for c in r if c.strip()), ""))
        kind = act_total_kind(label)
        if kind is None or not _AMOUNT.match(at(r, total_col)) or (kind == "vat" and "vat" in found):
            continue
        found[kind] = i
    return found


def _is_vat_label(label: str) -> bool:
    """«НДС 22 %», «Сумма НДС», «Итого НДС», «В том числе НДС»; not «Всего с НДС» or «Итого без НДС»."""
    return bool(_VAT_ROW.match(label)) and not any(word in label for word in ("всего", "с ндс", "без ндс"))


def _form_header(rows: list[list[str]], header_idx: int, where: str) -> tuple[str, date | None]:
    """Act number and date from the «Номер документа | Дата составления» block above the table."""
    for i, row in enumerate(rows[:header_idx]):
        normed = [_norm_header(cell) for cell in row]
        if "номер документа" not in normed or "дата составления" not in normed:
            continue
        c_num, c_date = normed.index("номер документа"), normed.index("дата составления")
        for values in rows[i + 1 : min(i + 4, header_idx)]:
            number = values[c_num].strip() if c_num < len(values) else ""
            raw_date = values[c_date].strip() if c_date < len(values) else ""
            if number or raw_date:
                return number, parse_form_date(raw_date, where)
    return "", None


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def locate_ks2_header(rows: list[list[str]]) -> tuple[int, dict[str, int | None]] | None:
    """Find the KS-2 header: the index of its last row and the column map.

    The unified form prints the header over two rows («Выполнено работ» above «количество»,
    «цена» and «стоимость»); such a pair is read as one row, column by column.
    """
    for i, row in enumerate(rows[:30]):
        found = _match_ks2_header(row)
        if found is not None:
            return i, found
        if i + 1 < len(rows):
            below = rows[i + 1]
            width = max(len(row), len(below))
            merged = [
                " ".join(
                    part
                    for part in (
                        row[k].strip() if k < len(row) else "",
                        below[k].strip() if k < len(below) else "",
                    )
                    if part
                )
                for k in range(width)
            ]
            found = _match_ks2_header(merged)
            if found is not None:
                return i + 1, found
    return None


def _match_ks2_header(row: list[str]) -> dict[str, int | None] | None:
    """Column map of one header row, or None if it lacks the code, quantity and price columns."""
    used: set[int] = set()
    # Claim description/name FIRST so "Наименование работ и материалов" never matches grade!
    c_name = _claim_col(
        row,
        used,
        exact=("наименование", "наименование работ", "наименование работ и затрат", "name"),
        contains=("наименование", "описание работ"),
    )
    c_code = _claim_col(
        row,
        used,
        exact=("код", "шифр", "обоснование", "расценка", "код гэсн", "code", "gesn"),
        contains=("шифр", "обоснование", "код расценки", "единичной расценки", "номер расценки"),
    )
    # Claim price BEFORE total so "Стоимость ед." never collides with "Стоимость всего" / "Сумма"
    c_price = _claim_col(
        row,
        used,
        exact=(
            "цена",
            "цена за ед",
            "цена за ед.",
            "стоимость ед",
            "стоимость ед.",
            "расценка за ед",
            "unitprice",
            "price",
        ),
        contains=("цена за ед", "стоимость ед", "расценка за ед"),
    )
    c_total = _claim_col(
        row,
        used,
        exact=("сумма", "всего", "итого", "стоимость", "стоимость всего", "total", "sum"),
        # "Стоимость, руб." of the unified form; the unit price is claimed above, so it is free here
        contains=("сумма", "стоимость всего", "всего руб", "стоимость"),
    )
    c_qty = _claim_col(
        row,
        used,
        exact=("кол-во", "количество", "объем", "qty", "quantity"),
        contains=("кол-во", "количество", "объем"),
    )
    if c_code is not None and c_qty is not None and c_price is not None:
        col_map = {
            "name": c_name,
            "code": c_code,
            "price": c_price,
            "total": c_total,
            "qty": c_qty,
            "unit": _claim_col(
                row,
                used,
                exact=("ед. изм.", "ед. изм", "ед.изм.", "ед.изм", "единица", "unit"),
                contains=("ед. изм", "ед.изм", "единица измерения"),
            ),
            "grade": _claim_col(
                row,
                used,
                exact=("марка", "марка материала", "класс материала", "класс", "grade"),
                contains=("марка", "класс материала"),
            ),
            "section": _claim_col(
                row,
                used,
                exact=("раздел", "глава", "section", "chapter"),
                contains=("раздел",),
            ),
            "act_type": _claim_col(
                row,
                used,
                exact=("тип акта", "сторно", "корректировка", "acttype"),
                contains=("тип акта", "сторно"),
            ),
            # «Номер позиции по смете»: the link to the estimate when a line has no rate code.
            "position": _claim_col(
                row,
                used,
                exact=("позиции по смете", "номер позиции по смете", "номер позиции", "поз. по смете"),
                contains=("позиции по смете", "номер позиции"),
            ),
            "ref_act": _claim_col(
                row,
                used,
                exact=("базовый акт", "исходный акт", "refact", "refactid"),
                contains=("базовый акт", "исходный акт"),
            ),
        }
        return col_map
    return None


def read_ks2_text(path: Path) -> str:
    """An act as the core checks it: an XML file as it is, a CSV/TSV/XLSX table as canonical act XML.

    The core and the optional module provero_ai both read acts through here, so the SHA-256 that binds
    a model matches file to its act is taken over the same text.
    """
    if path.suffix.lower() in {".xlsx", ".csv", ".tsv"}:
        return tabular_ks2_to_xml(path)
    return decode_xml_bytes(path.read_bytes(), path.name)


def tabular_ks2_to_xml(path: Path, act_id: str | None = None) -> str:
    """Convert an Excel (.xlsx, multi-sheet aware) or CSV/TSV KS-2 table into canonical KS-2 XML."""
    suffix = path.suffix.lower()
    sheet_candidates = read_xlsx_sheets(path) if suffix == ".xlsx" else [read_csv_rows(path)]

    chosen_rows: list[list[str]] | None = None
    header_idx: int | None = None
    col_map: dict[str, int | None] = {}

    with_act = [
        (rows, found) for rows in sheet_candidates if len(rows) >= 2 and (found := locate_ks2_header(rows))
    ]
    if len(with_act) > 1:
        # Checking the first and passing over the rest would let an act on another sheet go unpaid-for.
        raise ValueError(
            f"{path.name} has {len(with_act)} sheets with a KS-2 table: save each act as its own file"
        )
    if with_act:
        chosen_rows, (header_idx, col_map) = with_act[0]

    if chosen_rows is None or header_idx is None:
        raise ValueError(f"Could not locate KS-2 header row (Код/Шифр, Кол-во, Цена) in {path.name}")

    if col_map.get("total") is None:
        raise ValueError(
            f"KS-2 table {path.name} is missing mandatory 'Сумма' / 'Total' column "
            f"(refusing to fabricate totals silently)"
        )

    def _cell(r: list[str], key: str) -> str:
        idx = col_map.get(key)
        if idx is None or idx >= len(r):
            return ""
        return r[idx].strip()

    def _no_formulas(r: list[str], keys: tuple[str, ...], row_num: int) -> None:
        refs = []
        for key in keys:
            idx = col_map.get(key)
            cell = r[idx] if idx is not None and idx < len(r) else ""
            if isinstance(cell, FormulaCell):
                refs.append(cell.ref or f"{key}{row_num}")
        if refs:
            raise ValueError(
                f"KS-2 cells {', '.join(refs)} in {path.name} hold Excel formulas: "
                f"save the sheet as values and load it again"
            )

    # The unified form names the act and its date above the table; a plain table has neither.
    form_number, form_date = _form_header(chosen_rows, header_idx, path.name)
    resolved_act_id = act_id or form_number or path.stem
    current_section = ""
    vat_total = ""
    # A form of several pages repeats its header on each; such a row is not a work line.
    code_col = col_map["code"]
    header_words = {
        _norm_header(chosen_rows[k][code_col])
        for k in (header_idx - 1, header_idx)
        if k >= 0
        and code_col is not None
        and code_col < len(chosen_rows[k])
        and chosen_rows[k][code_col].strip()
    }
    totals = {i: kind for kind, i in act_total_rows(chosen_rows, header_idx, col_map).items()}
    act_sum = act_gross = ""
    storno_flags: list[bool] = []
    qty_signs: list[bool] = []
    ref_act_val = ""
    xml_lines: list[str] = []
    line_no = 0

    for row_num, r in enumerate(chosen_rows[header_idx + 1 :], start=header_idx + 2):
        if row_num - 1 in totals:
            # Payment follows these totals, so they are checked like the lines.
            _no_formulas(r, ("total",), row_num)
            act_sum = _cell(r, "total") if totals[row_num - 1] == "sum" else act_sum
            act_gross = _cell(r, "total") if totals[row_num - 1] == "gross" else act_gross
            vat_total = _cell(r, "total") if totals[row_num - 1] == "vat" else vat_total
            continue
        if is_column_number_row(r) or is_signature_row(r):
            continue
        code = _cell(r, "code")
        if code and _norm_header(code) in header_words:
            continue
        label = _norm_header(_cell(r, "name") or next((c for c in r if c.strip()), ""))
        if not code or _norm_header(code).startswith(("итого", "всего", "ндс")):
            # Rows without a work code: «Раздел 1. …» opens a section; subtotals and notes are skipped.
            if col_map.get("section") is None and (opens := _SECTION_ROW.match(label)):
                current_section = opens.group(1)
            continue

        qty = _cell(r, "qty")
        price = _cell(r, "price")
        total = _cell(r, "total")
        if not qty or not price or not total:
            raise ValueError(
                f"Incomplete KS-2 work row {row_num} ({code!r}) in {path.name}: "
                f"qty={qty!r}, price={price!r}, total={total!r}"
            )

        _no_formulas(r, ("qty", "price", "total"), row_num)
        line_no += 1
        unit = _cell(r, "unit")
        grade = _cell(r, "grade")
        section = _cell(r, "section") or current_section

        row_type_raw = _cell(r, "act_type").upper()
        is_row_storno = row_type_raw in {"STORNO", "СТОРНО", "КОРРЕКТИРОВКА"}
        storno_flags.append(is_row_storno)
        try:
            q_clean = qty.replace("\u00a0", "").replace(" ", "").replace(",", ".")
            qty_signs.append(Decimal(q_clean) < 0)
        except InvalidOperation:
            pass
        if is_row_storno and not ref_act_val:
            ref_act_val = _cell(r, "ref_act")

        sec_attr = f' section="{_xml_escape(section)}"' if section else ""
        # The work name lets the checker find a grade the form has no column for («бетон В25»).
        work_name = _cell(r, "name")
        name_attr = f' name="{_xml_escape(work_name)}"' if work_name else ""
        position = _cell(r, "position")
        position_attr = f' estimatePosition="{_xml_escape(position)}"' if position else ""
        # No grade column means the act does not state a grade; an empty cell in one does.
        grade_attr = f' grade="{_xml_escape(grade)}"' if col_map.get("grade") is not None else ""
        xml_lines.append(
            f'  <Line lineNo="{line_no}" code="{_xml_escape(code)}"{sec_attr}{name_attr}{position_attr} '
            f'unit="{_xml_escape(unit)}"{grade_attr} '
            f'qty="{_xml_escape(qty)}" unitPrice="{_xml_escape(price)}" total="{_xml_escape(total)}"/>'
        )

    if not xml_lines:
        raise ValueError(f"Tabular KS-2 file {path.name} contained zero valid work lines")

    if (any(storno_flags) and not all(storno_flags)) or (any(qty_signs) and not all(qty_signs)):
        raise ValueError(f"KS-2 file {path.name} mixes STORNO/negative and regular lines in a single act")

    act_type_attr = ' actType="STORNO"' if all(storno_flags) else ""
    ref_act_attr = f' refActId="{_xml_escape(ref_act_val)}"' if (all(storno_flags) and ref_act_val) else ""
    date_attr = f' date="{form_date.isoformat()}"' if form_date is not None else ""
    vat_attr = f' vatTotal="{_xml_escape(vat_total)}"' if vat_total else ""
    vat_attr += f' actTotal="{_xml_escape(act_sum)}"' if act_sum else ""
    vat_attr += f' actTotalWithVat="{_xml_escape(act_gross)}"' if act_gross else ""

    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<KS2Act actId="{_xml_escape(resolved_act_id)}"{act_type_attr}{ref_act_attr}{date_attr}{vat_attr}>\n'
        + "\n".join(xml_lines)
        + "\n</KS2Act>\n"
    )


def _ks6a_quantity(raw: str, code: str) -> Decimal:
    cleaned = raw.replace("\u00a0", "").replace(" ", "").replace(",", ".")
    try:
        val = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid KS-6a quantity for {code!r}: {raw!r}") from exc
    if not val.is_finite() or val < Decimal("0"):
        raise ValueError(f"Negative or non-finite KS-6a quantity for {code!r}: {val}")
    if val >= MAX_FIGURE:
        raise ValueError(f"Value out of range for KS-6a quantity of {code!r}: {raw!r}")
    return val


def _official_ks6a(rows: list[list[str]]) -> dict[str, Decimal] | None:
    """The unified KS-6a journal (Goskomstat No. 100): quantities done month by month.

    Seven constant columns describe the estimate position («Количество работ по смете» is the
    estimate's own quantity, not work done); then «Выполнено работ» gives each month a quantity, a
    cost and a cost since the start, and a «за ... год» block may total the year. The header takes
    up to four rows: column names, months, sub-columns, and the row of column numbers.
    Returns None for a table of another shape.
    """
    top = next(
        (i for i, row in enumerate(rows[:40]) if any("выполнено работ" in _norm_header(c) for c in row)),
        None,
    )
    if top is None:
        return None
    numbers = next(
        (i for i in range(top + 1, min(top + 6, len(rows))) if is_column_number_row(rows[i])), None
    )
    header_rows = rows[top : numbers if numbers is not None else min(top + 3, len(rows))]
    width = max(len(r) for r in header_rows)
    filled: list[list[str]] = []
    for row in header_rows:
        cells = [_norm_header(row[k]) if k < len(row) else "" for k in range(width)]
        # A merged cell keeps its text in its first column: carry it to the right.
        first = next((k for k, c in enumerate(cells) if c), width)
        for k in range(first + 1, width):
            cells[k] = cells[k] or cells[k - 1]
        filled.append(cells)
    columns = [" ".join(row[k] for row in filled if row[k]) for k in range(width)]
    code_col = next((k for k, h in enumerate(columns) if "единичной расценки" in h or "шифр" in h), None)
    if code_col is None:
        return None
    done = [
        k
        for k, h in enumerate(columns)
        if "выполнено работ" in h and filled[-1][k].startswith("количество") and "по смете" not in h
    ]
    year = [k for k in done if "год" in columns[k] and " за " in f" {columns[k]} "]
    months = [k for k in done if k not in year]
    if not months and not year:
        raise ValueError("KS-6a journal has no «количество» columns under «Выполнено работ»")
    result: dict[str, Decimal] = {}
    section = ""
    for row in rows[(numbers if numbers is not None else top + len(header_rows)) + 1 :]:
        if is_signature_row(row):
            continue
        code = row[code_col].strip() if code_col < len(row) else ""
        label = _norm_header(next((c for c in row if c.strip()), ""))
        if not code:
            if opens := _SECTION_ROW.match(label):
                section = opens.group(1)
            continue
        if (
            _norm_header(code).startswith(("итого", "всего", "накладные"))
            or _norm_header(code) in columns[code_col]
        ):
            continue
        qty_cols = year if any(k < len(row) and row[k].strip() for k in year) else months
        qty = sum(
            (_ks6a_quantity(row[k], code) for k in qty_cols if k < len(row) and row[k].strip()),
            Decimal("0"),
        )
        # Keyed by section when the journal has sections, and by code alone for the checker to fall back on.
        if section:
            result[f"{section}::{code}"] = result.get(f"{section}::{code}", Decimal("0")) + qty
        result[code] = result.get(code, Decimal("0")) + qty
    return result


def load_tabular_ks6a(path: Path) -> dict[str, Decimal]:
    """Load prior KS-6a cumulative quantities from Excel (.xlsx, multi-sheet aware) or CSV/TSV."""
    suffix = path.suffix.lower()
    sheet_candidates = read_xlsx_sheets(path) if suffix == ".xlsx" else [read_csv_rows(path)]

    chosen_rows: list[list[str]] | None = None
    header_idx: int | None = None
    c_code: int | None = None
    c_qty: int | None = None
    c_sec: int | None = None

    for rows in sheet_candidates:
        if len(rows) < 2:
            continue
        official = _official_ks6a(rows)
        if official is not None:
            return official
        for i, row in enumerate(rows[:30]):
            used: set[int] = set()
            _claim_col(row, used, exact=("наименование",), contains=("наименование",))
            cand_code = _claim_col(
                row,
                used,
                exact=("код", "шифр", "обоснование", "code", "gesn"),
                contains=("шифр", "обоснование"),
            )
            cand_qty = _claim_col(
                row,
                used,
                exact=("накопленный объем", "накоплено", "выполнено", "кол-во", "количество", "объем", "qty"),
                contains=("накоп", "выполнено", "кол-во", "количество", "объем"),
            )
            cand_sec = _claim_col(row, used, exact=("раздел", "section"), contains=("раздел",))
            if cand_qty is not None and "по смете" in _norm_header(row[cand_qty]):
                raise ValueError(
                    "KS-6a column of the estimate quantity («по смете») is not the quantity done"
                )
            if cand_code is not None and cand_qty is not None:
                chosen_rows = rows
                header_idx = i
                c_code, c_qty, c_sec = cand_code, cand_qty, cand_sec
                break
        if chosen_rows is not None:
            break

    if chosen_rows is None or header_idx is None or c_code is None or c_qty is None:
        raise ValueError(f"Could not locate KS-6a columns (Код, Накопленный объём) in {path.name}")

    result: dict[str, Decimal] = {}
    for r in chosen_rows[header_idx + 1 :]:
        if c_code >= len(r) or c_qty >= len(r) or is_signature_row(r):
            continue
        code = r[c_code].strip()
        raw_q = r[c_qty].strip()
        if not code or not raw_q or _norm_header(code).startswith(("итого", "всего")):
            continue
        cleaned = raw_q.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid KS-6a quantity for {code!r}: {raw_q!r}") from exc
        if not val.is_finite() or val < Decimal("0"):
            raise ValueError(f"Negative or non-finite KS-6a quantity for {code!r}: {val}")
        if val >= MAX_FIGURE:
            raise ValueError(f"Value out of range for KS-6a quantity of {code!r}: {raw_q!r}")
        key = (
            f"{r[c_sec].strip()}::{code}"
            if (c_sec is not None and c_sec < len(r) and r[c_sec].strip())
            else code
        )
        result[key] = result.get(key, Decimal("0")) + val

    return result
