"""Attacks a contractor's file can try, found by reading the checker as an adversary would.

Each test names a way to be paid more than the estimate allows, or to break the checker, and pins
down the answer: the payment is stopped, or the file is refused as an input error (a ValueError,
never a crash).
"""

from __future__ import annotations

import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.anonymizer import ConstructionAnonymizer
from provero.gge_parser import audit_construction_package
from provero.journal import JournalRow
from provero.tabular_io import load_tabular_ks6a, tabular_ks2_to_xml
from reliability_lab.oracle import disagreements

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
GGE = (
    '<GgeEstimate objectId="OBJ-RT" vatRate="22">'
    '<Item code="GESN-01" name="Бетон тяжёлый" unit="м3" grade="B25" qty="1000" unitPrice="3250.00"/>'
    '<Item code="GESN-02" name="Арматура" unit="т" grade="A500C" qty="100" unitPrice="42000.00"/>'
    "</GgeEstimate>"
)


def _act(*lines: str, act_id: str = "RT-1") -> str:
    return f'<KS2Act actId="{act_id}">{"".join(lines)}</KS2Act>'


def _line(
    n: int,
    code: str,
    unit: str,
    qty: str,
    price: str,
    total: str | None = None,
    extra: str = ' grade="B25"',
) -> str:
    if total is None:
        total = str((Decimal(qty) * Decimal(price)).quantize(Decimal("0.01")))
    return (
        f'<Line lineNo="{n}" code="{code}" unit="{unit}"{extra} qty="{qty}" '
        f'unitPrice="{price}" total="{total}"/>'
    )


def _types(res: object) -> set[str]:
    return {f.finding_type for f in res.findings}  # type: ignore[attr-defined]


# A share of a percent on the price -------------------------------------------------------------


def test_a_price_a_share_of_a_percent_above_the_estimate_is_stopped() -> None:
    # 3 252,90 against 3 250,00 is 0,09 %: 2 900 roubles on 1 000 m3, and no rounding explains it.
    res = audit_construction_package(GGE, [_act(_line(1, "GESN-01", "м3", "1000", "3252.90"))])
    assert res.verdict == "BLOCKED_OVERPAYMENT"
    assert _types(res) == {"PRICE_OVERCHARGE"}
    assert res.confirmed_overpayment_rub == Decimal("2900.00")


def test_the_same_share_spread_over_many_lines_is_stopped_too() -> None:
    lines = [_line(i, "GESN-01", "м3", "100", "3253.20") for i in range(1, 11)]
    res = audit_construction_package(GGE, [_act(*lines)])
    assert res.verdict == "BLOCKED_OVERPAYMENT"
    assert res.confirmed_overpayment_rub == Decimal("3200.00")


def test_kopeck_rounding_in_other_units_is_not_an_overcharge() -> None:
    # 38,04 per kilogram against 38 039,22 per tonne: the act rounded the price to the kopeck.
    gge = GGE.replace('qty="100" unitPrice="42000.00"', 'qty="100" unitPrice="38039.22"')
    act = _act(_line(1, "GESN-02", "кг", "1000", "38.04", extra=' grade="A500C"'))
    assert audit_construction_package(gge, [act]).verdict == "VERIFIED"
    # One kopeck above in the estimate's own units is rounding as well.
    act = _act(_line(1, "GESN-01", "м3", "10", "3250.01"))
    assert audit_construction_package(GGE, [act]).verdict == "VERIFIED"


# Figures no act holds ---------------------------------------------------------------------------

HOSTILE_FIGURES = ["1E+30", "-1E+30", "9E+999999", "1E+13", "NaN", "sNaN", "Infinity", "-Infinity"]


