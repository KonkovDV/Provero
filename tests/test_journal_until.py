"""A journal of the whole object: what was done before the acts under check, and what they bill themselves.

People keep one KS-6a journal for the whole object and hand it over as it is, with the months of the acts
under check in it. Read whole, it bills the same work twice, and an honest act stops. So the program asks
for the day where these acts begin and takes the volumes before it. A volume lost at that day would let
the same work be paid for twice: every layout here comes to its one right sum or to a refusal.
"""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from test_tables import _file

from provero.act import ParsedKS2Act, parse_ks2_act_full
from provero.cli import main as cli_main
from provero.messages_ru import detail_ru
from provero.report_generator import render_shadow_audit_markdown
from provero.tabular_io import load_tabular_ks6a, read_ks6a_file, tabular_ks2_to_xml

GGE = (
    '<GgeEstimate objectId="OBJ" vatRate="20">'
    '<Item code="GESN-01" name="Бетон" unit="м3" qty="100" unitPrice="3000.00"/>'
    '<Item code="GESN-02" name="Арматура" unit="т" qty="20" unitPrice="40000.00"/>'
    "</GgeEstimate>"
)
SEPTEMBER = date(2025, 9, 1)


def _act(number: str = "4", day: str = "2025-09-30", since: str = "", qty: int = 30) -> str:
    period = f' periodFrom="{since}"' if since else ""
    line = f'<Line lineNo="1" code="GESN-01" qty="{qty}" unit="м3" unitPrice="3000.00"'
    return f'<KS2Act actId="{number}" date="{day}"{period}>{line} total="{qty * 3000}.00"/></KS2Act>'


def _read(number: str = "4", day: str = "2025-09-30", since: str = "") -> ParsedKS2Act:
    return parse_ks2_act_full(_act(number, day, since))


def _journal(folder: Path, captions: str, *rows: str) -> Path:
    """One caption «Выполнено» over the times, the code of the work on the left."""
    over = "Шифр;Выполнено" + ";" * captions.count(";")
    return _file(folder, over, f";{captions}", *rows, name="журнал.csv")


def _done(folder: Path, captions: str, *rows: str, **options: Any) -> list[int]:
    return [int(row.qty) for row in load_tabular_ks6a(_journal(folder, captions, *rows), **options)]


# ---- What was done before a day ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("captions", "figures", "done"),
    [
        ("июнь 2025;июль 2025;сентябрь 2025;октябрь 2025", "10;20;30;40", 30),
        # The year is told once and goes on with the months.
        ("июнь 2025;июль;август;сентябрь;октябрь", "10;20;5;30;40", 35),
        ("ранее;сентябрь 2025;октябрь 2025", "35;30;40", 35),
        ("на 01.09.2025;сентябрь 2025;октябрь 2025", "35;30;40", 35),
        ("II квартал 2025;июль 2025;август 2025;сентябрь 2025", "10;20;5;30", 35),
        ("2024 год;август 2025;сентябрь 2025;2025 год", "10;25;30;55", 35),
        # The whole says of every volume when it was done, as long as the months say it of theirs.
        ("июль 2025;сентябрь 2025;с начала строительства", "35;30;65", 35),
        ("сентябрь 2025;октябрь 2025;на 01.11.2025", "30;40;105", 35),
        # A volume without a month of its own stays with the earlier ones: there it can only stop an act.
        ("июль 2025;сентябрь 2025;октябрь 2025;с начала строительства на 01.11.2025", "20;30;40;105", 35),
        ("июнь 2025;сентябрь 2025", ";30", None),
    ],
)
def test_the_volumes_before_a_day(tmp_path: Path, captions: str, figures: str, done: int | None) -> None:
    # A work that began on that day or later is not in the earlier volumes at all.
    assert _done(tmp_path, captions, f"GESN-01;{figures}", before=SEPTEMBER) == (
        [] if done is None else [done]
    )


