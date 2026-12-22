"""An estimate laid out as a table: the contract estimate of a public contract, or a list of works.

The table has to prove its own reading: a volume by a price gives the cost, and the positions come to the
total without VAT. What does not is refused with the row a person has to look at.
"""

from __future__ import annotations

import csv
import io
import json
import random
import runpy
import zipfile
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pytest

from provero.cli import main as cli_main
from provero.estimate import ParsedEstimate, parse_estimate_full
from provero.messages_ru import detail_ru
from provero.tabular_io import read_estimate_text, read_ks2_text

ROOT = Path(__file__).resolve().parents[1]
Row = Sequence[str]
# Order 841/pr of the Minstroy, Appendix 1 to the Methodika.
FORM: list[Row] = [
    ["Приложение № 2 к контракту № 12 от 01.02.2026"],
    ["Смета контракта"],
    ["Капитальный ремонт школы № 5"],
    ["(наименование объекта)"],
    [
        "N п/п <1>",
        "Наименование конструктивных решений (элементов), комплексов (видов) работ, оборудования <1>",
        "Единица измерения <1>",
        "Количество (объем работ) <1>",
        "Цена на единицу измерения, без НДС руб.",
        "Стоимость всего, руб. <3>",
        "Страна происхождения оборудования <4>",
    ],
    ["1", "2", "3", "4", "5", "6", "7"],
]
WORKS: list[Row] = [
    ["1", "Разборка полов", "м2", "1 000", "250,50", "250 500,00", ""],
    ["2", "Фундаменты из бетона В25", "м3", "120,5", "10 000,00", "1 205 000,00", ""],
    # Equipment: «стоимость без НДС (стоимость с НДС)».
    ["3", "Насосная установка", "шт", "2", "500 000,00", "1 000 000,00 (1 220 000,00)", "Россия"],
]
TOTALS: list[Row] = [
    ["", "Итого:", "", "", "", "2 455 500,00"],
    ["", "Сумма НДС (ставка 22%) по позициям: 1–3", "", "", "", "540 210,00"],
    ["", "Всего с НДС:", "", "", "", "2 995 710,00"],
]
SIGNED: list[Row] = [
    ["Заказчик", "", "", "", "", "(должность, подпись, инициалы, фамилия)"],
    ["Подрядчик", "", "", "", "", "(должность, подпись, инициалы, фамилия)"],
]


def _csv(path: Path, rows: Sequence[Row]) -> Path:
    out = io.StringIO()
    csv.writer(out, delimiter=";", lineterminator="\n").writerows(rows)
    path.write_text(out.getvalue(), encoding="utf-8")
    return path


def _read(tmp_path: Path, *rows: Row, name: str = "смета.csv") -> ParsedEstimate:
    return parse_estimate_full(read_estimate_text(_csv(tmp_path / name, rows)))


def _refusal(tmp_path: Path, *rows: Row) -> str:
    """What the person is told of a table that is not read."""
    with pytest.raises(ValueError) as refused:
        _read(tmp_path, *rows)
    said = detail_ru(str(refused.value))
    assert said != str(refused.value)
    return said


def _positions(estimate: ParsedEstimate) -> list[tuple[str, str, Decimal, Decimal]]:
    return [(key, item.name, item.approved_qty, item.unit_price) for key, item in estimate.items.items()]


def test_the_official_form_of_a_contract_estimate(tmp_path: Path) -> None:
    estimate = _read(tmp_path, *FORM, *WORKS, *TOTALS, *SIGNED)
    assert _positions(estimate) == [
        ("#1", "Разборка полов", 1000, Decimal("250.50")),
        ("#2", "Фундаменты из бетона В25", Decimal("120.5"), 10000),
        ("#3", "Насосная установка", 2, 500000),
    ]
    assert (estimate.object_id, estimate.source_format) == ("Капитальный ремонт школы № 5", "table")
    assert (estimate.vat_rate_pct, estimate.total_apart, estimate.unread) == (22, False, ())
    assert [item.unit for item in estimate.items.values()] == ["м2", "м3", "шт"]
    # The grade stands in the name, and so do the grades of the acts made by this estimate.
    assert estimate.items["#2"].material_grade == "В25"


