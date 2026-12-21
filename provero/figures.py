"""Exact figures: how a number of a document is read, and how far two numbers may stand apart.

Money and volumes are Decimal from the first character of a file to the verdict. Every tolerance the
check allows is a constant or a formula of this module, and docs/RULES.md states the same numbers.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

# No act, estimate or journal holds a figure of ten trillion. A bigger one, or an exponent that
# would overflow the arithmetic, is an input error, not a crash.
MAX_FIGURE = Decimal("1e13")
# A line's total may differ from quantity x price (rounded to the kopeck) by this much.
LINE_ARITHMETIC_TOLERANCE_RUB = Decimal("0.02")
# Prices in an act and in an estimate are kept to the kopeck. A price may exceed the estimate's by
# one kopeck of each side's rounding, carried into estimate units, and no more: a share of a
# percent allowed on every line would let a contractor add it to every line and still be paid.
PRICE_ROUNDING_RUB = Decimal("0.01")
# Decimal constants of the hot loops: a Decimal is immutable, and building one from text each time
# costs more than the arithmetic it takes part in. Each keeps the exponent of the literal it replaces.
ZERO = Decimal("0")
ZERO_RUB = Decimal("0.00")
KOPECK = Decimal("0.01")
HALF_KOPECK = Decimal("0.005")


def read_figure(
    raw: str | Decimal | int | float | None,
    field_name: str,
    *,
    allow_negative: bool = False,
) -> Decimal:
    if raw is None:
        raise ValueError(f"Missing decimal value for {field_name}")
    if isinstance(raw, Decimal):
        val = raw
    else:
        text = str(raw).strip()
        if not text:
            raise ValueError(f"Missing decimal value for {field_name}")
        cleaned = text.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value for {field_name}: {raw!r}") from exc
    if not val.is_finite():
        raise ValueError(f"Non-finite decimal value for {field_name}: {raw!r}")
    if val.copy_abs() >= MAX_FIGURE:
        raise ValueError(f"Value out of range for {field_name}: {raw!r}")
    if not allow_negative and val < ZERO:
        raise ValueError(f"Negative value disallowed for {field_name}: {val}")
    return val


def read_index(raw: str | None, field_name: str, default: Decimal) -> Decimal:
    if raw is None:
        return default
    val = read_figure(raw, field_name)
    if val <= Decimal("0"):
        raise ValueError(f"Price index must be strictly positive for {field_name}, got {val}")
    return val


def quotient(total: Decimal, qty: Decimal, where: str) -> Decimal:
    """total / qty, or the input error of a figure that no estimate holds."""
    try:
        result = total / qty
    except ArithmeticError:  # a divisor so small that the result overflows
        result = MAX_FIGURE
    if result >= MAX_FIGURE:
        raise ValueError(f"Value out of range for {where}: {total} / {qty}")
    return result


def price_rounding_slack(scale: Decimal) -> Decimal:
    """How far a price, in estimate units, may exceed the estimate's price: a kopeck of the
    estimate's rounding plus a kopeck of the act's, carried into estimate units (an act priced
    per kilogram against an estimate per tonne may round by up to ten roubles a tonne)."""
    return PRICE_ROUNDING_RUB + PRICE_ROUNDING_RUB / scale


def price_gap(price: Decimal, reference: Decimal, qty: Decimal, slack: Decimal) -> Decimal:
    """What `qty` at `price` costs above the same quantity at `reference`; zero while it is rounding.

    Rounding is a kopeck of each side a unit (`slack`), or two kopecks on the whole line. The second
    counts for a small volume of a dear rate: the price of 0,0523 of «100 м3» in an official estimate
    is its total, kept to the kopeck, divided by the volume, and may miss the true price by ten kopecks.
    """
    gap = (price - reference) * qty
    if (price - reference).copy_abs() <= slack or gap.copy_abs() <= LINE_ARITHMETIC_TOLERANCE_RUB:
        return ZERO_RUB
    return gap.quantize(KOPECK)
