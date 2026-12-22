"""Write the workbooks of examples/, byte for byte reproducible.

- ks2_from_1c.xlsx, the act of ks2_from_1c.csv as 1C exports it: title rows above the table header and the
  act's total below the lines, so the parser and the anonymizer have to find the header below a title and
  the end of the act above its last row.
- contract_estimate.xlsx, contract_ks2.xlsx and contract_ks6a.xlsx, a public contract: an estimate in the
  form of Order 841/pr, where no position has a rate code, an act and the journal of the act before it.
  The figures are made up. The act bills more rafters than the contract has, a price above the contract's
  and a work the contract does not name.

Every amount is counted here. Only the standard library is used, and the ZIP entries carry a fixed date,
so running the script again gives the same bytes.

    python scripts/make_example_xlsx.py
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
TITLE = [
    ["Акт о приёмке выполненных работ (унифицированная форма КС-2) № 14-03 от 31.03.2026"],
    ["Подрядчик: ООО «СтройИнвест-М», ИНН 7701234567, тел. +7 (495) 123-45-67"],
]
FIXED_DATE = (2026, 1, 1, 0, 0, 0)


class Work(NamedTuple):
    """A row of the contract estimate, of the act or of the journal: a number, a name, a unit and figures."""

    number: str
    name: str
    unit: str
    qty: Decimal
    price: Decimal = Decimal(0)

    @property
    def cost(self) -> Decimal:
        return self.qty * self.price


VAT = Decimal(22)
CONTRACT = [
    Work("1", "Разборка покрытия кровли", "м2", Decimal(1240), Decimal(310)),
    Work("2", "Стропильная система с огнезащитой", "м3", Decimal("38.5"), Decimal(46200)),
    Work("3", "Покрытие из профилированного листа", "м2", Decimal(1240), Decimal(1850)),
    Work("4", "Утепление чердачного перекрытия, 200 мм", "м2", Decimal(980), Decimal(1120)),
    Work("5", "Водосточная система", "м", Decimal(186), Decimal(2400)),
    Work("6", "Слуховые окна", "шт", Decimal(8), Decimal(18500)),
    Work("7", "Молниезащита", "компл", Decimal(1), Decimal(264000)),
]
PAID = [CONTRACT[0], CONTRACT[1]._replace(qty=Decimal(20))]  # by act 1
BILLED = [
    CONTRACT[1]._replace(qty=Decimal(25)),  # 45 with act 1, of 38.5
    CONTRACT[3]._replace(qty=Decimal(400), price=Decimal(1290)),
    CONTRACT[5],
    Work("", "Вывоз строительного мусора", "т", Decimal(45), Decimal(1900)),
]


def column(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


# The looks of a cell, by their place in STYLES. A figure of money has two decimals (number format 4).
PLAIN, TITLE_LINE, HEAD, TEXT, QTY, MONEY, TOTAL, TOTAL_MONEY = range(8)
STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="2"><border/><border>'
    + "".join(f'<{side} style="thin"/>' for side in ("left", "right", "top", "bottom"))
    + "</border></borders>"
    '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="8">'
    + "".join(
        f'<xf numFmtId="{number}" fontId="{font}" borderId="{line}" applyNumberFormat="1" applyFont="1" '
        f'applyBorder="1" applyAlignment="1"><alignment vertical="center"{align}/></xf>'
        for number, font, line, align in (
            (0, 0, 0, ""),
            (0, 1, 0, ""),
            (0, 1, 1, ' horizontal="center" wrapText="1"'),
            (0, 0, 1, ' wrapText="1"'),
            (0, 0, 1, ""),
            (4, 0, 1, ""),
            (0, 1, 1, ""),
            (4, 1, 1, ""),
        )
    )
    + "</cellXfs></styleSheet>"
)


class Cell(NamedTuple):
    """A figure or a text with its look; a figure counted in the sheet keeps its formula."""

    value: str | Decimal
    look: int = PLAIN
    formula: str = ""


def sheet_xml(rows: Sequence[Sequence[str | Cell]], strings: list[str], widths: Sequence[int] = ()) -> str:
    cells: list[str] = []
    for r, row in enumerate(rows, start=1):
        parts = []
        for c, cell in enumerate(row):
            value, look, formula = cell if isinstance(cell, Cell) else Cell(cell)
            place = f'r="{column(c)}{r}"' + (f' s="{look}"' if look else "")
            if isinstance(value, Decimal):
                counted = f"<f>{formula}</f>" if formula else ""
                parts.append(f"<c {place}>{counted}<v>{value:f}</v></c>")
            elif value:
                strings.append(value)
                parts.append(f'<c {place} t="s"><v>{len(strings) - 1}</v></c>')
            elif look:
                parts.append(f"<c {place}/>")
        cells.append(f'<row r="{r}">{"".join(parts)}</row>')
    columns = "".join(
        f'<col min="{c}" max="{c}" width="{width}" customWidth="1"/>'
        for c, width in enumerate(widths, start=1)
    )
    # A sheet with its own widths prints on one landscape page.
    before = f'<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><cols>{columns}</cols>' if columns else ""
    after = '<pageSetup paperSize="9" orientation="landscape" fitToHeight="0"/>' if columns else ""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"{before}<sheetData>{''.join(cells)}</sheetData>{after}</worksheet>"
    )


def workbook(rows: Sequence[Sequence[str | Cell]], name: str = "КС-2", widths: Sequence[int] = ()) -> bytes:
    """A workbook of one sheet; with the widths of its columns it has the looks of STYLES as well."""
    strings: list[str] = []
    sheet = sheet_xml(rows, strings, widths)
    shared = "".join(f'<si><t xml:space="preserve">{escape(s)}</t></si>' for s in strings)
    ns = "http://schemas.openxmlformats.org"
    sml = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    styled = bool(widths)
    parts = {
        "[Content_Types].xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="{ns}/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{sml}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{sml}.worksheet+xml"/>'
            f'<Override PartName="/xl/sharedStrings.xml" ContentType="{sml}.sharedStrings+xml"/>'
            + (f'<Override PartName="/xl/styles.xml" ContentType="{sml}.styles+xml"/>' if styled else "")
            + "</Types>"
        ),
        "_rels/.rels": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{ns}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{ns}/spreadsheetml/2006/main" '
            f'xmlns:r="{ns}/officeDocument/2006/relationships"><sheets><sheet name="{name}" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{ns}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{ns}/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            + (
                f'<Relationship Id="rId3" Type="{ns}/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                if styled
                else ""
            )
            + "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": sheet,
        "xl/sharedStrings.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="{ns}/spreadsheetml/2006/main" '
            f'count="{len(strings)}" uniqueCount="{len(strings)}">{shared}</sst>'
        ),
    }
    if styled:
        parts["xl/styles.xml"] = STYLES
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, text in parts.items():
            info = zipfile.ZipInfo(path, date_time=FIXED_DATE)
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


def ks2_from_1c() -> bytes:
    rows = list(csv.reader(io.StringIO((EXAMPLES / "ks2_from_1c.csv").read_text("utf-8-sig")), delimiter=";"))
    return workbook([*TITLE, [""], *rows, *totals(rows)])


# ---- The public contract ----------------------------------------------------------------------------------

Rows = list[list[str | Cell]]


def _titles(*lines: str) -> Rows:
    return [[Cell(line, TITLE_LINE)] for line in lines]


def _head(*captions: str) -> Rows:
    numbers = map(str, range(1, len(captions) + 1))
    return [[Cell(caption, HEAD) for caption in captions], [Cell(number, HEAD) for number in numbers]]


def _sums(works: Sequence[Work], empty: int, formulas: Sequence[str] = ("", "", "")) -> Rows:
    """«Итого», the VAT on it and the two together; the label stands after `empty` cells."""
    net = sum((work.cost for work in works), Decimal(0))
    vat = (net * VAT / 100).quantize(Decimal("0.01"))
    labels = ("Итого", f"Сумма НДС (ставка {VAT} %)", "Всего с НДС")
    return [
        [
            *[Cell("", TOTAL)] * empty,
            Cell(label, TOTAL),
            *[Cell("", TOTAL)] * 3,
            Cell(value, TOTAL_MONEY, how),
        ]
        for label, value, how in zip(labels, (net, vat, net + vat), formulas, strict=True)
    ]


def contract_estimate() -> bytes:
    """The form of Appendix 1 to the Methodika of Order 841/pr, counted by formulas as people do it."""
    titles = _titles("Приложение № 2 к контракту № 41-К от 02.02.2026", "Смета контракта")
    titles += [["Капитальный ремонт кровли школы № 5"], ["(наименование объекта)"]]
    head = _head(
        "№ п/п",
        "Наименование конструктивных решений (элементов), комплексов (видов) работ, оборудования",
        "Единица измерения",
        "Количество (объем работ)",
        "Цена на единицу измерения, без НДС, руб.",
        "Стоимость всего, без НДС, руб.",
    )
    first = len(titles) + len(head) + 1
    last = first + len(CONTRACT) - 1
    lines: Rows = [
        [
            *(Cell(work.number, TEXT), Cell(work.name, TEXT), Cell(work.unit, TEXT)),
            *(Cell(work.qty, QTY), Cell(work.price, MONEY), Cell(work.cost, MONEY, f"D{r}*E{r}")),
        ]
        for r, work in enumerate(CONTRACT, start=first)
    ]
    counted = (f"SUM(F{first}:F{last})", f"ROUND(F{last + 1}*{VAT}/100,2)", f"F{last + 1}+F{last + 2}")
    signed: Rows = [[""], ["", "Заказчик", "", "Подрядчик"]]
    rows = [*titles, *head, *lines, *_sums(CONTRACT, 1, counted), *signed]
    return workbook(rows, "Смета контракта", (7, 52, 12, 14, 18, 20))


def contract_ks2() -> bytes:
    titles = _titles("Акт о приемке выполненных работ № 2 от 31.03.2026")
    titles += [["Объект: Капитальный ремонт кровли школы № 5"], ["Контракт № 41-К от 02.02.2026"]]
    head = _head(
        *("Номер по порядку", "Номер позиции по смете", "Наименование работ", "Единица измерения"),
        *("Количество", "Цена за единицу, руб.", "Стоимость, руб."),
    )
    lines: Rows = [
        [
            *(Cell(str(n), TEXT), Cell(work.number, TEXT), Cell(work.name, TEXT), Cell(work.unit, TEXT)),
            *(Cell(work.qty, QTY), Cell(work.price, MONEY), Cell(work.cost, MONEY)),
        ]
        for n, work in enumerate(BILLED, start=1)
    ]
    return workbook([*titles, *head, *lines, *_sums(BILLED, 2)], "КС-2", (10, 11, 52, 12, 12, 16, 18))


def contract_ks6a() -> bytes:
    titles = _titles("Журнал учета выполненных работ (форма КС-6а)")
    titles += [["Объект: Капитальный ремонт кровли школы № 5"], ["Принято по акту № 1 от 27.02.2026"]]
    head = _head("Номер позиции по смете", "Наименование работ", "Единица измерения", "Количество")
    lines: Rows = [
        [*(Cell(text, TEXT) for text in (work.number, work.name, work.unit)), Cell(work.qty, QTY)]
        for work in PAID
    ]
    return workbook([*titles, *head, *lines], "КС-6а", (12, 52, 12, 14))


BOOKS = {
    "ks2_from_1c.xlsx": ks2_from_1c,
    "contract_estimate.xlsx": contract_estimate,
    "contract_ks2.xlsx": contract_ks2,
    "contract_ks6a.xlsx": contract_ks6a,
}


def main() -> int:
    for name, book in BOOKS.items():
        data = book()
        (EXAMPLES / name).write_bytes(data)
        print(f"Wrote examples/{name} ({len(data)} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
