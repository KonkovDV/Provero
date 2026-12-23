"""The rules of the check, one function each, under the numbers of docs/RULES.md.

A rule is a pure function: it gets the figures of one line or one act and answers with a breach, or
with None when the rule holds. What earlier acts have billed and what the journal states comes in as
an argument; the order of the checks and the running totals live in provero/audit.py.

Volumes come in the base unit of their measure (cubic metres, tonnes, pieces), and prices are compared
by cross products, so nothing is divided before the answer is known.

The money of a line is a chain. The line asks for its total; every rule that finds a breach says what
the line is still owed, and its money is the step between the two. The steps of one line add up to
what it asks for less what it is owed, no rouble is counted twice, and the reserve for a changed grade
is taken from what is left. docs/FORMAL_MODEL.md states this as a theorem, and the reliability lab
checks it on every package it generates.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from provero.act import KS2Line, ParsedKS2Act
from provero.estimate import EstimateItem
from provero.figures import (
    ACT_DRIFT_TOLERANCE_RUB,
    HALF_KOPECK,
    LINE_ARITHMETIC_TOLERANCE_RUB,
    PRICE_ROUNDING_RUB,
    VAT_TOLERANCE_RUB,
    ZERO,
    ZERO_RUB,
    shown,
    to_kopeck,
)
from provero.grades import ABOVE, SAME, Stated, stated_grade
from provero.linking import listed


@dataclass(frozen=True)
class Rule:
    """A rule as a refusal, a contract and 1C name it, and the level of proof behind it: VAL-0 the
    file cannot be read, VAL-1 the act disagrees with itself, VAL-2 it disagrees with the estimate."""

    number: str
    level: str


# Every finding type of the core. A number never changes and is never used again (docs/RULES.md).
RULES: dict[str, Rule] = {
    "DOUBLE_BILLING": Rule("R-01", "VAL-2"),
    "PRICE_OVERCHARGE": Rule("R-02", "VAL-2"),
    "UNIT_MISMATCH": Rule("R-03", "VAL-2"),
    "MATERIAL_SUBSTITUTION": Rule("R-04", "VAL-2"),
    "ARITHMETIC_MISMATCH": Rule("R-05", "VAL-1"),
    "ACT_ARITHMETIC_DRIFT": Rule("R-06", "VAL-1"),
    "ACT_TOTAL_MISMATCH": Rule("R-07", "VAL-1"),
    "VAT_MISMATCH": Rule("R-08", "VAL-1"),
    "UNKNOWN_CODE": Rule("R-09", "VAL-2"),
    "AMBIGUOUS_SECTION_CODE": Rule("R-10", "VAL-2"),
    "DUPLICATE_ACT_ID": Rule("R-11", "VAL-2"),
    "UNVERIFIED_STORNO_REF": Rule("R-12", "VAL-2"),
    "EXCESSIVE_STORNO": Rule("R-13", "VAL-2"),
    "STORNO_PRICE_MISMATCH": Rule("R-14", "VAL-2"),
    "STORNO_MATERIAL_MISMATCH": Rule("R-15", "VAL-2"),
    "MALFORMED_XML": Rule("R-16", "VAL-0"),
    "MALFORMED_KS6A": Rule("R-17", "VAL-0"),
    "EMPTY_PACKAGE": Rule("R-18", "VAL-0"),
    "GRADE_ABOVE_ESTIMATE": Rule("R-19", "VAL-2"),
    "STORNO_EXCEEDS_REF_ACT": Rule("R-20", "VAL-2"),
    "KS6A_UNPLACED_VOLUME": Rule("R-21", "VAL-2"),
}

# These find money above the lines: in the totals and the VAT row an act prints under them.
ABOVE_THE_LINES = frozenset({"ACT_TOTAL_MISMATCH", "VAT_MISMATCH"})

# 425-FZ: works accepted from this day bear VAT at 22 %; earlier works and corrections of them, 20 %.
VAT_22_FROM = date(2026, 1, 1)
GENERAL_VAT_RATES = (Decimal("20"), Decimal("22"))


class Breach(NamedTuple):
    """What a rule found: its finding type, the words for the report and the money.

    `reserve` marks money that is an estimate of a risk and not a proven overpayment.
    """

    finding_type: str
    detail: str
    rub: Decimal = ZERO_RUB
    reserve: bool = False


class Price(NamedTuple):
    """A price and the size of the unit it is for, in base units: 500.00 for «100 м3» is (500, 100)."""

    rub: Decimal
    unit_size: Decimal

    @property
    def each(self) -> Decimal:
        """The price of a base unit. A division rounds, but in the core's context equal prices give equal
        quotients and a higher price a higher one, whatever their units."""
        return self.rub / self.unit_size

    def above(self, other: Price) -> Decimal:
        """How much dearer than `other`, times both unit sizes: a cross product instead of a division."""
        return self.rub * other.unit_size - other.rub * self.unit_size

    def of(self, volume: Decimal) -> Decimal:
        """What a volume in base units costs at this price, to the kopeck."""
        return to_kopeck(volume * self.rub / self.unit_size)

    def dearer_than(self, other: Price, volume: Decimal) -> bool:
        """Whether `volume` at this price costs more than at `other` beyond what rounding explains.

        Rounding is a kopeck of each side, each in its own unit, or two kopecks on the whole line. The
        second counts for a small volume of a dear rate: the price of 0,0523 of «100 м3» in an official
        estimate is its total, kept to the kopeck, divided by the volume, and may miss the true price
        by ten kopecks.
        """
        above = self.above(other)
        if above <= PRICE_ROUNDING_RUB * (self.unit_size + other.unit_size):
            return False
        sizes = self.unit_size * other.unit_size
        return volume.copy_abs() * above > LINE_ARITHMETIC_TOLERANCE_RUB * sizes

    def differs_from(self, other: Price, volume: Decimal) -> bool:
        """The same in either direction."""
        return self.dearer_than(other, volume) or other.dearer_than(self, volume)


class Approved(NamedTuple):
    """What the estimate allows for a position: its price and its volume in base units."""

    item: EstimateItem
    price: Price
    limit: Decimal

    def volume(self, volume: Decimal) -> str:
        """A volume for a message, in the estimate's unit."""
        return f"{shown(volume, self.price.unit_size)} {self.item.unit}"

    def per_unit(self, price: Price) -> str:
        """A price for a message, for the estimate's unit: «325.00 / 100 м3»."""
        return f"{price.of(self.price.unit_size)} / {self.item.unit}"


