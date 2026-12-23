"""The money of a package multiplied by one factor so that the check answers as before.

The check compares amounts within fixed tolerances: a line with its quantity times its price to two
kopecks, a price with the approved one to a kopeck of each side, the VAT with its rate to a rouble.
Amounts multiplied and rounded one by one drift apart: of three kopecks above the approved price one is
left, and two kopecks of rounding turn into three. So nothing is rounded that need not be, and every
amount of an act is built again out of what the check compares it with, plus its own gap:

- the prices of a position in an act and in its corrections go through one growing function (`_Bill`);
- the gap of a sum within its tolerance stays as it was, and a gap beyond it is multiplied;
- a gap the factor would take to the other side of its tolerance stays as it was.

What comes out is the act the contractor would have billed against the multiplied estimate: the same
roundings, the same breaches. This is theorem 10 of docs/FORMAL_MODEL.md; the lab
(`reliability_lab.properties.copy_violations`) and tests/test_price_scale.py look for what breaks it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import NamedTuple

from provero.act import KS2Line, ParsedKS2Act
from provero.estimate import (
    ParsedEstimate,
    StatedPosition,
    by_rate,
    of_the_largest_volume,
    price_doubt,
    total_doubt,
    works_by_price,
    worth_of,
)
from provero.figures import (
    HALF_KOPECK,
    KOPECK,
    LINE_ARITHMETIC_TOLERANCE_RUB,
    VAT_TOLERANCE_RUB,
    ZERO,
    ZERO_RUB,
    exact,
    to_kopeck,
)
from provero.keys import act_key
from provero.linking import EstimateIndex
from provero.rules import GENERAL_VAT_RATES, Price, dearest, vat_of, vat_rate_on
from provero.unit_normalizer import common_base

# More decimals in the factor would make amounts longer than the check reads (figures.MAX_DIGITS).
MAX_FACTOR_DECIMALS = 6
# An amount of the estimate keeps this many: a price of any volume still comes out to the kopeck.
_FINEST = Decimal("1e-12")
# A price of an act may need more: a third of the price of «3 м2» has no last digit.
_FINEST_IN_ACT = Decimal("1e-24")

_ONE = Decimal(1)


class ScaledAct(NamedTuple):
    """The money of an act after scaling."""

    lines: list[tuple[Decimal, Decimal]]  # the price and the cost of each line
    total: Decimal | None  # «Итого»
    vat: Decimal | None
    gross: Decimal | None  # «Всего по акту»
    whole: tuple[Decimal, Decimal]  # the largest amount the act asks for, before and after

    @exact
    def part(self, amount: Decimal) -> Decimal:
        """An amount under the act's total («к оплате»), in the proportion of the total and never above it."""
        before, after = self.whole
        return (amount * after / before).quantize(KOPECK, rounding=ROUND_DOWN) if before else amount


# What the VAT inside a total may be charged at when the estimate names no rate: 1C may know it.
_VAT_RATES = tuple(map(Decimal, (0, 5, 7, 10, 20, 22)))
# A price before and after scaling.
_Pair = tuple[Price, Price]
# A sum of an act before and after scaling.
_Sum = tuple[Decimal, Decimal]
# Lines of one position: the price and the volume in base units.
_Lines = Sequence[tuple[Price, Decimal]]


def _differ(one: Price, other: Price, volume: Decimal) -> bool:
    return one.dearer_than(other, volume) or other.dearer_than(one, volume)


class _Bill:
    """The prices of one position in one act and in the corrections that name it.

    They all go through one growing function, `after`. So equal prices stay equal and the highest stays
    the highest, whatever their units, and a correction finds in the copy of the act the price it finds
    in the act (R-14)."""

    def __init__(self, factor: Decimal, approved: _Pair, lines: _Lines = (), back: _Lines = ()) -> None:
        self._approved = before, after = approved
        paid = dearest(price for price, _ in lines) if lines else before  # what a correction is held to
        # What a gap from the approved price is multiplied by, below that price and above it: the factor,
        # or one where the factor would take a line to the other side of its tolerance.
        for self._below, self._above in ((factor, factor), (factor, _ONE), (_ONE, _ONE)):
            to = self.after(paid) if lines else after
            if all(self.after(p).dearer_than(after, v) == p.dearer_than(before, v) for p, v in lines) and all(
                _differ(self.after(p), to, v) == _differ(p, paid, v) for p, v in back
            ):
                return
        self._below = self._above = factor

    def after(self, price: Price) -> Price:
        before, after = self._approved
        factor = self._above if price.above(before) > ZERO else self._below
        # Times the factor, the approved price itself may miss its new value: a repeated rate has a price
        # of its own, and so has every price when the gaps stay as they were.
        missing = (after.rub - factor * before.rub) / before.unit_size
        missing = missing.quantize(_FINEST_IN_ACT, rounding=ROUND_FLOOR)
        # A work billed at nothing costs nothing in the copy too.
        rub = max(factor * price.rub + missing * price.unit_size, ZERO)
        return Price(_plain(rub), price.unit_size)


