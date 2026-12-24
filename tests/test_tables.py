"""Acts and KS-6a journals laid out as tables: no money and no volume is lost without a word.

Tables come from people. A work has no code, a heading has a sum of its own, a journal runs over two
years, a cell shows other digits than it holds. Here every such case gets its answer: the figure that a
person sees, or a refusal that names the row.
"""

from __future__ import annotations

import zipfile
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pytest

from provero.act import parse_ks2_act_full
from provero.audit import audit_construction_package
from provero.spreadsheet import parse_csv, read_xlsx_sheets
from provero.tabular_io import load_tabular_ks6a, tabular_ks2_to_xml

GGE = (
    '<GgeEstimate objectId="OBJ" vatRate="22">'
    '<Item code="GESN-01" name="Бетон" unit="м3" qty="1000" unitPrice="3250.00"/>'
    '<Item code="GESN-02" name="Арматура" unit="т" qty="100" unitPrice="42000.00"/>'
    "</GgeEstimate>"
)
HEAD = "№;Шифр;Наименование;Ед.;Кол-во;Цена;Сумма"
WORK = "1;GESN-01;Бетон;м3;10;3250;32500"
TOTAL = ";;Итого;;;;32500"


def _file(folder: Path, *rows: str, name: str = "акт.csv") -> Path:
    path = folder / name
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


# ---- The rows of an act ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rows", "found"),
    [
        # A work without a code is billed all the same.
        ((WORK, "2;;Усиление плиты;компл;1;900000;900000"), [("UNKNOWN_CODE", "900000.00")]),
        # A sum above the total is a part of the total, or asks for nothing.
        ((WORK, ";;За срочность;;;;900000", ";;Итого;;;;932500"), [("ACT_TOTAL_MISMATCH", "900000.00")]),
        (("1;;Земляные работы;;;;32500", WORK, TOTAL), []),
        # What is held back from the total is within it, whichever column the label stands in.
        ((WORK, TOTAL, ";;К оплате за вычетом аванса 30 %;;;;22750"), []),
        ((WORK, TOTAL, ";К оплате за вычетом аванса 30 %;;;;;22750"), []),
        ((WORK, TOTAL, ";;в том числе материалы;;;;20000"), []),
        ((WORK, TOTAL, ";;Зачёт аванса;;;;9750"), []),
        # The next page of the form prints the header again.
        ((WORK, HEAD, "2;GESN-02;Арматура;т;1;42000;42000", ";;Итого;;;;74500"), []),
        (
            (WORK, TOTAL, ";;Налог на добавленную стоимость (22 %);;;;9150", ";;Всего с НДС;;;;41650"),
            [("VAT_MISMATCH", "2000.00")],
        ),
    ],
)
def test_every_sum_of_an_act_is_checked(tmp_path: Path, rows: Sequence[str], found: list[object]) -> None:
    answer = audit_construction_package(GGE, [tabular_ks2_to_xml(_file(tmp_path, HEAD, *rows))])
    assert [(f.finding_type, str(f.overpayment_rub)) for f in answer.findings] == found


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        ((WORK, "2;GESN-02;Арматура;т;1;;42000"), "Incomplete KS-2 work row 3"),
        ((WORK, "2;GESN-02;Арматура;т;;;42000"), "Incomplete KS-2 work row 3"),
        ((WORK, ";;Доплата за срочность;;;;900000"), "row 3 asks for 900000 outside the work lines"),
        ((WORK, TOTAL, ";;Доплата за срочность;;;;900000"), "row 4 asks for 900000 outside"),
        (("1;;Земляные работы;;;;32500", WORK), "row 2 asks for 32500 outside"),
        ((WORK, TOTAL, ";;К оплате;;;;42500"), "row 4 asks for 42500 outside"),
        ((WORK, TOTAL, ";К оплате;;;;;42500"), "row 4 asks for 42500 outside"),
        ((WORK, ";;Итого с учётом коэффициента 0,95;;;;30875"), "row 3 brings the total down"),
        ((WORK, ";;Итого по разделу 1;компл;1;900000;900000"), "row 3 calls itself a total"),
        ((WORK, ";;Акт о приемке выполненных работ № 8;;;;", WORK), "row 3 begins another act"),
        ((WORK, "№;Код;Работа;Ед. изм.;Объём;Цена;Стоимость", WORK), "row 3 begins another act"),
        ((WORK, "2;GESN-02;Арматура;т;-1;42000;-42000"), "mixes STORNO/negative and regular lines"),
        ((TOTAL,), "contained zero valid work lines"),
    ],
)
def test_a_row_that_no_rule_would_look_at_stops_the_act(
    tmp_path: Path, rows: Sequence[str], why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        tabular_ks2_to_xml(_file(tmp_path, HEAD, *rows))


@pytest.mark.parametrize(
    ("title", "number", "day"),
    [
        ("Акт № 14-03 о приемке выполненных работ от 31.03.2026", "14-03", "2026-03-31"),
        (
            "Акт о приемке выполненных работ № КС-2/14 от «31» марта 2026 г. по договору № 7 от 01.02.2025",
            "КС-2/14",
            "2026-03-31",
        ),
        ("АКТ О ПРИЕМКЕ ВЫПОЛНЕННЫХ РАБОТ\n№ 15;от 31.03.2026", "15", "2026-03-31"),
        # Without a number of its own an act goes by the name of its file.
        ("Акт о приемке выполненных работ (форма № КС-2)", "акт", None),
        ("Акт № б/н о приемке выполненных работ по контракту № 12 от 01.02.2025", "акт", None),
    ],
)
def test_the_title_gives_the_number_and_the_day(
    tmp_path: Path, title: str, number: str, day: str | None
) -> None:
    act = parse_ks2_act_full(tabular_ks2_to_xml(_file(tmp_path, title, HEAD, WORK)))
    assert (act.act_id, act.act_date and act.act_date.isoformat()) == (number, day)


def test_a_day_that_no_calendar_has_is_named(tmp_path: Path) -> None:
    title = "Акт № 1 о приемке выполненных работ от 31.02.2026"
    with pytest.raises(ValueError, match=r"Unreadable date '31\.02\.2026'"):
        tabular_ks2_to_xml(_file(tmp_path, title, HEAD, WORK))


# ---- The columns of an act -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "line"),
    [
        # The day the work was done is no volume of it.
        ("Шифр;Ед.;Дата выполнения работ;Кол-во;Цена;Сумма", "GESN-01;м3;15.03.2026;10;3250;32500"),
        # One caption over the quantity and the cost, the approved figure and the billed one under each.
        (
            "Шифр;Ед.;Цена;Количество;;Стоимость, руб.;\n;;;по смете;выполнено;по смете;выполнено",
            "GESN-01;м3;3250;1000;10;3250000;32500",
        ),
        ("Шифр;Ед.;Кол-во;Цена;Выполнено за отчётный период, руб.", "GESN-01;м3;10;3250;32500"),
        # A cost in its parts: the whole of it is the cost.
        (
            "Шифр;Ед.;Кол-во;Цена;Стоимость, руб.;;\n;;;;работа;материалы;всего",
            "GESN-01;м3;10;3250;12500;20000;32500",
        ),
    ],
)
def test_the_act_is_counted_by_the_columns_of_the_work_done(tmp_path: Path, header: str, line: str) -> None:
    (read,) = parse_ks2_act_full(tabular_ks2_to_xml(_file(tmp_path, header, line))).lines
    assert (read.billed_qty, read.unit_price, read.claimed_total) == (10, 3250, 32500)