@pytest.mark.parametrize(
    ("captions", "figures", "before", "why"),
    [
        ("III квартал 2025;октябрь 2025", "35;40", SEPTEMBER, "«Выполнено / III квартал 2025» стоит 35"),
        ("сентябрь 2025", "30", date(2025, 9, 15), "сколько из этого сделано до 15 сентября 2025 года"),
        ("с начала строительства", "65", SEPTEMBER, "сколько из этого сделано до 1 сентября 2025 года"),
        ("июль;август;сентябрь", "10;25;30", SEPTEMBER, "«Выполнено / июль» не называет год"),
        ("Акт № 1;Акт № 2;Акт № 3", "10;25;30", SEPTEMBER, "«Выполнено / Акт № 1» стоит 10"),
    ],
)
def test_a_volume_that_the_day_cuts_in_two_is_refused(
    tmp_path: Path, captions: str, figures: str, before: date, why: str
) -> None:
    with pytest.raises(ValueError, match="journal") as refused:
        _done(tmp_path, captions, f"GESN-01;{figures}", before=before)
    assert why in detail_ru(refused.value)


def test_a_guessed_year_needs_a_row_that_confirms_it(tmp_path: Path) -> None:
    # «ноябрь | декабрь | 2025 год» may be the last months of 2024 and all of 2025. The volumes come to one
    # sum either way, but before July 2025 were done 57 m3 or none, and nothing says which.
    captions, open_row = "Ноябрь;Декабрь;2025 год;Январь", "GESN-01;7;50;;12"
    july = date(2025, 7, 1)
    with pytest.raises(ValueError, match="names no year"):
        _done(tmp_path, captions, open_row, before=july)
    # Another work has 2025 filled in, and its months come to it: they are of 2025.
    assert _done(tmp_path, captions, open_row, "GESN-02;1;2;3;", before=july) == []
    assert _done(tmp_path, captions, open_row, "GESN-02;1;2;3;", before=date(2026, 1, 1)) == [57, 3]
    # And when they do not come to it, the journal is refused with or without a day.
    for options in ({}, {"before": july}):
        with pytest.raises(ValueError, match="name their year"):
            _done(tmp_path, captions, open_row, "GESN-02;1;2;40;", **options)
    # Cut.after stays safe even at date.max or on empty columns.
    from provero.journal_volumes import Cut, Volumes
    from provero.periods import SPAN, Period

    edge_cut = Cut(
        Volumes({0: Period(SPAN, date(9999, 12, 1), date(9999, 12, 31))}, {0: "дек 9999"}), date.max, []
    )
    assert edge_cut.after([0]) == date.max and edge_cut.after([]) == date.max