def dearest(prices: Iterable[Price]) -> Price:
    """The highest price. Of equal ones, that of the smallest unit: a kopeck of its rounding explains
    the most."""
    return max(prices, key=lambda price: (price.each, -price.unit_size))


class Paid(NamedTuple):
    """What the act of this package that a correction names was paid for the position."""

    highest: Price
    # Of the volume the act bills at the correction's own price, what no correction has returned yet,
    # or None when the act has no such price.
    left: Decimal | None = None

    def beyond(self, volume: Decimal) -> Decimal:
        """The part of a correction's volume, a negative one, that the act has not at its own price."""
        return min(volume + (self.left or ZERO), ZERO)

    def due(self, price: Price, volume: Decimal) -> Decimal:
        """What a correction of `volume` returns at least, to the kopeck: what the act bills at the
        correction's price goes back at this price, and the rest at the highest."""
        rest, top = self.beyond(volume), self.highest
        rub = (volume - rest) * price.rub * top.unit_size + rest * top.rub * price.unit_size
        return to_kopeck(rub / (price.unit_size * top.unit_size))


def _above(asked: Decimal, owed: Decimal) -> Decimal:
    return max(asked - owed, ZERO_RUB)


# --- a line of any act ------------------------------------------------------------------------------


def line_arithmetic(line: KS2Line, expected: Decimal) -> Breach | None:
    """R-05: the line's total is its quantity times its price, to two kopecks."""
    if (line.claimed_total - expected).copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB:
        return None
    return Breach(
        "ARITHMETIC_MISMATCH",
        f"Claimed total {line.claimed_total} != qty*price {expected}",
        _above(line.claimed_total, expected),
    )


