"""The Minstroy local estimate schema (LocalEstimateBaseIndexMethod 1.09) and the official KS-6a journal.

examples/lsr_bim_1_09.gge is our own data laid out by the official schema; it passes validation
against LocalEstimateBaseIndexMethod-1_09.xsd (see docs/field_runs.md). The KS-6a layout below
follows the unified form of Goskomstat No. 100: seven columns of the estimate position, then
«Выполнено работ» month by month (quantity, cost, cost since the start) and the year.
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.anonymizer import ConstructionAnonymizer
from provero.cli import main as cli_main
from provero.gge_parser import audit_construction_package, code_key, parse_estimate_full
from provero.journal import JournalRow
from provero.tabular_io import load_tabular_ks6a, tabular_ks2_to_xml

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LSR = (EXAMPLES / "lsr_bim_1_09.gge").read_text(encoding="utf-8")
FORM = EXAMPLES / "ks2_unified_form.csv"


def _line(code: str, qty: str, price: str, total: str, section: str = "1", extra: str = "") -> str:
    return (
        f'<Line lineNo="1" section="{section}" code="{code}" unit="м3" qty="{qty}" '
        f'unitPrice="{price}" total="{total}"{extra}/>'
    )


def test_the_official_estimate_reads_as_the_schema_says() -> None:
    est = parse_estimate_full(LSR)
    assert est.object_id == "02-01-01"
    assert est.vat_rate_pct is None  # the local estimate schema has no VAT
    concrete = est.items["1::ГЭСН06-01-001-01"]  # Prefix «ГЭСН» and Code «06-01-001-01» joined
    assert (concrete.unit, concrete.approved_qty, concrete.unit_price) == (
        "100 м3",
        Decimal("6"),
        Decimal("325000.00"),
    )
    assert (concrete.material_grade, concrete.position) == ("В25", "1")
    material = est.items["2::04.1.02.05-0045"]  # a resource priced on its own
    assert (material.approved_qty, material.unit_price, material.position) == (
        Decimal("540"),
        Decimal("7450.00"),
        "5",
    )


def test_a_1c_act_checks_against_the_official_estimate(tmp_path: Path) -> None:
    clean = audit_construction_package(LSR, [tabular_ks2_to_xml(FORM)], vat_rate_pct=Decimal("20"))
    assert clean.verdict == "VERIFIED", [f.detail for f in clean.findings]
    assert clean.vat_rate_pct == Decimal("22")  # works of January 2026

    over = FORM.read_text(encoding="utf-8").replace(
        "м3;300;3 250,00;975 000,00", "м3;700;3 250,00;2 275 000,00"
    )
    act = tmp_path / "act.csv"
    act.write_text(over, encoding="utf-8")
    result = audit_construction_package(LSR, [tabular_ks2_to_xml(act)], vat_rate_pct=Decimal("20"))
    assert {f.finding_type for f in result.findings} >= {"DOUBLE_BILLING"}


def test_codes_match_without_spaces_in_the_estimate_act_and_ks6a() -> None:
    assert code_key("ГЭСН 06-01-001-01") == code_key("гэсн06-01-001-01")
    act = '<KS2Act actId="A-1">' + _line("ГЭСН 06-01-001-01", "100", "3250.00", "325000.00") + "</KS2Act>"
    # The code sits in two sections, so the journal names the section; its code has a space.
    prior = {"1::ГЭСН 06-01-001-01": Decimal("550")}
    result = audit_construction_package(LSR, [act], prior_ks6a_cumulative=prior)
    # 550 m3 paid before + 100 now > 600 m3 in section 1: the prior volume must be found.
    assert [f.finding_type for f in result.findings] == ["DOUBLE_BILLING"]

    blocks = (
        '<KS2Act actId="A-2">' + _line("ГЭСН 08-02-001-01", "100", "4100.00", "410000.00", "2") + "</KS2Act>"
    )
    result = audit_construction_package(
        LSR, [blocks], prior_ks6a_cumulative={"гэсн 08-02-001-01": Decimal("600")}
    )
    assert [f.finding_type for f in result.findings] == ["DOUBLE_BILLING"]  # 600 + 100 > 620


def test_a_line_without_a_rate_code_is_matched_by_the_estimate_position_it_cites() -> None:
    cited = _line("--", "100", "4100.00", "410000.00", section="2", extra=' estimatePosition="4"')
    result = audit_construction_package(LSR, ['<KS2Act actId="A-1">' + cited + "</KS2Act>"])
    assert result.verdict == "VERIFIED", [f.detail for f in result.findings]
    uncited = _line("--", "100", "4100.00", "410000.00", section="2")
    result = audit_construction_package(LSR, ['<KS2Act actId="A-2">' + uncited + "</KS2Act>"])
    assert [f.finding_type for f in result.findings] == ["UNKNOWN_CODE"]


def test_the_vat_rate_option_applies_only_where_the_estimate_is_silent(capsys: Any) -> None:
    args = ["audit", "--gge", str(EXAMPLES / "lsr_bim_1_09.gge"), "--ks2", str(FORM), "--no-prior-acts"]
    assert cli_main([*args, "--vat-rate", "20", "--approval-limit", "6000000"]) == 0
    audit = json.loads(capsys.readouterr().out)["audit"]
    assert audit["vat_rate_pct"] == "22" and audit["total_claimed_vat_rub"] == "943088.28"
    assert cli_main([*args, "--vat-rate", "сто"]) == 1
    capsys.readouterr()


def test_the_controller_limit_is_on_the_amount_to_pay_with_vat(capsys: Any) -> None:
    # 4 286 764,90 without VAT is under 5 million; 5 229 853,18 to pay with VAT is over it.
    args = ["audit", "--gge", str(EXAMPLES / "lsr_bim_1_09.gge"), "--ks2", str(FORM), "--vat-rate", "22"]
    args.append("--no-prior-acts")
    assert cli_main(args) == 2
    assert json.loads(capsys.readouterr().out)["final_verdict"] == "ESCALATED_HITL"
    assert cli_main([*args, "--approval-limit", "6000000"]) == 0
    assert json.loads(capsys.readouterr().out)["final_verdict"] == "VERIFIED"
    assert cli_main([*args, "--approval-limit", "0"]) == 1
    assert "больше нуля" in json.loads(capsys.readouterr().out)["error"]


def test_the_anonymizer_hides_the_names_of_the_official_estimate() -> None:
    text = LSR.replace(
        "<Normative>", "<Signatures><ComposeFIO>Иванов И. И.</ComposeFIO></Signatures><Normative>"
    )
    text = text.replace("<Sections>", "<Sections>", 1)
    out = ConstructionAnonymizer(price_scale=Decimal("0.85")).anonymize_xml_str(text)
    for secret in ("Северный", "Корпус 14, монолитный каркас"):
        assert secret not in out
    est = parse_estimate_full(out)
    assert est.items["1::ГЭСН06-01-001-01"].unit_price == Decimal("276250.00")  # 325 000 x 0,85


def _official_ks6a_rows(year_total: str = "") -> list[list[str]]:
    """Seven columns, January to March, the year; four header rows as the printed form has."""
    width = 7 + 3 * 3 + 2
    rows = [[""] * width for _ in range(4)]
    names = [
        "Номер по порядку позиции по смете",
        "Конструктивные элементы и виды работ",
        "Номер единичной расценки",
        "Единица измерения",
        "Цена за единицу, руб.",
        "Количество работ по смете",
        "Сметная (договорная) стоимость, руб.",
    ]
    rows[0][:7] = names
    rows[0][7] = "Выполнено работ"
    for m, month in enumerate(("январь", "февраль", "март")):
        rows[1][7 + 3 * m] = month
        rows[2][7 + 3 * m : 10 + 3 * m] = [
            "количество",
            "стоимость, руб.",
            "стоимость с начала строительства, руб.",
        ]
    rows[1][16] = "за 2026 год"
    rows[2][16:18] = ["количество", "стоимость, руб."]
    rows[3] = [str(k) for k in range(1, width + 1)]
    data = [
        ["Раздел 1. Фундаментная плита"] + [""] * (width - 1),
        [
            "1",
            "Плита, бетон В25",
            "ГЭСН 06-01-001-01",
            "м3",
            "3250",
            "600",
            "1950000",
            "300",
            "975000",
            "975000",
            "250",
            "812500",
            "1787500",
            "",
            "",
            "",
            year_total,
            "",
        ],
        ["Итого"] + [""] * (width - 1),
    ]
    return [["Журнал учета выполненных работ"] + [""] * (width - 1), *rows, *data]


def _write(tmp_path: Path, rows: list[list[str]]) -> Path:
    path = tmp_path / "ks6a.csv"
    with path.open("w", encoding="cp1251", newline="") as out:
        csv.writer(out, delimiter=";").writerows(rows)
    return path


def test_the_official_ks6a_sums_the_months_and_ignores_the_estimate_quantity(tmp_path: Path) -> None:
    prior = load_tabular_ks6a(_write(tmp_path, _official_ks6a_rows()))
    # 300 + 250 m3 done; «Количество работ по смете» (600) is the estimate, not work done.
    assert prior == [
        JournalRow(
            "ГЭСН 06-01-001-01", Decimal("550"), section="1", position="1", name="Плита, бетон В25", unit="м3"
        )
    ]


def test_the_year_column_wins_over_the_months(tmp_path: Path) -> None:
    prior = load_tabular_ks6a(_write(tmp_path, _official_ks6a_rows(year_total="560")))
    assert [row.qty for row in prior] == [Decimal("560")]


def test_a_simple_table_cannot_pass_the_estimate_quantity_as_work_done(tmp_path: Path) -> None:
    rows = [["Шифр", "Количество работ по смете"], ["ГЭСН 06-01-001-01", "600"]]
    with pytest.raises(ValueError, match="only the quantity of the estimate"):
        load_tabular_ks6a(_write(tmp_path, rows))


@pytest.mark.parametrize(
    ("billed", "approved", "factor"),
    [
        ("м3", "1000 м3 грунта", Decimal("0.001")),
        ("м3", "100 м3 бетона и железобетона в деле", Decimal("0.01")),
        ("т", "1 т металлоконструкций", Decimal("1")),
        ("м2", "100 м2 покрытия", Decimal("0.01")),
        ("м3", "100 м2 покрытия", None),  # a different dimension stays a mismatch
    ],
)
def test_gesn_units_with_words_after_them(billed: str, approved: str, factor: Decimal | None) -> None:
    from provero.unit_normalizer import conversion_factor

    assert conversion_factor(billed, approved) == factor


# Each line has one unit in the ways people write it, and its size in the base unit of the measure.
SPELLINGS: list[tuple[int | str, str]] = [
    (1, "м3; м³; ㎥; m3; М 3; куб.м; куб. м.; м куб.; кубический метр; кубических метров; кубометр"),
    (1000, "1000 м3; 1 000 м3 грунта; тыс. м3; тыс.м3; 1 тысяча кубических метров"),
    ("0.001", "л; литр; 0,001 м3"),
    (1, "м2; м²; m2; кв.м; кв. м общей площади; м кв.; Квадратный метр; квадратных метров"),
    (10000, "га; гектар; 10 тыс. м2"),
    (1, "м; m; п.м.; м. п.; пог. м; м пог.; погонный метр; метров"),
    (1000, "км; km; километр"),
    (1, "т; тн; t; тонна; тонн; 1 т конструкций; 1000 кг"),
    ("0.001", "кг; kg; килограмм"),
    (1, "шт; шт.; штука; штук; ед.; единица; pcs"),
    (1000, "1000 шт.; тыс. шт; 1 тысяча штук"),
    (1, "компл.; комплект; к-т; set"),
    (1, "чел.-ч; чел-час; чел. ч; человеко-час"),
    (1, "маш.-ч; машино-часов"),
    (1, "мес.; месяц"),
    (1, "м3/сут; м3 / сут"),
    (1, "м3-км"),
    (1, "комплекс"),
    (1, "этап"),
    (1, "-"),
]


def test_one_unit_in_all_its_spellings_and_two_units_in_none() -> None:
    from provero.unit_normalizer import parse_unit

    lines: dict[str, list[int]] = {}
    for n, (size, texts) in enumerate(SPELLINGS):
        units = [parse_unit(text) for text in texts.split("; ")]
        assert {(unit.dimension, unit.scale_to_base) for unit in units} == {
            (units[0].dimension, Decimal(size))
        }, texts
        lines.setdefault(units[0].dimension, []).append(n)
    # A length is no area, a kit is no piece, and a flow of water is no volume of it.
    assert [same for same in lines.values() if len(same) > 1] == [[0, 1, 2], [3, 4], [5, 6], [7, 8], [9, 10]]


def test_without_the_journal_the_program_does_not_say_fine_to_pay(tmp_path: Path, capsys: Any) -> None:
    # The volumes of earlier acts are unknown, so work already paid could be billed again unseen.
    report_md = tmp_path / "report.md"
    args = ["audit", "--gge", str(EXAMPLES / "lsr_bim_1_09.gge"), "--ks2", str(FORM), "--vat-rate", "22"]
    args += ["--approval-limit", "6000000"]
    assert cli_main([*args, "--report-md", str(report_md)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["final_verdict"] == "ESCALATED_HITL" and out["audit"]["prior_volumes_known"] is False
    text = report_md.read_text(encoding="utf-8")
    assert "Нужна подпись контролёра: журнал КС-6а не передан" in text
    assert "повторное предъявление уже оплаченных работ не проверено" in text
    # Stated by the customer: no earlier acts. Or a journal: either may say «fine to pay».
    assert cli_main([*args, "--no-prior-acts"]) == 0
    assert json.loads(capsys.readouterr().out)["final_verdict"] == "VERIFIED"
    assert cli_main([*args, "--no-prior-acts", "--ks6a", str(EXAMPLES / "ks6a_prior.json")]) == 1
    assert "--no-prior-acts" in json.loads(capsys.readouterr().out)["error"]