@pytest.mark.parametrize(
    ("header", "line", "why"),
    [
        (
            "Шифр;Ед.;Кол-во;Цена, руб.;Цена за единицу;Сумма",
            "GESN-01;м3;10;3250;4250;42500",
            "several columns for the unit price: 'Цена, руб.', 'Цена за единицу'",
        ),
        ("Шифр;Ед.;Кол-во;Цена с НДС;Сумма", "GESN-01;м3;10;3250;32500", "'Цена с НДС' is with VAT"),
        ("Шифр;Ед.;Кол-во;Цена;Сумма, тыс. руб.", "GESN-01;м3;10;3250;32,5", "is not in roubles"),
        ("Шифр;Ед.;Кол-во;Цена в базисных ценах;Сумма", "GESN-01;м3;10;3250;32500", "is in base prices"),
        ("Шифр;Ед.;Кол-во;Цена", "GESN-01;м3;10;3250", "missing mandatory 'Сумма'"),
    ],
)
def test_a_guess_between_columns_is_not_made(tmp_path: Path, header: str, line: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        tabular_ks2_to_xml(_file(tmp_path, header, line))


# ---- The cells of a workbook -----------------------------------------------------------------------------

_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
# A text or a figure; a figure with the number format it is shown in or with its «=formula».
Cell = str | tuple[str, str]


def _cell(ref: str, cell: Cell, formats: list[str]) -> str:
    value, mark = (cell, "") if isinstance(cell, str) else cell
    if mark.startswith("="):
        return f'<c r="{ref}"><f>{escape(mark[1:])}</f><v>{value}</v></c>'
    if mark:
        formats.append(mark)
        return f'<c r="{ref}" s="{len(formats)}"><v>{value}</v></c>'
    try:
        Decimal(value)
    except ArithmeticError:
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
    return f'<c r="{ref}"><v>{value}</v></c>'


def _book(
    path: Path,
    *sheets: Sequence[Sequence[Cell]],
    hidden_rows: Sequence[int] = (),
    hidden_column: int = 0,
    merged: Sequence[str] = (),
    from_1904: bool = False,
) -> Path:
    """A workbook of the given sheets; rows and columns are counted from one."""
    formats: list[str] = []
    numbers = range(1, len(sheets) + 1)
    tabs = "".join(f'<sheet name="Лист{n}" sheetId="{n}" r:id="rId{n}"/>' for n in numbers)
    links = "".join(f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in numbers)
    column = f'<cols><col min="{hidden_column}" max="{hidden_column}" hidden="1"/></cols>'
    ranges = "".join(f'<mergeCell ref="{ref}"/>' for ref in merged)
    with zipfile.ZipFile(path, "w") as book:
        for n, rows in zip(numbers, sheets, strict=True):
            body = "".join(
                f'<row r="{r}"{" hidden=" + quoteattr("1") if r in hidden_rows else ""}>'
                + "".join(_cell(f"{chr(65 + c)}{r}", cell, formats) for c, cell in enumerate(row))
                + "</row>"
                for r, row in enumerate(rows, start=1)
            )
            book.writestr(
                f"xl/worksheets/sheet{n}.xml",
                f"<worksheet {_NS}>{column if hidden_column else ''}<sheetData>{body}</sheetData>"
                f"<mergeCells>{ranges}</mergeCells></worksheet>",
            )
        book.writestr(
            "xl/workbook.xml",
            f'<workbook {_NS} xmlns:r="{_OFFICE}"><workbookPr date1904="{int(from_1904)}"/>'
            f"<sheets>{tabs}</sheets></workbook>",
        )
        book.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{links}</Relationships>',
        )
        written = "".join(
            f'<numFmt numFmtId="{163 + n}" formatCode={quoteattr(code)}/>'
            for n, code in enumerate(formats, 1)
        )
        styles = "".join(f'<xf numFmtId="{163 + n}"/>' for n in range(1, len(formats) + 1))
        book.writestr(
            "xl/styles.xml",
            f'<styleSheet {_NS}><numFmts>{written}</numFmts><cellXfs><xf numFmtId="0"/>{styles}</cellXfs></styleSheet>',
        )
    return path


