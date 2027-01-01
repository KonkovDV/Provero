"""Exact figures: how a number of a document is read, and how far two numbers may stand apart.

Money and volumes are Decimal from the first character of a file to the verdict. A figure has at most
MAX_DIGITS digits and a unit's multiplier fewer still, so every sum and product of the check fits
PRECISION digits and is exact. Only a division and the rounding to a kopeck round, once each, and the
answer does not depend on the decimal settings of the program that calls the check (`exact`).

Every tolerance the check allows is a constant of this module, and docs/RULES.md states the same numbers.
"""

from __future__ import annotations

import decimal
import functools
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import ParamSpec, TypeVar

_P = ParamSpec("_P")
_R = TypeVar("_R")

# No act, estimate or journal holds a figure of ten trillion. A bigger one, or an exponent that
# would overflow the arithmetic, is an input error, not a crash.
MAX_FIGURE = Decimal("1e13")
_NEG_MAX_FIGURE = -MAX_FIGURE
# 1C keeps a number in 38 digits at most, Excel in 17.
MAX_DIGITS = 40
# The longest product of the check is a price times two unit multipliers times a quantity, added up
# over the lines of a package: far below this many digits.
PRECISION = 200

# A line's total may differ from quantity x price (rounded to the kopeck) by this much.
LINE_ARITHMETIC_TOLERANCE_RUB = Decimal("0.02")
# Prices in an act and in an estimate are kept to the kopeck. A price may exceed the estimate's by
# one kopeck of each side's rounding, each in its own unit, and no more: a share of a percent
# allowed on every line would let a contractor add it to every line and still be paid.
PRICE_ROUNDING_RUB = Decimal("0.01")
# Lines of an act may each be off by a rounding of the kopeck; together, by no more than this.
ACT_DRIFT_TOLERANCE_RUB = Decimal("1.00")
# The VAT row of an act is one rounded product; a contractor may also add up rounded lines.
VAT_TOLERANCE_RUB = Decimal("1.00")

# Decimal constants of the hot loops: a Decimal is immutable, and building one from text each time
# costs more than the arithmetic it takes part in.
ZERO = Decimal("0")
ZERO_RUB = Decimal("0.00")
KOPECK = Decimal("0.01")
HALF_KOPECK = Decimal("0.005")

_EXACT = decimal.Context(
    prec=PRECISION,
    rounding=decimal.ROUND_HALF_EVEN,
    traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow],
)
# Quotients of an estimate's own figures (a price out of a total and a volume, an index) and volumes
# shown in a message: enough digits for a reader, the same on every machine.
_TWENTY_EIGHT = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_EVEN)


def exact(fn: Callable[_P, _R]) -> Callable[_P, _R]:
    """Run a function of the core in the core's own decimal context, whatever the caller has set."""

    @functools.wraps(fn)
    def run(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with decimal.localcontext(_EXACT):
            return fn(*args, **kwargs)

    return run


def read_figure(
    raw: str | Decimal | int | float | None,
    field_name: str,
    *,
    allow_negative: bool = False,
) -> Decimal:
    """A number of a document, or the input error that names its field."""
    if raw is None:
        raise ValueError(f"Missing decimal value for {field_name}")
    short = False
    if type(raw) is str:
        cleaned = raw.strip()
        if not cleaned:
            raise ValueError(f"Missing decimal value for {field_name}")
        if "," in cleaned:
            cleaned = cleaned.replace(",", ".")
        if " " in cleaned:
            cleaned = cleaned.replace(" ", "")
        if "\u00a0" in cleaned:
            cleaned = cleaned.replace("\u00a0", "")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value for {field_name}: {raw!r}") from exc
        # Most figures are short plain text: their digits need no second look.
        short = len(cleaned) <= MAX_DIGITS and "e" not in cleaned and "E" not in cleaned
    elif isinstance(raw, Decimal):
        val = raw
    else:
        text = str(raw).strip()
        if not text:
            raise ValueError(f"Missing decimal value for {field_name}")
        cleaned = text.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value for {field_name}: {str(raw)!r}") from exc
        # Most figures are short plain text: their digits need no second look.
        short = len(cleaned) <= MAX_DIGITS and "e" not in cleaned and "E" not in cleaned
    if not val.is_finite():
        raise ValueError(f"Non-finite decimal value for {field_name}: {str(raw)!r}")
    if val >= MAX_FIGURE or val <= _NEG_MAX_FIGURE:
        raise ValueError(f"Value out of range for {field_name}: {str(raw)!r}")
    if not allow_negative and val < ZERO:
        raise ValueError(f"Negative value disallowed for {field_name}: {val}")
    if not short:
        _, digits, exponent = val.as_tuple()
        if len(digits) > MAX_DIGITS or (isinstance(exponent, int) and exponent < -MAX_DIGITS):
            raise ValueError(f"More than {MAX_DIGITS} digits in {field_name}")
    return val


def figure_or_none(text: str) -> Decimal | None:
    """The number a text is, be it below zero; None for any other text and for a number the check
    refuses."""
    try:
        return read_figure(text, "", allow_negative=True)
    except ValueError:
        return None


def read_index(raw: str | None, field_name: str, default: Decimal) -> Decimal:
    if raw is None:
        return default
    val = read_figure(raw, field_name)
    if val <= ZERO:
        raise ValueError(f"Price index must be strictly positive for {field_name}, got {val}")
    return val


def to_kopeck(rub: Decimal) -> Decimal:
    return rub.quantize(KOPECK)


def quotient(total: Decimal, qty: Decimal, where: str) -> Decimal:
    """total / qty to 28 digits, or the input error of a figure that no estimate holds."""
    try:
        result = _TWENTY_EIGHT.divide(total, qty)
    except ArithmeticError:  # a divisor so small that the result overflows
        result = MAX_FIGURE
    if result >= MAX_FIGURE:
        raise ValueError(f"Value out of range for {where}: {total} / {qty}")
    return result


def shown(volume: Decimal, unit_size: Decimal = Decimal("1")) -> str:
    """A volume for a message, in units of `unit_size`: no exponent, no trailing zeros."""
    return format(_TWENTY_EIGHT.divide(volume, unit_size).normalize(_TWENTY_EIGHT), "f")


def amount(number: str, unit: str) -> str:
    """A number with its unit. «6 100 м3» would read as six thousand one hundred: a unit that begins
    with a multiplier is set off by a sign, «6 × 100 м3»."""
    return f"{number} × {unit}" if unit[:1].isdigit() else f"{number} {unit}".rstrip()
