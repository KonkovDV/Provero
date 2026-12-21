"""The rules of the check, one function each, under the numbers of docs/RULES.md.

A rule is a pure function: it gets the figures of one line or one act and answers with a breach, or
with None when the rule holds. What earlier acts have billed and what the journal states comes in as
an argument; the order of the checks and the running totals live in provero/audit.py.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from provero.act import KS2Line, ParsedKS2Act
from provero.estimate import EstimateItem
from provero.figures import (
    HALF_KOPECK,
    KOPECK,
    LINE_ARITHMETIC_TOLERANCE_RUB,
    ZERO,
    ZERO_RUB,
    price_gap,
)
from provero.grades import billed_grade, grade_above, grade_key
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

# Lines of an act may each be off by a rounding of the kopeck; together, by no more than this.
ACT_DRIFT_TOLERANCE_RUB = Decimal("1.00")
# The VAT row of an act is one rounded product; a contractor may also add up rounded lines.
VAT_TOLERANCE_RUB = Decimal("1.00")
# 425-FZ: works accepted from this day bear VAT at 22 %; earlier works and corrections of them, 20 %.
VAT_22_FROM = date(2026, 1, 1)
_GENERAL_VAT_RATES = (Decimal("20"), Decimal("22"))


class Breach(NamedTuple):
    """What a rule found: its finding type, the words for the report and the money.

    `reserve` marks money that is an estimate of a risk and not a proven overpayment.
    """

    finding_type: str
    detail: str
    rub: Decimal = ZERO_RUB
    reserve: bool = False


def shown(volume: Decimal) -> str:
    """A volume in a message: no exponent, no trailing zeros."""
    return format(volume.normalize(), "f")


def to_kopeck(rub: Decimal) -> Decimal:
    return rub.quantize(KOPECK)


# --- a line of any act ------------------------------------------------------------------------------


def line_arithmetic(line: KS2Line, expected: Decimal) -> Breach | None:
    """R-05: the line's total is its quantity times its price, to two kopecks."""
    if (line.claimed_total - expected).copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB:
        return None
    return Breach(
        "ARITHMETIC_MISMATCH",
        f"Claimed total {line.claimed_total} != qty*price {expected}",
        max(line.claimed_total - expected, ZERO_RUB),
    )


def units_do_not_convert(line: KS2Line, item: EstimateItem) -> Breach:
    """R-03: the act measures the work by another quantity than the estimate."""
    return Breach(
        "UNIT_MISMATCH",
        f"Incompatible or invalid units: billed {line.unit!r} vs approved {item.unit!r}",
        max(line.claimed_total, ZERO_RUB),
    )


def units_out_of_range(line: KS2Line, item: EstimateItem) -> Breach:
    """R-03: each figure is in range in the act's unit, not in the estimate's."""
    return Breach(
        "UNIT_MISMATCH",
        f"Line out of range in approved units: billed {line.unit!r} vs approved {item.unit!r}",
        max(line.claimed_total, ZERO_RUB),
    )


def other_grade(line: KS2Line, item: EstimateItem) -> str | None:
    """The grade the line states when it is not the approved one, else None."""
    if not item.material_grade:
        return None
    stated = billed_grade(line, item.material_grade)
    return stated if stated is not None and grade_key(stated) != grade_key(item.material_grade) else None


# --- a line of an ordinary act ----------------------------------------------------------------------


def grade_changed(line: KS2Line, item: EstimateItem, volume: Decimal, risk_ratio: Decimal) -> Breach | None:
    """R-04: another grade than the approved one, with a reserve; R-19: a better one, without money.

    A better grade of the same kind at the estimate's price costs the customer nothing, but it is not
    what the design says: the designer agrees to the change before payment.
    """
    stated = other_grade(line, item)
    if stated is None:
        return None
    if grade_above(stated, item.material_grade):
        return Breach(
            "GRADE_ABOVE_ESTIMATE",
            f"Material grade above the estimate: billed {stated!r} vs approved .gge "
            f"{item.material_grade!r} (no overpayment; the designer approves the change)",
        )
    return Breach(
        "MATERIAL_SUBSTITUTION",
        f"Material grade substituted: billed {stated!r} vs approved .gge {item.material_grade!r} "
        f"(estimated {int(risk_ratio * 100)}% risk reserve)",
        to_kopeck(volume * item.unit_price * risk_ratio),
        reserve=True,
    )