def test_of_two_editions_the_corrected_one_is_in_force(tmp_path: Path) -> None:
    head: list[Row] = [
        ["Смета контракта (с учетом изменения)"],
        ["№ п/п", "Наименование работ", "Единица измерения", "Количество (объем работ)", ""]
        + ["Цена на единицу измерения, без НДС руб.", "", "Стоимость всего, руб.", ""],
        [
            "",
            "",
            "",
            *["Перво начальный", "С учетом корректировки"],
            *["Первоначальный", "С учетом корректировки"] * 2,
        ],
        ["1", "2", "3", "4", "5", "6", "7", "8", "9"],
    ]
    estimate = _read(
        tmp_path,
        *head,
        ["1", "Полы", "м2", "100", "", "200", "", "20 000", ""],  # nothing has changed
        ["2", "Окна", "шт", "10", "12", "9 000", "", "90 000", "108 000"],  # by the price it had
        ["3", "Кровля", "м2", "50", "-", "1 000", "-", "50 000", "-"],  # left out of the contract
        ["4", "Двери", "шт", "", "3", "", "15 000", "", "45 000"],  # added to it
        ["", "Итого:", "", "", "", "", "", "160 000", "173 000"],
    )
    assert _positions(estimate) == [
        ("#1", "Полы", 100, 200),
        ("#2", "Окна", 12, 9000),
        ("#3", "Кровля", 0, 1000),
        ("#4", "Двери", 3, 15000),
    ]
    assert not estimate.total_apart


def test_a_row_that_others_continue_and_add_up_to_is_their_heading(tmp_path: Path) -> None:
    under: list[Row] = [
        ["1.1", "Полы", "м2", "1000", "250,5", "250 500"],
        ["1.2", "Вывоз мусора", "т", "50", "1000", "50 000"],
        ["2", "Кровля", "м2", "10", "100", "1 000"],
        ["", "Итого", "", "", "", "301 500"],
    ]
    for heading in (
        ["1", "Подготовка", "", "", "", "300 500"],
        ["1.", "Подготовка", "компл", "1", "300 500", "300 500"],
        ["1", "Подготовка", "компл", "", "", "300 500"],
        ["1", "Подготовка"],
    ):
        assert list(_read(tmp_path, *FORM, heading, *under).items) == ["#1.1", "#1.2", "#2"]
    # Some programs number a material under its work («1.1»), and its cost is not in the work's.
    estimate = _read(
        tmp_path,
        *FORM,
        ["1", "Бетонирование", "м3", "100", "2000", "200 000"],
        ["1.1", "Бетон В25", "м3", "101,5", "5000", "507 500"],
        ["", "Итого", "", "", "", "707 500"],
    )
    assert list(estimate.items) == ["#1", "#1.1"]
    assert not estimate.total_apart


def test_numbers_that_begin_anew_in_each_section(tmp_path: Path) -> None:
    estimate = _read(
        tmp_path,
        *FORM,
        ["Раздел 1. Полы", "", "", "", "", "250 500,00"],
        WORKS[0],
        ["", "Итого по разделу 1", "", "", "", "250 500,00"],
        ["", "НДС 22%", "", "", "", "55 110,00"],
        ["Раздел 2. Фундаменты"],
        FORM[4],  # the next page
        FORM[5],
        ["1", *WORKS[1][1:]],
        ["", "Итого по разделу 2", "", "", "", "1 205 000,00"],
        ["", "НДС 22%", "", "", "", "265 100,00"],
        ["", "Всего по разделу 2 с НДС", "", "", "", "1 470 100,00"],
        ["", "Итого по смете контракта", "", "", "", "1 455 500,00"],
        ["", "НДС", "22%", "", "", "320 210,00"],
        ["", "Всего с НДС", "", "", "", "1 775 710,00"],
    )
    assert list(estimate.items) == ["1::#1", "2::#1"]
    assert (estimate.vat_rate_pct, estimate.total_apart) == (22, False)