@pytest.mark.parametrize("figure", HOSTILE_FIGURES)
@pytest.mark.parametrize("field", ["qty", "unitPrice", "total"])
def test_a_figure_out_of_range_in_an_act_is_an_input_error(field: str, figure: str) -> None:
    attrs = {"qty": "10", "unitPrice": "3250.00", "total": "32500.00", field: figure}
    act = (
        '<KS2Act actId="RT-2"><Line lineNo="1" code="GESN-01" unit="м3" grade="B25" '
        + " ".join(f'{k}="{v}"' for k, v in attrs.items())
        + "/></KS2Act>"
    )
    res = audit_construction_package(GGE, [act])
    assert res.verdict == "BLOCKED_MALFORMED"


@pytest.mark.parametrize("figure", ["1E+30", "9E+999999"])
def test_a_figure_out_of_range_in_the_estimate_or_the_journal_is_an_input_error(figure: str) -> None:
    act = _act(_line(1, "GESN-01", "м3", "10", "3250.00"))
    assert audit_construction_package(GGE.replace('qty="1000"', f'qty="{figure}"'), [act]).verdict == (
        "BLOCKED_MALFORMED"
    )
    res = audit_construction_package(GGE, [act], prior_ks6a_cumulative={"GESN-01": Decimal(figure)})
    assert res.verdict == "BLOCKED_MALFORMED"


def test_a_journal_table_with_an_exponent_is_refused(tmp_path: Path) -> None:
    ks6a = tmp_path / "ks6a.csv"
    ks6a.write_text("Шифр;Количество\nGESN-01;9E+999999\n", encoding="utf-8")
    with pytest.raises(ValueError, match="out of range"):
        load_tabular_ks6a(ks6a)


def _copy(tmp_path: Path, act: Path, gge: str = GGE, **settings: Any) -> str:
    """Everything the anonymizer writes about an act, in one text."""
    (tmp_path / "estimate.xml").write_text(gge, encoding="utf-8")
    out = tmp_path / "copy"
    ConstructionAnonymizer(**settings).anonymize_package(
        gge_path=tmp_path / "estimate.xml", ks2_paths=[act], out_dir=out
    )
    return "".join(path.read_text(encoding="utf-8") for path in sorted(out.iterdir()))


def test_the_anonymizer_refuses_an_out_of_range_figure(tmp_path: Path) -> None:
    act = tmp_path / "act.csv"
    act.write_text("Код;Ед.;Кол-во;Цена;Сумма\nGESN-01;м3;10;9E+999999;9E+999999\n", encoding="utf-8")
    with pytest.raises(ValueError, match="The check cannot read the act act.csv: .+ out of range"):
        _copy(tmp_path, act, price_scale=Decimal("1.07"))
    assert not (tmp_path / "copy").exists()


@pytest.mark.parametrize(
    "unit",
    [
        "1" + "0" * 1_000_000 + " м3",  # a multiplier a million digits long
        "0,0000001 м3",  # a multiplier below a millionth
        "1,000000000000000000001 м3",  # more digits than the products of the check are exact in
    ],
    # Short names: the million digits would go into the test's name and every report of it.
    ids=["million-digit-multiplier", "below-a-millionth", "twenty-two-digits"],
)
def test_a_unit_with_a_multiplier_no_estimate_has_stops_the_line(unit: str) -> None:
    # The line is stopped whole, as units that do not convert are (R-03), the other lines are checked.
    act = _act(_line(1, "GESN-01", unit, "1", "1.00"), _line(2, "GESN-01", "м3", "1", "3250.00"))
    res = audit_construction_package(GGE, [act], prior_ks6a_cumulative={})
    assert [(f.line_no, f.finding_type, f.overpayment_rub) for f in res.findings] == [
        (1, "UNIT_MISMATCH", Decimal("1.00"))
    ]


