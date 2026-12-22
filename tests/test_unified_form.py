"""The unified KS-2 form as 1C prints it, VAT by the act date (425-FZ) and grades read from work names.

A real act from 1C is not a flat table: the act number and date stand in a block above it, the
header spans two rows, a row of column numbers follows, «Раздел N» rows split the works, and the
VAT sits in a row under the total. The form has no grade column, so the grade is read from the
work name, and a Cyrillic «В25» is the same grade as a Latin «B25».
"""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.anonymizer import ConstructionAnonymizer
from provero.cli import main as cli_main
from provero.gge_parser import (
    KS2Line,
    audit_construction_package,
    billed_grade,
    grade_key,
    parse_ks2_act_full,
    vat_rate_on,
)
from provero.table_layout import is_column_number_row, total_kind
from provero.tabular_io import tabular_ks2_to_xml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
FORM = EXAMPLES / "ks2_unified_form.csv"
ESTIMATE_VAT_20 = (EXAMPLES / "simple_estimate_sections.xml").read_text(encoding="utf-8")  # VatRate="20"
ESTIMATE_VAT_22 = (EXAMPLES / "simple_estimate_vat22.xml").read_text(encoding="utf-8")  # VatRate="22"


def _form_rows() -> list[list[str]]:
    return [line.split(";") for line in FORM.read_text(encoding="utf-8").splitlines()]


def _cp1251_copy(tmp_path: Path, replace: dict[str, str] | None = None) -> Path:
    text = FORM.read_text(encoding="utf-8")
    for old, new in (replace or {}).items():
        assert old in text
        text = text.replace(old, new)
    path = tmp_path / "act_7.csv"
    path.write_bytes(text.replace("\n", "\r\n").encode("cp1251"))  # as 1C saves it on Windows
    return path


def _act(act_id: str, day: str, qty: int, vat: str, extra: str = "") -> str:
    total = Decimal(qty) * Decimal("3250.00")
    return (
        f'<KS2Act actId="{act_id}" date="{day}" vatTotal="{vat}"{extra}>'
        f'<Line lineNo="1" section="1" code="ГЭСН 06-01-001-01" unit="м3" grade="B25" '
        f'qty="{qty}" unitPrice="3250.00" total="{total:.2f}"/></KS2Act>'
    )


def test_the_form_reads_as_1c_prints_it(tmp_path: Path) -> None:
    act = parse_ks2_act_full(tabular_ks2_to_xml(_cp1251_copy(tmp_path)))
    assert act.act_id == "7"  # «Номер документа», not the file name
    assert act.act_date is not None and act.act_date.isoformat() == "2026-01-31"
    assert act.declared_vat_rub == Decimal("943088.28")  # the «НДС 22%» row, not «Всего с НДС»
    assert [(line.section, line.code, line.billed_qty) for line in act.lines] == [
        ("1", "ГЭСН 06-01-001-01", Decimal("300")),
        ("1", "ГЭСН 06-01-019-01", Decimal("45")),
        ("2", "ГЭСН 06-01-001-01", Decimal("240")),
        ("2", "ГЭСН 08-02-001-01", Decimal("200")),
    ]  # the «1 2 3 … 8» row is not a work line, «Раздел N» rows set the section
    assert act.lines[0].name == "Устройство фундаментных плит (бетон В25)"
    assert is_column_number_row(["1", "2", "3", "", "4"]) and not is_column_number_row(["1", "2", "4"])


def test_the_form_as_a_workbook_reads_the_same(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "make_example_xlsx", ROOT / "scripts" / "make_example_xlsx.py"
    )
    assert spec is not None and spec.loader is not None
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)
    rows = _form_rows()
    # Excel keeps a date as a day number: 46053 is 31.01.2026.
    rows = [[("46053" if cell == "31.01.2026" else cell) for cell in row] for row in rows]
    book = tmp_path / "act_7.xlsx"
    book.write_bytes(writer.workbook(rows))
    from_book = parse_ks2_act_full(tabular_ks2_to_xml(book))
    from_csv = parse_ks2_act_full(tabular_ks2_to_xml(_cp1251_copy(tmp_path)))
    assert from_book.act_date == from_csv.act_date
    assert from_book.declared_vat_rub == from_csv.declared_vat_rub
    assert [(x.section, x.code, x.billed_qty, x.claimed_total) for x in from_book.lines] == [
        (x.section, x.code, x.billed_qty, x.claimed_total) for x in from_csv.lines
    ]