def test_a_list_of_works_with_codes_and_no_prices(tmp_path: Path) -> None:
    estimate = _read(
        tmp_path,
        ["Шифр", "Наименование работ", "Ед. изм.", "Объём", "Стоимость, руб."],
        ["ГЭСН06-01-001-01", "Бетонная подготовка", "100 м3", "0,5", "163 800,00"],
        ["", "Уборка", "компл", "0", "0"],
        ["Итого", "", "", "", "163 800,00"],
        name="ведомость.csv",
    )
    first, second = estimate.items.values()
    assert (first.code, first.unit, first.unit_price) == ("ГЭСН06-01-001-01", "100 м3", 327600)
    assert (second.code, second.approved_qty, second.unit_price) == ("", 0, 0)
    assert estimate.object_id == "ведомость"  # the table names no object, and the file is all there is


@pytest.mark.parametrize(
    ("rows", "rate"),
    [
        ([["", "Итого", "", "", "", "1 455 500"], ["", "НДС не облагается"], ["", "Всего", "", "", "", "1455500"]], None),
        ([["", "Итого без НДС", "", "", "", "1455500"], ["", "НДС 0%", "", "", "", "0,00"], ["", "Всего с НДС", "", "", "", "1455500"]], 0),
        ([["", "Всего", "", "", "", "1775710"], ["", "в том числе НДС 22%", "", "", "", "320210"]], 22),
        ([["", "Итого", "", "", "", "1455500"], ["", "Налог на добавленную стоимость 22 %", "", "", "", "320210"], ["", "Всего", "", "", "", "1775710"]], 22),
        # Two rates: the act or 1C says which one its works have.
        ([["", "Итого", "", "", "", "1455500"], ["", "НДС 22 %", "", "", "", "55110"], ["", "НДС 10 %", "", "", "", "120500"], ["", "Всего с НДС", "", "", "", "1631110"]], None),
        # A sum in whole roubles is the same sum.
        ([["", "Итого", "", "", "", "1455499"]], None),
        # The price comes down for the whole contract, and the positions hold the lower ones already.
        ([["", "Итого по ценам НМЦК", "", "", "", "1600000"], ["", "Итого с коэффициентом снижения", "", "", "", "1455500"]], None),
    ],
)  # fmt: skip
def test_the_positions_come_to_the_total_without_vat(
    tmp_path: Path, rows: list[Row], rate: int | None
) -> None:
    estimate = _read(tmp_path, *FORM, *WORKS[:2], *rows)
    assert (len(estimate.items), estimate.total_apart, estimate.vat_rate_pct) == (2, False, rate)


@pytest.mark.parametrize(
    "rows",
    [
        # Costs that are no position: an act cannot bill them, and the answer says that they are there.
        [["3", "Непредвиденные затраты", "", "", "", "29110"], ["", "Итого", "", "", "", "1484610"]],
        [["3", "Непредвиденные затраты", "руб.", "", "", "29110"], ["", "Итого", "", "", "", "1484610"]],
        [["", "Итого", "", "", "", "1455500"], ["", "Всего с накладными расходами", "", "", "", "1700000"]],
        [["", "Итого", "", "", "", "1455500"], ["", "НДС 22%", "", "", "", "374000"], ["", "Всего с НДС", "", "", "", "2074000"]],
        # A position that was not read, its number and its name being a picture, say.
        [["", "Итого", "", "", "", "2455500"]],
    ],
)  # fmt: skip
def test_a_total_above_the_positions_is_named_in_the_answer(tmp_path: Path, rows: list[Row]) -> None:
    estimate = _read(tmp_path, *FORM, *WORKS[:2], *rows)
    assert (len(estimate.items), estimate.total_apart) == (2, True)