@pytest.mark.parametrize(
    "unit, qty, price, rules",
    [
        # Ten quadrillion м3 at a tenth of a kopeck each, and ten quintillion roubles for one м3: the
        # largest figures a file may hold, in the units that carry them furthest.
        ("1000 м3", "9999999999999", "1.00", ["DOUBLE_BILLING"]),
        ("0,000001 м3", "1", "9999999999999.00", ["PRICE_OVERCHARGE"]),
        ("1000 м3", "9999999999999.99", "9999999999999.99", ["PRICE_OVERCHARGE", "DOUBLE_BILLING"]),
    ],
)
def test_the_largest_figures_are_counted_exactly(unit: str, qty: str, price: str, rules: list[str]) -> None:
    act = _act(_line(1, "GESN-01", unit, qty, price, total="9999999999999.00"))
    res = audit_construction_package(GGE, [act], prior_ks6a_cumulative={})
    kinds = [f.finding_type for f in res.findings if f.finding_type != "ARITHMETIC_MISMATCH"]
    assert kinds == rules
    owed = Decimal("9999999999999.00") - res.confirmed_overpayment_rub
    # Nothing is owed above the approved 1000 м3 at the approved price, and never less than nothing.
    assert 0 <= owed <= Decimal("3250000.00")
    assert disagreements(GGE, [act], res, prior_ks6a_cumulative={}) == []


@pytest.mark.parametrize("day", ["2026-02-30", "2026-06-31", "0000-00-00", "31.12.2025 23:30"])
def test_a_date_no_calendar_has_is_an_input_error(day: str) -> None:
    # Dates are calendar days, read without a time or a time zone: an impossible one is a broken file.
    act = _act(_line(1, "GESN-01", "м3", "10", "3250.00")).replace(
        '<KS2Act actId="RT-1">', f'<KS2Act actId="RT-1" date="{day}">'
    )
    assert audit_construction_package(GGE, [act]).verdict == "BLOCKED_MALFORMED"


def test_a_leap_day_is_a_date() -> None:
    act = _act(_line(1, "GESN-01", "м3", "10", "3250.00")).replace(
        '<KS2Act actId="RT-1">', '<KS2Act actId="RT-1" date="2028-02-29">'
    )
    assert audit_construction_package(GGE, [act], prior_ks6a_cumulative={}).verdict != "BLOCKED_MALFORMED"


# A grade the name gives away --------------------------------------------------------------------


def test_a_grade_column_cannot_hide_the_grade_the_name_gives() -> None:
    act = _act(_line(1, "GESN-01", "м3", "100", "3250.00", extra=' grade="B25" name="Бетон В15"'))
    res = audit_construction_package(GGE, [act])
    assert _types(res) == {"MATERIAL_SUBSTITUTION"}
    assert "'В15'" in res.findings[0].detail


@pytest.mark.parametrize("name", ["Бетон В25", "Бетон тяжёлый", "Бетон В25, ранее В15 по проекту"])
def test_a_name_that_agrees_with_the_grade_column_passes(name: str) -> None:
    act = _act(_line(1, "GESN-01", "м3", "100", "3250.00", extra=f' grade="B25" name="{name}"'))
    assert audit_construction_package(GGE, [act]).verdict == "VERIFIED"


# Signers of the unified form ----------------------------------------------------------------------


def test_the_anonymizer_leaves_the_signers_of_the_form_behind(tmp_path: Path) -> None:
    form = (EXAMPLES / "ks2_unified_form.csv").read_text(encoding="utf-8").splitlines()
    form = [row for row in form if not row.startswith(";;Сдал") and not row.startswith(";;Принял")]
    form += [
        ";;Сдал;Начальник участка;;Иванов Иван Иванович;;",
        ";;;(должность);(подпись);(расшифровка подписи);;",
        ";;Принял;Инженер технадзора;;Петров П. П.;;",
        ";;Сдал: прораб Сидоров С.С.;;;;;",
    ]
    act = tmp_path / "a.csv"
    act.write_text("\n".join(form), encoding="utf-8")
    out = _copy(tmp_path, act, (EXAMPLES / "lsr_bim_1_09.gge").read_text(encoding="utf-8"))
    assert not [name for name in ("Иванов", "Петров", "Сидоров", "участка", "технадзора") if name in out]


