"""The money of a package multiplied by a secret factor so that the check answers as before.

The check compares amounts within fixed tolerances: a line with its quantity times its price to two
kopecks, a price with the approved one to a kopeck of each side, the VAT with its rate to a rouble.
Amounts multiplied and rounded one by one drift apart: of three kopecks above the approved price one is
left, and two kopecks of rounding turn into three. So every amount is built again out of what the check
compares it with, plus its own gap:

- the prices of a position in an act and in its corrections go through one growing function (`_Bill`);
- the gap of a sum within its tolerance stays as it was, and a gap beyond it is multiplied;
- a gap the factor would take to the other side of its tolerance stays as it was;
- a price comes to a whole kopeck, unless a comparison would change by that. Prices multiplied and left
  with all their decimals have a greatest common divisor, and it is the factor.

One factor hides little when somebody knows one of the prices, or that the contract has them in whole
roubles: ten such positions are enough to find it. So the customer may ask for a spread: then each work
has a factor of its own, drawn within the spread around the common one, and a price that is known says
nothing of the others. The check compares prices within one work only, so its answer stays.

What comes out is the act the contractor would have billed against the multiplied estimate: the same
roundings, the same breaches. This is theorem 10 of docs/FORMAL_MODEL.md; the lab
(`reliability_lab.properties.copy_violations`) and tests/test_price_scale.py look for what breaks it.
"""

from __future__ import annotations

import itertools
import random
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import NamedTuple

from provero.act import KS2Line, ParsedKS2Act
from provero.estimate import (
    EstimateItem,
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
    PRICE_ROUNDING_RUB,
    VAT_TOLERANCE_RUB,
    ZERO,
    ZERO_RUB,
    exact,
    to_kopeck,
)
from provero.keys import act_key, code_key, position_key
from provero.linking import EstimateIndex
from provero.order import in_order_of_events
from provero.rules import (
    GENERAL_VAT_RATES,
    Price,
    correction_grade,
    dearest,
    grade_of,
    vat_of,
    vat_rate_on,
)
from provero.unit_normalizer import common_base, parse_unit

# More decimals in the factor would make amounts longer than the check reads (figures.MAX_DIGITS).
MAX_FACTOR_DECIMALS = 6
MAX_SPREAD_PCT = 50
# What a price of an act is rounded to when a kopeck is too coarse: a third of the price of «3 м2» has no
# last digit.
_FINEST = Decimal("1e-24")

_ONE = Decimal(1)


class ScaledEstimate(NamedTuple):
    """The money of an estimate after scaling."""

    positions: list[tuple[Decimal, Decimal]]  # the price and the cost of each position
    total: Decimal | None  # the estimate's own


class ScaledAct(NamedTuple):
    """The money of an act after scaling."""

    lines: list[tuple[Decimal, Decimal]]  # the price and the cost of each line
    total: Decimal | None  # «Итого»
    vat: Decimal | None
    gross: Decimal | None  # «Всего по акту»


# What the VAT inside a total may be charged at when the estimate names no rate: 1C may know it.
_VAT_RATES = tuple(map(Decimal, (0, 5, 7, 10, 20, 22)))
# A price before and after scaling.
_Pair = tuple[Price, Price]
# A sum of an act before and after scaling.
_Sum = tuple[Decimal, Decimal]
# Lines of one position: the price and the volume in base units.
_Lines = Sequence[tuple[Price, Decimal]]


class _BackLine(NamedTuple):
    """A correction line held to an act or to the estimate."""

    price: Price
    volume: Decimal  # negative, in base units
    grade_ok: bool


def _differ(one: Price, other: Price, volume: Decimal) -> bool:
    return one.dearer_than(other, volume) or other.dearer_than(one, volume)


def _simulate_back(
    lines: _Lines,
    back: Sequence[_BackLine],
    before_hi: Price,
    copy: Mapping[Price, Price],
    after_hi: Price,
) -> bool:
    """Whether every correction line keeps its price-comparison answer with `beyond(volume)` tracking."""
    if not lines:
        return all(
            _differ(copy[b.price], after_hi, b.volume) == _differ(b.price, before_hi, b.volume) for b in back
        )
    orig_at: dict[Decimal, Decimal] = {}
    total_vol = ZERO
    for p, v in lines:
        orig_at[p.each] = orig_at.get(p.each, ZERO) + v
        total_vol += v
    orig_ret = ZERO
    orig_ret_at: dict[Decimal, Decimal] = {}
    for b in back:
        if b.price.each in orig_at:
            left = max(orig_at[b.price.each] - orig_ret_at.get(b.price.each, ZERO), ZERO)
            rem = min(b.volume + left, ZERO)
        else:
            rem = b.volume
        was = _differ(b.price, before_hi, rem)
        now = _differ(copy[b.price], after_hi, rem)
        if was != now:
            return False
        if not was and b.grade_ok and orig_ret - b.volume <= total_vol:
            orig_ret -= b.volume
            orig_ret_at[b.price.each] = orig_ret_at.get(b.price.each, ZERO) - b.volume
    return True