@pytest.mark.parametrize(
    ("rows", "said"),
    [
        ([], "под позициями нет итога сметы без НДС"),
        ([["", "Всего с НДС", "", "", "", "1900000"]], "под позициями нет итога сметы без НДС"),
        # A row counted twice would let the work be paid for twice.
        ([WORKS[1], ["", "Итого", "", "", "", "1455500"]], "в сумме дают 2 660 500,00 ₽, больше итога сметы 1 455 500 ₽"),
        ([["", "Итого", "", "", "", "1455500"], ["", "Итого с учетом снижения 0,95", "", "", "", "1382725"]], "итог уменьшен коэффициентом"),
        # Prices with the tax in them would let it be paid on every line.
        ([["", "Всего с НДС", "", "", "", "1455500"]], "цены в смете с НДС"),
        ([["", "Итого", "", "", "", "1455500"], ["", "в т.ч. НДС 22%", "", "", "", "262467"]], "цены в смете с НДС"),
        ([["", "Итого", "", "", "", "1455500"], ["", "НДС 22%", "", "", "", "262467,21"]], "цены в смете с НДС"),
        ([["", "Итого без НДС", "", "", "", "1193032,79"], ["", "НДС", "", "", "", "262467,21"], ["", "Итого", "", "", "", "1455500"]], "цены в смете с НДС"),
        # A position that lacks a figure, has a wrong one or none that can be read.
        ([["3", "Охрана", "мес", "", "", "29110"], ["", "Итого", "", "", "", "1484610"]], "строка 9: заполнена не полностью"),
        ([["3", "Кровля", "м2", "100", "250", ""], ["", "Итого", "", "", "", "1480500"]], "строка 9: заполнена не полностью"),
        ([["3", "Кровля", "м2", "", "250", ""], ["", "Итого", "", "", "", "1480500"]], "строка 9: заполнена не полностью"),
        ([["3", "Кровля", "м2", "100", "250", "30 000"], ["", "Итого", "", "", "", "1485500"]], "строка 9: объём 100 на цену 250 не даёт стоимость 30 000"),
        ([["3", "Кровля", "м2", "0", "", "30 000"], ["", "Итого", "", "", "", "1485500"]], "строка 9: объём 0 на цену"),
        ([["3", "Кровля", "м2", "100 м2", "250", "25 000"], ["", "Итого", "", "", "", "1480500"]], "строка 9: «100 м2» не читается как число"),
        ([["3", "Кровля", "м2", "100", "250", "25 000 (24 000)"], ["", "Итого", "", "", "", "1480500"]], "не читается как число"),
        ([["3", "Исключается кровля", "м2", "-100", "250", "-25 000"], ["", "Итого", "", "", "", "1430500"]], "строка 9: объём, цена или стоимость меньше нуля"),
        ([["3", "", "м2", "100", "250", "25 000"], ["", "Итого", "", "", "", "1480500"]], "строка 9: стоимость есть, а работа не названа"),
    ],
)  # fmt: skip
def test_a_table_that_contradicts_itself_is_refused_with_the_reason(
    tmp_path: Path, rows: list[Row], said: str
) -> None:
    assert said in _refusal(tmp_path, *FORM, *WORKS[:2], *rows)


@pytest.mark.parametrize(
    ("title", "said"),
    [
        ("Проект сметы контракта", "это проект сметы контракта, цены в нём до снижения на закупке"),
        ("Акт № 5 о приемке выполненных работ", "это не смета"),
        ("Журнал учета выполненных работ", "это не смета"),
        ("Справка о стоимости выполненных работ и затрат", "это не смета"),
        ("Локальный сметный расчет (смета) № 02-01-01", "Выгрузите смету из сметной программы в файл .gge"),
    ],
)
def test_another_document_is_not_an_estimate(tmp_path: Path, title: str, said: str) -> None:
    assert said in _refusal(tmp_path, [title], *FORM[4:], *WORKS, *TOTALS)