def price_above(price: Decimal, item: EstimateItem, volume: Decimal, slack: Decimal) -> Breach | None:
    """R-02: the act's price, in the estimate's unit, is not above the approved one."""
    gap = price_gap(price, item.unit_price, volume, slack)
    if gap <= ZERO:
        return None
    return Breach(
        "PRICE_OVERCHARGE",
        f"Scaled unit price {to_kopeck(price)} / {item.unit} "
        f"exceeds approved estimate {item.unit_price} / {item.unit}",
        gap,
    )


def volume_above(item: EstimateItem, before: Decimal, after: Decimal) -> Breach | None:
    """R-01: the volume billed so far, the journal included, stays within the approved one.

    Only what this line adds above the limit is its own: the volume over it before the line belongs
    to the lines that brought it.
    """
    if after <= item.approved_qty:
        return None
    excess = after - max(before, item.approved_qty)
    if excess <= ZERO:
        return None
    return Breach(
        "DOUBLE_BILLING",
        f"Cumulative billed {shown(after)} {item.unit} exceeds approved "
        f"estimate limit {shown(item.approved_qty)} {item.unit} by +{shown(excess)}",
        to_kopeck(excess * item.unit_price),
    )


# --- a line of a correction (storno) ----------------------------------------------------------------


def correction_price(
    act: ParsedKS2Act,
    item: EstimateItem,
    price: Decimal,
    paid_price: Decimal | None,
    volume: Decimal,
    slack: Decimal,
) -> Breach | None:
    """R-14: the volume goes back at the price it was paid by.

    The act of this package that the correction names knows that price (`paid_price`); for an act of
    an earlier package it is None and the estimate's price stands.
    """
    reference = item.unit_price if paid_price is None else paid_price
    gap = price_gap(price, reference, volume, slack).copy_abs()
    if not gap:
        return None
    source = (
        f"approved estimate price {item.unit_price} / {item.unit}"
        if paid_price is None
        else f"price {to_kopeck(paid_price)} / {item.unit} of act {act.ref_act_id!r}"
    )
    return Breach(
        "STORNO_PRICE_MISMATCH",
        f"Storno price {to_kopeck(price)} / {item.unit} does not match {source} (price arbitrage blocked)",
        gap,
    )


def correction_grade(line: KS2Line, item: EstimateItem) -> Breach | None:
    """R-15: a correction returns the material the estimate names."""
    stated = other_grade(line, item)
    if stated is None:
        return None
    return Breach(
        "STORNO_MATERIAL_MISMATCH",
        f"Storno material grade {stated!r} does not match approved {item.material_grade!r}",
    )


def correction_within_its_act(
    act: ParsedKS2Act, item: EstimateItem, billed: Decimal, returned: Decimal
) -> Breach | None:
    """R-20: a correction reverses only what the act it names has billed.

    A position the act did not bill, or more of it, is another act's volume, and reversing it at this
    act's rate moves money between VAT rates (a 2025 act at 20 % against works billed in 2026 at 22 %).
    """
    if returned <= billed:
        return None
    return Breach(
        "STORNO_EXCEEDS_REF_ACT",
        f"Storno reverses {shown(returned)} {item.unit} of position {item.key!r}, act {act.ref_act_id!r} "
        f"billed {shown(billed)} {item.unit}",
    )


