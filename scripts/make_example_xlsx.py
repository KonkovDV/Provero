"""Write examples/ks2_from_1c.xlsx from examples/ks2_from_1c.csv, byte for byte reproducible.

A KS-2 exported from 1C as a workbook carries title rows above the table header and the act's total
below the lines; the example has both, so the parser and the anonymizer have to find the header below
a title and the end of the act above its last row. The lines are the CSV's own, and the total is
counted from them. Only the standard library is used, and the ZIP entries carry a fixed date, so
running the script again gives the same bytes.

    python scripts/make_example_xlsx.py
"""

from __future__ import annotations

import csv
import io
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples" / "ks2_from_1c.csv"
TARGET = ROOT / "examples" / "ks2_from_1c.xlsx"
TITLE = [
    ["Акт о приёмке выполненных работ (унифицированная форма КС-2) № 14-03 от 31.03.2026"],
    ["Подрядчик: ООО «СтройИнвест-М», ИНН 7701234567, тел. +7 (495) 123-45-67"],
]
FIXED_DATE = (2026, 1, 1, 0, 0, 0)


def column(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def sheet_xml(rows: list[list[str]], strings: list[str]) -> str:
    cells: list[str] = []
    for r, row in enumerate(rows, start=1):
        parts = []
        for c, value in enumerate(row):
            if value == "":
                continue
            strings.append(value)
            parts.append(f'<c r="{column(c)}{r}" t="s"><v>{len(strings) - 1}</v></c>')
        cells.append(f'<row r="{r}">{"".join(parts)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(cells)}</sheetData></worksheet>"
    )


def workbook(rows: list[list[str]]) -> bytes:
    strings: list[str] = []
    sheet = sheet_xml(rows, strings)
    shared = "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in strings)
    ns = "http://schemas.openxmlformats.org"
    parts = {
        "[Content_Types].xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="{ns}/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{ns}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{ns}/spreadsheetml/2006/main" '
            f'xmlns:r="{ns}/officeDocument/2006/relationships"><sheets><sheet name="КС-2" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{ns}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{ns}/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": sheet,
        "xl/sharedStrings.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="{ns}/spreadsheetml/2006/main" '
            f'count="{len(strings)}" uniqueCount="{len(strings)}">{shared}</sst>'
        ),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, text.encode("utf-8"))
    return buffer.getvalue()


def totals(rows: list[list[str]]) -> list[list[str]]:
    """The two rows the unified form ends with; the act is one page long, so they are equal."""
    total = sum((Decimal(row[-1].replace(" ", "").replace(",", ".")) for row in rows[1:]), Decimal(0))
    amount = f"{total:,.2f}".replace(",", " ").replace(".", ",")
    blank = [""] * (len(rows[0]) - 4)
    return [["", "", label, *blank, amount] for label in ("Итого", "Всего по акту")]


def main() -> int:
    rows = list(csv.reader(io.StringIO(SOURCE.read_text(encoding="utf-8-sig")), delimiter=";"))
    data = workbook([*TITLE, [""], *rows, *totals(rows)])
    TARGET.write_bytes(data)
    print(f"Wrote {TARGET.relative_to(ROOT)} ({len(data)} bytes, {len(rows) - 1} lines).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