@pytest.mark.parametrize(
    ("captions", "said"),
    [
        (["№", "Наименование работ", "Ед. изм.", "Количество"], "не найдена таблица сметы"),
        (["Наименование работ", "Кол-во", "Стоимость с НДС, руб."], "В файле есть только «Стоимость с НДС, руб.»"),
        (["Наименование работ", "Кол-во", "Стоимость, тыс. руб."], "В файле есть только «Стоимость, тыс. руб.»"),
        (["Наименование работ", "Кол-во", "Стоимость в базисных ценах"], "нет нужной графы"),
        (["Наименование работ", "Выполненный объём", "Стоимость"], "В файле есть только «Выполненный объём»"),
        (["Наименование работ", "Кол-во", "Стоимость работ", "Стоимость материалов"], "сразу несколько граф"),
    ],
)  # fmt: skip
def test_the_columns_an_estimate_must_have(tmp_path: Path, captions: list[str], said: str) -> None:
    assert said in _refusal(tmp_path, captions, ["Кровля", *["1"] * (len(captions) - 1)])


def test_columns_of_no_use_do_not_stand_in_for_the_approved_ones(tmp_path: Path) -> None:
    captions = ["№", "Работы", "Ед.", "Количество", "Выполнено количество", "Остаток", "Цена по НМЦК, руб."]
    captions += [
        "Цена контракта, руб.",
        "Стоимость, руб.",
        "Стоимость с НДС, руб.",
        "в т.ч. материалы, стоимость",
    ]
    estimate = _read(
        tmp_path,
        captions,
        ["1", "Кровля", "м2", "100", "40", "60", "300", "250", "25 000", "30 500", "9 000"],
        ["", "Итого", "", "", "", "", "", "", "25 000", "30 500", "9 000"],
    )
    assert _positions(estimate) == [("#1", "Кровля", 100, 250)]


# ---- Workbooks -----------------------------------------------------------------------------------------

_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def _sheet(rows: Sequence[Row], marks: dict[str, str] | None = None, hidden: int = 0) -> str:
    """A sheet of text and numbers. `marks` are what the cells of some addresses have besides: a style
    («s="1"») or a formula («<f>…</f>»)."""
    body = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            mark = (marks or {}).get(ref, "")
            style, formula = (mark, "") if mark.startswith("s=") else ("", mark)
            figure = value.replace(" ", "").replace(",", ".")
            if figure.replace(".", "", 1).isdigit():
                cells.append(f'<c r="{ref}" {style}>{formula}<v>{figure}</v></c>')
            elif value:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        body.append(
            f'<row r="{r}"{" hidden=" + chr(34) + "1" + chr(34) if r == hidden else ""}>{"".join(cells)}</row>'
        )
    return f"<worksheet {_NS}><sheetData>{''.join(body)}</sheetData></worksheet>"


def _book(path: Path, *sheets: str) -> Path:
    numbers = range(1, len(sheets) + 1)
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    tabs = "".join(f'<sheet name="Лист{n}" sheetId="{n}" r:id="rId{n}"/>' for n in numbers)
    links = "".join(
        f'<Relationship Id="rId{n}" Type="{office}/worksheet" Target="worksheets/sheet{n}.xml"/>'
        for n in numbers
    )
    links += f'<Relationship Id="rId99" Type="{office}/styles" Target="styles.xml"/>'
    styles = (
        f'<styleSheet {_NS}><numFmts><numFmt numFmtId="170" formatCode="#,##0,&quot; тыс.&quot;"/></numFmts>'
        '<cellXfs><xf numFmtId="0"/><xf numFmtId="170"/><xf numFmtId="4"/></cellXfs></styleSheet>'
    )
    package = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(path, "w") as book:
        book.writestr(
            "xl/workbook.xml", f'<workbook {_NS} xmlns:r="{office}"><sheets>{tabs}</sheets></workbook>'
        )
        book.writestr(
            "xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{package}">{links}</Relationships>'
        )
        book.writestr("xl/styles.xml", styles)
        for n, sheet in zip(numbers, sheets, strict=True):
            book.writestr(f"xl/worksheets/sheet{n}.xml", sheet)
    return path


def test_a_workbook_says_the_same_as_the_csv(tmp_path: Path) -> None:
    rows = [*FORM, *WORKS, *TOTALS, *SIGNED]
    # The customer counts by formulas: their saved values are what the estimate shows.
    marks = {"F7": "<f>D7*E7</f>", "F8": 's="2"', "F10": "<f>SUM(F7:F9)</f>"}
    book = _book(tmp_path / "смета.xlsx", _sheet(rows, marks))
    assert parse_estimate_full(read_estimate_text(book)) == _read(tmp_path, *rows)