def units_do_not_convert(line: KS2Line, item: EstimateItem, asked: Decimal) -> Breach:
    """R-03: the act measures the work by another quantity than the estimate. Nothing of the line can
    be compared, so nothing of it is owed."""
    return Breach(
        "UNIT_MISMATCH",
        f"Incompatible or invalid units: billed {line.unit!r} vs approved {item.unit!r}",
        _above(asked, ZERO_RUB),
    )


def repeated_act(act_id: str, asked: Decimal, *, accepted: bool, copy: bool) -> Breach:
    """R-11: an act whose number the customer has accepted already, or another act of the package has.
    All of it is asked for a second time; a copy that says the same asks for nothing more."""
    if copy:
        return Breach("DUPLICATE_ACT_ID", f"Act {act_id!r} is in the package more than once, word for word")
    if accepted:
        detail = f"Act {act_id!r} is already among the accepted acts (replay blocked)"
    else:
        detail = f"Duplicate actId {act_id!r} detected in package (replay blocked)"
    return Breach("DUPLICATE_ACT_ID", detail, max(asked, ZERO_RUB))


def grade_of(line: KS2Line, item: EstimateItem) -> Stated | None:
    """The grade the line states for a work the estimate names a grade of, or None when it is silent."""
    return stated_grade(line, item.material_grade) if item.material_grade else None


# --- a line of an ordinary act ----------------------------------------------------------------------


def price_above(approved: Approved, price: Price, volume: Decimal, asked: Decimal) -> Breach | None:
    """R-02: the act's price is not above the approved one, or the volume is owed at the approved."""
    if not price.dearer_than(approved.price, volume):
        return None
    return Breach(
        "PRICE_OVERCHARGE",
        f"Scaled unit price {approved.per_unit(price)} "
        f"exceeds approved estimate {approved.item.unit_price} / {approved.item.unit}",
        _above(asked, approved.price.of(volume)),
    )


def volume_above(
    approved: Approved, prior: Decimal, before: Decimal, volume: Decimal, price: Price, asked: Decimal
) -> Breach | None:
    """R-01: the volume billed so far, the journal included, stays within the approved one.

    `prior` is what the position was billed before the package and `before` what it was billed before
    this line. Volume that was above the estimate already is the matter of the acts and lines that
    brought it: the line answers for its own excess. The rest is owed at `price`: the line's own, or
    the approved one when R-02 has refused the line's.
    """
    after = before + volume
    excess = after - max(before, approved.limit, prior)
    if excess <= ZERO:
        return None
    return Breach(
        "DOUBLE_BILLING",
        f"Cumulative billed {approved.volume(after)} exceeds approved "
        f"estimate limit {approved.volume(approved.limit)} by +{shown(excess, approved.price.unit_size)}",
        _above(asked, price.of(volume - excess)),
    )


def grade_changed(
    stated: Stated | None, item: EstimateItem, owed: Decimal, risk_ratio: Decimal
) -> Breach | None:
    """R-04: another grade than the approved one; R-19: a better one, without money.

    The reserve is a share of what the line is owed once the proven overpayment is off: a rouble
    already stopped is not held back a second time. A better grade of the same kind at the estimate's
    price costs the customer nothing, but it is not what the design says: the designer agrees to the
    change before payment.
    """
    if stated is None or stated.relation == SAME:
        return None
    if stated.relation == ABOVE:
        return Breach(
            "GRADE_ABOVE_ESTIMATE",
            f"Material grade above the estimate: billed {stated.text!r} vs approved .gge "
            f"{item.material_grade!r} (no overpayment; the designer approves the change)",
        )
    return Breach(
        "MATERIAL_SUBSTITUTION",
        f"Material grade substituted: billed {stated.text!r} vs approved .gge {item.material_grade!r} "
        f"(estimated {shown(risk_ratio * 100)}% risk reserve)",
        to_kopeck(max(owed, ZERO_RUB) * risk_ratio),
        reserve=True,
    )


