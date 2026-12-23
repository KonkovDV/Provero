"""The times of a journal's columns: which volumes add up, which lie inside others, which nobody can tell.

A volume lost between two columns lets the same work be paid for twice, so every layout here has either
its one right sum or a refusal that names the columns.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from provero.messages_ru import detail_ru
from provero.periods import (
    APART,
    HOLDS,
    INSIDE,
    PART,
    PAST,
    PERIOD,
    SINCE,
    SPAN,
    UNCLEAR,
    UNTIL,
    WHOLE,
    Period,
    period_of,
    relation,
)
from provero.tabular_io import load_tabular_ks6a
from tests.test_tables import Cell, _book, _file


def _days(first: tuple[int, int, int], after: tuple[int, int, int]) -> tuple[str, date, date]:
    return SPAN, date(*first), date(*after)


# ---- One caption -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("caption", "time"),
    [
        ("январь 2026", _days((2026, 1, 1), (2026, 2, 1))),
        ("Янв.26", _days((2026, 1, 1), (2026, 2, 1))),
        ("Выполнено за январь (2026 г.)", _days((2026, 1, 1), (2026, 2, 1))),
        ("01.2026", _days((2026, 1, 1), (2026, 2, 1))),
        ("2026-01", _days((2026, 1, 1), (2026, 2, 1))),
        ("I квартал 2026 г.", _days((2026, 1, 1), (2026, 4, 1))),
        ("первый квартал 2026", _days((2026, 1, 1), (2026, 4, 1))),
        ("I–II кв. 2026", _days((2026, 1, 1), (2026, 7, 1))),
        ("9 месяцев 2025 г.", _days((2025, 1, 1), (2025, 10, 1))),
        ("2 полугодие 2025 года", _days((2025, 7, 1), (2026, 1, 1))),
        ("январь – март 2026", _days((2026, 1, 1), (2026, 4, 1))),
        ("ноябрь – январь 2026", _days((2025, 11, 1), (2026, 2, 1))),
        ("январь, февраль 2026", _days((2026, 1, 1), (2026, 3, 1))),
        ("с 26.12 по 25.01.2026", _days((2025, 12, 26), (2026, 1, 26))),
        ("За отчётный период с 01.01.2026 по 31.01.2026", _days((2026, 1, 1), (2026, 2, 1))),
        ("2025/2026", _days((2025, 1, 1), (2027, 1, 1))),
        ("2026, I квартал", _days((2026, 1, 1), (2026, 4, 1))),
        ("Итого за 2025 год", _days((2025, 1, 1), (2026, 1, 1))),
        ("КС-2 № 5 от 31.01.2026 за январь 2026 г.", _days((2026, 1, 1), (2026, 2, 1))),
        # A group above gives what the caption leaves out.
        ("2026 год / январь", _days((2026, 1, 1), (2026, 2, 1))),
        ("март 2026 / с начала года", _days((2026, 1, 1), (2026, 4, 1))),
        ("Выполнено в 2026 году по месяцам / 3", _days((2026, 3, 1), (2026, 4, 1))),
        # A day closes all that was done before it.
        ("Выполнено на 01.01.2026", (UNTIL, date.min, date(2026, 1, 1))),
        ("Выполнено на / 31.12.2025", (UNTIL, date.min, date(2026, 1, 1))),
        ("Накопительно по январь 2026", (UNTIL, date.min, date(2026, 2, 1))),
        ("январь 2026 / с начала строительства", (UNTIL, date.min, date(2026, 2, 1))),
        ("С начала 2026 года", (SINCE, date(2026, 1, 1), date.min)),
        ("Выполнено после 01.01.2026", (SINCE, date(2026, 1, 1), date.min)),
        ("Нарастающим итогом", (WHOLE, date.min, date.min)),
        ("За отчётный период", (PERIOD, date.min, date.min)),
        ("Выполнено в прошлые годы", (PAST, date.min, date.min)),
        ("По актам КС-2 № / 4", (PART, date.min, date.min)),
    ],
)
def test_a_caption_names_its_time(caption: str, time: tuple[str, date, date]) -> None:
    period = period_of(caption.split(" / "))
    assert period is not None
    assert (period.kind, period.start, period.end) == time


@pytest.mark.parametrize("caption", ["Выполнено, 100 м3", "Количество", "Марка", "Объём, 2000 м3", "1 кв. м"])
def test_a_unit_and_a_word_name_no_time(caption: str) -> None:
    assert period_of([caption]) is None


@pytest.mark.parametrize(
    ("left", "right", "stand"),
    [
        ("I квартал 2026", "февраль 2026", HOLDS),
        ("I квартал 2026", "апрель 2026", APART),
        ("декабрь 2025", "2025 год", INSIDE),
        ("на 01.01.2026", "январь 2026", APART),
        ("на 01.02.2026", "январь 2026", HOLDS),
        ("на 15.01.2026", "январь 2026", UNCLEAR),
        ("на 01.01.2026", "за отчётный период", APART),
        ("за отчётный период", "на 01.02.2026", INSIDE),
        ("ранее", "за отчётный период", APART),
        ("ранее", "январь 2026", APART),
        ("январь 2026", "ранее", UNCLEAR),
        ("с начала года", "с начала строительства", INSIDE),
        ("на начало года", "с начала года", APART),
        ("акт № 1", "акт № 2", APART),
        ("январь, март", "февраль 2026", UNCLEAR),
    ],
)
def test_two_times_stand_to_each_other(left: str, right: str, stand: str) -> None:
    one, other = period_of([left]), period_of([right])
    assert one is not None and other is not None
    assert relation(one, other) == stand


# ---- One row -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "row", "done"),
    [
        # Quarters that are closed and months that are not.
        ("Шифр;Выполнено в 2026 году;;;\n;I квартал;II квартал;июль;август", "G;300;300;200;200", 1000),
        ("Шифр;I квартал 2026;январь;февраль;март;апрель", "G;30;10;10;10;5", 35),
        ("Шифр;9 месяцев 2025;октябрь 2025;ноябрь 2025", "G;600;200;200", 1000),
        # Acts by their numbers, under a group and by themselves.
        ("Шифр;Выполнено по актам КС-2 №;;\n;1;2;3", "G;300;300;400", 1000),
        ("Шифр;Выполнено;;\n;Акт № 1;Акт № 2;Акт № 3", "G;300;300;400", 1000),
        ("Шифр;Выполнено;\n;КС-2 № 1 от 31.01.2026;КС-2 № 2 от 28.02.2026", "G;300;400", 700),
        # A day and what came after it; the state at the end takes in all that stands before it.
        ("Шифр;Выполнено на 01.01.2026;Выполнено за отчётный период", "G;600;400", 1000),
        ("Шифр;Выполнено;;\n;На начало периода;За период;На конец периода", "G;600;400;1000", 1000),
        ("Шифр;Выполнено с начала года;Выполнено с начала строительства", "G;400;1000", 1000),
        ("Шифр;Выполнено в прошлые годы;Выполнено с начала года", "G;600;400", 1000),
        # The months go on from one year into the next, whichever of them names it.
        ("Шифр;ноябрь;декабрь;январь;январь", "G;1;2;4;8", 15),
        ("Шифр;ноябрь;декабрь;2025 год;январь;февраль", "G;30;30;60;10;5", 75),
        ("Шифр;Выполнено на 01.12.2025;декабрь;январь", "G;50;5;5", 60),
        ("Шифр;ноябрь;декабрь;с начала года;январь", "G;30;30;60;10", 70),
        ("Шифр;январь;февраль;2026 год", "G;30;20;55", 55),
        ("Шифр;декабрь 2024;2025 год;январь 2026;февраль", "G;40;340;10;5", 395),
        # «В том числе» is a part of the column before it.
        ("Шифр;Выполнено;в том числе январь;в том числе февраль", "G;100;40;30", 100),
        ("Шифр;Выполнено за 2025 год;в т. ч. декабрь;январь 2026", "G;60;20;30", 90),
        # The volume of the estimate, a norm, a share and a sum are no volumes of work done.
        ("Шифр;Кол-во по смете;Расход на 1 м3;% выполнения;Выполнено", "G;100;2;40;40", 40),
        ("Шифр;Кол-во;Цена;Всего", "G;4;3250;13000", 4),
        # A months' sum and «Выполнено» that say the same.
        ("Шифр;Выполнено;январь;февраль", "G;30;10;20", 30),
        ("Шифр;Кол-во;январь;февраль", "G;30;10;20", 30),
        # The numbers of the columns, with the way they are counted, are no work.
        ("Шифр;Ед.;Выполнено ранее;За период;Всего\n1;2;3;4;5=3+4", "G;м3;40;60;100", 100),
    ],
)
def test_the_volumes_of_a_row_come_to_one(tmp_path: Path, header: str, row: str, done: int) -> None:
    (read,) = load_tabular_ks6a(_file(tmp_path, header, row, name="журнал.csv"))
    assert (read.code, read.qty) == ("G", done)


@pytest.mark.parametrize(
    ("caption", "unit", "rows_unit", "read"),
    [
        ("Выполнено, 100 м3", "", "", "100 м3"),
        ("Выполнено (м2)", "", "", "м2"),
        ("Выполнено, 100 м3", ";Ед.", ";100 м3", "100 м3"),
        ("Выполнено, т. ч. декабрь 2025", ";Ед.", ";м3", "м3"),
    ],
)
def test_the_unit_of_a_volume_may_stand_in_its_caption(
    tmp_path: Path, caption: str, unit: str, rows_unit: str, read: str
) -> None:
    path = _file(tmp_path, f"Шифр{unit};{caption}", f"G{rows_unit};10", name="журнал.csv")
    assert [(row.unit, row.qty) for row in load_tabular_ks6a(path)] == [(read, 10)]


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        (
            ("Шифр;Кол-во;Акт № 1;Акт № 2", "G;1000;100;100"),
            "журнал.csv, строка 2: в графе «Кол-во» объём 1000, а остальные графы дают 200. Напишите в "
            "заголовке, что это за объём, например «Количество по смете»",
        ),
        (
            ("Шифр;Выполнено ранее;Выполнено", "G;40;60"),
            "журнал.csv, строка 2: в графе «Выполнено» объём 60, а остальные графы дают 40. Напишите в "
            "заголовке, за какое время этот объём: «Выполнено с начала строительства» или, например, "
            "«Выполнено за март 2026»",
        ),
        (
            ("Шифр;январь 2026;Выполнено ранее", "G;40;60"),
            "журнал.csv, строка 2: из заголовков «январь 2026» и «Выполнено ранее» не видно, входит ли один "
            "объём в другой. Допишите в них сроки или добавьте графу «Выполнено с начала строительства»",
        ),
        (
            ("Шифр;декабрь;2025 год;январь", "G;40;340;10"),
            "журнал.csv, строка 2: в графе «2025 год» объём 340, а графы перед ней дают 40. Допишите год в их "
            "заголовках, например «Декабрь 2025»",
        ),
        (
            ("Шифр;Выполнено ранее;ноябрь;декабрь;2025 год", "G;50;30;25;105"),
            "журнал.csv, строка 2: из заголовков «Выполнено ранее» и «2025 год» не видно, входит ли один "
            "объём в другой. Допишите в них сроки или добавьте графу «Выполнено с начала строительства»",
        ),
        (
            ("Шифр;Кол-во;Дополнительно", "G;10;5"),
            "журнал.csv: в графе C («Дополнительно») стоят числа, а заголовок не говорит, какие. Подпишите "
            "графу, например «Выполнено за март 2026», или удалите её",
        ),
        (
            ("Шифр;Кол-во;", "G;10;5"),
            "журнал.csv: в графе C стоят числа, а заголовка у неё нет. Подпишите графу, например «Выполнено "
            "за март 2026», или удалите её",
        ),
        (
            ("Шифр;Кол-во", "G;10", ";", "Шифр;Наименование;Выполнено", "H;Бетон;20"),
            "журнал.csv: со строки 4 начинается другая таблица с объёмами. Соберите журнал в одну таблицу с "
            "общей шапкой",
        ),
        (
            ("Шифр;Ед.;Выполнено, 100 м3", "G;м3;10"),
            "журнал.csv, строка 2: единица измерения «м3», а в заголовке графы с объёмом указано «100 м3». "
            "Приведите их к одной",
        ),
        (
            ("Шифр;Выполнено за январь, 100 м3;Выполнено за февраль, м3", "G;1;10"),
            "журнал.csv: в графах с объёмом разные единицы измерения: «Выполнено за январь, 100 м3», "
            "«Выполнено за февраль, м3». Приведите их к одной",
        ),
    ],
)
def test_a_volume_nobody_can_place_stops_the_journal(tmp_path: Path, rows: Sequence[str], why: str) -> None:
    with pytest.raises(ValueError) as refusal:
        load_tabular_ks6a(_file(tmp_path, *rows, name="журнал.csv"))
    assert detail_ru(refusal.value) == why


def test_a_column_that_describes_the_work_may_hold_figures(tmp_path: Path) -> None:
    header = "№ п/п;Шифр;№ КС-2;Этаж;Масса, т;Примечание;Выполнено"
    path = _file(tmp_path, header, "1;G;5;2;0,5;7;10", "2;H;5;3;1,5;8;20", name="журнал.csv")
    assert [(row.code, row.qty) for row in load_tabular_ks6a(path)] == [("G", 10), ("H", 20)]
    # What was done since the start takes in whatever stands beside it.
    path = _file(
        tmp_path, "Шифр;Корпус 1;Корпус 2;Выполнено с начала строительства", "G;4;6;10", name="ж.csv"
    )
    assert [row.qty for row in load_tabular_ks6a(path)] == [10]


# ---- The sheets of a workbook --------------------------------------------------------------------------------


def test_a_sheet_that_goes_on_with_the_journal_is_never_lost(tmp_path: Path) -> None:
    header: list[Cell] = ["Шифр", "Выполнено"]
    first, second = ["ГЭСН06-01-001-01", "600"], ["ГЭСН06-01-001-01", "400"]
    for name, more in (("rows.xlsx", [second]), ("years.xlsx", [["Шифр", "2026 год"], second])):
        with pytest.raises(ValueError, match="2 sheets with a KS-6a table"):
            load_tabular_ks6a(_book(tmp_path / name, [header, first], more))
    # A sheet of notes and one of another document are no part of the journal.
    notes: list[list[Cell]] = [["Журнал ведёт прораб", ""], ["Листов", "12"]]
    estimate: list[list[Cell]] = [
        ["Локальная смета № 1", "", ""],
        ["Шифр", "Кол-во", "Цена"],
        ["G", "5", "7"],
    ]
    for name, sheet in (("notes.xlsx", notes), ("estimate.xlsx", estimate)):
        assert [row.qty for row in load_tabular_ks6a(_book(tmp_path / name, [header, first], sheet))] == [600]


# ---- Against a model that counts days ------------------------------------------------------------------------

_MONTHS = "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь".split()


def _random_layout(rng: random.Random) -> tuple[list[str], list[int], int]:
    """Captions, volumes and the right sum of a journal of 2025 and 2026: every month has its own volume, and
    each column states the volume of the months its caption names."""
    volume = [rng.randint(1, 50) for _ in range(24)]
    last = rng.randint(2, 24)
    captions, figures = [], []
    month = 0
    while month < last:
        year, of_year = 2025 + month // 12, month % 12
        length = (
            rng.choice([1, 1, 1, 3, 12]) if of_year == 0 else rng.choice([1, 1, 3]) if of_year % 3 == 0 else 1
        )
        length = min(length, last - month) if month + length > last else length
        if length == 12:
            caption = rng.choice([f"{year} год", f"Выполнено за {year} г."])
        elif length == 3 and month % 3 == 0:
            caption = f"{'I II III IV'.split()[of_year // 3]} квартал {year}"
        else:
            length = 1
            caption = rng.choice(
                [
                    f"{_MONTHS[of_year]} {year}",
                    f"{of_year + 1:02}.{year}",
                    f"{_MONTHS[of_year][:3]}.{year % 100}",
                ]
            )
            caption = caption.replace("май.", "май ")
        captions.append(caption)
        figures.append(sum(volume[month : month + length]))
        month += length
        if month % 12 == 0 and length < 12 and rng.random() < 0.5:  # a total that closes the year
            captions.append(rng.choice([f"Итого за {year} год", f"{year}"]))
            figures.append(sum(volume[month - 12 : month]))
    if rng.random() < 0.3:
        captions.append("Выполнено с начала строительства")
        figures.append(sum(volume[:last]))
    return captions, figures, sum(volume[:last])


def test_random_journals_come_to_the_sum_of_their_months(tmp_path: Path) -> None:
    rng = random.Random(6)
    for n in range(400):
        captions, figures, done = _random_layout(rng)
        path = tmp_path / f"{n}.csv"
        header = f"Шифр;Выполнено{';' * (len(captions) - 1)}\n;{';'.join(captions)}"
        path.write_text(f"{header}\nG;{';'.join(map(str, figures))}\n", encoding="utf-8")
        assert [row.qty for row in load_tabular_ks6a(path)] == [Decimal(done)], captions


def test_the_relation_of_two_times_reads_the_same_both_ways() -> None:
    turned = {HOLDS: INSIDE, INSIDE: HOLDS}
    captions = "январь 2026/I квартал 2026/2025 год/2026 год/с начала года/за период/ранее/акт № 1/всего/на 01.02.2026"
    times: list[Period] = [time for text in captions.split("/") if (time := period_of([text]))]
    spans = [time for time in times if time.kind == SPAN]
    for one in spans:
        for other in spans:
            if one != other:
                found = relation(one, other)
                assert relation(other, one) == turned.get(found, found)
    for time in times:
        if time.kind != WHOLE:
            assert relation(Period(WHOLE), time) == HOLDS
            assert relation(time, Period(WHOLE)) == INSIDE