def test_what_a_person_does_not_see_is_not_approved(tmp_path: Path) -> None:
    rows = [*FORM, *WORKS, *TOTALS]
    thousands = _book(tmp_path / "формат.xlsx", _sheet(rows, {"F8": 's="1"'}))
    with pytest.raises(ValueError, match="show other digits") as refused:
        read_estimate_text(thousands)
    assert "в ячейках F8 видно не то число" in detail_ru(str(refused.value))
    hidden = parse_estimate_full(read_estimate_text(_book(tmp_path / "строка.xlsx", _sheet(rows, hidden=8))))
    assert list(hidden.items) == ["#1", "#3"]
    assert hidden.total_apart


def test_the_sheet_that_calls_itself_the_contract_estimate(tmp_path: Path) -> None:
    estimate = _sheet([*FORM, *WORKS, *TOTALS])
    list_of_works = _sheet([*FORM[4:], *WORKS, *TOTALS])
    act = _sheet([["Акт № 1 о приемке выполненных работ"], *FORM[4:], *WORKS, *TOTALS])
    for others in ([list_of_works, estimate], [act, estimate], [act, list_of_works]):
        assert len(parse_estimate_full(read_estimate_text(_book(tmp_path / "b.xlsx", *others))).items) == 3
    for twice in ([estimate, estimate], [list_of_works, act, list_of_works]):
        with pytest.raises(ValueError, match="2 sheets with an estimate"):
            read_estimate_text(_book(tmp_path / "b.xlsx", *twice))


# ---- What the check makes of it ------------------------------------------------------------------------

ACT: list[Row] = [
    ["Акт о приемке выполненных работ № 1 от 28.02.2026"],
    ["Номер по порядку", "Номер позиции по смете", "Наименование работ", "Номер единичной расценки"]
    + ["Единица измерения", "Количество", "Цена за единицу, руб.", "Стоимость, руб."],
    ["1", "1", "Разборка полов", "", "м2", "400", "250,50", "100 200,00"],
    ["2", "2", "Фундаменты из бетона В25", "", "м3", "120,5", "10 000,00", "1 205 000,00"],
    ["", "", "Итого", "", "", "", "", "1 305 200,00"],
    ["", "", "Сумма НДС 22 %", "", "", "", "", "287 144,00"],
    ["", "", "Всего с учетом НДС", "", "", "", "", "1 592 344,00"],
]


def _audit(capsys: Any, *args: str) -> tuple[int, dict[str, Any]]:
    code = cli_main(["audit", *args])
    out, err = capsys.readouterr()
    return code, json.loads(out or err)


def test_an_act_is_checked_against_a_contract_estimate_in_excel(tmp_path: Path, capsys: Any) -> None:
    estimate = str(_book(tmp_path / "смета.xlsx", _sheet([*FORM, *WORKS, *TOTALS, *SIGNED])))
    act = str(_csv(tmp_path / "акт.csv", ACT))
    code, report = _audit(capsys, "--gge", estimate, "--ks2", act, "--no-prior-acts")
    assert (code, report["final_verdict"], report["audit"]["not_checked"]) == (0, "VERIFIED", [])
    # The same work at another price, more of it than approved, and a work that nobody approved.
    rows = [list(row) for row in ACT[:4]]
    rows[2][5:] = ["400", "260,50", "104 200,00"]
    rows[3][5:] = ["130,5", "10 000,00", "1 305 000,00"]
    rows.append(["3", "", "Уборка снега", "", "м2", "10", "100,00", "1 000,00"])
    code, report = _audit(capsys, "--gge", estimate, "--ks2", str(_csv(tmp_path / "2.csv", rows)))
    found = [(f["finding_type"], f["overpayment_rub"]) for f in report["audit"]["findings"]]
    assert (code, report["final_verdict"]) == (2, "BLOCKED_OVERPAYMENT")
    assert found == [
        ("PRICE_OVERCHARGE", "4000.00"),
        ("DOUBLE_BILLING", "100000.00"),
        ("UNKNOWN_CODE", "1000.00"),
    ]