def test_a_clean_form_passes_and_a_bad_one_is_stopped(tmp_path: Path) -> None:
    clean = audit_construction_package(ESTIMATE_VAT_20, [tabular_ks2_to_xml(_cp1251_copy(tmp_path))])
    assert clean.verdict == "VERIFIED", [f.detail for f in clean.findings]
    assert clean.vat_rate_pct == Decimal("22")  # works of January 2026, although the estimate says 20 %
    assert clean.total_claimed_vat_rub == Decimal("943088.28")

    bad_csv = _cp1251_copy(
        tmp_path,
        {
            "Устройство плит перекрытий (бетон В25)": "Устройство плит перекрытий (бетон В15)",
            ";;НДС 22%;;;;;943 088,28": ";;НДС 20%;;;;;857 352,98",
            ";;Всего с НДС;;;;;5 229 853,18": ";;Всего с НДС;;;;;5 144 117,88",  # consistent with 20 %
        },
    )
    bad = audit_construction_package(ESTIMATE_VAT_20, [tabular_ks2_to_xml(bad_csv)])
    found = {(f.finding_type, f.line_no) for f in bad.findings}
    assert found == {("MATERIAL_SUBSTITUTION", 3), ("VAT_MISMATCH", 0)}
    vat = next(f for f in bad.findings if f.finding_type == "VAT_MISMATCH")
    assert vat.detail.endswith("at 22% for works of 2026-01-31")


@pytest.mark.parametrize(
    ("estimate", "day", "vat", "mismatch"),
    [
        (ESTIMATE_VAT_22, "2025-12-20", "65000.00", False),  # works of 2025: 20 %, whatever the estimate says
        (ESTIMATE_VAT_20, "15.01.2026", "71500.00", False),  # works of 2026: 22 %
        (ESTIMATE_VAT_20, "2026-01-15", "65000.00", True),  # the old rate in 2026 is a mistake
        (ESTIMATE_VAT_22, "2025-12-31", "71500.00", True),  # and the new rate in 2025 too
    ],
)
def test_vat_follows_the_date_of_the_works(estimate: str, day: str, vat: str, mismatch: bool) -> None:
    result = audit_construction_package(estimate, [_act("A-1", day, 100, vat)])
    assert any(f.finding_type == "VAT_MISMATCH" for f in result.findings) is mismatch


def test_a_correction_keeps_the_rate_of_the_works_it_corrects() -> None:
    first = _act("A-2025", "2025-12-20", 100, "65000.00")
    storno = (
        '<KS2Act actId="S-2026" actType="STORNO" refActId="A-2025" date="2026-02-10" vatTotal="-6500.00">'
        '<Line lineNo="1" section="1" code="ГЭСН 06-01-001-01" unit="м3" grade="B25" '
        'qty="-10" unitPrice="3250.00" total="-32500.00"/></KS2Act>'
    )
    result = audit_construction_package(ESTIMATE_VAT_20, [first, storno])
    assert not [f for f in result.findings if f.finding_type == "VAT_MISMATCH"], result.findings
    assert result.vat_rate_pct == Decimal("20")


def test_acts_on_both_sides_of_the_new_year_have_no_single_rate() -> None:
    result = audit_construction_package(
        ESTIMATE_VAT_20,
        [_act("A-2025", "2025-12-20", 100, "65000.00"), _act("A-2026", "2026-01-20", 50, "35750.00")],
    )
    assert result.verdict == "VERIFIED", result.findings
    assert result.vat_rate_pct is None and result.total_claimed_vat_rub is None


def test_the_rate_rule_leaves_other_rates_and_undated_acts_alone() -> None:
    from datetime import date

    assert vat_rate_on(Decimal("20"), date(2026, 1, 1)) == Decimal("22")
    assert vat_rate_on(Decimal("22"), date(2025, 12, 31)) == Decimal("20")
    assert vat_rate_on(Decimal("10"), date(2026, 3, 1)) == Decimal("10")  # a reduced rate stays
    assert vat_rate_on(Decimal("20"), None) == Decimal("20")
    assert vat_rate_on(None, date(2026, 3, 1)) is None


def test_a_bad_date_is_an_input_error_in_russian(tmp_path: Path, capsys: Any) -> None:
    xml_act = _act("A-1", "31.02.2026", 100, "71500.00")
    result = audit_construction_package(ESTIMATE_VAT_20, [xml_act])
    assert result.verdict == "BLOCKED_MALFORMED"

    csv_act = _cp1251_copy(tmp_path, {";;;7;31.01.2026;": ";;;7;32.13.2026;"})
    code = cli_main(["audit", "--gge", str(EXAMPLES / "simple_estimate_sections.xml"), "--ks2", str(csv_act)])
    answer = json.loads(capsys.readouterr().out)
    assert code == 1
    assert answer["error"] == "в файле act_7.csv не читается дата «32.13.2026»"


