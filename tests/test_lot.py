"""«Проверо.Жребий»: the draw itself, the list, the files of the other side and the command line.

The first tests go through every outcome of `provero.lot.tournament` with its exact probability, so what
theorems 11-13 of docs/FORMAL_MODEL.md promise is checked on the code that runs, not on a sample.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import random
import re
import shlex
import shutil
import subprocess  # nosec B404 - runs the OneScript binary with a fixed argument list
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import cache
from math import ceil, floor, prod
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from altered import altered

import provero.lot as lot_module
from provero.cli import main
from provero.journal import JournalRow
from provero.lot import (
    COIN_DIGITS,
    CURRENCIES,
    MOST_KOPECKS,
    WHOLE,
    Coin,
    Rates,
    chance,
    chances_of,
    draw,
    fingerprint,
    limit_for,
    make_list,
    read_lot,
    read_rates,
    tournament,
)
from provero.lot_page import render_lot_html
from provero.messages_ru import detail_ru
from provero.notary import verify_lot_independently
from provero.strict_json import canonical_jcs_bytes

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
ONESCRIPT = os.environ.get("PROVERO_ONESCRIPT") or shutil.which("oscript")
MADE = date(2026, 12, 22)
RATES = Rates(date(2026, 12, 24), {"USD": "83.2114", "EUR": "89.0695", "CNY": "12.3718"})
# The file of the Bank of Russia for 22.12.2026, cut down to four of its currencies.
RATES_XML = (
    '<?xml version="1.0" encoding="windows-1251"?><ValCurs Date="{day}" name="Foreign Currency Market">'
    '<Valute ID="R01235"><NumCode>840</NumCode><CharCode>USD</CharCode><Nominal>1</Nominal>'
    "<Name>Доллар США</Name><Value>83,2114</Value><VunitRate>83,2114</VunitRate></Valute>"
    '<Valute ID="R01239"><NumCode>978</NumCode><CharCode>EUR</CharCode><Nominal>1</Nominal>'
    "<Name>Евро</Name><Value>89,0695</Value><VunitRate>89,0695</VunitRate></Valute>"
    '<Valute ID="R01375"><NumCode>156</NumCode><CharCode>CNY</CharCode><Nominal>10</Nominal>'
    "<Name>Китайских юаней</Name><Value>123,7180</Value><VunitRate>12,3718</VunitRate></Valute>"
    '<Valute ID="R01820"><NumCode>392</NumCode><CharCode>JPY</CharCode><Nominal>100</Nominal>'
    "<Name>Иен</Name><Value>53,1000</Value><VunitRate>0,531</VunitRate></Valute></ValCurs>"
)

Outcomes = dict[frozenset[int], Fraction]


# --- every outcome of the draw ------------------------------------------------------------------------------


class _Asked(Exception):
    """A coin the branch being replayed has no answer for yet."""


def _outcomes(algorithm: Callable[[Sequence[int], Coin], list[int]], chances: Sequence[int]) -> Outcomes:
    """Every set of positions the algorithm can draw, with its exact probability: both answers of each
    coin are tried, and a branch weighs what its coins do."""
    found: Outcomes = {}
    open_branches: list[tuple[tuple[bool, ...], Fraction]] = [((), Fraction(1))]
    while open_branches:
        answers, weight = open_branches.pop()
        ahead = iter(answers)

        def coin(_: int, k: int, n: int, ahead: Any = ahead) -> bool:
            for answer in ahead:
                return bool(answer)
            raise _Asked(Fraction(k, n))

        try:
            drawn = frozenset(algorithm(chances, coin))
        except _Asked as question:
            yes = question.args[0]
            open_branches += [
                ((*answers, answer), weight * share)
                for answer, share in ((True, yes), (False, 1 - yes))
                if share
            ]
        else:
            found[drawn] = found.get(drawn, Fraction(0)) + weight
    return found


def _nobody_of(outcomes: Outcomes, positions: frozenset[int]) -> Fraction:
    return sum((share for drawn, share in outcomes.items() if not drawn & positions), Fraction(0))


def _broken_promises(
    algorithm: Callable[[Sequence[int], Coin], list[int]], money: Sequence[int], limit: int
) -> list[str]:
    """What theorems 11-13 promise of a draw and an algorithm does not keep, for one act."""
    chances = [chance(u, limit) for u in money]
    outcomes = _outcomes(algorithm, chances)
    mean = Fraction(sum(chances), WHOLE)
    broken = []
    if sum(outcomes.values()) != 1:
        broken.append("the outcomes do not make a whole")
    for number, parts in enumerate(chances, start=1):
        if 1 - _nobody_of(outcomes, frozenset({number})) != Fraction(parts, WHOLE):
            broken.append(f"the chance of position {number}")
    if any(not floor(mean) <= len(drawn) <= ceil(mean) for drawn in outcomes):
        broken.append("the number of positions drawn")
    for size in range(1, len(money) + 1):
        for some in itertools.combinations(range(1, len(money) + 1), size):
            missed = _nobody_of(outcomes, frozenset(some))
            apart = prod((1 - Fraction(chances[i - 1], WHOLE) for i in some), start=Fraction(1))
            overstated = sum(money[i - 1] for i in some)
            if missed > apart:
                broken.append(f"{some} slip by oftener than apart")
            if missed * (limit + overstated) > limit:
                broken.append(f"it pays to overstate {some}")
    return broken


@pytest.mark.parametrize("positions", [1, 2, 3, 4])
def test_every_outcome_of_the_draw_keeps_its_promises(positions: int) -> None:
    for money in itertools.product((0, 100, 230, 700), repeat=positions):
        for limit in (100, 450):
            assert _broken_promises(tournament, money, limit) == [], (money, limit)


def _ruler(chances: Sequence[int], coin: Coin) -> list[int]:
    """The usual way of an inspector: the chances laid end to end, and a mark at an even step. With a
    start at one of four places it keeps the chances of quarters and halves."""
    start = next(at for at in range(4) if coin(at, 1, 4 - at)) * WHOLE // 4
    ends = list(itertools.accumulate(chances, initial=0))
    return [
        number
        for number, (low, high) in enumerate(itertools.pairwise(ends), start=1)
        if any(low <= start + mark * WHOLE < high for mark in range(len(chances)))
    ]


def test_a_ruler_would_not_do() -> None:
    # Four positions, each measured with the chance 1/2: the ruler takes the first and the third only
    # together, so both slip by in half of the draws and not in a quarter.
    broken = _broken_promises(_ruler, (100, 100, 100, 100), 100)
    assert "(1, 3) slip by oftener than apart" in broken
    assert "it pays to overstate (1, 3)" in broken
    assert not [problem for problem in broken if problem.startswith("the chance")]


def _best_plans(acts: Sequence[set[tuple[Fraction, Fraction]]], limit: int) -> tuple[Fraction, ...]:
    """The best a contractor can do who sees the result of every lot before the next act: an act is his
    plans for it, how much more is overstated and the chance that nobody finds it.

    First, when a find ends the lots: the most that the mean of «what stays unnoticed, and F» can be
    over the endings without a find. Then, when the lots go on after a find: his mean gain, penalties
    paid, and the mean of what stays unnoticed.
    """

    @cache
    def standing_and_limit(act: int, standing: Fraction) -> Fraction:
        if act == len(acts):
            return standing + limit
        return max(missed * standing_and_limit(act + 1, standing + more) for more, missed in acts[act])

    @cache
    def gain(act: int, standing: Fraction, penalty: int) -> Fraction:
        if act == len(acts):
            return standing
        return max(
            missed * gain(act + 1, standing + more, penalty)
            + (1 - missed) * (gain(act + 1, Fraction(0), penalty) - penalty)
            for more, missed in acts[act]
        )

    nothing = Fraction(0)
    return standing_and_limit(0, nothing), gain(0, nothing, limit), gain(0, nothing, 0)


def test_no_plan_for_the_whole_contract_pays() -> None:
    # Three acts, one after another; the contractor may overstate each position by nothing, half or all
    # of its money. Theorem 11: when a find ends the lots, the mean of (what stays unnoticed + F) is no
    # higher than the F he began with; when they go on, his gain is still not above zero. What stays
    # unnoticed then may be more than F, and the last line keeps the theorem from promising otherwise.
    shares = (Fraction(0), Fraction(1, 2), Fraction(1))

    def plans(money: Sequence[int], limit: int) -> set[tuple[Fraction, Fraction]]:
        outcomes = _outcomes(tournament, [chance(u, limit) for u in money])
        every = itertools.product(*([u * share for share in shares] for u in money))
        return {
            (sum(plan, Fraction(0)), _nobody_of(outcomes, frozenset(i for i, g in enumerate(plan, 1) if g)))
            for plan in every
        }

    above = 0
    for limit in (100, 300):
        for contract in itertools.product(((100, 250), (400,), (30, 30, 500)), repeat=3):
            ended, gain, unnoticed = _best_plans([plans(money, limit) for money in contract], limit)
            assert ended <= limit and gain <= 0, (contract, limit)
            above += unnoticed > limit
    assert above > 0


def test_the_chance_is_the_least_that_leaves_no_gain() -> None:
    for money, limit in itertools.product((1, 99, 460_000_000, MOST_KOPECKS - 1), (1, 100, 10**8, 10**15)):
        parts = chance(money, limit)
        assert Fraction(parts - 1, WHOLE) < Fraction(money, money + limit) <= Fraction(parts, WHOLE) <= 1
    assert chance(0, 100) == 0


def test_sure_and_empty_chances() -> None:
    always: Coin = lambda number, k, n: k == n  # noqa: E731
    assert tournament([], always) == []
    assert tournament([0, 0], always) == []
    assert tournament([WHOLE, 0, WHOLE, WHOLE], always) == [1, 3, 4]
    assert _outcomes(tournament, [WHOLE, WHOLE // 2]) == {
        frozenset({1}): Fraction(1, 2),
        frozenset({1, 2}): Fraction(1, 2),
    }


def test_the_limit_for_a_number_of_measurements_is_the_least_one() -> None:
    rng = random.Random(20261222)
    for _ in range(60):
        money = [rng.randrange(0, 10 ** rng.randint(3, 10)) for _ in range(rng.randint(1, 30))]
        if not any(money):
            continue
        wanted = rng.randint(1, 12)
        limit = limit_for(money, wanted)

        def mean(rub: int, money: list[int] = money) -> Fraction:
            return Fraction(sum(chance(u, 100 * rub) for u in money), WHOLE)

        assert limit % 100 == 0 and mean(limit // 100) <= wanted
        assert limit == 100 or mean(limit // 100 - 1) > wanted
    # Exactly the measurements asked for are not too many, and a limit may take all the money there is.
    assert limit_for([100, 100], 1) == 100
    assert limit_for([100] * 3, 1) == 300 and limit_for([100] * 300, 1) == 30_000


# --- packages -----------------------------------------------------------------------------------------------


def _estimate(*items: tuple[str, str, str, str, str], name: str = "Устройство плит") -> str:
    """Positions of a section: number, code, unit, approved quantity, price."""
    lines = "".join(
        f'<item position="{number}" code="{code}" name="{name} {number}" unit="{unit}" quantity="{qty}" '
        f'unitPrice="{price}"/>'
        for number, code, unit, qty, price in items
    )
    return f'<estimate objectId="КОРПУС-14" vatRate="22"><section id="1">{lines}</section></estimate>'


def _act(number: str, day: str, *lines: tuple[str, str, str, str, str]) -> str:
    rows = "".join(
        f'<line lineNo="{at}" position="{position}" code="{code}" unit="{unit}" quantity="{qty}" '
        f'unitPrice="{price}" total="{(Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))}" '
        'section="1"/>'
        for at, (position, code, unit, qty, price) in enumerate(lines, start=1)
    )
    return f'<ks2 actId="{number}" date="{day}">{rows}</ks2>'


SLAB, STEEL, WALL = "ГЭСН06-01-001-01", "ГЭСН06-01-019-01", "ГЭСН08-02-001-01"
ESTIMATE = _estimate(
    ("1", SLAB, "100 м3", "10", "400000"), ("2", STEEL, "т", "80", "38000"), ("3", WALL, "м3", "500", "4100")
)
FIRST = _act("1", "2026-11-30", ("1", SLAB, "м3", "300", "4000"), ("2", STEEL, "т", "20", "38000"))
SECOND = _act("2", "2026-12-21", ("1", SLAB, "м3", "200", "4000"), ("3", WALL, "м3", "150.5", "4100"))
LIMIT = Decimal(1_000_000)


def _lot(act: str = FIRST, journal: Any = None, **settings: Any) -> dict[str, Any]:
    settings = {"registered": MADE, "limit_rub": LIMIT} | settings
    return make_list(ESTIMATE, [act], {} if journal is None else journal, **settings)


def _rows(lot: Mapping[str, Any], *names: str) -> list[tuple[str, ...]]:
    return [tuple(row[name] for name in names) for row in lot["Список"]["Позиции"]]


def test_the_list_states_what_stands_on_the_contractors_word() -> None:
    lot = _lot()
    assert _rows(lot, "КодСметы", "Единица", "ОбъемСНачала", "ОбъемНаСлове", "СуммаНаСловеРуб") == [
        (f"1::{SLAB}", "м3", "300", "300", "1200000.00"),
        (f"1::{STEEL}", "т", "20", "20", "760000.00"),
    ]
    the_list = lot["Список"]
    assert (the_list["ИтогоНаСловеРуб"], the_list["ПределПотерьРуб"]) == ("1960000.00", "1000000.00")
    assert the_list["Акты"][0]["НомерАкта"] == "1" and the_list["ДатаРегистрации"] == "2026-12-22"
    assert lot["ОтпечатокСпискаSHA256"] == fingerprint(the_list)
    assert chances_of(the_list) == [545_454_545_455, 431_818_181_819]


def test_every_rouble_goes_through_one_lot() -> None:
    first = draw(_lot(), RATES)
    journal = [
        JournalRow(SLAB, Decimal(300), "1", "1", unit="м3"),
        JournalRow(STEEL, Decimal(20), "1", "2", unit="т"),
    ]
    second = _lot(SECOND, journal, after=first, registered=date(2026, 12, 24))
    assert _rows(second, "КодСметы", "ОбъемСНачала", "ОбъемНаСлове", "СуммаНаСловеРуб") == [
        (f"1::{SLAB}", "500", "200", "800000.00"),
        (f"1::{STEEL}", "20", "0", "0.00"),  # nothing new, and the next lot still finds its volume here
        (f"1::{WALL}", "150.5", "150.5", "617050.00"),
    ]
    assert second["Список"]["ОтпечатокПрошлогоСписка"] == first["ОтпечатокСпискаSHA256"]
    # The two lists together hold the money of everything billed, once.
    whole = _lot(SECOND, journal)
    sums = [Decimal(lot["Список"]["ИтогоНаСловеРуб"]) for lot in (first, second, whole)]
    assert sums[0] + sums[1] == sums[2]
    # The customer may also take the volumes of the journal as they are.
    accepted = _lot(SECOND, journal, prior_accepted=True)
    assert _rows(accepted, "СуммаНаСловеРуб") == _rows(second, "СуммаНаСловеРуб")
    assert accepted["Список"]["ПрошлыеОбъемыПриняты"] is True


def test_a_position_of_a_new_edition_is_on_the_word_again() -> None:
    first = draw(_lot(), RATES)
    journal = {f"1::{SLAB}": Decimal(3), f"1::{STEEL}": Decimal(20)}
    renamed = ESTIMATE.replace("Устройство плит 1", "Устройство свай 1")
    lot = make_list(renamed, [SECOND], journal, registered=MADE, limit_rub=LIMIT, after=first)
    assert _rows(lot, "ОбъемСНачала", "ОбъемНаСлове")[:2] == [("500", "500"), ("20", "0")]


def test_a_volume_taken_back_and_billed_again_is_drawn_again() -> None:
    # 300 went through the first lot, a correction takes back 100, and the next act bills 200: what
    # stands above the first lot's volume is 100, and the 100 taken back come through the lot again.
    first = draw(_lot(), RATES)
    journal = {f"1::{SLAB}": Decimal(3), f"1::{STEEL}": Decimal(20)}
    back = _act("1-С", "2026-12-20", ("1", SLAB, "м3", "-100", "4000"))
    storno = back.replace("<ks2 ", '<ks2 type="STORNO" refActId="1" ')
    settings: dict[str, Any] = {"limit_rub": LIMIT, "known_prior_act_ids": {"1"}}
    lot = make_list(ESTIMATE, [storno, SECOND], journal, registered=MADE, after=first, **settings)
    assert _rows(lot, "КодСметы", "ОбъемСНачала", "ОбъемНаСлове")[0] == (f"1::{SLAB}", "400", "100")

    # In two lots: the first of them states 200, so the act that follows is drawn as a whole.
    steel = _act("3", "2026-12-20", ("2", STEEL, "т", "1", "38000"))
    lower = draw(
        make_list(ESTIMATE, [storno, steel], journal, registered=MADE, after=first, **settings), RATES
    )
    assert _rows(lower, "ОбъемСНачала", "ОбъемНаСлове") == [("200", "0"), ("21", "1")]
    now = {f"1::{SLAB}": Decimal(2), f"1::{STEEL}": Decimal(21)}
    again = make_list(ESTIMATE, [SECOND], now, registered=MADE, after=lower, limit_rub=LIMIT)
    assert _rows(again, "ОбъемСНачала", "ОбъемНаСлове")[0] == ("400", "200")


# --- the draw -----------------------------------------------------------------------------------------------


def test_a_known_draw() -> None:
    # Pinned: whoever repeats the draw by docs/LOT.md, in 1C or by hand, gets these positions.
    lot = draw(_lot(SECOND, {f"1::{SLAB}": Decimal(3), f"1::{STEEL}": Decimal(20)}), RATES)
    assert lot["ОтпечатокСпискаSHA256"] == "f7ecb01313ec4b81160607eacdff08be9fb95b5478f2b3f52c77f3f3bd509bd8"
    assert lot["Жребий"] == {
        "ДатаКурсов": "2026-12-24",
        "КурсыРуб": {"USD": "83.2114", "EUR": "89.0695", "CNY": "12.3718"},
        "БудниБезКурсов": [],
        "ПозицииКОбмеру": [1],
    }


def _random_lot(rng: random.Random, positions: int) -> dict[str, Any]:
    """A list with any sums, sealed as the program seals one."""
    lot = _lot()
    the_list = lot["Список"]
    money = [rng.choice((0, 1, rng.randrange(10**4), rng.randrange(10**11))) for _ in range(positions)]
    money[rng.randrange(positions)] = 10 ** rng.randint(2, 11)
    the_list["Позиции"] = [
        dict(the_list["Позиции"][0], СуммаНаСловеРуб=f"{u // 100}.{u % 100:02d}") for u in money
    ]
    the_list["ИтогоНаСловеРуб"] = f"{sum(money) // 100}.{sum(money) % 100:02d}"
    the_list["ПределПотерьРуб"] = f"{rng.randint(1, 10 ** rng.randint(1, 9))}.00"
    lot["ОтпечатокСпискаSHA256"] = fingerprint(the_list)
    return lot


def test_the_notary_draws_the_same_positions_by_its_own_code() -> None:
    rng = random.Random(20261222)
    seen = 0
    for _ in range(400):
        lot = _random_lot(rng, rng.randint(1, 40))
        rub = {name: f"{rng.randrange(10**4, 10**6) / 10**4:.4f}" for name in CURRENCIES}
        drawn = draw(lot, Rates(date(2026, 12, 24 + rng.randrange(8)), rub))
        answer = verify_lot_independently(json.dumps(drawn, ensure_ascii=False))
        assert answer.ok, answer.violations
        assert answer.verdict_code == "NOTARY_DRAW_VERIFIED"
        chosen = drawn["Жребий"]["ПозицииКОбмеру"]
        mean = Fraction(sum(chances_of(drawn["Список"])), WHOLE)
        assert floor(mean) <= len(chosen) <= ceil(mean)
        seen += len(chosen)
    assert seen > 1000


def test_every_product_of_the_draw_fits_the_numbers_of_1c() -> None:
    # 1C counts exactly in 38 digits and OneScript, which runs the module in the tests, in 28.
    most = max(
        (MOST_KOPECKS - 1) * WHOLE,  # a sum and the parts of a chance
        (2**48 - 1) * 2 * WHOLE,  # a coin and the denominator of a match
        WHOLE * 2**48,
    )
    assert most < 10**28


def test_a_coin_that_falls_on_nothing_measures_a_position_there_is(monkeypatch: pytest.MonkeyPatch) -> None:
    # As many digits of a SHA-256 as LOT.md, the notary and the 1C module take. All of them may be
    # zeros, and even then a chance of nothing does not come up: position 0 does not exist.
    assert COIN_DIGITS == 12
    lot, zeros = _lot(), SimpleNamespace(hexdigest=lambda: "0" * 64)
    monkeypatch.setattr(lot_module, "hashlib", SimpleNamespace(sha256=lambda _: zeros))
    assert draw(lot, RATES)["Жребий"]["ПозицииКОбмеру"] == [1]


@pytest.mark.parametrize(
    ("day", "skipped"),
    [
        (date(2026, 12, 24), []),
        (date(2026, 12, 25), ["2026-12-23"]),
        (date(2027, 1, 12), None),
    ],
)
def test_the_weekdays_without_rates_are_named(day: date, skipped: list[str] | None) -> None:
    lot = draw(_lot(), RATES._replace(day=day))
    named = lot["Жребий"]["БудниБезКурсов"]
    if skipped is None:  # 23 December to 10 January: the reader compares them with the calendar
        assert named[0] == "2026-12-23" and named[-1] == "2027-01-08" and len(named) == 13
    else:
        assert named == skipped
    assert verify_lot_independently(json.dumps(lot)).ok


def test_the_rates_of_the_last_day_are_still_in_time() -> None:
    last = draw(_lot(), RATES._replace(day=MADE + timedelta(days=31)))
    assert verify_lot_independently(json.dumps(last)).ok
    # Near date.max, adding 31 days would overflow; day-delta checks keep valid draws working and refuse early ones cleanly.
    year_end = draw(_lot(registered=date(9999, 12, 29)), RATES._replace(day=date(9999, 12, 31)))
    assert verify_lot_independently(json.dumps(year_end)).ok
    with pytest.raises(ValueError) as still_has_earliest:
        draw(_lot(registered=date(9999, 12, 29)), RATES._replace(day=date(9999, 12, 30)))
    assert "31 декабря 9999 года или позже" in detail_ru(str(still_has_earliest.value))
    with pytest.raises(ValueError) as at_date_max:
        draw(_lot(registered=date(9999, 12, 30)), RATES._replace(day=date(9999, 12, 31)))
    assert detail_ru(str(at_date_max.value)) == (
        "курсы, действующие с 31 декабря 9999 года, могли быть известны 30 декабря 9999 года, в день списка"
    )


def test_the_rates_of_the_bank_of_russia_are_read_as_published() -> None:
    text = RATES_XML.format(day="22.12.2026")
    published = Rates(date(2026, 12, 22), {"USD": "83.2114", "EUR": "89.0695", "CNY": "12.3718"})
    assert read_rates(text) == published
    # Only a <Valute> is a rate, whatever else the file comes to hold.
    note = "<Note><CharCode>USD</CharCode><Nominal>1</Nominal><Value>1,0000</Value></Note></ValCurs>"
    assert read_rates(text.replace("</ValCurs>", note)) == published
    # Trailing zeros and short/long official decimals normalize to the 4..12-digit contract of 1C and notary.
    variant = (
        RATES_XML.format(day="24.12.2026")
        .replace("83,2114", "83,20")
        .replace("89,0695", "89,06950")
        .replace(
            "<Nominal>10</Nominal><Name>Китайских юаней</Name><Value>123,7180</Value>",
            "<Nominal>100000000</Nominal><Name>Китайских юаней</Name><Value>0,0001</Value>",
        )
    )
    normalized = read_rates(variant)
    assert normalized.rub == {"USD": "83.2000", "EUR": "89.0695", "CNY": "0.000000000001"}
    assert verify_lot_independently(json.dumps(draw(_lot(), normalized))).ok
    # Boundary 9-digit integer rate passes; 10-digit, 13-decimal and non-terminating rates are refused.
    upper = read_rates(RATES_XML.format(day="24.12.2026").replace("83,2114", "999999999,9999"))
    assert upper.rub["USD"] == "999999999.9999"
    assert verify_lot_independently(json.dumps(draw(_lot(), upper))).ok
    for broken_xml, currency in (
        (RATES_XML.format(day="24.12.2026").replace("<Nominal>10<", "<Nominal>3<"), "CNY"),
        (
            RATES_XML.format(day="24.12.2026").replace(
                "<Nominal>10</Nominal><Name>Китайских юаней</Name><Value>123,7180</Value>",
                "<Nominal>1000000000</Nominal><Name>Китайских юаней</Name><Value>0,0001</Value>",
            ),
            "CNY",
        ),
        (RATES_XML.format(day="24.12.2026").replace("83,2114", "1000000000,0000"), "USD"),
    ):
        with pytest.raises(ValueError) as refusal:
            read_rates(broken_xml)
        assert detail_ru(str(refusal.value)) == f"курс {currency} не похож на официальный курс Банка России"
    dup_usd = text.replace(
        "</ValCurs>",
        "<Valute><CharCode>USD</CharCode><Nominal>1</Nominal><Value>999,0000</Value></Valute></ValCurs>",
    )
    with pytest.raises(ValueError) as duplicate_refusal:
        read_rates(dup_usd)
    assert detail_ru(str(duplicate_refusal.value)) == "в файле курсов валюта USD указана больше одного раза"


@pytest.mark.parametrize(
    ("old", "new", "russian"),
    [
        ("ValCurs", "Rates", "это не файл курсов Банка России на день (XML_daily.asp)"),
        ("<CharCode>USD", "<CharCode>AUD", "в файле курсов нет: USD"),
        ("83,2114", "0,0000", "курс USD должен быть больше нуля"),
        ("<Nominal>10<", "<Nominal>0<", "курс CNY должен быть больше нуля"),
        ("83,2114", "курс", "курс USD: вместо числа стоит «курс»"),
        ('Date="22.12.2026" ', "", "ValCurs: дата «» не читается, нужен вид 31.01.2026 или 2026-01-31"),
    ],
)
def test_a_wrong_file_of_rates_is_refused_in_russian(old: str, new: str, russian: str) -> None:
    with pytest.raises(ValueError) as refusal:
        read_rates(RATES_XML.format(day="22.12.2026").replace(old, new))
    assert detail_ru(str(refusal.value)) == russian


# --- refusals -----------------------------------------------------------------------------------------------

OVERPRICED = FIRST.replace('unitPrice="4000"', 'unitPrice="5000"').replace("1200000.00", "1500000.00")
DRAWN = draw(_lot(), RATES)


def _huge() -> dict[str, Any]:
    """Sixteen works that come to a hundred trillion roubles exactly."""
    works = [(str(n), f"ГЭСН06-01-{n:03d}-01", "м3", "1000000", "6250000") for n in range(1, 17)]
    act = _act("1", "2026-11-30", *works)
    return make_list(_estimate(*works), [act], {}, registered=MADE, limit_rub=LIMIT)


@pytest.mark.parametrize(
    ("make", "russian"),
    [
        (lambda: _lot(OVERPRICED), "проверка нашла расхождения (1)"),
        (lambda: make_list(ESTIMATE, [FIRST], None, registered=MADE, limit_rub=LIMIT), "нужен журнал КС-6а"),
        (lambda: _lot(limit_rub=None), "укажите одно из двух"),
        (lambda: _lot(measurements=3), "укажите одно из двух"),
        (lambda: _lot(limit_rub=None, measurements=0), "--measurements: укажите целое число от 1"),
        (lambda: _lot(limit_rub=Decimal("0")), "--loss-limit: укажите сумму"),
        (lambda: _lot(limit_rub=Decimal("0.005")), "--loss-limit: укажите сумму"),
        (lambda: _lot(limit_rub=Decimal("-5")), "--loss-limit меньше нуля"),
        (lambda: _lot(after=DRAWN, prior_accepted=True), "укажите либо прошлый жребий"),
        (lambda: _lot(after=_lot()), "прошлый жребий ещё не брошен"),
        (lambda: _lot(after=DRAWN), "новых денег на слове подрядчика в этих актах нет"),
        (
            lambda: make_list(
                ESTIMATE.replace("КОРПУС-14", "КОРПУС-15"),
                [SECOND],
                {},
                registered=MADE,
                limit_rub=LIMIT,
                after=DRAWN,
            ),
            "прошлый жребий составлен по объекту «КОРПУС-14», а смета — по объекту «КОРПУС-15»",
        ),
        (_huge, "на слове подрядчика больше ста триллионов рублей"),
        (lambda: draw(DRAWN, RATES), "жребий уже брошен"),
        (lambda: draw(_lot(), RATES._replace(day=date(2026, 12, 23))), "могли быть известны 22 декабря 2026"),
        (
            lambda: draw(_lot(), RATES._replace(day=date(2027, 1, 23))),
            "слишком поздние. Жребий бросают по первым курсам, действующим с 24 декабря 2026 года или позже",
        ),
        (lambda: read_lot("[]"), "это не файл жребия (формат Provero.Жребий.v1)"),
        (lambda: read_lot('{"ФорматОбмена": 1, "ФорматОбмена": 1}'), "поле «ФорматОбмена» записано дважды"),
    ],
)
def test_a_lot_that_cannot_be_made_says_why_in_russian(make: Callable[[], object], russian: str) -> None:
    with pytest.raises(ValueError) as refusal:
        make()
    assert russian in detail_ru(str(refusal.value))


def test_the_smallest_settings_are_taken() -> None:
    assert sum(chances_of(_lot(limit_rub=None, measurements=1)["Список"])) <= WHOLE
    assert _lot(limit_rub=Decimal("0.01"))["Список"]["ПределПотерьРуб"] == "0.01"


def test_a_list_too_large_to_read_back_is_not_written(monkeypatch: pytest.MonkeyPatch) -> None:
    size = 2 * len(canonical_jcs_bytes(_lot()))
    monkeypatch.setattr(lot_module, "MAX_JSON_BYTES", size)
    _lot()
    monkeypatch.setattr(lot_module, "MAX_JSON_BYTES", size - 1)
    with pytest.raises(ValueError, match="larger than the 8 MiB the program reads back"):
        _lot()


def test_a_file_goes_to_the_draw_only_when_it_is_a_list_as_it_was_made() -> None:
    made = _lot()
    assert read_lot(json.dumps(made)) == made
    for other in ("[]", '{"ФорматОбмена": "Provero.1C.Protocol.v1"}'):
        with pytest.raises(ValueError) as refusal:
            read_lot(other)
        assert detail_ru(str(refusal.value)) == "это не файл жребия (формат Provero.Жребий.v1)"
    # The contractor has seen the list and swaps two sums in it: the total stands, and the dear position
    # would be drawn less often.
    dear, cheap = made["Список"]["Позиции"]
    dear["СуммаНаСловеРуб"], cheap["СуммаНаСловеРуб"] = cheap["СуммаНаСловеРуб"], dear["СуммаНаСловеРуб"]
    with pytest.raises(ValueError) as refusal:
        read_lot(json.dumps(made))
    assert "список не сходится со своим отпечатком SHA-256" in detail_ru(str(refusal.value))


def test_a_volume_of_the_journal_that_finds_no_position_stops_the_lot() -> None:
    # A code of the estimate in two sections: the journal names the code alone, and the act another work.
    estimate = ESTIMATE.replace(
        "</estimate>",
        f'<section id="2"><item position="1" code="{SLAB}" name="Плита 2" unit="100 м3" quantity="5" '
        'unitPrice="410000"/></section></estimate>',
    )
    act = _act("2", "2026-12-21", ("3", WALL, "м3", "10", "4100"))
    settings: dict[str, Any] = {"registered": MADE, "limit_rub": LIMIT}
    with pytest.raises(ValueError) as refusal:
        make_list(estimate, [act], {SLAB: Decimal(2)}, **settings)
    assert f"не относятся ни к одной позиции сметы: {SLAB}" in detail_ru(str(refusal.value))
    lot = make_list(estimate, [act], {SLAB: Decimal(2)}, **settings, prior_accepted=True)
    assert _rows(lot, "СуммаНаСловеРуб") == [("41000.00",)]


def test_a_row_of_the_journal_outside_the_estimate_is_named_in_the_list() -> None:
    lot = _lot(SECOND, {"ГЭСН77-01-001-01": Decimal(5)})
    assert lot["Список"]["СтрокиЖурналаВнеСметы"] == ["ГЭСН77-01-001-01"]
    assert "ГЭСН77-01-001-01" in render_lot_html(lot)


# --- a file from the other side -----------------------------------------------------------------------------


def _changed(path: str, value: object, *, sealed: bool = True) -> dict[str, Any]:
    """The drawn lot with one field changed or, with `...`, taken out; sealed again if a forger did."""
    lot = json.loads(json.dumps(DRAWN))
    *way, last = path.split("/")
    place: Any = lot
    for step in way:
        place = place[int(step) if isinstance(place, list) else step]
    if value is ...:
        del place[last]
    else:
        place[int(last) if isinstance(place, list) else last] = value
    if sealed and isinstance(lot.get("Список"), dict):
        lot["ОтпечатокСпискаSHA256"] = fingerprint(lot["Список"])
    return lot


FORGERIES: list[tuple[str, object, bool]] = [
    ("Список/ПределПотерьРуб", "9000000.00", False),
    ("Список/Позиции/0/Наименование", "Другая работа", False),
    ("Список/ПределПотерьРуб", "0.00", True),
    ("Список/ПределПотерьРуб", "1000000", True),
    ("Список/ПределПотерьРуб", "100000000000000.00", True),
    ("Список/ИтогоНаСловеРуб", "1960000.01", True),
    ("Список/ДатаРегистрации", "22.12.2026", True),
    ("Список/ДатаРегистрации", "2026-02-30", True),
    ("Список/ДатаРегистрации", "2026-12-23", True),
    ("Список/ДатаРегистрации", "2026-11-22", True),
    ("Список/ДатаРегистрации", "2026-12-18", True),
    ("Список/КонтрольнаяСуммаСметыSHA256", "841bb2", True),
    ("Список/ОтпечатокПрошлогоСписка", "нет", True),
    ("Список/ПрошлыеОбъемыПриняты", 0, True),
    ("Список/СтрокиЖурналаВнеСметы", [1], True),
    ("Список/Акты", [], True),
    ("Список/Акты/0/НомерАкта", 7, True),
    ("Список/Позиции/0/ОбъемНаСлове", "301", True),
    ("Список/Позиции/0/ОбъемНаСлове", "-1", True),
    ("Список/Позиции/0/ОбъемСНачала", "3E2", True),
    ("Список/Позиции/0/СуммаНаСловеРуб", "-1200000.00", True),
    ("Список/Позиции/0/СуммаНаСловеРуб", 1200000, True),
    ("Список/Позиции/1", "работа", True),
    ("Список/Комментарий", "после", True),
    ("Список/Акты", ..., True),
    ("Список", ..., True),
    ("Жребий/ПозицииКОбмеру", [1], True),
    ("Жребий/ПозицииКОбмеру", [1, 2], True),
    ("Жребий/ПозицииКОбмеру", [], True),
    ("Жребий/БудниБезКурсов", ["2026-12-23"], True),
    ("Жребий/ДатаКурсов", "24.12.2026", True),
    ("Жребий/ДатаКурсов", "2026-12-25", True),
    ("Жребий/КурсыРуб", {"USD": "83.2114"}, True),
    ("Жребий/КурсыРуб/USD", "83.2115", True),
    ("Жребий/КурсыРуб/USD", "83,2114", True),
    ("Жребий/КурсыРуб", ..., True),
    ("Жребий", None, True),
    ("ОтпечатокСпискаSHA256", ..., False),
    ("ФорматОбмена", "Provero.Жребий.v2", True),
    ("Примечание", "обмер отменён", True),
]


@pytest.mark.parametrize(("path", "value", "sealed"), FORGERIES)
def test_no_changed_field_passes_the_check(path: str, value: object, sealed: bool) -> None:
    text = json.dumps(_changed(path, value, sealed=sealed), ensure_ascii=False)
    # The rates of the file are compared with the Bank of Russia's own: a forger changes them too.
    answer = verify_lot_independently(text, official_rates=(RATES.day.isoformat(), RATES.rub))
    assert not answer.ok and answer.verdict_code.startswith("NOTARY_REJECTED")
    for problem in answer.violations:
        assert detail_ru(problem) != problem, f"no Russian words for: {problem}"


def test_the_untouched_file_passes_and_its_draft_is_a_list() -> None:
    drawn = json.dumps(DRAWN, ensure_ascii=False)
    assert verify_lot_independently(drawn, official_rates=("2026-12-24", RATES.rub)).ok
    assert read_lot(drawn) == DRAWN
    listed = verify_lot_independently(json.dumps(_lot(), ensure_ascii=False))
    assert listed.ok and listed.verdict_code == "NOTARY_LIST_VERIFIED"
    unready = verify_lot_independently(json.dumps(_lot()), official_rates=("2026-12-24", RATES.rub))
    assert [detail_ru(problem) for problem in unready.violations] == [
        "жребий ещё не брошен: сверять курсы не с чем"
    ]


# --- docs/LOT.md --------------------------------------------------------------------------------------------


def _said(amount: Fraction, digits: int = 0) -> str:
    """«1 711 764,90», the way the document writes a figure."""
    return f"{float(amount):,.{digits}f}".replace(",", " ").replace(".", ",")


def test_the_document_shows_this_program(tmp_path: Path) -> None:
    text = (ROOT / "docs" / "LOT.md").read_text(encoding="utf-8")
    rows = [[cell.strip() for cell in line.split("|")[1:-1]] for line in text.splitlines() if "|" in line]
    # The commands of the document, word for word but for the folder their files go to.
    (tmp_path / "var").mkdir()
    blocks = [block.partition("```")[0] for block in text.split("```bash\n")[1:]]
    for block in blocks:
        words = shlex.split(block.replace("\\\n", " "))
        places = {"var": tmp_path / "var", "examples": EXAMPLES}
        parts = [word.partition("/") for word in words[1:]]
        assert (
            main([str(places[a] / b) if a in places and b else a + slash + b for a, slash, b in parts]) == 0
        )
    lot = read_lot((tmp_path / "var" / "draw.json").read_bytes())
    the_list, facts = lot["Список"], lot["Жребий"]
    assert f"`{lot['ОтпечатокСпискаSHA256']}`" in text

    stakes = [Fraction(row["СуммаНаСловеРуб"]) for row in the_list["Позиции"]]
    chances = [Fraction(c, WHOLE) for c in chances_of(the_list)]
    for number, (row, u, p) in enumerate(zip(the_list["Позиции"], stakes, chances, strict=True), start=1):
        assert [str(number), row["Наименование"], _said(u, 2), f"{_said(100 * p, 1)} %"] in rows
    assert f"Учебный акт № 7 на {_said(sum(stakes, Fraction(0)), 2)} ₽, предел потерь 1 млн ₽" in text
    seed = ";".join((lot["ОтпечатокСпискаSHA256"], facts["ДатаКурсов"], *facts["КурсыРуб"].values()))
    for number in range(2, len(stakes) + 2):
        toss = hashlib.sha256(f"{seed};{number}".encode()).hexdigest()[:12]
        assert [str(number), f"`{toss}`", _said(Fraction(int(toss, 16), 16**12), 4)] in rows
    in_bold = [int(number) for number in re.findall(r"\*\*позиция (\d)\*\*", text)]
    assert in_bold == facts["ПозицииКОбмеру"] == [2, 3]

    # What the contractor gains by his best plan when two positions of the four are chosen each way.
    everyone = frozenset(range(1, 5))
    pairs = [frozenset(pair) for pair in itertools.combinations(everyone, 2)]
    dearest = frozenset(sorted(everyone, key=lambda number: -stakes[number - 1])[:2])

    def best(outcomes: Outcomes) -> Fraction:
        plans = [frozenset(plan) for r in range(5) for plan in itertools.combinations(everyone, r)]
        gains = [
            (missed := _nobody_of(outcomes, plan) if plan else Fraction(1))
            * sum((stakes[number - 1] for number in plan), Fraction(0))
            - (1 - missed) * 1_000_000
            for plan in plans
        ]
        return max(gains)

    gains = {row[0]: row[2] for row in rows if len(row) == 3}
    assert gains["Две самые дорогие"] == f"{_said(best({dearest: Fraction(1)}))} ₽"
    assert gains["Две наугад"] == f"{_said(best(dict.fromkeys(pairs, Fraction(1, 6))))} ₽"
    assert best(_outcomes(tournament, chances_of(the_list))) == 0
    assert gains[f"Жребий, в среднем {_said(sum(chances, Fraction(0)), 2)} позиции"] == "0 ₽"

    # An act of 4.6 million in 500 equal lines, and twelve such acts overstated by a tenth.
    for limit, said in ((1_000_000, "1 млн ₽"), (300_000, "300 тыс. ₽"), (100_000, "100 тыс. ₽")):
        mean = Fraction(500 * chance(920_000, 100 * limit), WHOLE)
        assert [said, f"{floor(mean)} или {ceil(mean)}"] in rows
    assert 0.0106 < (1 / 1.46) ** 12 < 0.011 and "с вероятностью не больше 1,1 %" in text


# --- the same draw in 1C ------------------------------------------------------------------------------------


def _in_1c(folder: Path, cases: Sequence[tuple[dict[str, Any] | str, Rates | None]]) -> list[list[str]]:
    """What integrations/1c/provero_lot.bsl answers about each lot or raw text, run in OneScript: a list
    it draws, a drawn lot it checks. The rates come out of the base of 1C."""
    module = folder / "provero_lot.os"
    shutil.copyfile(ROOT / "integrations" / "1c" / "provero_lot.bsl", module)
    listing: list[dict[str, Any]] = []
    for number, (lot, rates) in enumerate(cases):
        path = folder / f"{number}.json"
        text = lot if isinstance(lot, str) else json.dumps(lot, ensure_ascii=False)
        path.write_text(text, encoding="utf-8")
        of_the_base = {} if rates is None else {
            "day": rates.day.strftime("%Y%m%d"), **{name.lower(): rate for name, rate in rates.rub.items()}
        }  # fmt: skip
        listing.append({"name": str(number), "file": str(path), "draw": "Жребий" not in lot, **of_the_base})
    (folder / "cases.json").write_text(json.dumps(listing), encoding="utf-8")
    script = ROOT / "tests" / "onescript" / "check_lots.os"
    said = subprocess.run(  # nosec B603 - the OneScript binary and files this test wrote
        [str(ONESCRIPT), str(script), str(module), str(folder / "cases.json")],
        capture_output=True,
        check=True,
        timeout=300,
    ).stdout.decode("utf-8")
    answers = [line.split("|") for line in said.splitlines()]
    assert [answer[0] for answer in answers] == [case["name"] for case in listing], said
    return [answer[1:] for answer in answers]


@pytest.mark.skipif(not ONESCRIPT, reason="OneScript (oscript) is not installed here")
def test_1c_draws_the_same_positions_and_refuses_the_rest(tmp_path: Path) -> None:
    rng = random.Random(20261224)
    lists, drawn, days = [], [], []
    for _ in range(150):
        rub = {name: f"{rng.randrange(10**4, 10**6) / 10**4:.4f}" for name in CURRENCIES}
        days.append(Rates(date(2026, 12, 24 + rng.randrange(8)), rub))
        lists.append(_random_lot(rng, rng.randint(1, 40)))
        drawn.append(draw(lists[-1], days[-1]))
    hostile = _lot()
    hostile["Список"]["Позиции"][0]["Наименование"] = 'Плита «А» "Б" \\ \t\r\n\x01\x1f\x7f\u2028 ё 🧱'
    hostile["ОтпечатокСпискаSHA256"] = fingerprint(hostile["Список"])
    cases = [*zip(lists, days, strict=True), *zip(drawn, days, strict=True), (draw(hostile, RATES), None)]
    answers = _in_1c(tmp_path, cases)
    for answer, lot in zip(answers, [*drawn, *drawn, cases[-1][0]], strict=True):
        numbers = lot["Жребий"]["ПозицииКОбмеру"]
        assert answer[:2] == ["1", ",".join(map(str, numbers))], answer

    wrong: list[tuple[str, object, bool, str]] = [
        ("Список/ПределПотерьРуб", "9000000.00", False, "не сходится со своим отпечатком"),
        ("Список/Позиции/0/Наименование", "Другая работа", False, "не сходится со своим отпечатком"),
        ("Список/ПределПотерьРуб", "0.00", True, "больше нуля"),
        ("Список/ПределПотерьРуб", "1000000", True, "Сумма записана неверно"),
        ("Список/ИтогоНаСловеРуб", "1960000.01", True, "не равно сумме позиций"),
        ("Список/ДатаРегистрации", "2026-02-30", True, "Дата записана неверно"),
        ("Список/ДатаРегистрации", "2026-12-23", True, "не подходят списку"),
        ("Список/ДатаРегистрации", "2026-11-22", True, "не подходят списку"),
        ("Список/ДатаРегистрации", "2026-12-18", True, "Будни без курсов"),
        ("Список/Позиции/0/СуммаНаСловеРуб", 1200000, True, "Вместо текста"),
        ("Список/Позиции/1", "работа", True, "Поля в перечне Позиции"),
        ("Список/Комментарий", "после", True, "Поля списка"),
        ("Список", ..., True, "Поля файла"),
        ("Жребий/ПозицииКОбмеру", [1, 2], True, "следуют другие позиции"),
        ("Жребий/ПозицииКОбмеру", [], True, "следуют другие позиции"),
        ("Жребий/БудниБезКурсов", ["2026-12-23"], True, "Будни без курсов"),
        ("Жребий/ДатаКурсов", "2026-12-25", True, "а в базе 1С первые курсы на 2026-12-24"),
        ("Жребий/КурсыРуб/USD", "83.2115", True, "Курс USD в жребии 83.2115, а в базе 1С 83.2114"),
        ("Жребий/КурсыРуб/USD", "83,2114", True, "Курс USD записан неверно"),
        ("Жребий/КурсыРуб", ..., True, "Поля жребия"),
        ("ФорматОбмена", "Provero.Жребий.v2", True, "Это не файл жребия"),
    ]
    refused = _in_1c(tmp_path, [(_changed(path, value, sealed=s), RATES) for path, value, s, _ in wrong])
    for (path, value, _, reason), answer in zip(wrong, refused, strict=True):
        assert answer[0] == "0" and reason in answer[3], (path, value, answer)

    # The reader of 1C takes the last of two fields with one name and stops where the first object ends.
    drawn_text = json.dumps(DRAWN, ensure_ascii=False)
    texts = [
        (drawn_text.replace("{", '{"ВерсияПрограммы": "0", ', 1), "записано дважды"),
        (drawn_text + drawn_text, "что-то кроме жребия"),
        (drawn_text + " " * 8 * 1024 * 1024, "длиннее 8 МиБ"),
        ("", "Текст файла пуст"),
        ("[]", "Это не файл жребия"),
    ]
    for (raw, reason), answer in zip(
        texts, _in_1c(tmp_path, [(raw, RATES) for raw, _ in texts]), strict=True
    ):
        assert not verify_lot_independently(raw).ok
        assert answer[0] == "0" and reason in answer[3], (raw[:60], answer)


@pytest.mark.skipif(not ONESCRIPT, reason="OneScript (oscript) is not installed here")
def test_1c_refuses_every_lot_the_notary_refuses(tmp_path: Path) -> None:
    """A list and a drawn lot with one field changed and the fingerprint taken anew: two programs in two
    languages read them, and neither lets through what the other stops."""
    values = (..., None, "", "x", 0, 1, True, [], ["2"], "0", "1.", "400.5", "2026-12-23", "a" * 64, "1.00")
    cases, answers = [], []
    for base in (_lot(), DRAWN):
        for lot in (base, *altered(base, values)):
            if isinstance(lot.get("Список"), dict):
                lot["ОтпечатокСпискаSHA256"] = fingerprint(lot["Список"])
            answers.append(verify_lot_independently(json.dumps(lot, ensure_ascii=False)))
            cases.append((lot, RATES if "Жребий" not in lot else None))
    assert sum(answer.ok for answer in answers) > 50 and sum(not answer.ok for answer in answers) > 700
    for answer, said in zip(answers, _in_1c(tmp_path, cases), strict=True):
        assert answer.ok or said[0] == "0", (answer.violations, said)


@pytest.mark.parametrize("text", ["", "{", "null", "1", '"текст"', "{}", "[[[]]]", '{"a": NaN}'])
def test_the_check_of_a_lot_answers_on_anything(text: str) -> None:
    assert not verify_lot_independently(text).ok


# --- the sheets and the command line ------------------------------------------------------------------------


def test_the_sheets_show_the_file_and_hold_its_texts_as_texts() -> None:
    listed, order = render_lot_html(_lot()), render_lot_html(DRAWN)
    assert "Список к жребию" in listed and "54,5 %" in listed and "300 м³" in listed
    assert "24.12.2026 или позже" in listed and DRAWN["ОтпечатокСпискаSHA256"] in listed
    assert "Задание на обмер" in order and "20 т" in order and "USD 83,2114" in order
    hostile = _changed("Список/Позиции/0/Наименование", "<script>alert(1)</script>")
    assert "<script" not in render_lot_html(hostile)
    assert "установленные после 31.12.9999" in render_lot_html(_lot(registered=date(9999, 12, 31)))


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def test_the_commands_from_an_act_to_an_order(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    listed, drawn, order = tmp_path / "список.json", tmp_path / "жребий.json", tmp_path / "задание.html"
    rates = tmp_path / "курсы.xml"
    rates.write_bytes(RATES_XML.format(day="24.12.2026").encode("cp1251"))
    package = [
        "--gge",
        str(EXAMPLES / "simple_estimate_sections.xml"),
        "--ks2",
        str(EXAMPLES / "ks2_unified_form.csv"),
    ]
    code, lot = _run(
        capsys,
        "lot",
        *package,
        "--no-prior-acts",
        "--measurements",
        "2",
        "--registered",
        "22.12.2026",
        "--out",
        str(listed),
    )
    assert code == 0 and Fraction(sum(chances_of(lot["Список"])), WHOLE) <= 2
    code, answer = _run(
        capsys,
        "draw",
        "--lot",
        str(listed),
        "--rates",
        str(rates),
        "--out",
        str(drawn),
        "--report-html",
        str(order),
    )
    assert code == 0 and answer["Список"] == lot["Список"]
    assert "Задание на обмер" in order.read_text(encoding="utf-8")
    code, answer = _run(capsys, "verify-lot", "--lot", str(drawn), "--rates", str(rates))
    assert code == 0 and answer["ok"] and answer["violations"] == []

    # A second lot of the same package finds nothing new, and a changed file is refused.
    code, answer = _run(
        capsys, "lot", *package, "--no-prior-acts", "--loss-limit", "1000000", "--after", str(drawn)
    )
    assert code == 1 and answer["error"].startswith("новых денег на слове подрядчика")
    changed = drawn.read_text(encoding="utf-8").replace('"ОбъемСНачала": "300"', '"ОбъемСНачала": "900"')
    drawn.write_text(changed, encoding="utf-8")
    code, answer = _run(capsys, "verify-lot", "--lot", str(drawn))
    assert code == 2 and answer["violations"] == [
        "список не сходится со своим отпечатком SHA-256: его изменили после составления"
    ]
    code, answer = _run(capsys, "lot", *package, "--loss-limit", "1000000")
    assert code == 1 and "нужен журнал КС-6а" in answer["error"]