@pytest.mark.parametrize(
    ("text", "gone", "kept"),
    [
        ("Прораб Кузнецов Олег", "Кузнецов", "Прораб "),
        ("Инженер технадзора Смирнова Анна", "Смирнова", "Инженер технадзора "),
        ("Поставщик 7707083893", "7707083893", "Поставщик "),  # an INN by its control digits
        ("Объект по адресу г. Москва, ул. Ленина, д. 5", "Ленина", "Объект по адресу "),
        ("Договор подряда № 12/2025 от 15.03.2025", "12/2025", "Договор подряда № "),
    ],
)
def test_the_anonymizer_finds_people_and_details_in_free_text(text: str, gone: str, kept: str) -> None:
    out = ConstructionAnonymizer(salt="rt").scrub_free_text(text)
    assert gone not in out and out.startswith(kept)


@pytest.mark.parametrize(
    "text", ["Устройство плит перекрытий (бетон В25)", "Армирование А500С", "ГЭСН 06-01-001-01", "1234567890"]
)
def test_work_names_codes_and_other_figures_stay(text: str) -> None:
    assert ConstructionAnonymizer(salt="rt").scrub_free_text(text) == text


def test_the_heading_of_the_form_gives_away_neither_the_contract_nor_the_coefficient(tmp_path: Path) -> None:
    lsr = (EXAMPLES / "lsr_bim_1_09.gge").read_text(encoding="utf-8")
    out = _copy(tmp_path, EXAMPLES / "ks2_unified_form.csv", lsr, price_scale=Decimal("1.07"))
    assert "12/2025" not in out  # the contract number
    # The estimate cost of the heading is not copied, neither as it was nor times the factor.
    assert "4287264" not in out and "4587373" not in out and "4 287 264" not in out


def test_a_journal_with_signatures_under_it_still_reads(tmp_path: Path) -> None:
    ks6a = tmp_path / "ks6a.csv"
    ks6a.write_text(
        "Шифр;Количество\nGESN-01;10\nСдал;Иванов И. И.\n(должность);(подпись)\nПринял;Петров П. П.\n",
        encoding="utf-8",
    )
    assert load_tabular_ks6a(ks6a) == [JournalRow("GESN-01", Decimal("10"))]


# Excel formulas: what is checked must be what a person sees ---------------------------------------


def _xlsx(path: Path, rows: list[list[tuple[str, str | None]]]) -> Path:
    """A one-sheet workbook; a cell is (value, formula or None), numbers as numbers."""
    cells_xml = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, (value, formula) in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            f = f"<f>{formula}</f>" if formula else ""
            try:
                Decimal(value)
                cells.append(f'<c r="{ref}">{f}<v>{value}</v></c>')
            except ArithmeticError:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')
        cells_xml.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        + "".join(cells_xml)
        + "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


HEAD = [("Код", None), ("Ед. изм.", None), ("Кол-во", None), ("Цена", None), ("Сумма", None)]


def test_an_act_whose_sum_is_an_excel_formula_is_refused(tmp_path: Path) -> None:
    # The saved value agrees with the estimate; the formula adds 50 000 when Excel opens the file.
    row = [("GESN-01", None), ("м3", None), ("10", None), ("3250", None), ("32500", "C2*D2+50000")]
    act = _xlsx(tmp_path / "act.xlsx", [HEAD, row])
    with pytest.raises(ValueError, match="E2 .*hold Excel formulas"):
        tabular_ks2_to_xml(act)


def test_the_totals_are_checked_like_the_lines(tmp_path: Path) -> None:
    row = [("GESN-01", None), ("м3", None), ("10", None), ("3250", None), ("32500", None)]
    total = [("Итого", None), ("", None), ("", None), ("", None), ("32500", "SUM(E2:E2)")]
    with pytest.raises(ValueError, match="E3 .*hold Excel formulas"):
        tabular_ks2_to_xml(_xlsx(tmp_path / "act.xlsx", [HEAD, row, total]))
    # A subtotal of a section is not read, so its formula does not matter.
    part = [("Итого по разделу 1", None), ("", None), ("", None), ("", None), ("32500", "SUM(E2:E2)")]
    total = [("Итого", None), ("", None), ("", None), ("", None), ("32500", None)]
    xml = tabular_ks2_to_xml(_xlsx(tmp_path / "act2.xlsx", [HEAD, row, part, total]))
    assert audit_construction_package(GGE, [xml]).verdict == "VERIFIED"


