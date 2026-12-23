"""The copy a customer hands over: nothing in it leads back to the people, the sums and the days.

The lab proves that a copy gets the answer of its package (docs/FORMAL_MODEL.md, theorem 10), and
tests/test_price_scale.py keeps the edges of the tolerances. Here are the texts around the money: how an
amount and a date are written in a sentence, where a form keeps a name, and which files are taken.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.anonymizer import AnonymizeStats, ConstructionAnonymizer
from provero.cli import main as cli_main
from provero.table_layout import parse_form_date
from provero.tabular_io import load_tabular_ks6a

GGE = (
    '<GgeEstimate objectId="OBJ" vatRate="22">'
    '<Item code="GESN-01" name="Бетон" number="1" unit="м3" qty="1000" unitPrice="3250.00"/>'
    '<Item code="GESN-02" name="Арматура" number="2" unit="т" qty="100" unitPrice="42000.00"/>'
    "</GgeEstimate>"
)
HEAD = "№;Шифр;Наименование;Ед.;Кол-во;Цена;Сумма"
WORK = "1;GESN-01;Бетон;м3;10;3250;32500"
TITLE = "Акт № 7 о приемке выполненных работ от 31.01.2026"


def _anonymizer(**settings: Any) -> ConstructionAnonymizer:
    return ConstructionAnonymizer(**{"price_scale": Decimal("0.8"), "shift_days": 30, **settings})


def _package(
    folder: Path,
    *acts: Sequence[str],
    journal: Sequence[str] = (),
    known: Sequence[str] = (),
    out: str = "copy",
    **settings: Any,
) -> tuple[AnonymizeStats, dict[str, str]]:
    """The files of the copy by their names. `anonymize_package` itself compares the answers."""
    files = {"смета.xml": [GGE], **{f"акт {n}.csv": act for n, act in enumerate(acts, 1)}}
    if journal:
        files["журнал.csv"] = journal
    for name, lines in files.items():
        (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    stats = _anonymizer(**settings).anonymize_package(
        gge_path=folder / "смета.xml",
        ks2_paths=[folder / f"акт {n}.csv" for n in range(1, len(acts) + 1)],
        out_dir=folder / out,
        ks6a_path=folder / "журнал.csv" if journal else None,
        known_acts=known,
    )
    return stats, {path.name: path.read_text(encoding="utf-8") for path in (folder / out).iterdir()}


# ---- Texts ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "copy"),
    [
        # The usual words of a contract and of an act: figures, the sum in words, kopecks.
        (
            "на сумму 1 250 000,00 (Один миллион двести пятьдесят тысяч) рублей 00 копеек",
            "на сумму 1000000.00 (сумма прописью скрыта) 00 копеек",
        ),
        (
            "двести пятьдесят тысяч (250 000) рублей",
            "(сумма прописью скрыта) (200000.00) рублей",
        ),
        ("К оплате: 22750", "К оплате: 18200.00"),
        ("Всего по акту 1 250 000,00", "Всего по акту 1000000.00"),
        ("Сумма НДС 22 % – 275 000", "Сумма НДС 22 % – 220000.00"),
        ("Сметная стоимость 12 500 тыс. руб.", "Сметная стоимость 10000.00 тыс. руб."),
        ("1.234.567,50 руб.", "987654.00 руб."),
        ("1 250 000-00 руб.", "1000000.00 руб."),
        ("32500=00 руб.", "26000.00 руб."),
        ("руб. 32 500,00", "руб. 26000.00"),
        ("Цена:32500р.", "Цена:26000.00р."),
        ("от 1250 до 1300 руб.", "от 1000.00 до 1040.00 руб."),
        ("корпус 2 32 500 руб.", "корпус 2 26000.00 руб."),
        ("10 руб. 50 коп.", "8.00 руб. 50 коп."),
    ],
)
def test_an_amount_in_a_text_does_not_give_the_factor_away(text: str, copy: str) -> None:
    assert _anonymizer().scrub_free_text(text) == copy
    # With the factor of one there is nothing to give away: the text keeps its amounts.
    assert _anonymizer(price_scale=Decimal(1)).scrub_free_text(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "Итого по разделу 12",
        "Итого по смете № 02-01-1250",
        "Всего по смете № 1250",
        "Стоимость в ценах 2001 г.",
        "Итого за 2026 год",
        "Итого 1250 м2",
        "Плита 1200,00 мм",
        "Труба 57х3,5, ГОСТ 1050-88, СП 63.13330.2018, ФСБЦ-01.7.15.03-0042",
        "Кладка в пять рядов, морозостойкость сто пятьдесят циклов, 10 (десять) дней",
        "СанПиН 2.1.2.2645-10, позиция 1.2.26",
        "Форма по ОКУД 0322005",
    ],
)
def test_a_figure_that_is_no_money_and_no_date_stays(text: str) -> None:
    assert _anonymizer().scrub_free_text(text) == text


@pytest.mark.parametrize(
    "day",
    ["31.01.2026", "1.2.2026", "31.01.2026г.", "2026-01-31", "2026-01-31T00:00:00", "31 января 2026 г."]
    + ["«1» февраля 2026 года", "31 янв 2026", "9 сент 2026", "46053", "46053.0"]
    + ["31.12.2025", "«31» декабря 2025 г."],
)
def test_every_date_the_check_reads_moves_by_the_same_days(day: str) -> None:
    # The day the VAT rate changed stays where it was: the days before it move back.
    was, copy = parse_form_date(day, "act"), parse_form_date(_anonymizer().shift_date_cell(day), "copy")
    assert was is not None
    assert copy == was + timedelta(days=30 if was >= date(2026, 1, 1) else -30)


def test_dates_in_a_sentence_move_too() -> None:
    text = "с 01.01.26 по 31.01.26, от 31/01/2026, договор от 5.3.2025"
    assert (
        _anonymizer().scrub_free_text(text) == "с 31.01.26 по 02.03.26, от 02/03/2026, договор от 03.02.2025"
    )


@pytest.mark.parametrize(
    ("text", "copy"),
    [
        ("ИНН/КПП 7707083893/770701001", "РЕКВИЗИТ-0001"),
        ("ОГРН 1027700132195, р/с 40702810900000012345", "РЕКВИЗИТ-0001, р/с СЧЕТ-0001"),
        ("СНИЛС 112-233-445 95", "РЕКВИЗИТ-0001"),
        ("к/н 77:01:0001001:1024", "к/н УЧАСТОК-0001"),
        ("+7 (999) 123-45-67, ivanov@example.ru", "ТЕЛ-0001, EMAIL-0001"),
        ("ИП Сидоров С. С., ЖК «Северный»", "ИП-0001, ОБЪЕКТ-0001"),
        ("Муниципальный контракт: 0373200041525000123", "Муниципальный контракт: ДОГОВОР-0001"),
        (
            "доп. соглашение № 3 к договору № 7-СМР",
            "доп. соглашение № ДОГОВОР-0001 к договору № ДОГОВОР-0002",
        ),
        ("по договору подряда 12/2025", "по договору подряда ДОГОВОР-0001"),
        ("контроль качества 12 шт.", "контроль качества 12 шт."),
    ],
)
def test_requisites_and_contracts_get_codes(text: str, copy: str) -> None:
    assert _anonymizer().scrub_free_text(text) == copy


def test_a_long_cell_does_not_hold_the_program_up() -> None:
    """Every search is linear: a cell of a hundred thousand characters takes a moment."""
    parts = ("1", "1 ", "а", "А.", "Иванов ", "один ", "договор ", "г. М ", "ООО «", "a@", "«1» ", "прораб ")
    for part in (*parts, "12.12.", "8 999 ", "контракт № ", "111 ", "1-", "(один ", "до 1 "):
        text = part * (100_000 // len(part))
        started = time.perf_counter()
        _anonymizer().scrub_free_text(text)
        assert time.perf_counter() - started < 10, part


# ---- Acts and journals in tables --------------------------------------------------------------------------


def test_the_rows_under_the_total_are_scaled_with_it(tmp_path: Path) -> None:
    act = [
        *("Стоимость работ с начала строительства;;;;;;12 500 000,00", TITLE, HEAD, WORK, ";;Итого;;;;32500"),
        *(";;К оплате за вычетом аванса 30 %;;;;22750", ";К оплате;;;;;22750"),
        "Сумма прописью: тридцать две тысячи пятьсот рублей;;;;;;",
    ]
    _, files = _package(tmp_path, act)
    assert files["act_001.csv"].splitlines() == [
        "Стоимость работ с начала строительства;;;;;;10000000.00",
        "Акт № АКТ-0001 о приемке выполненных работ от 02.03.2026",
        HEAD,
        "1;GESN-01;Бетон;м3;10;2600.00;26000.00",
        ";;Итого;;;;26000.00",
        ";;К оплате за вычетом аванса 30 %;;;;18200.00",
        ";К оплате;;;;;18200.00",
        "Сумма прописью: (сумма прописью скрыта);;;;;;",
    ]


def test_a_page_sum_keeps_its_own_rounding(tmp_path: Path) -> None:
    pages = [HEAD, "1;GESN-01;Бетон;м3;1,333;3250;4332,25", ";;Итого;;;;4332,26"]
    pages += ["2;GESN-02;Арматура;т;0,333;42000;13986", ";;Итого;;;;13986", ";;Всего по акту;;;;18318,25"]
    _, files = _package(tmp_path, pages)
    sums = [row.split(";")[-1] for row in files["act_001.csv"].splitlines()[2:]]
    assert sums == ["3465.80", "3465.81", "11188.80", "11188.80", "14654.60"]


def test_acts_get_codes_in_the_order_of_their_numbers(tmp_path: Path) -> None:
    # The check takes acts without a date by their numbers, 9 before 10, so the codes follow them.
    exhausted = "1;GESN-01;Бетон;м3;600;3250;1950000"
    acts = [[f"Акт № {n} о приемке выполненных работ", HEAD, exhausted] for n in ("10", "9")]
    stats, files = _package(tmp_path, *acts, known=["8", "№ 10"])
    assert files["act_001.csv"].startswith("Акт № АКТ-0002 о")
    assert files["act_002.csv"].startswith("Акт № АКТ-0001 о")
    assert list(stats.known_acts) == ["АКТ-0003", "АКТ-0002"]
    # With a salt the codes come in an order of their own. Where that moves a refusal to another act,
    # nothing is written.
    refused = 0
    for salt in "abcdefgh":
        try:
            _package(tmp_path, *acts, out=salt, salt=salt)
        except ValueError as exc:
            assert "answer of the original: DOUBLE_BILLING in act 1, line 1" in str(exc)
            assert not (tmp_path / salt).exists()
            refused += 1
    assert 0 < refused < 8


def test_an_act_without_a_number_gets_one_in_the_copy(tmp_path: Path) -> None:
    # The check names such an act by its file, and the file of the copy has another name.
    _, files = _package(tmp_path, [HEAD, WORK])
    assert files["act_001.csv"].splitlines()[:2] == ["Акт № АКТ-0001", HEAD]


def test_the_copy_of_a_journal_is_the_works_and_their_volumes(tmp_path: Path) -> None:
    # Neither names, nor money, nor the months: beside shifted dates they would give the shift away.
    journal = [
        "Подрядчик: ООО «Ромашка»;;;;;;;;",
        "№ по смете;Шифр;Наименование;Ед.;Цена;Выполнено;;Стоимость, руб.;",
        ";;;;;на 01.12.2025;декабрь 2025;ноябрь;декабрь",
        "1;2;3;4;5;6;7;8;9",
        "Раздел 1. Фундаменты;;;;;;;;",
        "1;GESN-01;Бетон, прораб Кузнецов Олег;м3;3250;500;495;1625000;1608750",
        "Сдал;Иванов И. И.;;;;;;;",
    ]
    _, files = _package(tmp_path, [TITLE, HEAD, WORK], journal=journal)
    assert files["ks6a.csv"].splitlines() == [
        "Журнал учёта выполненных работ (КС-6а)",
        "Раздел;№ позиции по смете;Шифр;Наименование работ;Ед. изм.;Выполнено с начала строительства",
        "1;1;GESN-01;Бетон, прораб ФИО-0001;м3;995",
    ]
    (row,) = load_tabular_ks6a(tmp_path / "copy" / "ks6a.csv")
    assert (row.section, row.position, row.code, row.unit, row.qty) == ("1", "1", "GESN-01", "м3", 995)


# ---- Files ------------------------------------------------------------------------------------------------


def test_a_folder_with_other_files_is_not_handed_over(tmp_path: Path) -> None:
    _package(tmp_path, [TITLE, HEAD, WORK])
    _package(tmp_path, [TITLE, HEAD, WORK])  # the same package once more: its own files are replaced
    (tmp_path / "copy" / "акт с подписью.pdf").write_bytes(b"%PDF")
    with pytest.raises(ValueError, match="already holds other files: акт с подписью.pdf"):
        _package(tmp_path, [TITLE, HEAD, WORK])
    assert (tmp_path / "copy" / "act_001.csv").exists()


@pytest.mark.parametrize(
    ("option", "name", "said"),
    [
        ("--ks2", "акт.docx", "формат «.docx» не поддерживается, подойдут .xml, .csv, .tsv, .xlsx"),
        ("--ks6a", "журнал.xml", "формат «.xml» не поддерживается, подойдут .json, .csv, .tsv, .xlsx"),
    ],
)
def test_a_format_the_check_does_not_read_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str, name: str, said: str
) -> None:
    files = {"--gge": "смета.xml", "--ks2": "акт.csv", option: name}
    for file, text in (("смета.xml", GGE), ("акт.csv", f"{HEAD}\n{WORK}\n"), (name, "x")):
        (tmp_path / file).write_text(text, encoding="utf-8")
    options = [part for key, file in files.items() for part in (key, str(tmp_path / file))]
    assert cli_main(["anonymize", *options, "--out-dir", str(tmp_path / "copy")]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == said
    assert not (tmp_path / "copy").exists()


def test_an_estimate_in_a_table_becomes_an_xml_of_its_positions(tmp_path: Path) -> None:
    table = [
        "СМЕТА КОНТРАКТА;;;;;",
        "Школа № 5;;;;;",
        "№ п/п;Наименование;Ед. изм.;Кол-во;Цена за единицу, руб.;Стоимость, руб.",
        "1;Устройство бетонных фундаментов;м3;100;1000,00;100000,00",
        ";Итого;;;;100000,00",
    ]
    act = "№;Наименование;Ед.;Кол-во;Цена;Сумма\n1;Устройство бетонных фундаментов;м3;120;1000;120000\n"
    (tmp_path / "смета.csv").write_text("\n".join(table), encoding="utf-8")
    (tmp_path / "акт.csv").write_text(act, encoding="utf-8")
    stats = _anonymizer().anonymize_package(
        gge_path=tmp_path / "смета.csv", ks2_paths=[tmp_path / "акт.csv"], out_dir=tmp_path / "copy"
    )
    copy = (tmp_path / "copy" / stats.names[str(tmp_path / "смета.csv")]).read_text(encoding="utf-8")
    assert 'Name="Устройство бетонных фундаментов"' in copy and 'UnitPrice="800.00"' in copy
    assert "Школа" not in copy