class _Held(NamedTuple):
    """An act as its corrections see it."""

    day: date | None
    bills: dict[str, _Bill]  # by position


class PriceScale:
    """One factor for every amount of a package, and the prices its acts are held to: the estimate's,
    and for a correction those of the act it names."""

    def __init__(self, factor: Decimal) -> None:
        if not factor.is_finite() or factor <= ZERO:
            raise ValueError("price_scale must be a finite Decimal > 0")
        exponent = factor.normalize().as_tuple().exponent
        if isinstance(exponent, int) and exponent < -MAX_FACTOR_DECIMALS:
            raise ValueError(f"price_scale must have at most {MAX_FACTOR_DECIMALS} decimal places")
        self._factor = factor
        self._index: EstimateIndex | None = None
        self._vat_rate: Decimal | None = None  # an estimate may leave it to 1C
        self._scaled: dict[str, Decimal] = {}  # the price of each position after scaling, by its key
        self._accepted: frozenset[str] = frozenset()
        self._acts: dict[str, _Held] = {}
        # The lines of the corrections, by the act they name and by position.
        self._back: dict[str, dict[str, list[tuple[Price, Decimal]]]] = {}

    @property
    def changes(self) -> bool:
        return self._factor != 1

    @exact
    def exactly(self, amount: Decimal, price: tuple[Decimal, Decimal] | None = None) -> Decimal:
        """An amount, not rounded to the kopeck. The amounts of a position with a price of its own
        (`repeated_rates`) are multiplied as this price is, before and after."""
        before, after = price or (_ONE, self._factor)
        return _plain((amount * after / before).quantize(_FINEST))

    @exact
    def rounded(self, amount: Decimal) -> Decimal:
        """An amount that nothing is compared with. It never rounds to zero: the check refuses an act
        with a total below zero, be it by a kopeck."""
        scaled = (amount * self._factor).quantize(KOPECK, rounding=ROUND_HALF_UP)
        return scaled if scaled or not amount else KOPECK.copy_sign(amount)

    @exact
    def repeated_rates(self, stated: Sequence[StatedPosition]) -> dict[int, Decimal]:
        """New prices, by the place of the position, for each rate that a section holds more than once.

        The check takes two positions of a rate for one when their prices differ by rounding only. A
        kopeck between them would become three, and three kopecks one: so positions taken for one get
        one price, and the others stay further apart than rounding explains."""
        prices: dict[int, Decimal] = {}
        positions = [position.item for position in stated]
        for places in by_rate(positions):
            for work in works_by_price([positions[p] for p in places]) if len(places) > 1 else ():
                groups = [[places[n] for n in group] for group in work]
                shown = {n: of_the_largest_volume(*(positions[p] for p in g)) for n, g in enumerate(groups)}
                order = sorted(shown, key=lambda n: shown[n].unit_price)
                of_work = [[stated[p] for p in groups[n]] for n in order]
                for n, price in zip(order, self._apart(of_work), strict=True):
                    prices |= dict.fromkeys(groups[n], price)
        return prices

    def _apart(self, of_work: Sequence[Sequence[StatedPosition]]) -> list[Decimal]:
        """The prices of one work, the lower first, multiplied and still apart."""
        prices: list[Decimal] = []
        doubt = ZERO  # of the price before
        for group in of_work:
            item = of_the_largest_volume(*(position.item for position in group))
            # A price worked out of a total is rounded to a kopeck again when the copy is read.
            whole = any(position.derived for position in group)
            price = self.rounded(item.unit_price) if whole else self.exactly(item.unit_price)
            if prices:
                explained = prices[-1] + doubt + price_doubt(item)
                price = max(price, explained.quantize(KOPECK, rounding=ROUND_FLOOR) + KOPECK)
            prices.append(price)
            doubt = price_doubt(item)
        return prices

    @exact
    def own_total(
        self, total: Decimal, positions: Sequence[StatedPosition], prices: Mapping[int, Decimal]
    ) -> Decimal:
        """The estimate's own total: as far from what its positions come to as it was. `prices` are the
        new ones of `repeated_rates`."""
        after = ZERO
        for place, position in enumerate(positions):
            own = (position.price, prices[place]) if place in prices and position.price else None
            after += self.exactly(position.worth, own)
        return max(after + self._gap(total - worth_of(positions), total_doubt(positions)), ZERO)

    def hold_to(self, before: ParsedEstimate, after: ParsedEstimate) -> None:
        """Take the estimate of the package and its scaled copy: the acts are held to its prices."""
        items = list(before.items.values()), list(after.items.values())
        if [len(item.numbers) for item in items[0]] != [len(item.numbers) for item in items[1]]:
            raise ValueError("The copy of the estimate would not keep its positions as the original has them")
        self._index = EstimateIndex(before.items)
        self._scaled = {item.key: copy.unit_price for item, copy in zip(*items, strict=True)}
        self._vat_rate = before.vat_rate_pct

    @exact
    def know_acts(self, acts: Iterable[ParsedKS2Act], accepted: Iterable[str]) -> None:
        """Take the acts of the package and the numbers of those accepted before it. The check stops a
        second act of such a number, and holds a correction of the first one to the estimate."""
        self._accepted = frozenset(map(act_key, accepted))
        for act in acts:
            for place in map(self._place, act.lines) if act.is_storno else ():
                if place is not None:
                    of_act = self._back.setdefault(act_key(act.ref_act_id), {})
                    of_act.setdefault(place.key, []).append((place.price, place.volume))

    @exact
    def act(self, act: ParsedKS2Act) -> ScaledAct:
        """The money of an act. A correction comes after the act it corrects, whose prices it returns."""
        places = [self._place(line) for line in act.lines]
        if act.is_storno:
            held = self._acts.get(act_key(act.ref_act_id), _Held(None, {}))
        else:
            held = _Held(act.act_date, self._bills(act_key(act.act_id), filter(None, places)))
            if (number := act_key(act.act_id)) not in self._accepted:
                self._acts.setdefault(number, held)
        lines = [self._line(*pair, held.bills) for pair in zip(act.lines, places, strict=True)]
        before = sum((line.claimed_total for line in act.lines), ZERO_RUB)
        after = sum((cost for _, cost in lines), ZERO_RUB)
        asked = [(before, after)]
        vat = total = gross = None
        known = self._vat_rate is not None
        due = vat_rate_on(self._vat_rate if known else GENERAL_VAT_RATES[0], held.day) or ZERO
        if (stated := act.declared_vat_rub) is not None:
            vat = _beside(*self._vat(stated, before, after, due), storno=act.is_storno)
            asked.append((before + stated, after + vat))
        if (stated := act.printed_total) is not None:
            allowance = max(LINE_ARITHMETIC_TOLERANCE_RUB, HALF_KOPECK * len(lines))
            total = _beside(after, self._gap(stated - before, allowance), storno=act.is_storno)
            asked.append((stated, total))
        if (stated := act.printed_gross) is not None:
            base = asked[-1] if total is not None else asked[0]
            if act.declared_vat_rub is not None and vat is not None:
                compared = charged = [(base[0] + act.declared_vat_rub, base[1] + vat)]
            else:  # the total holds no VAT, or the VAT at the act's rate
                compared = _with_vat(base, (ZERO, due) if known else (ZERO,))
                # Only 1C may know the rate, or the day of acceptance that makes 20 % of it 22 %.
                fixed = known and due not in GENERAL_VAT_RATES
                charged = compared if fixed else _with_vat(base, _VAT_RATES)
            gross = self._gross(stated, compared, charged, storno=act.is_storno)
            asked.append((stated, gross))
        return ScaledAct(lines, total, vat, gross, max(asked))

    def _gap(self, gap: Decimal, tolerance: Decimal) -> Decimal:
        scaled = (gap * self._factor).quantize(KOPECK, rounding=ROUND_HALF_UP)
        beyond = min(gap.copy_abs(), scaled.copy_abs()) > tolerance
        return scaled if beyond else gap

    def _gross(
        self, stated: Decimal, compared: Sequence[_Sum], charged: Sequence[_Sum], *, storno: bool
    ) -> Decimal:
        """«Всего по акту»: accepted in the copy when the check accepts it in the act, and refused when not.

        The check accepts what is beside one of the `compared` sums, and such a total stays beside the
        same one. The sum without VAT goes first: at any rate that 1C may know it is among them. Any other
        total was made of one of the `charged` sums and stays beside it. In the copy of an act of a few
        roubles that may be beside a `compared` sum too: then the total goes to where none of them is."""
        for before, after in compared:
            if (stated - before).copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB:
                return _beside(after, stated - before, storno=storno)

        def beside(sums: Sequence[_Sum]) -> tuple[Decimal, Decimal]:
            before, after = min(sums, key=lambda pair: (stated - pair[0]).copy_abs())
            return after, self._gap(stated - before, LINE_ARITHMETIC_TOLERANCE_RUB)

        accepted = [after for _, after in compared]
        for sums in (charged, compared):
            total = _beside(*beside(sums), storno=storno)
            if all((total - after).copy_abs() > LINE_ARITHMETIC_TOLERANCE_RUB for after in accepted):
                return total
        gap = beside(compared)[1].copy_abs()
        return min(accepted) - gap if storno else max(accepted) + gap

    def _vat(self, stated: Decimal, before: Decimal, after: Decimal, due: Decimal) -> tuple[Decimal, Decimal]:
        """The VAT row as a tax and a gap from it: the tax is at the rate the row was charged at, or,
        where the check would answer otherwise, at the rate that is due."""
        charged = _percent(stated, before)
        tax, gap = vat_of(after, charged), self._gap(stated - vat_of(before, charged), VAT_TOLERANCE_RUB)
        owed, off = vat_of(after, due), stated - vat_of(before, due)
        differed = off.copy_abs() > VAT_TOLERANCE_RUB
        differs = (tax + gap - owed).copy_abs() > VAT_TOLERANCE_RUB
        return (tax, gap) if differs == differed else (owed, off)

    def _place(self, line: KS2Line) -> _Place | None:
        """What a line is compared with, or None for a line the estimate has nothing for."""
        item = self._index.find_line(line) if self._index is not None else None
        sizes = common_base(line.unit, item.unit) if item is not None else None
        if item is None or sizes is None:
            return None
        own, theirs = sizes
        approved = Price(item.unit_price, theirs), Price(self._scaled[item.key], theirs)
        return _Place(item.key, approved, Price(line.unit_price, own), line.billed_qty * own)

    def _bills(self, number: str, places: Iterable[_Place]) -> dict[str, _Bill]:
        """The prices of an act, by position."""
        lines: dict[str, list[tuple[Price, Decimal]]] = {}
        approved: dict[str, _Pair] = {}
        for place in places:
            lines.setdefault(place.key, []).append((place.price, place.volume))
            approved[place.key] = place.approved
        back = self._back.get(number, {})
        return {
            key: _Bill(self._factor, approved[key], of_key, back.get(key, ()))
            for key, of_key in lines.items()
        }

    def _line(
        self, line: KS2Line, place: _Place | None, bills: Mapping[str, _Bill]
    ) -> tuple[Decimal, Decimal]:
        """The price and the cost of a line. `bills` is what its act, or the act it corrects, bills."""
        if place is None:
            price = self.exactly(line.unit_price)
        else:
            alone = [(place.price, place.volume)]  # a correction of what no act of the package bills
            bill = bills.get(place.key) or _Bill(self._factor, place.approved, back=alone)
            price = bill.after(place.price).rub
        gap = line.claimed_total - to_kopeck(line.billed_qty * line.unit_price)
        worth, gap = to_kopeck(line.billed_qty * price), self._gap(gap, LINE_ARITHMETIC_TOLERANCE_RUB)
        cost = _beside(worth, gap, storno=line.is_storno)
        return price, min(cost, -KOPECK) if line.is_storno else cost


class _Place(NamedTuple):
    """A line at its position of the estimate, in base units."""

    key: str
    approved: _Pair
    price: Price
    volume: Decimal


def _with_vat(base: _Sum, rates: Iterable[Decimal]) -> list[_Sum]:
    """A sum with the VAT at each of the rates."""
    before, after = base
    return [(before + vat_of(before, rate), after + vat_of(after, rate)) for rate in rates]


def _beside(worth: Decimal, gap: Decimal, *, storno: bool) -> Decimal:
    """An amount `gap` away from what the check compares it with, on its other side where the act may
    not hold such an amount: an ordinary one asks for nothing below zero, a correction for less."""
    amount = worth + gap
    turned = amount >= ZERO if storno else amount < ZERO
    return worth - gap if turned else amount


def _plain(amount: Decimal) -> Decimal:
    """An amount without the zeros at its end, kopecks aside."""
    amount = amount.normalize()
    exponent = amount.as_tuple().exponent
    return amount if isinstance(exponent, int) and exponent < -2 else amount.quantize(KOPECK)


def _percent(tax: Decimal, base: Decimal) -> Decimal:
    """The whole percent nearest to the tax on a base: the rate it was charged at."""
    return (100 * tax / base).to_integral_value() if base else ZERO