# --- a line of a correction (storno) ----------------------------------------------------------------


def correction_price(
    act: ParsedKS2Act,
    approved: Approved,
    price: Price,
    paid: Paid | None,
    volume: Decimal,
    asked: Decimal,
) -> Breach | None:
    """R-14: the volume goes back at the price it was paid by.

    The act of this package that the correction names knows these prices (`paid`). At the correction's
    own price goes back as much as the act bills at it, and the rest is held to the highest price of the
    position: if any price of the act would do for any volume, a hundred units could be returned at the
    price of the one cheap unit among them and billed again. What rounding explains is measured on that
    rest, for only it could be returned too cheaply. For an act of an earlier package `paid` is None,
    and the estimate's price stands.

    `volume` is negative, and so are the sums. A correction at a lower price returns less than was paid,
    and the difference is money; at a higher price it returns more, and the documents disagree without
    an overpayment.
    """
    held_to = paid or Paid(approved.price)
    highest = held_to.highest
    if not price.differs_from(highest, held_to.beyond(volume)):
        return None
    if paid is None:
        source = f"approved estimate price {approved.item.unit_price} / {approved.item.unit}"
    else:
        source = f"price {approved.per_unit(highest)} of act {act.ref_act_id!r}"
        if paid.left is not None:
            source += f", which has {approved.volume(paid.left)} left at the storno price"
    return Breach(
        "STORNO_PRICE_MISMATCH",
        f"Storno price {approved.per_unit(price)} does not match {source} (price arbitrage blocked)",
        _above(asked, held_to.due(price, volume)),
    )


def correction_grade(stated: Stated | None, item: EstimateItem) -> Breach | None:
    """R-15: a correction returns the material the estimate names."""
    if stated is None or stated.relation == SAME:
        return None
    return Breach(
        "STORNO_MATERIAL_MISMATCH",
        f"Storno material grade {stated.text!r} does not match approved {item.material_grade!r}",
    )


def correction_within_its_act(
    act: ParsedKS2Act, approved: Approved, billed: Decimal, returned: Decimal
) -> Breach | None:
    """R-20: a correction reverses only what the act it names has billed.

    A position the act did not bill, or more of it, is another act's volume, and reversing it at this
    act's rate moves money between VAT rates (a 2025 act at 20 % against works billed in 2026 at 22 %).
    """
    if returned <= billed:
        return None
    return Breach(
        "STORNO_EXCEEDS_REF_ACT",
        f"Storno reverses {approved.volume(returned)} of position {approved.item.key!r}, "
        f"act {act.ref_act_id!r} billed {approved.volume(billed)}",
    )


def correction_within_volume(
    act: ParsedKS2Act, approved: Approved, volume: Decimal, before: Decimal, *, journal_given: bool
) -> Breach | None:
    """R-13: a correction of an earlier act cannot take back more than the journal shows as billed."""
    if before + volume >= ZERO:
        return None
    if not journal_given:
        return Breach(
            "EXCESSIVE_STORNO",
            f"Storno adjustment {approved.volume(volume)} (ref {act.ref_act_id}) has nothing to be held "
            f"against: no KS-6a journal was given",
        )
    return Breach(
        "EXCESSIVE_STORNO",
        f"Storno adjustment {approved.volume(volume)} (ref {act.ref_act_id}) "
        f"exceeds previously billed cumulative {approved.volume(before)}",
    )


# --- the KS-6a journal ------------------------------------------------------------------------------