def test_files_given_in_place_of_one_another(tmp_path: Path, capsys: Any) -> None:
    estimate = str(_csv(tmp_path / "смета.csv", [*FORM, *WORKS, *TOTALS]))
    act = str(_csv(tmp_path / "акт.csv", ACT))
    code, answer = _audit(capsys, "--gge", act, "--ks2", estimate)
    assert (code, answer["error"]) == (
        1,
        "акт.csv: это не смета. Судя по заголовку, это другой документ: акт, справка КС-3 или журнал КС-6а",
    )
    with pytest.raises(ValueError, match="is not a KS-2 act: it calls itself contract estimate"):
        read_ks2_text(Path(estimate))


@pytest.mark.parametrize(
    ("start", "name", "said"),
    [
        (b"%PDF-1.7", "смета.pdf", "это файл PDF"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "смета.xls", "это файл старого Office (.xls или .doc)"),
        (b"PK\x03\x04", "смета.ods", "это файл Office другого вида или архив"),
        (b"{\\rtf1", "смета.rtf", "это документ RTF"),
        (b"\xff\xd8\xff\xe0", "смета.gge", "это картинка"),
    ],
)
def test_a_file_that_is_no_table_and_no_xml(tmp_path: Path, start: bytes, name: str, said: str) -> None:
    (tmp_path / name).write_bytes(start + b" the rest")
    for read in (read_estimate_text, read_ks2_text):
        with pytest.raises(ValueError) as refused:
            read(tmp_path / name)
        answer = detail_ru(str(refused.value))
        assert answer.startswith(f"{name}: {said}")
        assert "Программа читает таблицы .xlsx и .csv" in answer


def test_a_plain_estimate_with_a_total_of_its_own() -> None:
    items = '<Item number="1" name="Полы" unit="м2" qty="3" unitPrice="100.00" cost="{}"/>'
    for total, cost, apart in (("300", "300", False), ("299", "300", False), ("350", "300", True)):
        for root in (
            f'<Estimate total="{total}">{{}}</Estimate>',
            f"<Estimate><Total>{total}</Total>{{}}</Estimate>",
        ):
            estimate = parse_estimate_full(root.format(items.format(cost)))
            assert (estimate.total_apart, estimate.unread) == (apart, ()), root


# ---- Any estimate comes back from its table ------------------------------------------------------------


def _russian(value: Decimal, rng: random.Random) -> str:
    text = f"{value:,f}" if rng.random() < 0.5 else f"{value:f}"
    text = text.replace(",", rng.choice([" ", "\u00a0"]))
    return text.replace(".", ",") if rng.random() < 0.7 else text


