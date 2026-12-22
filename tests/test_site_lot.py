"""The page of the lot: its answers are the program's own.

The figures of the page are those of docs/LOT.md, its chances are the exact ones, and its calendar is a
year of draws anybody can repeat. That the visitor sees these answers is checked by scripts/check_site.py,
on the built site.
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import date, timedelta
from fractions import Fraction
from itertools import combinations
from math import sqrt
from pathlib import Path

import pytest

from provero.lot import read_rates

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
assert _spec is not None and _spec.loader is not None
build_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_site)
lot = build_site.page_module("lot")
GAME = lot.Game()
VALUES = build_site.lot_page_values()
OVERSTATED = [plan for plan in GAME.plans if plan]


def test_the_page_and_the_document_tell_one_story() -> None:
    lines = (ROOT / "docs" / "LOT.md").read_text(encoding="utf-8").splitlines()
    said = {line.split("|")[1].strip()[:12]: line.split("|")[-2].strip() for line in lines if "|" in line}
    for way, row in (("dearest", "Две самые до"), ("random", "Две наугад"), ("lot", "Жребий, в ср")):
        assert f"{GAME.gain(way, GAME.best(way)):,} ₽".replace(",", " ") == said[row]
    # The last day of the calendar is the worked example of the document, made by the commands it shows.
    xml = (ROOT / "examples" / "cbr_rates_2026-12-22.xml").read_bytes().decode("cp1251")
    assert GAME.rates[-1] == read_rates(xml) and lot.registered_for(GAME.rates[-1].day) == date(2026, 12, 18)
    assert GAME.measured["lot"][-1] == lot.works([2, 3])


def test_the_chances_behind_the_answers_are_exact() -> None:
    numbers = range(1, len(GAME.kopecks) + 1)
    for outcomes in GAME.outcomes.values():
        assert sum(outcomes.values()) == 1
    for number, kopecks in zip(numbers, GAME.kopecks, strict=True):
        fair = Fraction(kopecks, kopecks + 100 * lot.FINE_RUB)
        assert 0 <= 1 - GAME.missed("lot", lot.works([number])) - fair < Fraction(1, 10**12)
        assert GAME.gain("lot", lot.works([number])) == 0
    for plan in OVERSTATED:
        free = len(numbers) - plan.bit_count()
        assert GAME.missed("random", plan) == Fraction(free * (free - 1) // 2, 6)
        assert GAME.gain("lot", plan) <= 0
        # Of two overstated works the lot misses both no oftener than two separate draws would.
        for one, two in combinations([1 << i for i in range(4) if plan >> i & 1], 2):
            assert GAME.missed("lot", one | two) <= GAME.missed("lot", one) * GAME.missed("lot", two)


def test_every_day_of_the_calendar_is_a_draw_of_that_day() -> None:
    days = [rates.day for rates in GAME.rates]
    assert days == sorted(set(days)) and {day.year for day in days} == {2026}
    for day in days:
        registered = lot.registered_for(day)
        assert registered.weekday() < 5
        # Nobody passed over a rate that suited worse: these are the first ones the list may take.
        assert min(other for other in days if other >= registered + timedelta(days=2)) == day
    # The year is a fair sample of the chances: each plan is caught about as often as it should be.
    for way in ("random", "lot"):
        for plan in OVERSTATED:
            risk = float(1 - GAME.missed(way, plan))
            spread = sqrt(len(days) * risk * (1 - risk))
            assert abs(GAME.caught(way, plan) - len(days) * risk) <= 3 * spread, (way, plan)


@pytest.mark.parametrize("way", ["dearest", "random", "lot"])
def test_an_answer_says_what_the_figures_do(way: str) -> None:
    for plan in OVERSTATED:
        answer, gain, times = GAME.answer(way, plan), GAME.gain(way, plan), GAME.caught(way, plan)
        assert answer.tone == ("bad" if gain > 0 else "good")
        assert ("в плюсе" in answer.verdict, "в минусе" in answer.verdict) == (gain > 0, gain < 0)
        if gain:
            assert answer.verdict.endswith(f" {abs(gain):,} ₽".replace(",", " "))
        # «В среднем» is said of a chance, never of a sure thing.
        assert ("В среднем" in answer.verdict) == (0 < GAME.missed(way, plan) < 1)
        assert ("Это ваш лучший план" in answer.about) == (plan == GAME.best(way))
        if 0 < times < len(GAME.rates):
            assert answer.year == f"Из 240 дней 2026 года вы попались бы в {times}."
        else:
            assert ("ни разу" in answer.year) == (times == 0)
    assert GAME.answer(way, 0).verdict == "Акт верный, вы получаете своё"


def test_the_page_opens_with_an_answer_and_carries_the_rest() -> None:
    data = json.loads(VALUES["game_data"])
    assert (
        set(data["ways"]) == set(GAME.outcomes) == set(re.findall(r'value="([a-z]+)"', VALUES["game_ways"]))
    )
    for way, answers in data["ways"].items():
        assert [int(drawn, 16) for drawn in answers["measured"]] == GAME.measured[way]
        assert len(answers["measured"]) == len(data["days"]) == int(VALUES["game_last"]) + 1
        for plan, texts in zip(GAME.plans, answers["answers"], strict=True):
            assert [text.replace("\u00a0", " ") for text in texts] == list(GAME.answer(way, plan))
    opened = data["ways"][lot.FIRST_WAY]["answers"][lot.FIRST_PLAN]
    shown = [VALUES[f"game_{part}"] for part in ("tone", "verdict", "about", "year")]
    assert shown == [text.replace("\u00a0", " ") for text in opened]
    # The usual way lets the contractor through on every day of the year: nothing on the calendar is found.
    squares = re.findall(r'<i class="(found|missed)"></i>', VALUES["game_calendar"])
    assert len(squares) == len(data["days"]) and "found" not in squares
    ticked = re.findall(r'value="(\d)" checked', VALUES["game_works"])
    assert sum(map(int, ticked)) == lot.FIRST_PLAN


def test_a_text_after_code_gets_the_same_typography() -> None:
    page = "<p>Команда <code>a b</code> на вашем столе снимет 1 365 000 ₽ за 48 часов, это 5 $ в час.</p>"
    want = page.replace(" вашем", "\u00a0вашем").replace(
        "1 365 000 ₽ за 48 ч", "1\u00a0365\u00a0000\u00a0₽ за\u00a048\u00a0ч"
    )
    assert build_site.typo(page) == want.replace("5 $ в ч", "5\u00a0$ в\u00a0ч")


def test_a_name_of_a_document_stays_on_one_line() -> None:
    said = build_site.typo("<p>Акты КС-2 и акт КС-2 по приказу № 871/пр</p>")
    assert said.count('кт\u00a0<span class="nobr">КС-2</span>') == 1
    assert said.count('кты\u00a0<span class="nobr">КС-2</span>') == 1
    assert '№\u00a0<span class="nobr">871/пр</span>' in said
