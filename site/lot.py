"""The page of the lot: what overstating a sample act brings the contractor, by the way the customer
chooses what to measure.

The visitor of site/lot.html is the contractor: he marks the works that are in the act and not on the
site, and the way of choosing. Every answer is worked out here, when the site is built, and
site/assets/js/lot.js only shows the one asked for. The money, the chances and the draws come from
provero/lot.py; the exchange rates are those the Bank of Russia set in 2026 (site/cbr_rates_2026.csv,
from www.cbr.ru/scripts/XML_dynamic.asp).
"""

from __future__ import annotations

import csv
import hashlib
import html
import json
import re
from collections.abc import Callable, Iterator, Sequence
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any, NamedTuple

from provero.lot import COIN_DIGITS, Rates, chances_of, draw, make_list, tournament
from provero.tabular_io import read_estimate_text, read_ks2_text

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
RATES = Path(__file__).with_name("cbr_rates_2026.csv")
FINE_RUB = 1_000_000  # the limit of losses and the fine for a find, as in docs/LOT.md
MEASURED = 2  # the lot measures two works of four on average, so the other ways measure two as well
FIRST_PLAN, FIRST_WAY = 0b1100, "dearest"  # what the page opens with: works 3 and 4 are overstated

WAYS = (  # the value of the radio button, its title and a line about it
    ("dearest", "Самые дорогие", "Вы заранее знаете, какие измерят"),
    ("random", "Наугад", "У дорогой и у дешёвой работы шансы равны"),
    ("lot", "Жребием", "Чем дороже работа, тем выше шанс, а выбирают будущие курсы Банка России"),
)
MONTHS = tuple("январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь".split())
MONTHS_OF = tuple("января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split())

# A set of works is a number: 1 is the first position of the list, 2 the second, 4 the third, 8 the fourth.
Outcomes = dict[int, Fraction]


class Answer(NamedTuple):
    """What the page says to a plan of the contractor under a way of choosing."""

    tone: str  # bad: overstating pays; good: it does not
    verdict: str
    about: str
    year: str


class _Asked(Exception):
    """The draw asked for a coin that has no answer yet; the argument is the chance of heads."""


def works(positions: Sequence[int]) -> int:
    return sum(1 << (position - 1) for position in positions)


def named(plan: int) -> str:
    """The works of a set by their numbers: «работу 2», «работы 1, 3 и 4»."""
    numbers = [str(i + 1) for i in range(plan.bit_length()) if plan >> i & 1]
    if len(numbers) == 1:
        return f"работу {numbers[0]}"
    return f"работы {', '.join(numbers[:-1])} и {numbers[-1]}"


def outcomes_of(chances: Sequence[int]) -> Outcomes:
    """Every set the lot can draw, with its exact chance: each coin is answered both ways."""
    found: Outcomes = {}
    ahead: list[tuple[tuple[bool, ...], Fraction]] = [((), Fraction(1))]
    while ahead:
        answers, weight = ahead.pop()
        replay = iter(answers)

        def coin(_: int, k: int, n: int, told: Iterator[bool] = replay) -> bool:
            for answer in told:
                return answer
            raise _Asked(Fraction(k, n))

        try:
            drawn = works(tournament(chances, coin))
        except _Asked as question:
            heads: Fraction = question.args[0]
            both = ((True, heads), (False, 1 - heads))
            ahead += [((*answers, answer), weight * share) for answer, share in both if share]
        else:
            found[drawn] = found.get(drawn, Fraction(0)) + weight
    return found


def rates_of_the_year() -> list[Rates]:
    with RATES.open(encoding="utf-8", newline="") as table:
        return [
            Rates(date.fromisoformat(row.pop("date")), row) for row in csv.DictReader(table, delimiter=";")
        ]


def registered_for(rates_day: date) -> date:
    """The last working day on which nobody knew the rates of a day: they are set one day later at least."""
    day = rates_day - timedelta(days=2)
    return day - timedelta(days=max(0, day.weekday() - 4))


class Game:
    """The sample act of docs/LOT.md, the three ways of choosing and a year of draws."""

    def __init__(self) -> None:
        estimate = read_estimate_text(EXAMPLES / "simple_estimate_sections.xml")
        act = read_ks2_text(EXAMPLES / "ks2_unified_form.csv")
        self.rates = rates_of_the_year()
        lots = [
            make_list(estimate, [act], {}, registered=registered_for(r.day), limit_rub=Decimal(FINE_RUB))
            for r in self.rates
        ]
        positions: list[dict[str, Any]] = lots[-1]["Список"]["Позиции"]
        self.names = [str(row["Наименование"]) for row in positions]
        self.kopecks = [int(row["СуммаНаСловеРуб"].replace(".", "")) for row in positions]
        self.plans = range(1 << len(positions))
        numbers = range(1, len(positions) + 1)
        dearest = works(sorted(numbers, key=lambda n: -self.kopecks[n - 1])[:MEASURED])
        pairs = [works(pair) for pair in combinations(numbers, MEASURED)]
        # The exact chance of every set of works to be measured.
        self.outcomes: dict[str, Outcomes] = {
            "dearest": {dearest: Fraction(1)},
            "random": {pair: Fraction(1, len(pairs)) for pair in pairs},
            "lot": outcomes_of(chances_of(lots[-1]["Список"])),
        }
        # What is measured on each day of the year: the program itself throws the lot.
        self.measured: dict[str, list[int]] = {
            "dearest": [dearest] * len(lots),
            "random": [pairs[_die(lot["ОтпечатокСпискаSHA256"], len(pairs))] for lot in lots],
            "lot": [
                works(draw(lot, rates)["Жребий"]["ПозицииКОбмеру"])
                for lot, rates in zip(lots, self.rates, strict=True)
            ],
        }

    def overstated(self, plan: int) -> int:
        """Roubles in the act for works nobody did: a marked work is overstated whole. Part of it would
        bring less at the same risk."""
        return round(Fraction(sum(money for i, money in enumerate(self.kopecks) if plan >> i & 1), 100))

    def missed(self, way: str, plan: int) -> Fraction:
        """The chance that none of the overstated works is measured."""
        return sum((share for drawn, share in self.outcomes[way].items() if not drawn & plan), Fraction(0))

    def gain(self, way: str, plan: int) -> int:
        """What the plan brings on average: the overstated money when it is missed, the fine when it is
        found, for then the overstated money is taken off the act."""
        kopecks = sum(money for i, money in enumerate(self.kopecks) if plan >> i & 1)
        missed = self.missed(way, plan)
        return round(Fraction(kopecks, 100) * missed - FINE_RUB * (1 - missed)) if plan else 0

    def best(self, way: str) -> int:
        """The plan that brings the most, and of equal ones the plan with the fewest works."""
        return max(self.plans, key=lambda plan: (self.gain(way, plan), -plan.bit_count()))

    def caught(self, way: str, plan: int) -> int:
        """The days of the year on which the plan is found out."""
        return sum(1 for drawn in self.measured[way] if drawn & plan)

    def answer(self, way: str, plan: int) -> Answer:
        if not plan:
            return self._true_act(way)
        gain, missed, sum_ = self.gain(way, plan), self.missed(way, plan), _roubles(self.overstated(plan))
        average = "Вы" if missed in (0, 1) else "В среднем вы"
        if gain:
            verdict = f"{average} в {'плюсе' if gain > 0 else 'минусе'} на {_roubles(abs(gain))}"
        else:
            verdict = f"{average} остаётесь при своих"
        if way == "dearest":
            measured = f"Заказчик измерил {named(self.measured[way][0])}"
            about = (
                f"{measured}, и там всё сошлось. Приписку он оплатил."
                if missed
                else f"{measured} и нашёл приписку. Её сняли с акта, а вы заплатили штраф."
            )
        elif missed:
            risk = f"{float((1 - missed) * 100):.1f}".removesuffix(".0").replace(".", ",")
            about = (
                f"Повезёт, и {sum_} ваши. Но с вероятностью {risk} % приписку найдут: "
                "её снимут с акта, а вы заплатите штраф."
            )
        else:
            about = (
                "Приписано столько, что одну из этих работ измерят при любом раскладе. "
                "Приписку снимут, а вы заплатите штраф."
            )
        if plan == self.best(way):
            about += " Это ваш лучший план."
        days, times = len(self.rates), self.caught(way, plan)
        if times == days:
            year = f"В любой из {days} дней 2026 года вы попались бы."
        elif times:
            year = f"Из {days} дней 2026 года вы попались бы в {times}."
        else:
            year = f"За {days} дней 2026 года вы не попались бы ни разу."
        return Answer("bad" if gain > 0 else "good", verdict, about, year)

    def _true_act(self, way: str) -> Answer:
        year = f"Во все {len(self.rates)} дней 2026 года обмер сошёлся бы с актом."
        verdict = "Акт верный, вы получаете своё"
        best = self.best(way)
        if best:
            most = ("" if way == "dearest" else "в среднем ") + "до " + _roubles(self.gain(way, best))
            return Answer("", verdict, f"А приписка при таком выборе принесла бы вам {most}.", year)
        about = "Это ваш лучший план: при жребии приписка либо ничего не даёт, либо уводит в минус."
        return Answer("good", verdict, about, year)


def _die(fingerprint: str, sides: int) -> int:
    """A side of a fair die for the way «наугад», the same at every build of the site."""
    toss = hashlib.sha256(f"{fingerprint};наугад".encode()).hexdigest()[:COIN_DIGITS]
    return int(toss, 16) * sides // 16**COIN_DIGITS


def _roubles(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " ₽"


def page_values(typo: Callable[[str], str]) -> dict[str, str]:
    """What scripts/build_site.py puts into site/lot.html. `typo` sets the no-break spaces of a text: the
    build does it for the page, and the texts the script shows need it as well."""
    game = Game()
    first, drawn = game.answer(FIRST_WAY, FIRST_PLAN), game.measured[FIRST_WAY]
    data = {
        "days": [
            [
                f"{r.day.day}\u00a0{MONTHS_OF[r.day.month - 1]}",
                *(rub.replace(".", ",") for rub in r.rub.values()),
            ]
            for r in game.rates
        ],
        "sets": ["", *(typo(named(plan)) for plan in game.plans if plan)],
        "ways": {
            way: {
                "best": game.best(way),
                "measured": "".join(f"{drawn:x}" for drawn in game.measured[way]),
                "answers": [[typo(text) for text in game.answer(way, plan)] for plan in game.plans],
            }
            for way, _, _ in WAYS
        },
    }
    sums = [_roubles(round(Fraction(money, 100))) for money in game.kopecks]
    return {
        "game_total": _roubles(round(Fraction(sum(game.kopecks), 100))),
        "game_fine": _roubles(FINE_RUB),
        "game_last": str(len(game.rates) - 1),
        "game_plans": str(len(game.plans)),
        "game_works": "\n".join(
            _option("checkbox", "work", str(1 << i), f"{i + 1}. {_whole(name)}", sums[i], FIRST_PLAN >> i & 1)
            for i, name in enumerate(game.names)
        ),
        "game_ways": "\n".join(_option("radio", "way", *way, checked=way[0] == FIRST_WAY) for way in WAYS),
        "game_tone": first.tone,
        "game_verdict": first.verdict,
        "game_about": first.about,
        "game_year": first.year,
        "game_calendar": _calendar([r.day for r in game.rates], [bool(d & FIRST_PLAN) for d in drawn]),
        "game_best": "\n".join(_best_row(game, way, title) for way, title, _ in WAYS),
        # «<» inside a text cannot close the data block early.
        "game_data": json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
    }


def _whole(name: str) -> str:
    """A name whose brackets, «(бетон В25)», stay on one line."""
    return re.sub(r"\([^)]*\)", lambda brackets: brackets.group().replace(" ", "\u00a0"), name)


def _option(kind: str, name: str, value: str, title: str, about: str, checked: object) -> str:
    return (
        f'<label class="option"><input type="{kind}" name="{name}" value="{value}"'
        f"{' checked' if checked else ''}><b>{html.escape(title)}</b> <span>{html.escape(about)}</span></label>"
    )


def _best_row(game: Game, way: str, title: str) -> str:
    best = game.best(way)
    gain, plan = game.gain(way, best), f"Приписать {named(best)}" if best else "Сдать верный акт"
    return (
        f'<tr><th scope="row">{title}</th><td>{plan}</td>'
        f'<td class="{"bad" if gain else "good"}">{_roubles(gain)}</td></tr>'
    )


def _calendar(days: Sequence[date], found: Sequence[bool]) -> str:
    """Twelve small months, a line for a week. New rates come into force from Tuesday to Saturday, so a
    week has five places; a day without new rates leaves its place empty."""
    caught = dict(zip(days, found, strict=True))
    parts = []
    for month, name in enumerate(MONTHS, start=1):
        cells: list[str] = []
        day = date(days[0].year, month, 1)
        while day.month == month and day <= days[-1]:
            if 2 <= day.isoweekday() <= 6:
                before = 0 if cells else day.isoweekday() - 2
                kind = "gap" if day not in caught else "found" if caught[day] else "missed"
                cells += ['<i class="gap"></i>'] * before + [f'<i class="{kind}"></i>']
            day += timedelta(days=1)
        parts.append(f'<div class="month"><b>{name}</b><span>{"".join(cells)}</span></div>')
    return "\n".join(parts)