COLUMNS = ["Шифр", "Ед.", "Кол-во", "Цена", "Сумма"]
LINE: list[Cell] = ["GESN-01", "м3", "10", "3250", "32500"]


def test_a_figure_is_read_with_the_digits_excel_keeps(tmp_path: Path) -> None:
    # The file holds binary doubles: 36.9 with a tail, 10 with an exponent.
    line = ["GESN-01", "м3", "36.900000000000006", "1E1", "3.69E2"]
    act = parse_ks2_act_full(tabular_ks2_to_xml(_book(tmp_path / "акт.xlsx", [COLUMNS, line])))
    assert [str(f) for f in (act.lines[0].billed_qty, act.lines[0].claimed_total)] == ["36.9", "369"]


def test_a_value_left_under_a_merged_cell_is_not_read(tmp_path: Path) -> None:
    # «Итого» is merged over the quantity and the price, which still hold figures of a work.
    rows = [COLUMNS, LINE, ["Итого", "компл", "1", "32500", "32500"]]
    book = _book(tmp_path / "акт.xlsx", rows, merged=["A3:D3"])
    assert parse_ks2_act_full(tabular_ks2_to_xml(book)).printed_total == 32500
    with pytest.raises(ValueError, match="calls itself a total"):
        tabular_ks2_to_xml(_book(tmp_path / "2.xlsx", rows))
    with pytest.raises(ValueError, match="merged cells one over another in row 3"):
        read_xlsx_sheets(_book(tmp_path / "3.xlsx", rows, merged=["A3:D3", "B2:B4"]))


@pytest.mark.parametrize(
    ("day", "shown", "from_1904"),
    [
        ("46112", "dd.mm.yyyy", False),
        ("44650", "dd.mm.yyyy", True),
        ("46112", '[$-419]d mmmm yyyy" г.";@', False),
    ],
)
def test_a_day_number_is_the_date_it_shows(tmp_path: Path, day: str, shown: str, from_1904: bool) -> None:
    rows: list[Sequence[Cell]] = [["Номер документа", "Дата составления"], ["7", (day, shown)], COLUMNS, LINE]
    act = tabular_ks2_to_xml(_book(tmp_path / "акт.xlsx", rows, from_1904=from_1904))
    assert '<KS2Act actId="7" date="2026-03-31">' in act