# Hidden sheets, rows and columns: a person cannot see them ---------------------------------------


def _sheet(rows: list[list[str]], *, hidden_rows: frozenset[int] = frozenset(), cols: str = "") -> str:
    body = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            try:
                Decimal(value)
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            except ArithmeticError:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')
        hidden = ' hidden="1"' if r in hidden_rows else ""
        body.append(f'<row r="{r}"{hidden}>{"".join(cells)}</row>')
    return (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + cols
        + "<sheetData>"
        + "".join(body)
        + "</sheetData></worksheet>"
    )


def _book(path: Path, sheets: list[tuple[str, str, str]]) -> Path:
    """A workbook of (name, state, sheet XML) in tab order, with its workbook part and relations."""
    book = "".join(
        f'<sheet name="{name}" sheetId="{i}" state="{state}" r:id="rId{i}"/>'
        for i, (name, state, _) in enumerate(sheets, start=1)
    )
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{book}</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>',
        )
        for i, (_, _, xml) in enumerate(sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", xml)
    return path


ROW_HEAD = ["Код", "Ед. изм.", "Кол-во", "Цена", "Сумма"]


def test_a_hidden_sheet_cannot_stand_in_for_the_act_a_person_sees(tmp_path: Path) -> None:
    clean = _sheet([ROW_HEAD, ["GESN-01", "м3", "10", "3250", "32500"]])
    shown = _sheet([ROW_HEAD, ["GESN-01", "м3", "10", "4250", "42500"]])
    book = _book(tmp_path / "act.xlsx", [("старый", "hidden", clean), ("Акт", "visible", shown)])
    res = audit_construction_package(GGE, [tabular_ks2_to_xml(book)])
    assert _types(res) == {"PRICE_OVERCHARGE"}  # the visible sheet, at 4 250 a cubic metre


def test_hidden_rows_and_columns_are_not_read(tmp_path: Path) -> None:
    # Column D is hidden and holds the estimate price; E, the one on screen, holds 4 250.
    cols = '<cols><col min="4" max="4" width="0" customWidth="1"/></cols>'
    rows = [
        ["Код", "Ед. изм.", "Кол-во", "Цена", "Цена за единицу", "Сумма"],
        ["GESN-01", "м3", "10", "3250", "4250", "42500"],
        ["Итого", "", "", "", "", "42500"],
        ["Итого", "", "", "", "", "32500"],  # a hidden row with a clean total after the real one
    ]
    book = _book(
        tmp_path / "act.xlsx", [("Акт", "visible", _sheet(rows, hidden_rows=frozenset({4}), cols=cols))]
    )
    xml = tabular_ks2_to_xml(book)
    assert 'unitPrice="4250"' in xml and 'actTotal="42500"' in xml
    assert _types(audit_construction_package(GGE, [xml])) == {"PRICE_OVERCHARGE"}


def test_a_workbook_with_two_parts_of_one_name_is_refused(tmp_path: Path) -> None:
    # A ZIP may hold two entries of one name. Excel may show the first sheet, while a reader that
    # opens a part by name gets the last: what is checked would not be what a person sees.
    import warnings

    from provero.spreadsheet import read_xlsx_sheets

    source = EXAMPLES / "ks2_from_1c.xlsx"
    forged = tmp_path / "forged.xlsx"
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(forged, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, zin.read(info))
        sheet = next(n for n in zin.namelist() if n.startswith("xl/worksheets/sheet"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # zipfile warns about the duplicate name; that is the attack
            zout.writestr(sheet.upper(), zin.read(sheet))
    with pytest.raises(ValueError, match="two parts named"):
        read_xlsx_sheets(forged)
    assert read_xlsx_sheets(source)  # the workbook as Excel saved it still reads


def test_a_workbook_with_two_acts_is_refused(tmp_path: Path) -> None:
    act = _sheet([ROW_HEAD, ["GESN-01", "м3", "10", "3250", "32500"]])
    book = _book(tmp_path / "acts.xlsx", [("Акт 7", "visible", act), ("Акт 8", "visible", act)])
    with pytest.raises(ValueError, match="2 sheets with a KS-2 table"):
        tabular_ks2_to_xml(book)


def test_the_anonymizer_leaves_hidden_content_behind(tmp_path: Path) -> None:
    secret = _sheet([["Контакт"], ["Иванов Иван Иванович, +7 999 123-45-67"]])
    act = _sheet([ROW_HEAD, ["GESN-01", "м3", "10", "3250", "32500"]])
    book = _book(tmp_path / "act.xlsx", [("скрытый", "hidden", secret), ("Акт", "visible", act)])
    out = _copy(tmp_path, book)
    assert "GESN-01" in out and "Иванов" not in out and "999" not in out


# The totals under the lines: payment follows them -------------------------------------------------


def _form(tmp_path: Path, replace: dict[str, str]) -> Path:
    text = (EXAMPLES / "ks2_unified_form.csv").read_text(encoding="utf-8")
    for old, new in replace.items():
        assert old in text
        text = text.replace(old, new)
    path = tmp_path / "act.csv"
    path.write_text(text, encoding="utf-8")
    return path


LSR = (EXAMPLES / "lsr_bim_1_09.gge").read_text(encoding="utf-8")


def test_an_act_total_above_its_lines_is_stopped(tmp_path: Path) -> None:
    # Every line is in order; «Итого» and «Всего с НДС» ask a million more.
    act = _form(
        tmp_path,
        {";;Итого;;;;;4 286 764,90": ";;Итого;;;;;5 286 764,90", "5 229 853,18": "6 449 853,18"},
    )
    res = audit_construction_package(LSR, [tabular_ks2_to_xml(act)], vat_rate_pct=Decimal("22"))
    assert [(f.gge_code, f.overpayment_rub) for f in res.findings] == [
        ("ACT-TOTAL", Decimal("1000000.00")),  # «Итого» above the sum of the lines
        ("ACT-GROSS", Decimal("220000.00")),  # 22 % on that million, above «Итого» plus the VAT row
    ]
    assert res.confirmed_overpayment_rub == Decimal("1220000.00")  # 6 449 853,18 - 5 229 853,18


def test_a_total_with_vat_that_does_not_add_up_is_stopped(tmp_path: Path) -> None:
    act = _form(tmp_path, {"5 229 853,18": "5 329 853,18"})
    res = audit_construction_package(LSR, [tabular_ks2_to_xml(act)], vat_rate_pct=Decimal("22"))
    assert _types(res) == {"ACT_TOTAL_MISMATCH"}
    assert res.findings[0].overpayment_rub == Decimal("100000.00")


def test_the_example_form_adds_up() -> None:
    xml = tabular_ks2_to_xml(EXAMPLES / "ks2_unified_form.csv")
    assert 'actTotal="4 286 764,90"' in xml and 'actTotalWithVat="5 229 853,18"' in xml
    assert audit_construction_package(LSR, [xml], vat_rate_pct=Decimal("22")).verdict == "VERIFIED"
    # Non-finite or out-of-range VAT rates are refused cleanly even when the estimate already states VAT.
    for est in (LSR, GGE):
        for bad in (Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-1"), Decimal("101")):
            with pytest.raises(ValueError, match="VatRate must be in"):
                audit_construction_package(est, [xml], vat_rate_pct=bad)
    # Boundary VAT rates 0 and 100 are accepted on an estimate without VAT; existing estimate VAT stays intact.
    assert audit_construction_package(LSR, [xml], vat_rate_pct=Decimal("0")).vat_rate_pct == Decimal("0")
    assert audit_construction_package(LSR, [xml], vat_rate_pct=Decimal("100")).vat_rate_pct == Decimal("100")
    assert audit_construction_package(GGE, [xml], vat_rate_pct=Decimal("0")).vat_rate_pct == Decimal("22")