class _Bill:
    """The prices of one position in one act and in the corrections that name it.

    They all go through one growing function, `after`, so the comparisons of the check mostly end as they
    did; `_keeps` tries them, and of the functions in `__init__` the first that keeps them all is taken."""

    def __init__(
        self, factor: Decimal, approved: _Pair, lines: _Lines = (), back: Sequence[_BackLine] = ()
    ) -> None:
        self._approved = approved
        anchors: list[_Pair] = [approved]
        if lines:
            top = dearest(p for p, _ in lines)
            before_a, after_a = approved
            scaled_top = (
                max(
                    (factor * top.rub).quantize(KOPECK, rounding=ROUND_HALF_UP),
                    KOPECK if top.rub else ZERO,
                )
                + ZERO
            )
            cap_top = (
                max(
                    (after_a.rub * top.unit_size / before_a.unit_size).quantize(KOPECK, rounding=ROUND_FLOOR),
                    KOPECK if top.rub else ZERO,
                )
                + ZERO
            )
            for rub in (scaled_top, min(top.rub, cap_top) if top.rub else ZERO, cap_top):
                cand = (top, Price(_plain(rub), top.unit_size))
                if cand not in anchors:
                    anchors.append(cand)
        # What a gap from the anchor price is multiplied by, below that price and above it: the factor,
        # or one where the factor would take a line to the other side of its tolerance. A price finer than
        # a kopeck is the last resort.
        gaps = ((factor, factor), (factor, _ONE), (_ONE, _ONE))
        for self._to, self._anchor, (self._below, self._above) in itertools.product(
            (KOPECK, _FINEST), anchors, gaps
        ):
            if self._keeps(lines, back):
                return
        self._anchor = self._approved
        self._below = self._above = factor

    def after(self, price: Price) -> Price:
        before, after = self._anchor
        factor = self._above if price.above(before) > ZERO else self._below
        # Times the factor, the anchor price itself may miss its new value: a repeated rate has a price
        # of its own, and so has every price when the gaps stay as they were.
        missing = (after.rub - factor * before.rub) / before.unit_size
        missing = missing.quantize(_FINEST, rounding=ROUND_FLOOR)
        rub = (factor * price.rub + missing * price.unit_size).quantize(self._to, rounding=ROUND_HALF_UP)
        # A work billed at nothing costs nothing in the copy too, and any other costs something.
        floored = max(rub, self._to if price.rub else ZERO) + ZERO
        return Price(_plain(floored), price.unit_size)

    def _keeps(self, lines: _Lines, back: Sequence[_BackLine]) -> bool:
        """Whether every line of the act and of its corrections would get the answer it got."""
        before, after = self._approved
        copy = {price: self.after(price) for price in (*(p for p, _ in lines), *(b.price for b in back))}
        if any(copy[p].dearer_than(after, v) != p.dearer_than(before, v) for p, v in lines):
            return False
        if not back:
            return True
        # A correction finds its own price among those of the act: equal prices stay equal, whatever
        # their units, and different ones different.
        pairs = {(price.each, scaled.each) for price, scaled in copy.items()}
        if not len({one for one, _ in pairs}) == len({other for _, other in pairs}) == len(pairs):
            return False
        # Anything else it returns is held to the highest price of the act (R-14).
        if lines:
            before_hi = dearest(p for p, _ in lines)
            after_hi = dearest(copy[p] for p, _ in lines)
            if copy[before_hi] != after_hi:
                return False
            return _simulate_back(lines, back, before_hi, copy, after_hi)
        return _simulate_back((), back, before, copy, after)


class _Held(NamedTuple):
    """An act as its corrections see it."""

    day: date | None
    bills: dict[str, _Bill]  # by position