def correction_within_volume(
    act: ParsedKS2Act, item: EstimateItem, volume: Decimal, before: Decimal
) -> Breach | None:
    """R-13: a correction cannot take back more than was ever billed."""
    if before + volume >= ZERO:
        return None
    return Breach(
        "EXCESSIVE_STORNO",
        f"Storno adjustment {volume} {item.unit} (ref {act.ref_act_id}) "
        f"exceeds previously billed cumulative {before} {item.unit}",
    )


# --- the KS-6a journal ------------------------------------------------------------------------------


def journal_volume_unplaced(
    item: EstimateItem, same_code: Iterable[EstimateItem], unplaced: Decimal
) -> Breach | None:
    """R-21: every volume the journal states for a billed code belongs to a position of the estimate.

    Volume no position takes would be missing from the running total, and work already paid for could
    be billed again unseen.
    """
    if unplaced <= ZERO:
        return None
    return Breach(
        "KS6A_UNPLACED_VOLUME",
        f"KS-6a volume {shown(unplaced)} of work code {item.code!r} matches no estimate position "
        f"of that code ({listed(other.key for other in same_code)})",
    )


def journal_volume_nameless(nameless: Decimal) -> Breach | None:
    """R-21 for journal rows without a rate code that no position takes."""
    if nameless <= ZERO:
        return None
    return Breach(
        "KS6A_UNPLACED_VOLUME",
        f"KS-6a volume {shown(nameless)} of rows without a rate code matches no estimate position",
    )


# --- the sums of an act -----------------------------------------------------------------------------


def vat_rate_on(estimate_rate: Decimal | None, act_date: date | None) -> Decimal | None:
    """The VAT rate an act is checked at.

    An estimate at the general rate (20 or 22 %) was priced before or after 425-FZ; what counts is
    when the works were accepted: 22 % from 1 January 2026, 20 % before. Without a date, and for
    a reduced or zero rate, the estimate's rate stands.
    """
    if estimate_rate is None or act_date is None or estimate_rate not in _GENERAL_VAT_RATES:
        return estimate_rate
    return Decimal("22") if act_date >= VAT_22_FROM else Decimal("20")


def vat_of(base: Decimal, rate: Decimal) -> Decimal:
    return to_kopeck(base * rate / Decimal("100"))


def act_drift(claimed: Decimal, expected: Decimal) -> Breach | None:
    """R-06: kopecks added line by line, each within its tolerance, do not grow into a sum."""
    drift = (claimed - expected).copy_abs()
    if drift <= ACT_DRIFT_TOLERANCE_RUB:
        return None
    return Breach(
        "ACT_ARITHMETIC_DRIFT",
        f"Cumulative act arithmetic drift {drift} RUB exceeds {ACT_DRIFT_TOLERANCE_RUB} RUB "
        f"(claimed {claimed} vs expected {expected})",
        max(claimed - expected, ZERO_RUB),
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
        max(declared - expected, ZERO_RUB),
    )


def act_total(printed: Decimal, claimed: Decimal, lines: int) -> Breach | None:
    """R-07: «Итого» is the sum of the lines. Each line is kept to the kopeck, so the sum may differ
    by half a kopeck of rounding a line."""
    if (printed - claimed).copy_abs() <= max(LINE_ARITHMETIC_TOLERANCE_RUB, HALF_KOPECK * lines):
        return None
    return Breach(
        "ACT_TOTAL_MISMATCH",
        f"Act total {printed} RUB != sum of its lines {claimed} RUB",
        max(printed - claimed, ZERO_RUB),
    )


def act_gross(printed: Decimal, expected: Iterable[Decimal]) -> Breach | None:
    """R-07: «Всего по акту» is one of the sums the act's own rows give."""
    sums = list(expected)
    if any((printed - s).copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB for s in sums):
        return None
    return Breach(
        "ACT_TOTAL_MISMATCH",
        f"Act total with VAT {printed} RUB != {' or '.join(str(s) for s in sums)} RUB",
        max(printed - max(sums), ZERO_RUB),
    )