def test_any_month_of_a_random_journal_divides_it(tmp_path: Path) -> None:
    rng = random.Random(20251224)
    names = "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь".split()
    for _ in range(300):
        first = rng.randrange(24)  # months since January 2024
        volumes = [rng.randint(0, 40) for _ in range(rng.randint(2, 14))]
        months = [(2024 + m // 12, m % 12) for m in range(first, first + len(volumes))]
        captions = [
            f"{names[k]} {year}" if n == 0 or rng.random() < 0.3 else names[k]
            for n, (year, k) in enumerate(months)
        ]
        figures = [str(volume or "") for volume in volumes]
        if rng.random() < 0.4:
            captions.append(rng.choice(["Всего", "с начала строительства"]))
            figures.append(str(sum(volumes)))
        if not any(volumes):
            continue
        cut = rng.randrange(len(volumes))
        before, expected = date(months[cut][0], months[cut][1] + 1, 1), sum(volumes[:cut])
        got = _done(tmp_path, ";".join(captions), f"G;{';'.join(figures)}", before=before)
        assert got == ([expected] if expected else []), (captions, figures, before)


# ---- The columns that hold one another -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("captions", "figures", "done"),
    [
        # The empty year no longer hides October inside «на 01.10.2025».
        (
            "ранее;октябрь 2025;ноябрь 2025;Итого за 2025 год;январь 2026;на 01.10.2025",
            "60;16;58;;14;60",
            148,
        ),
        # «С начала года» is the same time as its months and the year, not one more volume.
        ("январь 2026;с начала года", "10;10", 10),
        ("ноябрь;декабрь;с начала года;2025 год", "46;38;84;84", 84),
    ],
)
def test_a_volume_counts_once(tmp_path: Path, captions: str, figures: str, done: int) -> None:
    assert _done(tmp_path, captions, f"GESN-01;{figures}") == [done]


def test_a_year_with_a_later_month_is_not_within_an_earlier_day(tmp_path: Path) -> None:
    captions = "до 01.11.2025;ноябрь 2025;декабрь 2025;2025 год;с начала строительства на 01.02.2025"
    with pytest.raises(ValueError, match="do not tell whether one volume is inside the other"):
        _done(tmp_path, captions, "GESN-01;446;59;49;422;180")  # 554 in all, 446 by the old reading


# ---- The acts under check in the journal ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("captions", "figures", "act", "why"),
    [
        # Both ways out are named: these months are the acts', or the acts are not in the journal yet.
        (
            "июль 2025;сентябрь 2025;октябрь 2025",
            "35;30;40",
            _act(),
            (
                "--ks6a-before 2025-09",
                "--ks6a-before 2025-11",
                "Работы акта «4» начались 1 сентября 2025 года",
            ),
        ),
        # An act for September is often signed in October.
        ("июль 2025;сентябрь 2025", "35;30", _act(day="2025-10-05"), ("--ks6a-before 2025-09",)),
        # The whole up to a later day than the months before it come to.
        ("июль 2025;с начала строительства на 01.10.2025", "35;65", _act(), ("--ks6a-before 2025-09",)),
        # From the 26th to the 25th: the journal divides by months, and so does the advice.
        ("июль 2025;сентябрь 2025", "35;30", _act(since="2025-08-26"), ("начались 26 августа", "2025-09:")),
        # A number of an act and a month without a year say it too.
        ("Акт № 3;Акт № 4", "35;30", _act(), ("уже есть объёмы проверяемого акта «4»",)),
        ("июль;август;сентябрь", "10;25;30", _act(), ("«Выполнено / сентябрь» не называет год",)),
    ],
)
def test_a_journal_with_the_acts_under_check_is_asked_about(
    tmp_path: Path, captions: str, figures: str, act: str, why: Sequence[str]
) -> None:
    with pytest.raises(ValueError, match="KS-6a journal") as refused:
        _done(tmp_path, captions, f"GESN-01;{figures}", acts=[parse_ks2_act_full(act)])
    for words in why:
        assert words in detail_ru(refused.value)


@pytest.mark.parametrize(
    ("captions", "figures", "act"),
    [
        ("июль 2025;август 2025", "10;25", _act()),
        # The months of the form that are not filled in yet.
        ("июль 2025;август 2025;сентябрь 2025;октябрь 2025", "10;25;;0", _act()),
        # The period of the act says that its works are of October, whatever day it is signed.
        ("июль 2025;сентябрь 2025", "35;30", _act(day="2025-10-05", since="2025-10-01")),
        ("Акт № 1;Акт № 2", "10;25", _act()),
        ("июль;август", "10;25", _act()),
        ("с начала строительства", "35", _act()),
    ],
)
def test_a_journal_as_of_the_day_before_is_taken_as_it_is(
    tmp_path: Path, captions: str, figures: str, act: str
) -> None:
    got = _done(tmp_path, captions, f"GESN-01;{figures}", acts=[parse_ks2_act_full(act)])
    assert got == [sum(int(figure or 0) for figure in figures.split(";"))]