def test_grades_compare_by_look_and_come_from_the_work_name() -> None:
    assert grade_key("В25") == grade_key("B25") and grade_key("А500С") == grade_key("A500C")
    assert grade_key("B7,5") == grade_key("В7.5") and grade_key("D500") == grade_key("Д500")

    def line(grade: str = "", name: str = "", stated: bool = False) -> KS2Line:
        one = Decimal(1)
        return KS2Line("A", 1, "C", "м3", grade, one, one, one, name=name, grade_stated=bool(grade) or stated)

    both = line(name="Плита из бетона В25 с армированием А500С")
    assert billed_grade(both, "A500C") == "А500С" and billed_grade(both, "B25") == "В25"
    assert billed_grade(line(name="Кладка стен"), "D500") is None  # the act does not say
    assert billed_grade(line(grade="B15", name="бетон В25"), "B25") == "B15"  # the column wins
    assert billed_grade(line(name="бетон В15, ранее В25"), "B25") == "В25"  # the approved one is named


def test_the_anonymizer_keeps_the_form_and_the_vat_side(tmp_path: Path) -> None:
    rows = _form_rows()
    # 60 days back would move 31.01.2026 into 2025 and change the VAT rate: dates move away from 1 January.
    anon = ConstructionAnonymizer(shift_days=-60, price_scale=Decimal("0.8")).anonymize_rows(rows)
    flat = [";".join(row) for row in anon]
    number_row = next(row for row in anon if any(cell.startswith("АКТ-") for cell in row))
    assert number_row[3].startswith("АКТ-")  # «Номер документа» is coded like every act number
    assert number_row[4] == "01.04.2026"  # «Дата составления», on the same side of the boundary
    assert "1;2;3;4;5;6;7;8" in flat  # the column numbers are layout, not a line to scale
    assert not any("Монолит-Строй" in r or "Девелопер Север" in r for r in flat)

    original = tmp_path / "original.csv"
    original.write_text(FORM.read_text(encoding="utf-8"), encoding="utf-8")
    masked = tmp_path / "masked.csv"
    masked.write_text("\n".join(flat) + "\n", encoding="utf-8")
    before = audit_construction_package(ESTIMATE_VAT_20, [tabular_ks2_to_xml(original)])
    after = audit_construction_package(ESTIMATE_VAT_20, [tabular_ks2_to_xml(masked)])
    assert before.verdict == after.verdict == "VERIFIED"
    assert before.vat_rate_pct == after.vat_rate_pct == Decimal("22")


def _official_layout() -> list[list[str]]:
    """Our own act laid out on the columns of the official two-page КС-2 blank (Госкомстат № 100).

    The blank spreads the table over merged cells (columns 0, 2, 5, 14, 16, 20, 24 and 29), breaks
    header cells into lines, repeats the header on its second page and numbers sections by hand.
    """
    rows = [[""] * 31 for _ in range(48)]

    def put(r: int, c: int, value: str) -> None:
        rows[r][c] = value

    put(0, 24, "Унифицированная форма № КС- 2")
    put(10, 1, "Подрядчик (Субподрядчик)")
    put(10, 9, "ООО «Монолит-Строй», Москва")
    put(15, 13, "Номер документа")
    put(15, 16, "Дата составления")
    put(15, 22, "Отчетный период")
    put(16, 22, "с")
    put(16, 26, "по")
    put(17, 11, "АКТ")
    put(17, 13, "12")
    put(17, 16, "28.02.2026")
    header = {0: "Номер", 5: "Наименование работ", 14: "Номер единичной расценки", 16: "Единица измерения"}
    sub = {
        0: "по\nпоряд-\nку",
        2: "позиции по смете",
        20: "количество",
        24: "цена за единицу,\nруб.",
        29: "стоимость,\nруб.",
    }
    for top in (20, 33):  # the header of page 1 and its repeat on page 2
        for c, text in header.items():
            put(top, c, text)
        put(top, 20, "Выполнено работ")
        for c, text in sub.items():
            put(top + 1, c, text)
        for k, c in enumerate((0, 2, 5, 14, 16, 20, 24, 29), start=1):
            put(top + 2, c, str(k))
    cols = (0, 2, 5, 14, 16, 20, 24, 29)
    lines = [
        (23, ("", "", "1. Фундаментная плита", "", "", "", "", "")),
        (24, ("1", "1", "Бетон В25", "ГЭСН 06-01-001-01", "м3", "100", "3 250,00", "325 000,00")),
        (25, ("2", "2", "Подготовка основания", "--", "кв. м", "50", "10,00", "500,00")),
        (31, ("", "", "", "", "", "", "Итого", "325 500,00")),
        (32, ("", "", "", "", "", "", "", "")),
        (36, ("", "", "2. Типовой этаж", "", "", "", "", "")),
        (
            37,
            (
                "3",
                "1",
                "Плиты перекрытий, бетон В25",
                "ГЭСН 06-01-001-01",
                "м3",
                "40",
                "3 250,00",
                "130 000,00",
            ),
        ),
        (40, ("", "", "", "", "", "", "Всего по акту", "455 500,00")),
    ]
    for r, values in lines:
        for c, value in zip(cols, values, strict=True):
            if value:
                put(r, c, value)
    return rows