def journal_volume_unplaced(code: str, volumes: str, same_code: Iterable[EstimateItem]) -> Breach:
    """R-21: every volume the journal states for a billed code belongs to a position of the estimate.

    Volume no position takes would be missing from the running total, and work already paid for could
    be billed again unseen.
    """
    return Breach(
        "KS6A_UNPLACED_VOLUME",
        f"KS-6a volume {volumes} of work code {code!r} matches no estimate position "
        f"of that code ({listed(item.key for item in same_code)})",
    )


def journal_volume_nameless(volumes: str) -> Breach:
    """R-21 for journal rows that no position takes and no rate code tells from the billed work."""
    return Breach(
        "KS6A_UNPLACED_VOLUME",
        f"KS-6a volume {volumes} of rows without a rate code of the estimate matches no estimate position",
    )


def journal_unit_does_not_convert(item: EstimateItem, volumes: str) -> Breach:
    """R-21 for a journal that measures a work by another quantity than the estimate."""
    return Breach(
        "KS6A_UNPLACED_VOLUME",
        f"KS-6a volume {volumes} of estimate position {item.key!r} does not convert to {item.unit!r}",
    )


# --- the sums of an act -----------------------------------------------------------------------------


def vat_rate_on(estimate_rate: Decimal | None, act_date: date | None) -> Decimal | None:
    """The VAT rate an act is checked at.

    An estimate at the general rate (20 or 22 %) was priced before or after 425-FZ; what counts is
    when the works were accepted: 22 % from 1 January 2026, 20 % before. Without a date, and for
    a reduced or zero rate, the estimate's rate stands.
    """
    if estimate_rate is None or act_date is None or estimate_rate not in GENERAL_VAT_RATES:
        return estimate_rate
    return Decimal("22") if act_date >= VAT_22_FROM else Decimal("20")


def vat_of(base: Decimal, rate: Decimal) -> Decimal:
    return to_kopeck(base * rate / 100)


def act_drift(claimed: Decimal, expected: Decimal) -> Breach | None:
    """R-06: kopecks added line by line, each within its tolerance, do not grow into a sum. The two
    sums are over the lines no other rule has taken money from: those are already counted in full."""
    drift = (claimed - expected).copy_abs()
    if drift <= ACT_DRIFT_TOLERANCE_RUB:
        return None
    return Breach(
        "ACT_ARITHMETIC_DRIFT",
        f"Cumulative act arithmetic drift {drift} RUB exceeds {ACT_DRIFT_TOLERANCE_RUB} RUB "
        f"(claimed {claimed} vs expected {expected})",
        _above(claimed, expected),
    )


def act_vat(declared: Decimal, claimed: Decimal, rate: Decimal, on: date | None) -> Breach | None:
    """R-08: the VAT row is the lines' sum at the rate of the day the works were accepted."""
    expected = vat_of(claimed, rate)
    if (declared - expected).copy_abs() <= VAT_TOLERANCE_RUB:
        return None
    return Breach(
        "VAT_MISMATCH",
        f"Declared VAT {declared} RUB != expected {expected} RUB at {rate}%"
        + (f" for works of {on.isoformat()}" if on is not None else ""),
        _above(declared, expected),
    )


def act_total(printed: Decimal, claimed: Decimal, lines: int) -> Breach | None:
    """R-07: «Итого» is the sum of the lines. Each line is kept to the kopeck, so the sum may differ
    by half a kopeck of rounding a line."""
    if (printed - claimed).copy_abs() <= max(LINE_ARITHMETIC_TOLERANCE_RUB, HALF_KOPECK * lines):
        return None
    return Breach(
        "ACT_TOTAL_MISMATCH",
        f"Act total {printed} RUB != sum of its lines {claimed} RUB",
        _above(printed, claimed),
    )


def act_gross(printed: Decimal, expected: Sequence[Decimal]) -> Breach | None:
    """R-07: «Всего по акту» is one of the sums the act's own rows give."""
    if any((printed - s).copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB for s in expected):
        return None
    return Breach(
        "ACT_TOTAL_MISMATCH",
        f"Act total with VAT {printed} RUB != {' or '.join(str(s) for s in expected)} RUB",
        _above(printed, max(expected)),
    )
