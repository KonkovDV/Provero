"""The copy a customer hands over: nothing in it leads back to the people, the sums and the days.

The lab proves that a copy gets the answer of its package (docs/FORMAL_MODEL.md, theorem 10), and
tests/test_price_scale.py keeps the edges of the tolerances. Here is what a copy holds: the works, their
volumes and prices, and of the rest of a document nothing; how a name, an amount and a date are written in
the name of a work; which files are taken and where the copy goes.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.act import ParsedKS2Act, parse_ks2_act_full
from provero.anonymizer import AnonymizeStats, ConstructionAnonymizer
from provero.audit import audit_construction_package
from provero.cli import main as cli_main
from provero.estimate import parse_estimate_full
from provero.journal import JournalRow
from provero.tabular_io import read_ks6a_file

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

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
            "на сумму СУММА-0002 СУММА-0001 00 копеек",
        ),
        ("двести пятьдесят тысяч (250 000) рублей", "СУММА-0001 (СУММА-0002) рублей"),
        ("К оплате: 22750", "К оплате: СУММА-0001"),
        ("Всего по акту 1 250 000,00", "Всего по акту СУММА-0001"),
        ("Сумма НДС 22 % – 275 000", "Сумма НДС 22 % – СУММА-0001"),
        ("Сметная стоимость 12 500 тыс. руб.", "Сметная стоимость СУММА-0001 тыс. руб."),
        ("1.234.567,50 руб.", "СУММА-0001 руб."),
        ("1,250,000.00 руб.", "СУММА-0001 руб."),
        ("руб. 32 500,00", "руб. СУММА-0001"),
        ("Цена:32500р.", "Цена:СУММА-0001р."),
        ("от 1250 до 1300 руб.", "от СУММА-0001 до СУММА-0002 руб."),
        ("корпус 2 32 500 руб.", "корпус 2 СУММА-0001 руб."),
        ("10 руб. 50 коп.", "СУММА-0001 руб. 50 коп."),
        # One amount has one code, however it is written.
        (
            "32500=00 руб., 32 500-00 руб., 32 500,00 руб.",
            "СУММА-0001 руб., СУММА-0001 руб., СУММА-0001 руб.",
        ),
    ],
)
def test_an_amount_in_a_text_does_not_give_the_factor_away(text: str, copy: str) -> None:
    assert _anonymizer().scrub_free_text(text) == copy
    # With the factor of one there is nothing to give away: the text keeps its amounts.
    same = _anonymizer(price_scale=Decimal(1))
    assert same.scrub_free_text(text) == text
    spread = _anonymizer(price_scale=Decimal(1), price_spread=Decimal(5))
    assert spread.scrub_free_text(text) == copy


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


def test_every_date_the_check_reads_moves_by_the_same_days() -> None:
    # The day the VAT rate changed stays where it was: the days before it move back.
    anon = _anonymizer()
    assert anon.shifted(date(2026, 1, 1)) == date(2026, 1, 31)
    assert anon.shifted(date(2025, 12, 31)) == date(2025, 12, 1)
    assert _anonymizer(shift_days=-30).shifted(date(2025, 12, 31)) == date(2025, 12, 1)
    # A day at the end of the calendar is no day of a building, and it stops nothing.
    assert anon.shifted(date.max) == date.max and anon.shifted(date.min) == date.min
    assert _anonymizer().scrub_free_text("до 31.12.9999") == "до 31.12.9999"
    for days in (3651, -3651, 10**12):
        with pytest.raises(ValueError, match="shift_days must be at most 3650"):
            _anonymizer(shift_days=days)


def test_dates_in_a_sentence_move_too() -> None:
    text = "с 01.01.26 по 31.01.26, от 31/01/2026, договор от 5.3.2025"
    assert (
        _anonymizer().scrub_free_text(text) == "с 31.01.26 по 02.03.26, от 02/03/2026, договор от 03.02.2025"
    )
    period = "Охрана 01.01.2026-31.01.2026"
    assert _anonymizer().scrub_free_text(period) == "Охрана 31.01.2026 - 02.03.2026"


@pytest.mark.parametrize(
    ("text", "copy"),
    [
        ("Охрана за январь 2026 г.", "Охрана за МЕСЯЦ-0001"),
        ("Охрана за январь", "Охрана за МЕСЯЦ-0001"),
        ("Прогрев бетона, январь-март 2026", "Прогрев бетона, МЕСЯЦ-0001"),
        ("Уборка снега: декабрь 2025, январь 2026 года", "Уборка снега: МЕСЯЦ-0001, МЕСЯЦ-0002"),
        ("Дежурство за IV квартал 2025 г.", "Дежурство за МЕСЯЦ-0001"),
        ("Дежурство 01.2026", "Дежурство МЕСЯЦ-0001"),
        ("Работы 31 января 2026 г.", "Работы 2 марта 2026 г."),
        ("Маяк 2026, мартеновская печь, ГОСТ 2.105-2019", "Маяк 2026, мартеновская печь, ГОСТ 2.105-2019"),
    ],
)
def test_a_month_does_not_give_the_shift_away(text: str, copy: str) -> None:
    # Beside an act of a moved date the month of its works would tell by how many days it is moved.
    assert _anonymizer().scrub_free_text(text) == copy
    assert _anonymizer(shift_days=0).scrub_free_text(text) == text


def test_one_month_has_one_code() -> None:
    anon = _anonymizer()
    names = ("Охрана за январь 2026", "Охрана за Январь 2026 г.", "Охрана за январь 2026 года")
    assert {anon.scrub_free_text(name) for name in names} == {"Охрана за МЕСЯЦ-0001"}
    assert anon.scrub_free_text("Охрана за февраль 2026") == "Охрана за МЕСЯЦ-0002"


@pytest.mark.parametrize(
    ("text", "copy"),
    [
        ("ИНН/КПП 7707083893/770701001", "РЕКВИЗИТ-0001"),
        ("ОГРН 1027700132195, р/с 40702810900000012345", "РЕКВИЗИТ-0001, р/с СЧЕТ-0001"),
        ("СНИЛС 112-233-445 95", "РЕКВИЗИТ-0001"),
        ("к/н 77:01:0001001:1024", "к/н УЧАСТОК-0001"),
        ("+7 (999) 123-45-67, ivanov@example.ru", "ТЕЛ-0001, EMAIL-0001"),
        ("тел. (495) 123-45-67, иванов@строй.рф", "тел. ТЕЛ-0001, EMAIL-0001"),
        ("ИП Сидоров С. С., ЖК «Северный»", "ИП-0001, ОБЪЕКТ-0001"),
        ("ИП Сидоров", "ИП-0001"),
        ("ИВАНОВ И.И., И. И. ИВАНОВ, ИВАНОВ ИВАН ИВАНОВИЧ", "ФИО-0001, ФИО-0002, ФИО-0003"),
        # An organization with its form in full or in short, before the name or after it, in any quotes.
        ("Вывоз грунта, Акционерное общество «Северный трест»", "Вывоз грунта, ОРГ-0001"),
        ("силами ООО Ромашка", "силами ОРГ-0001"),
        ("Общество с ограниченной ответственностью «СЗ «Ромашка»»", "ОРГ-0001"),
        ("ООО “Ромашка”, АО „Лютик“", "ОРГ-0001, ОРГ-0002"),
        ("«Монолит-Строй», ООО", "ОРГ-0001"),
        ("ГБУ города Москвы «Жилищник»", "ОРГ-0001"),
        ("Государственное бюджетное общеобразовательное учреждение «Школа»", "ОРГ-0001"),
        ("Ремонт кровли школы № 5", "Ремонт кровли ОБЪЕКТ-0001"),
        ("вывоз на улицу Ленина, д. 5; Ленинский проспект, 12", "вывоз на АДРЕС-0001; АДРЕС-0002"),
        ("1027700132195, 1027700132194", "РЕКВИЗИТ-0001, 1027700132194"),  # by its control digit
        ("www.romashka-stroy.ru", "САЙТ-0001"),
        ("Муниципальный контракт: 0373200041525000123", "Муниципальный контракт: ДОГОВОР-0001"),
        (
            "доп. соглашение № 3 к договору № 7-СМР",
            "доп. соглашение № ДОГОВОР-0001 к договору № ДОГОВОР-0002",
        ),
        ("по договору подряда 12/2025", "по договору подряда ДОГОВОР-0001"),
        ("контроль качества 12 шт.", "контроль качества 12 шт."),
        ("Щит АО-1, извещатель ИП 212-45", "Щит АО-1, извещатель ИП 212-45"),
    ],
)
def test_requisites_and_contracts_get_codes(text: str, copy: str) -> None:
    assert _anonymizer().scrub_free_text(text) == copy


def test_a_long_cell_does_not_hold_the_program_up() -> None:
    """Every search is linear: a cell of a hundred thousand characters takes a moment."""
    parts = ("1", "1 ", "а", "А.", "Иванов ", "один ", "договор ", "г. М ", "ООО «", "a@", "«1» ", "прораб ")
    parts += ("А-", "Аа ", "ААА-", "государственное ", "улица А ", "«а", "январь ", "за I кв. ", "01.2026-")
    for part in (*parts, "12.12.", "8 999 ", "контракт № ", "111 ", "1-", "(один ", "до 1 "):
        text = part * (100_000 // len(part))
        started = time.perf_counter()
        _anonymizer().scrub_free_text(text)
        assert time.perf_counter() - started < 10, part


# ---- What a copy holds --------------------------------------------------------------------------------------


def test_a_copy_holds_what_the_check_reads_and_nothing_else(tmp_path: Path) -> None:
    # The form as a contractor sends it. The heading, the signatures, the notes, the money under the total
    # and a column the check has no name for stay with the customer, however they are written.
    act = [
        "Заказчик;ООО Лютик;КПП;770701001;ОКПО;12345678;;",
        "Подрядчик;Акционерное общество «Северный трест»;Телефон;(495) 123-45-67;;;;",
        "Стройка;Жилой дом, Химки, Ленина 5;Договор №;12/2025-СМР;;;;",
        "Отчетный период: 01.01.2026-31.01.2026;;;;;;;",
        "Стоимость работ с начала строительства;;;;;;12 500 000,00;",
        TITLE + ";;;;;;;",
        HEAD + ";Ответственный",
        WORK + ";прораб Кузнецов",
        "2;GESN-02;Арматура (силами ООО Ромашка);т;1;42000;42000;мастер Орлов",
        ";;Итого;;;;74500;",
        ";;К оплате за вычетом аванса 30 %;;;;52150;",
        "Сумма прописью: семьдесят четыре тысячи пятьсот рублей;;;;;;;",
        "Сдал;прораб;(подпись);Кузнецов О. П.;;;;",
    ]
    _, files = _package(tmp_path, act)
    assert files["act_001.xml"].splitlines() == [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<KS2Act actId="АКТ-0001" date="2026-03-02" actTotal="59600.00">',
        '  <Line lineNo="1" code="GESN-01" name="Бетон" unit="м3" qty="10" unitPrice="2600.00" total="26000.00"/>',
        '  <Line lineNo="2" code="GESN-02" name="Арматура (силами ОРГ-0001)" unit="т" qty="1" '
        'unitPrice="33600.00" total="33600.00"/>',
        "</KS2Act>",
    ]
    assert files["estimate.xml"].splitlines() == [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<Estimate objectId="OBJ-0001" vatRate="22">',
        '  <Item Number="1" Code="GESN-01" Name="Бетон" Unit="м3" Quantity="1000" UnitPrice="2600.00" '
        'Total="2600000.00"/>',
        '  <Item Number="2" Code="GESN-02" Name="Арматура" Unit="т" Quantity="100" UnitPrice="33600.00" '
        'Total="3360000.00"/>',
        "</Estimate>",
    ]


def test_the_requisites_of_an_xml_act_stay_with_the_customer(tmp_path: Path) -> None:
    line = '<Line lineNo="1" code="GESN-01" name="Бетон" unit="м3" qty="1" unitPrice="1.00" total="1.00"'
    act = (
        '<KS2Act actId="7" date="2026-01-31" inn="7707083893" contractorName="ООО Лютик" address="Ленина 5">'
        "<!-- Иванов --><Signature>ИВАНОВ И.И.</Signature><Phone>(495) 123-45-67</Phone>"
        f'{line} foreman="Кузнецов"><Note>Согласовано с Петровым</Note></Line></KS2Act>'
    )
    copy = ConstructionAnonymizer().anonymize_xml_str(act)
    assert copy.splitlines()[1:] == [
        '<KS2Act actId="АКТ-0001" date="2026-01-31">',
        f"  {line}/>",
        "</KS2Act>",
    ]


def test_the_copy_of_an_official_estimate_is_its_positions() -> None:
    # Of the Minstroy schema the check needs the positions; who drew the estimate up, for what object and
    # of what resources stays with the customer.
    text = (EXAMPLES / "lsr_bim_1_09.gge").read_text(encoding="utf-8")
    copy = ConstructionAnonymizer(price_scale=Decimal("0.85")).anonymize_xml_str(text)
    before, after = parse_estimate_full(text), parse_estimate_full(copy)
    assert list(after.items) == list(before.items) and after.object_id == "OBJ-0001"
    assert [item.name for item in after.items.values()] == [item.name for item in before.items.values()]
    assert len(copy) < len(text) / 3
    for part in ("Северный", "Корпус 14", "Resource", "Signatures", "xmlns"):
        assert part not in copy


def test_the_prices_of_a_copy_do_not_give_the_factor_away() -> None:
    # Prices multiplied and not rounded have a greatest common divisor, the factor in kopecks: the real
    # prices were restored from a copy to the last one. Rounded to a kopeck they have none.
    prices = ("25508.29", "8301.11", "15992.40", "9930.60", "36220.38", "14619.55")
    items = "".join(
        f'<Item code="GESN-{n:02}" name="Работа {n}" unit="м3" qty="100" unitPrice="{price}"/>'
        for n, price in enumerate(prices, 1)
    )
    copy = _anonymizer(price_scale=Decimal("0.8137")).anonymize_xml_str(
        f'<GgeEstimate objectId="O">{items}</GgeEstimate>'
    )
    scaled = [item.unit_price for item in parse_estimate_full(copy).items.values()]
    assert [int(price * 100) for price in scaled] == [price * 100 for price in scaled]
    assert math.gcd(*(int(price * 100) for price in scaled)) == 1
    for price, original in zip(scaled, prices, strict=True):
        assert abs(price / Decimal("0.8137") - Decimal(original)) < Decimal("0.01")


def _factors(kopecks: Sequence[int]) -> list[int]:
    """The factors, in thousandths, that make these prices out of whole roubles, to a rounded kopeck."""
    return [
        k
        for k in range(500, 1500)
        if all(abs(round(shown * 10 / k) * k - shown * 10) <= 5 for shown in kopecks)
    ]


def test_every_work_may_have_a_factor_of_its_own() -> None:
    # Whole roubles are usual in a contract, and there one factor for all gives itself away.
    prices = (9850, 3250, 42000, 12441, 27666, 1450, 64554, 8120, 11875, 706440)
    items = "".join(
        f'<Item code="GESN-{n:02}" name="Работа {n}" unit="м3" qty="100" unitPrice="{price}"/>'
        for n, price in enumerate(prices, 1)
    )
    estimate = f'<GgeEstimate objectId="O">{items}</GgeEstimate>'
    line = '<Line lineNo="{0}" code="GESN-{1}" unit="м3" qty="{2}" unitPrice="{3}" total="{4}"/>'
    dearer = line.format(1, "01", 10, 9900, 99000) + line.format(2, "01", 1, 9850, 9850)
    act = f'<KS2Act actId="1">{dearer}{line.format(3, "02", 200, 3250, 650000)}</KS2Act>'
    back = f'<KS2Act actId="2" actType="STORNO" refActId="1">{line.format(1, "01", -1, 9850, -9850)}</KS2Act>'

    def copy(**settings: Any) -> tuple[list[Decimal], list[ParsedKS2Act], list[tuple[str, int]]]:
        text, acts, _ = _anonymizer(**settings).anonymize_texts(estimate, [act, back])
        answer = audit_construction_package(text, acts)
        found = [(finding.finding_type, finding.line_no) for finding in answer.findings]
        positions = parse_estimate_full(text).items.values()
        return [item.unit_price for item in positions], list(map(parse_ks2_act_full, acts)), found

    common, _, found = copy()
    assert _factors([int(price * 100) for price in common]) == [800]
    assert found == [("PRICE_OVERCHARGE", 1), ("DOUBLE_BILLING", 3)]
    spread, (billed, returned), found = copy(price_spread=Decimal(10))
    assert _factors([int(price * 100) for price in spread]) == []
    assert all(
        Decimal("0.72") <= price / before <= Decimal("0.88")
        for price, before in zip(spread, prices, strict=True)
    )
    # The rate has one factor in the estimate, the act and its correction: the findings are the same.
    assert found == [("PRICE_OVERCHARGE", 1), ("DOUBLE_BILLING", 3)]
    assert (
        billed.lines[1].unit_price == returned.lines[0].unit_price == spread[0] < billed.lines[0].unit_price
    )
    # The factors are drawn anew in every run, so nobody works them out from the settings.
    assert copy(price_spread=Decimal(10))[0] != spread
    for pct in ("-1", "50.5", "NaN"):
        with pytest.raises(ValueError, match="price_spread must be from 0 to 50 percent"):
            _anonymizer(price_spread=Decimal(pct))


def test_a_line_keeps_its_own_rounding(tmp_path: Path) -> None:
    # A total may hold the rounding of its pages: the kopeck stays in the copy.
    act = [HEAD, "1;GESN-01;Бетон;м3;1,333;3250;4332,25", "2;GESN-02;Арматура;т;0,333;42000;13986"]
    _, files = _package(tmp_path, [*act, ";;Итого по акту;;;;18318,26"])
    copy = parse_ks2_act_full(files["act_001.xml"])
    assert [line.claimed_total for line in copy.lines] == [Decimal("3465.80"), Decimal("11188.80")]
    assert copy.printed_total == Decimal("14654.61")


def test_acts_get_codes_in_the_order_of_their_numbers(tmp_path: Path) -> None:
    # The check takes acts without a date by their numbers, 9 before 10, so the codes follow them.
    exhausted = "1;GESN-01;Бетон;м3;600;3250;1950000"
    acts = [[f"Акт № {n} о приемке выполненных работ", HEAD, exhausted] for n in ("10", "9")]
    stats, files = _package(tmp_path, *acts, known=["8", "№ 10"])
    assert '<KS2Act actId="АКТ-0002">' in files["act_001.xml"]
    assert '<KS2Act actId="АКТ-0001">' in files["act_002.xml"]
    assert list(stats.known_acts) == ["АКТ-0003", "АКТ-0002"]
    # The customer reads a report about the copy by the two lists: which file, which act.
    assert [Path(path).name for path in stats.names] == ["смета.xml", "акт 1.csv", "акт 2.csv"]
    assert list(stats.names.values()) == ["estimate.xml", "act_001.xml", "act_002.xml"]
    assert list(stats.acts.values()) == ["АКТ-0002", "АКТ-0001"]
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


def test_an_act_without_a_number_is_one_in_the_copy_too(tmp_path: Path) -> None:
    # The check names such an act by its file and says so; the file of the copy has another name.
    _, files = _package(tmp_path, [HEAD, WORK])
    assert '<KS2Act actId="АКТ-0001" numberFrom="file">' in files["act_001.xml"]
    answer = audit_construction_package(files["estimate.xml"], [files["act_001.xml"]])
    assert "NO_ACT_NUMBER" in {gap.kind for gap in answer.not_checked}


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
    assert files["ks6a.json"] == (
        '[\n{"section": "1", "position": "1", "code": "GESN-01", "name": "Бетон, прораб ФИО-0001", '
        '"unit": "м3", "qty": "995"}\n]\n'
    )
    assert read_ks6a_file(tmp_path / "copy" / "ks6a.json") == [
        JournalRow("GESN-01", Decimal(995), "1", "1", "Бетон, прораб ФИО-0001", "м3")
    ]


def test_nothing_in_a_copy_opens_as_a_formula(tmp_path: Path) -> None:
    # A name of a work that Excel would run as a formula stays a text: a copy has no tables.
    formula = '1;GESN-01;"=HYPERLINK(""http://romashka.ru/?""&A1;""Бетон"")";м3;10;3250;32500'
    _, files = _package(tmp_path, [TITLE, HEAD, formula], journal=["Шифр;Количество", "GESN-01;500"])
    assert sorted(files) == ["act_001.xml", "estimate.xml", "ks6a.json"]
    assert "romashka" not in files["act_001.xml"]


# ---- Files ------------------------------------------------------------------------------------------------


def test_the_copy_goes_into_an_empty_folder(tmp_path: Path) -> None:
    # The customer hands the folder over: what lay in it would go with the copy or be written over.
    act = [TITLE, HEAD, WORK]
    (tmp_path / "copy").mkdir()
    _package(tmp_path, act)
    kept = (tmp_path / "copy" / "act_001.xml").read_bytes()
    with pytest.raises(ValueError, match=r"copy already holds files: act_001\.xml, estimate\.xml"):
        _package(tmp_path, act, price_scale=Decimal(2))
    assert (tmp_path / "copy" / "act_001.xml").read_bytes() == kept
    (tmp_path / "with a scan").mkdir()
    (tmp_path / "with a scan" / "акт с подписью.pdf").write_bytes(b"%PDF")
    with pytest.raises(ValueError, match="already holds files: акт с подписью.pdf"):
        _package(tmp_path, act, out="with a scan")
    # The folder of the originals is no place for the copy either.
    before = {path: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}
    with pytest.raises(ValueError, match="already holds files"):
        _package(tmp_path, act, out=".")
    assert {path: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()} == before


def test_a_file_the_check_cannot_read_is_refused_with_its_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    word = b"PK\x03\x04 word/document.xml"
    no_price = b'<KS2Act actId="7"><Line lineNo="1" code="GESN-01" unit="m3" qty="1" total="1.00"/></KS2Act>'
    for option, name, content, said in (
        ("--ks2", "акт.docx", word, "акт.docx: это файл Office другого вида или архив"),
        ("--ks6a", "журнал.docx", word, "журнал.docx: это файл Office другого вида или архив"),
        ("--ks2", "без цены.xml", no_price, "акт без цены.xml: "),
    ):
        files = {"--gge": "смета.xml", "--ks2": "акт.csv", option: name}
        (tmp_path / "смета.xml").write_text(GGE, encoding="utf-8")
        (tmp_path / "акт.csv").write_text(f"{HEAD}\n{WORK}\n", encoding="utf-8")
        (tmp_path / name).write_bytes(content)
        options = [part for key, file in files.items() for part in (key, str(tmp_path / file))]
        assert cli_main(["anonymize", *options, "--out-dir", str(tmp_path / "copy")]) == 1
        assert json.loads(capsys.readouterr().out)["error"].startswith(said)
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