def test_the_official_two_page_blank_reads_line_by_line(tmp_path: Path) -> None:
    import csv

    path = tmp_path / "blank.csv"
    with path.open("w", encoding="cp1251", newline="") as out:
        csv.writer(out, delimiter=";").writerows(_official_layout())
    act = parse_ks2_act_full(tabular_ks2_to_xml(path))
    assert (act.act_id, act.act_date and act.act_date.isoformat()) == ("12", "2026-02-28")
    assert [(x.section, x.code, x.unit, x.billed_qty) for x in act.lines] == [
        ("1", "ГЭСН 06-01-001-01", "м3", Decimal("100")),
        ("1", "--", "кв. м", Decimal("50")),
        ("2", "ГЭСН 06-01-001-01", "м3", Decimal("40")),
    ]  # the repeated header and the column numbers of page 2 are not work lines

    result = audit_construction_package(ESTIMATE_VAT_20, [tabular_ks2_to_xml(path)])
    no_code = [f for f in result.findings if f.line_no == 2]
    assert [f.finding_type for f in no_code] == ["UNKNOWN_CODE"]
    assert no_code[0].detail == "KS-2 line has no rate code ('--') to match the approved estimate"


@pytest.mark.parametrize(
    ("label", "is_vat"),
    [
        ("ндс 22%", True),
        ("сумма ндс", True),
        ("итого ндс", True),  # the VAT total
        ("в том числе ндс", True),
        ("в т.ч. ндс 20%", True),
        ("всего с ндс", False),  # the gross total, not the tax
        ("итого с ндс", False),
        ("итого без ндс", False),
        ("итого", False),
    ],
)
def test_the_vat_row_is_the_tax_not_a_total(label: str, is_vat: bool) -> None:
    assert (total_kind(label) == "vat") is is_vat


def test_a_blank_grade_the_act_states_is_still_checked() -> None:
    """Blanking the grade must not hide a swap: only an act without a grade field is read by name."""
    blank = (
        '<KS2Act actId="A-1"><Line lineNo="1" section="1" code="ГЭСН 06-01-019-01" unit="т" grade="" '
        'qty="45" unitPrice="38039.22" total="1711764.90"/></KS2Act>'
    )
    found = audit_construction_package(ESTIMATE_VAT_20, [blank]).findings
    assert [f.finding_type for f in found] == ["MATERIAL_SUBSTITUTION"]
    no_field = blank.replace(' grade=""', ' name="Армирование А500С"')
    assert audit_construction_package(ESTIMATE_VAT_20, [no_field]).verdict == "VERIFIED"


def test_a_vat_cell_without_an_amount_is_not_read(tmp_path: Path) -> None:
    act = parse_ks2_act_full(
        tabular_ks2_to_xml(_cp1251_copy(tmp_path, {";;НДС 22%;;;;;943 088,28": ";;НДС 22%;;;;;Х"}))
    )
    assert act.declared_vat_rub is None  # a placeholder is not an amount, and the act still reads


def test_an_excel_day_number_date_is_shifted_too() -> None:
    rows = [[("46053" if cell == "31.01.2026" else cell) for cell in row] for row in _form_rows()]
    anon = ConstructionAnonymizer(shift_days=30).anonymize_rows(rows)
    number_row = next(row for row in anon if any(cell.startswith("АКТ-") for cell in row))
    assert number_row[4] == "46083"  # 02.03.2026: the day number moved by 30 days
