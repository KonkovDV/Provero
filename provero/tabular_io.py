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
"""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET  # nosec B405
import zipfile
import zlib
from decimal import Decimal, InvalidOperation
from pathlib import Path

MAX_TABULAR_BYTES = 15 * 1024 * 1024  # 15 MiB compressed file size cap
MAX_XLSX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024  # 25 MiB actual streamed byte cap
MAX_XLSX_ENTRIES = 200
MAX_ROWS = 50_000
MAX_COLS = 256
_STREAM_CHUNK_BYTES = 64 * 1024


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


def _parse_sheet_xml(sheet_root: ET.Element, shared_strings: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for elem in sheet_root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "row":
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
            row_map[col_idx] = val.strip()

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
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_ENTRIES:
            raise ValueError(f"XLSX archive exceeds entry count limit ({MAX_XLSX_ENTRIES})")

        names = set(zf.namelist())
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_bytes = _read_zip_member_limited(zf, "xl/sharedStrings.xml", budget)
            ss_root = _safe_xml_from_bytes(ss_bytes)
            for si in ss_root.iter():
                if si.tag.rsplit("}", 1)[-1] == "si":
                    parts = [t.text or "" for t in si.iter() if t.tag.rsplit("}", 1)[-1] == "t"]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_names:
            raise ValueError("XLSX workbook contains no worksheet XML")

        for sname in sheet_names:
            s_bytes = _read_zip_member_limited(zf, sname, budget)
            s_root = _safe_xml_from_bytes(s_bytes)
            sheets_rows.append(_parse_sheet_xml(s_root, shared_strings))

    return sheets_rows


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


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def locate_ks2_header(rows: list[list[str]]) -> tuple[int, dict[str, int | None]] | None:
    """Find KS-2 header row using priority-ordered non-colliding Russian/English aliases."""
    for i, row in enumerate(rows[:30]):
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
            contains=("шифр", "обоснование", "код расценки"),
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
            contains=("сумма", "стоимость всего", "всего руб"),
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
                "ref_act": _claim_col(
                    row,
                    used,
                    exact=("базовый акт", "исходный акт", "refact", "refactid"),
                    contains=("базовый акт", "исходный акт"),
                ),
            }
            return i, col_map
    return None


def tabular_ks2_to_xml(path: Path, act_id: str | None = None) -> str:
    """Convert an Excel (.xlsx, multi-sheet aware) or CSV/TSV KS-2 table into canonical KS-2 XML."""
    suffix = path.suffix.lower()
    sheet_candidates = read_xlsx_sheets(path) if suffix == ".xlsx" else [read_csv_rows(path)]

    chosen_rows: list[list[str]] | None = None
    header_idx: int | None = None
    col_map: dict[str, int | None] = {}

    for rows in sheet_candidates:
        if len(rows) < 2:
            continue
        found = locate_ks2_header(rows)
        if found is not None:
            chosen_rows = rows
            header_idx, col_map = found
            break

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

    resolved_act_id = act_id or path.stem
    storno_flags: list[bool] = []
    qty_signs: list[bool] = []
    ref_act_val = ""
    xml_lines: list[str] = []
    line_no = 0

    for row_num, r in enumerate(chosen_rows[header_idx + 1 :], start=header_idx + 2):
        code = _cell(r, "code")
        if not code:
            continue
        norm_code = _norm_header(code)
        if norm_code.startswith(("итого", "всего", "ндс")):
            continue

        qty = _cell(r, "qty")
        price = _cell(r, "price")
        total = _cell(r, "total")
        if not qty or not price or not total:
            raise ValueError(
                f"Incomplete KS-2 work row {row_num} ({code!r}) in {path.name}: "
                f"qty={qty!r}, price={price!r}, total={total!r}"
            )

        line_no += 1
        unit = _cell(r, "unit")
        grade = _cell(r, "grade")
        section = _cell(r, "section")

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
        xml_lines.append(
            f'  <Line lineNo="{line_no}" code="{_xml_escape(code)}"{sec_attr} '
            f'unit="{_xml_escape(unit)}" grade="{_xml_escape(grade)}" '
            f'qty="{_xml_escape(qty)}" unitPrice="{_xml_escape(price)}" total="{_xml_escape(total)}"/>'
        )

    if not xml_lines:
        raise ValueError(f"Tabular KS-2 file {path.name} contained zero valid work lines")

    if (any(storno_flags) and not all(storno_flags)) or (any(qty_signs) and not all(qty_signs)):
        raise ValueError(f"KS-2 file {path.name} mixes STORNO/negative and regular lines in a single act")

    act_type_attr = ' actType="STORNO"' if all(storno_flags) else ""
    ref_act_attr = f' refActId="{_xml_escape(ref_act_val)}"' if (all(storno_flags) and ref_act_val) else ""

    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<KS2Act actId="{_xml_escape(resolved_act_id)}"{act_type_attr}{ref_act_attr}>\n'
        + "\n".join(xml_lines)
        + "\n</KS2Act>\n"
    )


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
        if c_code >= len(r) or c_qty >= len(r):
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
        key = (
            f"{r[c_sec].strip()}::{code}"
            if (c_sec is not None and c_sec < len(r) and r[c_sec].strip())
            else code
        )
        result[key] = result.get(key, Decimal("0")) + val

    return result