def test_a_slip_in_the_month_loses_no_volume(tmp_path: Path) -> None:
    # July and August would be neither among the earlier volumes nor in an act.
    journal = ("июнь 2025;июль 2025;август 2025;сентябрь 2025", "GESN-01;10;20;5;30")
    with pytest.raises(ValueError, match="later than --ks6a-before 2025-07") as refused:
        _done(tmp_path, *journal, before=date(2025, 7, 1), acts=[_read()])
    assert "Укажите --ks6a-before 2025-09" in detail_ru(refused.value)
    assert _done(tmp_path, *journal, before=SEPTEMBER, acts=[_read()]) == [35]


@pytest.mark.parametrize(
    ("day", "since", "begun"),
    [
        ("2025-09-30", "", "2025-09-01"),
        ("2025-10-10", "", "2025-09-01"),
        ("2025-10-11", "", "2025-10-01"),
        ("2026-01-05", "", "2025-12-01"),
        ("2025-10-05", "2025-10-01", "2025-10-01"),
        ("2025-09-25", "2025-08-26", "2025-08-26"),
        ("", "2025-09-01", "2025-09-01"),
        ("", "", None),
    ],
)
def test_the_first_day_of_the_works_of_an_act(day: str, since: str, begun: str | None) -> None:
    works_since = _read(day=day, since=since).works_since
    assert (works_since and works_since.isoformat()) == begun


@pytest.mark.parametrize(
    ("block", "period"),
    [
        (";;7;30.09.2025;26.08.2025;25.09.2025", "2025-08-26"),
        (";;7;30.09.2025;01.09.2025;30.09.2025", None),  # what the date of the act says by itself
        (";;7;05.10.2025;01.10.2025;31.10.2025", "2025-10-01"),
        (";;7;30.09.2025;сентябрь 2025;", None),
    ],
)
def test_the_form_gives_the_reporting_period(tmp_path: Path, block: str, period: str | None) -> None:
    rows = (
        ";;Номер документа;Дата составления;Отчетный период;",
        ";;;;с;по",
        block,
        "№;Шифр;Наименование;Ед.;Кол-во;Цена;Сумма",
        "1;GESN-01;Бетон;м3;10;3250;32500",
    )
    act = parse_ks2_act_full(tabular_ks2_to_xml(_file(tmp_path, *rows)))
    assert (act.period_from and act.period_from.isoformat()) == period


# ---- From the command line to 1C -------------------------------------------------------------------------------


def _audit(folder: Path, capsys: pytest.CaptureFixture[str], *options: str) -> dict[str, Any]:
    """The answer of `provero audit` to two acts, for September and October, with the journal of the object."""
    _journal(folder, "июль 2025;сентябрь 2025;октябрь 2025", "GESN-01;35;30;30", "GESN-02;10;;")
    (folder / "смета.xml").write_text(GGE, encoding="utf-8")
    acts = [folder / "акт 4.xml", folder / "акт 5.xml"]
    acts[0].write_text(_act(), encoding="utf-8")
    acts[1].write_text(_act("5", "2025-10-31"), encoding="utf-8")
    names = ["--gge", str(folder / "смета.xml"), "--ks2", *map(str, acts)]
    cli_main(["audit", *names, *options])
    return dict(json.loads(capsys.readouterr().out))


def test_the_journal_of_the_whole_object_checks_as_the_one_of_the_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    whole, of_the_day = str(tmp_path / "журнал.csv"), tmp_path / "на 1 сентября.csv"
    of_the_day.write_text("Шифр;июль 2025\nGESN-01;35\nGESN-02;10\n", encoding="utf-8")
    refused = _audit(tmp_path, capsys, "--ks6a", whole)
    assert refused["code"] == "CLI_INPUT_ERROR"
    assert "--ks6a-before 2025-09" in refused["error"]

    checked = _audit(tmp_path, capsys, "--ks6a", whole, "--ks6a-before", "2025-09")
    by_hand = _audit(tmp_path, capsys, "--ks6a", str(of_the_day))
    assert checked["final_verdict"] == by_hand["final_verdict"] == "VERIFIED"
    assert checked["audit"]["findings"] == by_hand["audit"]["findings"] == []
    # The volumes are the same, and so is their checksum; the day is on record.
    assert checked["inputs"].pop("ks6a_before") == "2025-09-01"
    assert by_hand["inputs"].pop("ks6a_before") == ""
    assert checked["inputs"] == by_hand["inputs"]