def _random_table(
    rng: random.Random,
) -> tuple[list[Row], list[tuple[str, str, Decimal, Decimal]], int | None]:
    """An estimate in one of the ways a customer lays it out, what it says and its VAT rate."""
    sections = rng.choice([0, 0, 1, 3])
    codes = rng.random() < 0.3
    prices = rng.random() < 0.8
    head = ["№ п/п", *(["Шифр"] if codes else []), "Наименование работ", "Ед. изм.", "Количество"]
    head += [*(["Цена за ед., руб."] if prices else []), "Стоимость, руб. (без НДС)"]
    width = len(head)

    def row(first: str, name: str, cost: Decimal | None = None, **cells: str) -> Row:
        out = [
            first,
            *([cells.get("code", "")] if codes else []),
            name,
            cells.get("unit", ""),
            cells.get("qty", ""),
        ]
        out += [cells.get("price", "")] if prices else []
        return [*out, "" if cost is None else _russian(cost, rng)]

    rows: list[Row] = [["Смета контракта"], ["Объект: Школа № 5"], head]
    if rng.random() < 0.5:
        rows.append([str(n) for n in range(1, width + 1)])
    said: list[tuple[str, str, Decimal, Decimal]] = []
    whole = Decimal(0)
    for section in range(1, sections + 1) if sections else [0]:
        if section:
            rows.append([f"Раздел {section}. Работы очереди {section}"])
        subtotal = Decimal(0)
        for group in range(1, rng.randint(2, 4)):
            parts = rng.choice([0, 0, 2, 3])
            lines = []
            for part in range(1, parts + 1) if parts else [0]:
                number = f"{group}.{part}" if part else str(group)
                qty = Decimal(rng.randint(1, 500_000)).scaleb(-rng.choice([0, 1, 3]))
                price = Decimal(rng.randint(100, 5_000_000)).scaleb(-2)
                cost = (qty * price).quantize(Decimal("0.01"))
                if not prices:  # it is worked out of the cost, to a kopeck
                    price = (cost / qty).quantize(Decimal("0.01"))
                name = f"Работа {section}-{number}"
                code = f"ГЭСН06-{section:02}-{group:03}-{part:02}" if codes else ""
                cells = {"unit": "м2", "qty": _russian(qty, rng), "price": _russian(price, rng), "code": code}
                lines.append(row(number + rng.choice(["", "."]), name, cost, **cells))
                key = code or f"#{number}"
                said.append((f"{section}::{key}" if section else key, name, qty, price))
                subtotal += cost
            if parts:
                of_these = sum(
                    (Decimal(line[-1].translate({32: None, 160: None, 44: 46})) for line in lines), Decimal(0)
                )
                rows.append(row(str(group), f"Группа {group}", rng.choice([None, of_these])))
            rows += lines
            if rng.random() < 0.1:  # the next page
                rows.append(head)
        if section and rng.random() < 0.5:
            rows.append(row("", f"Итого по разделу {section}", subtotal))
        whole += subtotal
    rate = rng.choice([None, 20, 22])
    rows.append(row("", rng.choice(["Итого", "Итого по смете", "Итого без НДС", "ИТОГО:"]), whole))
    if rate:
        vat = (whole * rate / 100).quantize(Decimal("0.01"))
        rows += [row("", f"НДС {rate}%", vat), row("", "Всего с НДС", whole + vat)]
    rows += [["Заказчик", "Иванов И. И."], ["М.П."]]
    return rows, said, rate


def test_any_estimate_comes_back_from_its_table(tmp_path: Path) -> None:
    rng = random.Random(20261222)
    for _ in range(300):
        rows, said, rate = _random_table(rng)
        estimate = _read(tmp_path, *rows)
        assert _positions(estimate) == said, rows
        assert (estimate.vat_rate_pct, estimate.total_apart, estimate.object_id) == (rate, False, "Школа № 5")


def test_the_contract_example_of_the_repository(tmp_path: Path, capsys: Any) -> None:
    """The three workbooks of the demo page: what the script writes, and the answer the documents name."""
    script = runpy.run_path(str(ROOT / "scripts" / "make_example_xlsx.py"))
    for name, rows in script["BOOKS"].items():
        with (
            zipfile.ZipFile(ROOT / "examples" / name) as committed,
            zipfile.ZipFile(io.BytesIO(rows())) as made,
        ):
            assert {part: committed.read(part) for part in committed.namelist()} == {
                part: made.read(part) for part in made.namelist()
            }, name
    files = [str(ROOT / "examples" / f"contract_{kind}.xlsx") for kind in ("estimate", "ks2", "ks6a")]
    code, report = _audit(
        capsys, "--gge", files[0], "--ks2", files[1], "--ks6a", files[2], "--known-acts", "1"
    )
    audit = report["audit"]
    assert (code, report["final_verdict"], audit["not_checked"]) == (2, "BLOCKED_OVERPAYMENT", [])
    assert sorted((f["finding_type"], f["overpayment_rub"]) for f in audit["findings"]) == [
        ("DOUBLE_BILLING", "300300.00"),
        ("PRICE_OVERCHARGE", "68000.00"),
        ("UNKNOWN_CODE", "85500.00"),
    ]
