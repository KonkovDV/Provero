"""Zero-dependency Excel (.xlsx) and CSV/TSV (UTF-8 / Windows-1251) loader for KS-2 and KS-6a.

Built strictly on Python stdlib (`zipfile`, `xml.etree.ElementTree`, `csv`, `io`) so the
air-gapped on-premise container keeps `dependencies = []` while reading real exports from
1C:USO, 1C:ERP, Grand-Smeta, and contractor spreadsheets.

Security guarantees:
- Zip-bomb protection for `.xlsx`: rejects archives exceeding entry count or uncompressed byte caps,
  and rejects XML DOCTYPE/ENTITY inside worksheet XML.
- Flexible Russian column header mapping (`Код`/`Шифр`/`Обоснование`, `Ед. изм.`, `Кол-во`,
  `Цена`, `Сумма`, `Раздел`, `Марка`, `Сторно`).
"""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
import io
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

MAX_TABULAR_BYTES = 15 * 1024 * 1024  # 15 MiB file size cap
MAX_XLSX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024  # 25 MiB zip-bomb cap
MAX_XLSX_ENTRIES = 200
MAX_ROWS = 50_000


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


def _safe_xml_from_bytes(data: bytes) -> ET.Element:
    text = data.decode("utf-8", errors="strict")
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Disallowed DOCTYPE/ENTITY inside XLSX XML part")
    return ET.fromstring(text)


def _col_ref_to_index(cell_ref: str) -> int:
    """Convert Excel cell reference ('C12' -> 2)."""
    col = 0
    for ch in cell_ref:
        if "A" <= ch <= "Z":
            col = col * 26 + (ord(ch) - ord("A") + 1)
        elif "a" <= ch <= "z":
            col = col * 26 + (ord(ch) - ord("a") + 1)
        else:
            break
    return max(0, col - 1)