@pytest.mark.parametrize("day", ["2025-09", "09.2025", "2025-09-01", "01.09.2025"])
def test_the_day_stands_in_the_report_and_in_the_protocol(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], day: str
) -> None:
    journal = ["--ks6a", str(tmp_path / "журнал.csv"), "--ks6a-before", day]
    protocol = _audit(tmp_path, capsys, *journal, "--format", "1c-json")
    assert protocol["ПараметрыПроверки"]["ЖурналКС6аДо"] == "2025-09-01"
    text = render_shadow_audit_markdown(_audit(tmp_path, capsys, *journal))
    assert "Журнал КС-6а взят до 01.09.2025" in text


@pytest.mark.parametrize(
    ("options", "why"),
    [
        (["--ks6a-before", "2025-09"], "добавьте сам журнал ключом --ks6a"),
        (["--no-prior-acts", "--ks6a-before", "2025-09"], "добавьте сам журнал ключом --ks6a"),
        (["--ks6a", "{}/журнал.csv", "--ks6a-before", "сентябрь"], "нужен месяц (2026-01) или день"),
        (["--ks6a", "{}/журнал.csv", "--ks6a-before", "2025-13"], "а стоит «2025-13»"),
        (["--ks6a", "{}/журнал.csv", "--ks6a-before", ""], "нужен месяц (2026-01) или день"),
        (["--ks6a", "{}/журнал.json", "--ks6a-before", "2025-09"], "у каждой работы один объём"),
    ],
)
def test_a_key_that_nothing_answers_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: Sequence[str], why: str
) -> None:
    (tmp_path / "журнал.json").write_text('{"GESN-01": 35}', encoding="utf-8")
    answer = _audit(tmp_path, capsys, *(option.format(tmp_path) for option in options))
    assert answer["code"] == "CLI_INPUT_ERROR"
    assert why in answer["error"]


def test_an_accepted_act_in_the_package_does_not_move_the_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Act 4 is accepted already and handed over again: the works under check begin with act 5.
    journal = ["--ks6a", str(tmp_path / "журнал.csv"), "--known-acts", "4"]
    assert "Работы акта «5» начались 1 октября 2025 года" in _audit(tmp_path, capsys, *journal)["error"]
    checked = _audit(tmp_path, capsys, *journal, "--ks6a-before", "2025-10")
    assert [f["finding_type"] for f in checked["audit"]["findings"]] == ["DUPLICATE_ACT_ID"]


def test_the_copy_for_an_archive_run_takes_the_same_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _audit(tmp_path, capsys, "--no-prior-acts")  # writes the files
    names = ["--gge", tmp_path / "смета.xml", "--ks2", tmp_path / "акт 4.xml", tmp_path / "акт 5.xml"]
    command = ["anonymize", *map(str, names), "--ks6a", str(tmp_path / "журнал.csv")]
    out = tmp_path / "копия"
    assert cli_main([*command, "--out-dir", str(out)]) == 1
    assert "--ks6a-before 2025-09" in json.loads(capsys.readouterr().out)["error"]
    assert not out.exists()
    assert cli_main([*command, "--out-dir", str(out), "--ks6a-before", "2025-09"]) == 0
    # The copy has one volume a work: those of the months before the day.
    (journal,) = out.glob("ks6a*")
    volumes = [row.qty for row in read_ks6a_file(journal)]  # type: ignore[union-attr]
    assert volumes == [Decimal(35), Decimal(10)]


def test_a_json_journal_saved_by_windows_is_read(tmp_path: Path) -> None:
    # Notepad puts a mark before the text.
    path = tmp_path / "журнал.json"
    path.write_bytes(b'\xef\xbb\xbf{"GESN-01": 35.5}')
    assert read_ks6a_file(path) == {"GESN-01": Decimal("35.5")}