@pytest.mark.parametrize(
    ("row", "column", "cell", "why"),
    [
        (2, 2, ("46112", "=TODAY()"), "cells B2 .* hold Excel formulas"),
        (2, 1, ("7", "=6+1"), "cells A2 .* hold Excel formulas"),
        (4, 3, ("10", "=C5/2"), "cells C4 .* hold Excel formulas"),
        (4, 5, ("32500", '"1"#,##0'), "cells E4 .* show other digits"),  # 132 500 on the screen
        (4, 5, ("32500", "#,##0,"), "cells E4 .* show other digits"),  # 33 on the screen
        (4, 5, ("32500", ";;;"), "cells E4 .* show other digits"),  # nothing on the screen
        (4, 3, ("10", '0.00" м3"'), ""),
        (4, 5, ("32500", "#,##0.00\\ [$₽-419]"), ""),
    ],
)
def test_a_figure_that_shows_otherwise_is_not_checked(
    tmp_path: Path, row: int, column: int, cell: Cell, why: str
) -> None:
    rows: list[list[Cell]] = [
        ["Номер документа", "Дата составления"],
        ["7", ("46112", "dd.mm.yyyy")],
        [*COLUMNS],
        [*LINE],
    ]
    rows[row - 1][column - 1] = cell
    book = _book(tmp_path / "акт.xlsx", rows)
    if why:
        with pytest.raises(ValueError, match=why):
            tabular_ks2_to_xml(book)
    else:
        assert audit_construction_package(GGE, [tabular_ks2_to_xml(book)]).findings == []


# ---- CSV -------------------------------------------------------------------------------------------------