def read_xlsx_rows(path: Path) -> list[list[str]]:
    """Read first worksheet of an .xlsx workbook safely using only Python stdlib."""
    raw = path.read_bytes()
    if len(raw) > MAX_TABULAR_BYTES:
        raise ValueError(f"XLSX file exceeds size limit ({MAX_TABULAR_BYTES} bytes)")

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_ENTRIES:
            raise ValueError(f"XLSX archive exceeds entry count limit ({MAX_XLSX_ENTRIES})")
        total_uncompressed = sum(info.file_size for info in infos)
        if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"XLSX uncompressed size ({total_uncompressed} bytes) exceeds zip-bomb limit"
            )

        names = set(zf.namelist())
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = _safe_xml_from_bytes(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.rsplit("}", 1)[-1] == "si":
                    parts = [
                        t.text or ""
                        for t in si.iter()
                        if t.tag.rsplit("}", 1)[-1] == "t"
                    ]
                    shared_strings.append("".join(parts))

        sheet_name = None
        for candidate in ("xl/worksheets/sheet1.xml",):
            if candidate in names:
                sheet_name = candidate
                break
        if sheet_name is None:
            sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheets:
                raise ValueError("XLSX workbook contains no worksheet XML")
            sheet_name = sheets[0]

        sheet_root = _safe_xml_from_bytes(zf.read(sheet_name))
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
                max_col = max(max_col, col_idx)
                cell_type = cell.attrib.get("t", "")
                val = ""
                if cell_type == "inlineStr":
                    val = "".join(
                        t.text or ""
                        for t in cell.iter()
                        if t.tag.rsplit("}", 1)[-1] == "t"
                    )
                else:
                    v_node = next(
                        (c for c in cell if c.tag.rsplit("}", 1)[-1] == "v"),
                        None,
                    )
                    if v_node is not None and v_node.text is not None:
                        if cell_type == "s":
                            idx = int(v_node.text)
                            val = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                        else:
                            val = v_node.text
                row_map[col_idx] = val.strip()

            if max_col >= 0:
                rows.append([row_map.get(c, "") for c in range(max_col + 1)])
                if len(rows) > MAX_ROWS:
                    raise ValueError(f"XLSX worksheet exceeds row limit ({MAX_ROWS})")

    return rows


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


def _match_col(headers: list[str], aliases: tuple[str, ...]) -> int | None:
    for idx, h in enumerate(headers):
        nh = _norm_header(h)
        for alias in aliases:
            if nh == alias or alias in nh:
                return idx
    return None


def _xml_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def tabular_ks2_to_xml(path: Path, act_id: str | None = None) -> str:
    """Convert an Excel (.xlsx) or CSV/TSV KS-2 table into canonical Provero KS-2 XML."""
    suffix = path.suffix.lower()
    rows = read_xlsx_rows(path) if suffix == ".xlsx" else read_csv_rows(path)
    if len(rows) < 2:
        raise ValueError(f"Tabular KS-2 file {path.name} has fewer than 2 rows")

    # Locate header row (first row containing code/qty/price columns)
    header_idx = None
    col_map: dict[str, int | None] = {}
    for i, row in enumerate(rows[:20]):
        c_code = _match_col(row, ("код", "шифр", "обоснование", "расценка", "code", "gesn"))
        c_qty = _match_col(row, ("кол-во", "количество", "объем", "qty", "quantity"))
        c_price = _match_col(row, ("цена", "расценка за ед", "стоимость ед", "unitprice", "price"))
        if c_code is not None and c_qty is not None and c_price is not None:
            header_idx = i
            col_map = {
                "code": c_code,
                "unit": _match_col(row, ("ед. изм", "ед.изм", "единица", "unit")),
                "grade": _match_col(row, ("марка", "материал", "класс", "grade")),
                "section": _match_col(row, ("раздел", "section", "глава")),
                "qty": c_qty,
                "price": c_price,
                "total": _match_col(row, ("сумма", "всего", "итого", "стоимость", "total")),
                "act_type": _match_col(row, ("тип акта", "сторно", "корректировка", "acttype")),
                "ref_act": _match_col(row, ("базовый акт", "исходный акт", "refact")),
            }
            break

    if header_idx is None:
        raise ValueError(
            f"Could not locate KS-2 header row (Код/Шифр, Кол-во, Цена) in {path.name}"
        )

    def _cell(r: list[str], key: str) -> str:
        idx = col_map.get(key)
        if idx is None or idx >= len(r):
            return ""
        return r[idx].strip()

    resolved_act_id = act_id or path.stem
    act_type_attr = ""
    ref_act_attr = ""
    xml_lines: list[str] = []
    line_no = 0
    for r in rows[header_idx + 1 :]:
        code = _cell(r, "code")
        qty = _cell(r, "qty")
        price = _cell(r, "price")
        if not code or not qty:
            continue
        if _norm_header(code).startswith(("итого", "всего", "ндс")):
            continue
        line_no += 1
        total = _cell(r, "total")
        if not total:
            try:
                q_dec = Decimal(qty.replace("\u00a0", "").replace(" ", "").replace(",", "."))
                p_dec = Decimal(price.replace("\u00a0", "").replace(" ", "").replace(",", "."))
                total = str((q_dec * p_dec).quantize(Decimal("0.01")))
            except InvalidOperation:
                total = ""
        unit = _cell(r, "unit")
        grade = _cell(r, "grade")
        section = _cell(r, "section")
        if not act_type_attr and _cell(r, "act_type").upper() in {"STORNO", "СТОРНО", "КОРРЕКТИРОВКА"}:
            act_type_attr = ' actType="STORNO"'
            ref_val = _cell(r, "ref_act")
            if ref_val:
                ref_act_attr = f' refActId="{_xml_escape(ref_val)}"'

        sec_attr = f' section="{_xml_escape(section)}"' if section else ""
        xml_lines.append(
            f'  <Line lineNo="{line_no}" code="{_xml_escape(code)}"{sec_attr} '
            f'unit="{_xml_escape(unit)}" grade="{_xml_escape(grade)}" '
            f'qty="{_xml_escape(qty)}" unitPrice="{_xml_escape(price)}" total="{_xml_escape(total)}"/>'
        )

    if not xml_lines:
        raise ValueError(f"Tabular KS-2 file {path.name} contained zero valid work lines")

    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<KS2Act actId="{_xml_escape(resolved_act_id)}"{act_type_attr}{ref_act_attr}>\n'
        + "\n".join(xml_lines)
        + "\n</KS2Act>\n"
    )


def load_tabular_ks6a(path: Path) -> dict[str, Decimal]:
    """Load prior KS-6a cumulative quantities from Excel (.xlsx) or CSV/TSV."""
    suffix = path.suffix.lower()
    rows = read_xlsx_rows(path) if suffix == ".xlsx" else read_csv_rows(path)
    if len(rows) < 2:
        raise ValueError(f"Tabular KS-6a file {path.name} has fewer than 2 rows")

    header_idx = None
    c_code = c_qty = c_sec = None
    for i, row in enumerate(rows[:20]):
        c_code = _match_col(row, ("код", "шифр", "обоснование", "code", "gesn"))
        c_qty = _match_col(row, ("накоп", "кол-во", "количество", "объем", "выполнено", "qty"))
        c_sec = _match_col(row, ("раздел", "section"))
        if c_code is not None and c_qty is not None:
            header_idx = i
            break

    if header_idx is None or c_code is None or c_qty is None:
        raise ValueError(f"Could not locate KS-6a columns (Код, Накопленный объём) in {path.name}")

    result: dict[str, Decimal] = {}
    for r in rows[header_idx + 1 :]:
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
        key = f"{r[c_sec].strip()}::{code}" if (c_sec is not None and c_sec < len(r) and r[c_sec].strip()) else code
        result[key] = result.get(key, Decimal("0")) + val

    return result