class PriceScale:
    """The factors of a package, and the prices its acts are held to: the estimate's, and for a
    correction those of the act it names.

    With a spread, in percent, every work has a factor of its own, which `draw` gives; the gaps of the
    sums of an act go by the common one."""

    def __init__(self, factor: Decimal, spread: Decimal = ZERO, draw: random.Random | None = None) -> None:
        if not factor.is_finite() or factor <= ZERO:
            raise ValueError("price_scale must be a finite Decimal > 0")
        exponent = factor.normalize().as_tuple().exponent
        if isinstance(exponent, int) and exponent < -MAX_FACTOR_DECIMALS:
            raise ValueError(f"price_scale must have at most {MAX_FACTOR_DECIMALS} decimal places")
        if not (spread.is_finite() and ZERO <= spread <= MAX_SPREAD_PCT):
            raise ValueError(f"price_spread must be from 0 to {MAX_SPREAD_PCT} percent")
        self._factor = factor
        self._spread = spread
        self._draw = draw or random.SystemRandom()
        self._of_work: dict[str, Decimal] = {}
        self._index: EstimateIndex | None = None
        self._vat_rate: Decimal | None = None  # an estimate may leave it to 1C
        self._scaled: dict[str, Decimal] = {}  # the price of each position after scaling, by its key
        self._accepted: frozenset[str] = frozenset()
        self._acts: dict[str, _Held] = {}
        # The lines of the corrections, by the act they name and by position.
        self._back: dict[str, dict[str, list[_BackLine]]] = {}
        # Minimum approved price per (section, code_key, position_key) needed to keep cross-unit storno gaps.
        self._floors: dict[tuple[str, str, str], Decimal] = {}

    @property
    def changes(self) -> bool:
        return self._factor != 1 or self._spread != ZERO

    @exact
    def reserve_floors(
        self, approved: ParsedEstimate, acts: Sequence[ParsedKS2Act], accepted: Iterable[str] = ()
    ) -> None:
        """Keep estimate prices high enough for cross-unit storno price mismatches to remain distinguishable."""
        self._floors.clear()
        if not self.changes:
            return
        accepted_keys = frozenset(map(act_key, accepted))
        seen: set[str] = set()
        admitted_ordinary: set[str] = set()
        index = EstimateIndex(approved.items)
        ordinary_lines: dict[tuple[str, str], list[tuple[Price, Decimal]]] = {}
        storno_lines: dict[tuple[str, str], list[_BackLine]] = {}
        ordered = in_order_of_events([(i, "", act) for i, act in enumerate(acts, start=1)])
        for _, _, act in ordered:
            assert isinstance(act, ParsedKS2Act)
            key = act_key(act.act_id)
            if key in accepted_keys or key in seen:
                continue
            seen.add(key)
            if not act.is_storno:
                admitted_ordinary.add(key)
                for line in act.lines:
                    item = index.find_line(line)
                    sizes = common_base(line.unit, item.unit) if item is not None else None
                    if item is not None and sizes is not None:
                        ordinary_lines.setdefault((key, item.key), []).append(
                            (Price(line.unit_price, sizes[0]), line.billed_qty * sizes[0])
                        )
            else:
                ref_key = act_key(act.ref_act_id)
                if ref_key not in admitted_ordinary and ref_key not in accepted_keys:
                    continue
                for line in act.lines:
                    item = index.find_line(line)
                    sizes = common_base(line.unit, item.unit) if item is not None else None
                    if item is not None and sizes is not None:
                        grade_ok = correction_grade(grade_of(line, item), item) is None
                        storno_lines.setdefault((ref_key, item.key), []).append(
                            _BackLine(Price(line.unit_price, sizes[0]), line.billed_qty * sizes[0], grade_ok)
                        )
        for (ref_key, item_key), back_lines in storno_lines.items():
            item = approved.items[item_key]
            u_est = parse_unit(item.unit).scale_to_base
            approved_price = Price(item.unit_price, u_est)
            act_lines = ordinary_lines.get((ref_key, item_key), ())
            ref_price = dearest(p for p, _ in act_lines) if act_lines else approved_price
            all_below = sorted(
                {p.each for p, _ in act_lines if p.each < ref_price.each}
                | {bl.price.each for bl in back_lines if bl.price.each < ref_price.each}
            )
            second_low = all_below[1] if len(all_below) >= 2 else None
            orig_at: dict[Decimal, Decimal] = {}
            total_vol = ZERO
            for p, v in act_lines:
                orig_at[p.each] = orig_at.get(p.each, ZERO) + v
                total_vol += v
            orig_ret = ZERO
            orig_ret_at: dict[Decimal, Decimal] = {}
            for b in back_lines:
                if b.price.each in orig_at:
                    left = max(orig_at[b.price.each] - orig_ret_at.get(b.price.each, ZERO), ZERO)
                    rem = min(b.volume + left, ZERO)
                else:
                    rem = b.volume
                if rem != ZERO and ref_price.dearer_than(b.price, rem):
                    need_each = max(
                        PRICE_ROUNDING_RUB
                        * (ref_price.unit_size + b.price.unit_size)
                        / (ref_price.unit_size * b.price.unit_size),
                        LINE_ARITHMETIC_TOLERANCE_RUB / rem.copy_abs(),
                    )
                    b_min_each = min(b.price.each, KOPECK / b.price.unit_size) if b.price.rub else ZERO
                    ref_round_each = KOPECK / ref_price.unit_size
                    approved_gap_each = max(approved_price.each - ref_price.each, ZERO)
                    total_each = need_each + b_min_each + ref_round_each + approved_gap_each
                    if second_low is not None:
                        total_each = max(
                            total_each,
                            ref_price.each - second_low + ref_round_each + approved_gap_each,
                        )
                    margin = 2 * KOPECK if b.price.rub else KOPECK
                    need_rub = min(
                        (total_each * u_est).quantize(KOPECK, rounding=ROUND_FLOOR) + margin,
                        item.unit_price,
                    )
                    nums = item.numbers or frozenset({""})
                    for num in nums:
                        fkey = (item.section, code_key(item.code), num)
                        if need_rub > self._floors.get(fkey, ZERO):
                            self._floors[fkey] = need_rub
                if not _differ(b.price, ref_price, rem) and b.grade_ok and orig_ret - b.volume <= total_vol:
                    orig_ret -= b.volume
                    orig_ret_at[b.price.each] = orig_ret_at.get(b.price.each, ZERO) - b.volume

    def _floor_of(self, item: EstimateItem) -> Decimal:
        num = position_key(item.position)
        sec, code = item.section, code_key(item.code)
        return max(self._floors.get((sec, code, num), ZERO), self._floors.get((sec, code, ""), ZERO))

    def _factor_of(self, work: EstimateItem | KS2Line) -> Decimal:
        """The factor of a work, the same for its rate in every position, act and correction."""
        if not self._spread:
            return self._factor
        rate = code_key(work.code) or work.name
        if rate not in self._of_work:
            share = self._spread * self._draw.randint(-(10**6), 10**6) / 10**8
            smallest = _ONE.scaleb(-MAX_FACTOR_DECIMALS)
            self._of_work[rate] = max((self._factor * (1 + share)).quantize(smallest), smallest)
        return self._of_work[rate]

    def _scaled_price(self, work: EstimateItem | KS2Line) -> Decimal:
        """The price of a work multiplied, to the kopeck. It never rounds to zero: a work billed at
        nothing is another work."""
        scaled = (work.unit_price * self._factor_of(work)).quantize(KOPECK, rounding=ROUND_HALF_UP)
        return scaled if scaled or not work.unit_price else KOPECK.copy_sign(work.unit_price)

    @exact
    def estimate(self, positions: Sequence[StatedPosition], total: Decimal | None) -> ScaledEstimate:
        """The money of an estimate. Its own total stays as far from what the positions come to as it was."""
        if not self.changes:
            return ScaledEstimate([(p.item.unit_price, _plain(p.worth)) for p in positions], total)
        repeated = self._repeated_rates(positions)
        money: list[tuple[Decimal, Decimal]] = []
        for place, position in enumerate(positions):
            price = (
                repeated[place]
                if place in repeated
                else max(self._scaled_price(position.item), self._floor_of(position.item))
            )
            money.append((price, to_kopeck(price * position.item.approved_qty)))
        if total is not None:
            gap = self._gap(total - worth_of(positions), total_doubt(positions))
            total = max(to_kopeck(sum((cost for _, cost in money), ZERO) + gap), ZERO)
        return ScaledEstimate(money, total)

    def _repeated_rates(self, stated: Sequence[StatedPosition]) -> dict[int, Decimal]:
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
            group_floor = max((self._floor_of(p.item) for p in group), default=ZERO)
            price = max(self._scaled_price(item), group_floor)
            if prices:
                explained = prices[-1] + doubt + price_doubt(item)
                price = max(price, explained.quantize(KOPECK, rounding=ROUND_FLOOR) + KOPECK)
            prices.append(price)
            doubt = price_doubt(item)
        return prices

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
        seen: set[str] = set()
        ordered = in_order_of_events([(i, "", act) for i, act in enumerate(acts, start=1)])
        for _, _, act in ordered:
            assert isinstance(act, ParsedKS2Act)
            key = act_key(act.act_id)
            if key in self._accepted or key in seen:
                continue
            seen.add(key)
            for place in map(self._place, act.lines) if act.is_storno else ():
                if place is not None:
                    of_act = self._back.setdefault(act_key(act.ref_act_id), {})
                    of_act.setdefault(place.key, []).append(
                        _BackLine(place.price, place.volume, place.grade_ok)
                    )

    @exact
    def act(self, act: ParsedKS2Act) -> ScaledAct:
        """The money of an act. A correction comes after the act it corrects, whose prices it returns."""
        if not self.changes:
            money = [(line.unit_price, line.claimed_total) for line in act.lines]
            return ScaledAct(money, act.printed_total, act.declared_vat_rub, act.printed_gross)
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
        vat = total = gross = None
        known = self._vat_rate is not None
        due = vat_rate_on(self._vat_rate if known else GENERAL_VAT_RATES[0], held.day) or ZERO
        if (stated := act.declared_vat_rub) is not None:
            vat = _beside(*self._vat(stated, before, after, due), storno=act.is_storno)
        base = before, after  # what «Всего по акту» is made of
        if (stated := act.printed_total) is not None:
            allowance = max(LINE_ARITHMETIC_TOLERANCE_RUB, HALF_KOPECK * len(lines))
            total = _beside(after, self._gap(stated - before, allowance), storno=act.is_storno)
            base = stated, total
        if (stated := act.printed_gross) is not None:
            if act.declared_vat_rub is not None and vat is not None:
                compared = charged = [(base[0] + act.declared_vat_rub, base[1] + vat)]
            else:  # the total holds no VAT, or the VAT at the act's rate
                compared = _with_vat(base, (ZERO, due) if known else (ZERO,))
                # Only 1C may know the rate, or the day of acceptance that makes 20 % of it 22 %.
                fixed = known and due not in GENERAL_VAT_RATES
                charged = compared if fixed else _with_vat(base, _VAT_RATES)
            gross = self._gross(stated, compared, charged, storno=act.is_storno)
        return ScaledAct(lines, total, vat, gross)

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
        price, volume = Price(line.unit_price, own), line.billed_qty * own
        grade_ok = correction_grade(grade_of(line, item), item) is None
        return _Place(item.key, self._factor_of(item), approved, price, volume, grade_ok)

    def _bills(self, number: str, places: Iterable[_Place]) -> dict[str, _Bill]:
        """The prices of an act, by position."""
        lines: dict[str, list[tuple[Price, Decimal]]] = {}
        held: dict[str, tuple[Decimal, _Pair]] = {}
        for place in places:
            lines.setdefault(place.key, []).append((place.price, place.volume))
            held[place.key] = place.factor, place.approved
        back = self._back.get(number, {})
        return {key: _Bill(*held[key], of_key, back.get(key, ())) for key, of_key in lines.items()}

    def _line(
        self, line: KS2Line, place: _Place | None, bills: Mapping[str, _Bill]
    ) -> tuple[Decimal, Decimal]:
        """The price and the cost of a line. `bills` is what its act, or the act it corrects, bills."""
        if place is None:
            price = self._scaled_price(line)
        else:
            alone = [
                _BackLine(place.price, place.volume, place.grade_ok)
            ]  # a correction of what no act of the package bills
            bill = bills.get(place.key) or _Bill(place.factor, place.approved, back=alone)
            price = bill.after(place.price).rub
        gap = line.claimed_total - to_kopeck(line.billed_qty * line.unit_price)
        worth, gap = to_kopeck(line.billed_qty * price), self._gap(gap, LINE_ARITHMETIC_TOLERANCE_RUB)
        cost = _beside(worth, gap, storno=line.is_storno)
        return price, min(cost, -KOPECK) if line.is_storno else cost


class _Place(NamedTuple):
    """A line at its position of the estimate, in base units."""

    key: str
    factor: Decimal
    approved: _Pair
    price: Price
    volume: Decimal
    grade_ok: bool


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