def test_a_csv_file_is_read_as_a_spreadsheet_opens_it() -> None:
    table = [["Шифр", "Кол-во", "Цена"], ["GESN-01", "10,5", "3250"]]
    for separator, text in (
        (";", "Шифр;Кол-во;Цена\nGESN-01;10,5;3250\n"),
        ("\t", "Шифр\tКол-во\tЦена\nGESN-01\t10,5\t3250\n"),
        (",", 'Шифр,Кол-во,Цена\nGESN-01,"10,5",3250\n'),
        ("|", "sep=|\nШифр|Кол-во|Цена\nGESN-01|10,5|3250\n"),  # the file names its separator
        (";", "Шифр;Кол-во;Цена\rGESN-01;10,5;3250\r"),  # lines of an old Mac
    ):
        assert parse_csv(text.encode("utf-8")) == (table, separator)
        assert parse_csv(text.encode("cp1251")) == (table, separator)
    # A message names the row a text editor shows, whatever stands in the cells above it.
    rows, _ = parse_csv('Шифр;Кол-во;Цена\n\n"GESN\n01";1;2\nGESN-02;3;4\n'.encode())
    assert [row.number for row in rows] == [1, 3, 5]


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("Шифр;Кол-во;Цена\n" + "1" * 200_000 + ";1;2", "Malformed CSV file"),
        ("sep=\r\nШифр;Кол-во;Цена\n", "as its separator"),
        ('sep="\nШифр"Кол-во"Цена\n', "as its separator"),
        ("sep=0\nШифр0Кол-во0Цена\n", "as its separator"),
        ("Шифр;Кол-во;Цена\n" * 50_001, "exceeds row limit"),
    ],
    ids=["field-too-long", "empty-sep", "quote-sep", "digit-sep", "too-many-rows"],
)
def test_a_csv_file_that_cannot_be_a_table_is_refused(text: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        parse_csv(text.encode("utf-8"))


# ---- The volumes of a journal ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "row", "done"),
    [
        # Two years: 60 in 2025 and 30 in January. The total of a year does not hide the next one.
        ("Шифр;2025 год;;;2026 год\n;ноябрь;декабрь;всего;январь", "G;30;30;60;30", 90),
        ("Шифр;2025;;2026;\n;ноябрь;декабрь;январь;февраль", "G;10;20;30;40", 100),
        # The months of this year are filled, its total is not yet.
        ("Шифр;2026 год;;\n;январь;февраль;с начала года", "G;10;20;", 30),
        ("Шифр;Выполнено;;\n;январь;февраль;с начала строительства", "G;10;20;90", 90),
        ("Шифр;Выполнено;;\n;январь;февраль;с начала строительства", "G;10;20;25", 30),
        ("Шифр;Выполнено ранее;За отчётный период", "G;40;60", 100),
        ("Шифр;Выполнено на 01.01.2026;январь 2026", "G;40;5", 45),
        # The estimate and what is left of it are not work done.
        ("Шифр;Количество по смете;Выполнено;Остаток объёма", "G;100;40;60", 40),
        # A volume given back in one month is taken off the others.
        ("Шифр;январь;февраль", "G;10;-4", 6),
        ("Шифр;2025 год;2026 год\n;всего;январь", "G;60;-4", 56),
        # Money done by months is no volume.
        ("Шифр;Количество;;Стоимость, руб.;\n;январь;февраль;январь;февраль", "G;4;6;13000;19500", 10),
        ("Шифр;Количество;;Стоимость, руб.;\n;по смете;выполнено;по смете;выполнено", "G;9;4;29250;13000", 4),
        ("Шифр;Выполнено, м3;Выполнено, руб.", "G;4;13000", 4),
    ],
)
def test_the_volume_done_is_put_together(tmp_path: Path, header: str, row: str, done: int) -> None:
    (read,) = load_tabular_ks6a(_file(tmp_path, header, row, name="журнал.csv"))
    assert (read.code, read.qty) == ("G", done)


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        (("Шифр;Выполнено;Выполнено", "G;10;20"), "several columns for the volume done"),
        (("Шифр;Выполнено за период", "G;10"), "states only the volume of one period"),
        (("Шифр;Количество по смете", "G;10"), "states only the quantity of the estimate"),
        (("Шифр;Плановое количество", "G;10"), "has no column of the volume done"),
        (("Шифр;Кол-во", "G;10", ";5"), "row 3: a volume of no named work"),
        (("Шифр;Кол-во", "G;-4"), "Negative or non-finite KS-6a quantity for 'G': -4"),
        (("Шифр;Кол-во", "G;десять 10 м3"), "Invalid KS-6a quantity for 'G'"),
        (("Акт о приемке выполненных работ № 5;", "Шифр;Кол-во", "G;10"), "is not a KS-6a journal"),
    ],
)
def test_a_journal_that_leaves_the_volume_in_doubt_is_refused(
    tmp_path: Path, rows: Sequence[str], why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        load_tabular_ks6a(_file(tmp_path, *rows, name="журнал.csv"))


def test_the_rows_of_a_journal_name_their_works(tmp_path: Path) -> None:
    def rows(*lines: str) -> list[tuple[str, str, str, int]]:
        journal = load_tabular_ks6a(_file(tmp_path, *lines, name="журнал.csv"))
        return [(row.section, row.position, row.code, int(row.qty)) for row in journal]

    by_sections = (
        "Шифр;Ед.;Кол-во",
        "Раздел 1. Подвал;;",
        "G;м3;10",
        "Итого;;10",
        "Раздел 2. Этаж;;",
        "G;м3;20",
    )
    assert rows(*by_sections) == [("1", "", "G", 10), ("2", "", "G", 20)]
    assert rows("Поз. по смете;Наименование;Кол-во", "12;Бетон;10") == [("", "12", "", 10)]
    # «№ п/п» with points cites the estimate where the table has nothing else to cite it by.
    assert rows("№;Наименование;Выполнено", "2.1.3;Бетон;10") == [("", "2.1.3", "", 10)]
    # A row for every month of one work: the check adds them up.
    assert rows("Период;Шифр;Кол-во", "январь 2026;G;40", "февраль 2026;G;10") == [
        ("", "", "G", 40),
        ("", "", "G", 10),
    ]


def test_a_hidden_volume_of_the_journal_is_never_lost(tmp_path: Path) -> None:
    months: list[Cell] = ["Шифр", ("46023", "mmm yyyy"), ("46054", "mmm yyyy")]  # January and February
    work: list[Cell] = ["G", "10", "20"]
    rows = load_tabular_ks6a(_book(tmp_path / "1.xlsx", [months, work], hidden_column=2))
    assert [row.qty for row in rows] == [30]  # a collapsed month still counts
    with pytest.raises(ValueError, match=r"hidden rows with volumes \(3-4, 6\)"):
        load_tabular_ks6a(_book(tmp_path / "2.xlsx", [months, *[work] * 5], hidden_rows=(3, 4, 6)))
    # A hidden column that does not say what it is of is left out like any other.
    plain = [["Шифр", "Кол-во", "Выполнено"], work]
    assert [row.qty for row in load_tabular_ks6a(_book(tmp_path / "3.xlsx", plain, hidden_column=2))] == [20]
    with pytest.raises(ValueError, match="2 sheets with a KS-6a table"):
        load_tabular_ks6a(_book(tmp_path / "4.xlsx", [months, work], [months, work]))
