"""«Проверо.Жребий»: which volumes are measured on site, drawn so that overstating them never pays.

The check of `provero/audit.py` proves that an act agrees with the estimate and the journal. That the
works are built still rests on the contractor's word, and a document or a photo that looks right costs
nothing any more. So a few positions are measured and chance picks them: a position with u roubles on
the word is drawn with the chance u / (u + F). A position found overstated has everything billed so far
measured, and the acts that follow too. Then, whatever the contractor does and whatever he has seen,
less than F slips by unnoticed on average, over the whole contract and not in every act; and when a
find costs him F or more, he gains nothing by overstating (theorems 11-13 of docs/FORMAL_MODEL.md).

Nobody controls the draw and everybody can repeat it. `make_list` states the positions, the money on
the word and F on the day the act is handed in, and seals them with a SHA-256 the other side receives.
`draw` takes the first official exchange rates the Bank of Russia sets after that day: together with the
SHA-256 they decide who is drawn. Every number of it is whole and below 10^28, so 1C counts the same
(integrations/1c/provero_lot.bsl), and `provero/notary.py` repeats the draw by code of its own.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, NamedTuple

from provero import __version__
from provero.act import parse_act_date
from provero.audit import audit_construction_package
from provero.estimate import parse_estimate_full
from provero.figures import ZERO, exact, read_figure
from provero.journal import Journal, Ks6aJournal, checked_journal, read_journal
from provero.linking import EstimateIndex, listed, shortened
from provero.notary import LOT_FORMAT, verify_lot_independently
from provero.strict_json import MAX_JSON_BYTES, canonical_jcs_bytes, loads_strict
from provero.strict_xml import attribute, child_text, local_tag, parse_xml, tag_key
from provero.unit_normalizer import parse_unit

WHOLE = 10**12  # a chance of 1: chances are whole numbers of these parts
COIN_DIGITS = 12  # hex digits of a SHA-256 that one coin takes, 48 bits
CURRENCIES = ("USD", "EUR", "CNY")
# 10^14 roubles: a product of a sum and WHOLE stays within the 28 digits that 1C counts exactly.
MOST_KOPECKS = 10**16
# The longest pause between two official rates is the New Year's, under two weeks.
LONGEST_WAIT = timedelta(days=31)

# A coin: the number of the position that enters a match, and true with the chance k / n.
Coin = Callable[[int, int, int], bool]


class Rates(NamedTuple):
    """Official rates of the Bank of Russia: the day they are in force from and roubles for one unit."""

    day: date
    rub: dict[str, str]


# --- the mathematics ----------------------------------------------------------------------------------------


def chance(kopecks: int, limit: int) -> int:
    """u / (u + F) in parts of WHOLE, rounded up: no smaller chance keeps a contractor from gaining by
    this position alone (theorem 12)."""
    return -(-kopecks * WHOLE // (kopecks + limit))


def tournament(chances: Sequence[int], coin: Coin) -> list[int]:
    """The positions drawn, by their numbers from 1.

    At most one chance stays open, and the next position plays against it. When the two add up to 1 or
    less, one takes the sum and the other is out; when they add up to more, one is drawn and the other
    keeps the rest. No match changes anyone's chance on average, and a set of positions slips by no
    oftener than if each had been drawn apart (theorem 13).
    """
    drawn: list[int] = []
    holder, held = 0, 0
    for number, entering in enumerate(chances, start=1):
        if not entering:
            continue
        both = held + entering
        if both <= WHOLE:
            if not coin(number, held, both):
                holder = number
            held = both
            continue
        if coin(number, WHOLE - entering, 2 * WHOLE - both):
            drawn.append(holder)
            holder = number
        else:
            drawn.append(number)
        held = both - WHOLE
    if held and coin(len(chances) + 1, held, WHOLE):
        drawn.append(holder)
    return sorted(drawn)


def limit_for(kopecks: Sequence[int], measurements: int) -> int:
    """The smallest F in whole roubles, returned in kopecks, that takes no more than so many
    measurements on average. Their mean number is less than all the money divided by F."""
    low, high = 1, sum(kopecks) // 100 + 1
    while low < high:
        middle = (low + high) // 2
        if sum(chance(u, 100 * middle) for u in kopecks) <= measurements * WHOLE:
            high = middle
        else:
            low = middle + 1
    return 100 * low


# --- the list -----------------------------------------------------------------------------------------------


@exact
def make_list(
    gge_xml: str,
    ks2_acts_xml: list[str],
    journal: Journal | None,
    *,
    registered: date,
    limit_rub: Decimal | None = None,
    measurements: int | None = None,
    after: Mapping[str, Any] | None = None,
    prior_accepted: bool = False,
    **check: Any,
) -> dict[str, Any]:
    """The positions of acts that are fine to pay, with the money each leaves on the contractor's word.

    Every rouble goes through one lot. What stands on the word is the volume billed since the start of
    the works, by the journal and the acts, less the volume an earlier lot of the contract (`after`) has
    covered. With `prior_accepted` the customer takes the volumes of the journal as they are, and only
    the new ones are drawn. F is stated (`limit_rub`) or worked out of the `measurements` the customer
    is ready to make on average. `check` holds the other options of `audit_construction_package`.
    """
    if journal is None:
        raise ValueError("A lot needs the KS-6a journal: --ks6a, or --no-prior-acts when nothing was billed")
    if after is not None and prior_accepted:
        raise ValueError("--after and --prior-accepted exclude each other")
    result = audit_construction_package(gge_xml, ks2_acts_xml, journal, **check)
    if result.verdict != "VERIFIED":
        raise ValueError(
            f"The check found {len(result.findings)} discrepancies: a lot is for acts fine to pay"
        )
    items = parse_estimate_full(gge_xml).items
    ledger = read_journal(checked_journal(journal), EstimateIndex(items))
    if not prior_accepted:
        _all_placed(ledger)
    earlier = {} if after is None else _covered_by(after, result.object_id)

    rows, stakes = [], []
    for item in items.values():
        total = result.volumes.get(item.key, ZERO)
        if total <= ZERO:
            continue
        unit, name = parse_unit(item.unit), shortened(item.name)
        # After a new edition of the estimate a key may stand for another work: its volume is on the word.
        before = ledger.volumes if prior_accepted else earlier.get((name, unit.base_unit), {})
        on_word = max(total - before.get(item.key, ZERO), ZERO)
        worth = Fraction(on_word) * Fraction(item.unit_price) * 100 / Fraction(unit.scale_to_base)
        stakes.append(-(-worth.numerator // worth.denominator))
        rows.append(
            {
                "КодСметы": item.key,
                "НомерПоСмете": item.position,
                "Наименование": name,
                "Единица": unit.base_unit,
                "ОбъемСНачала": _plain(total),
                "ОбъемНаСлове": _plain(on_word),
                "СуммаНаСловеРуб": _roubles(stakes[-1]),
            }
        )
    if not any(stakes):
        raise ValueError("The acts leave no new money on the contractor's word: there is nothing to draw")
    if sum(stakes) >= MOST_KOPECKS:
        raise ValueError("More than 100 trillion roubles on the contractor's word: check the estimate")
    return _sealed(
        {
            "ИдентификаторОбъекта": result.object_id,
            "КонтрольнаяСуммаСметыSHA256": result.estimate_sha256,
            "Акты": [
                {
                    "НомерАкта": act["act_id"],
                    "ДатаАкта": act["act_date"],
                    "КонтрольнаяСуммаАктаSHA256": act["sha256"],
                }
                for act in result.checked_acts
            ],
            "ДатаРегистрации": registered.isoformat(),
            "ПределПотерьРуб": _roubles(_limit(stakes, limit_rub, measurements)),
            "ИтогоНаСловеРуб": _roubles(sum(stakes)),
            "ОтпечатокПрошлогоСписка": "" if after is None else after["ОтпечатокСпискаSHA256"],
            "ПрошлыеОбъемыПриняты": prior_accepted,
            "СтрокиЖурналаВнеСметы": list(result.ks6a_not_in_estimate),
            "Позиции": rows,
        }
    )


def _all_placed(ledger: Ks6aJournal) -> None:
    """A volume of the journal that names no position would leave its money out of the lot in silence."""
    placeless = [row for rows in (*ledger.unplaced.values(), *ledger.other_unit.values()) for row in rows]
    if names := dict.fromkeys(row.key or "--" for row in (*placeless, *ledger.nameless)):
        raise ValueError(f"KS-6a journal has volumes the lot cannot place in the estimate: {listed(names)}")


def _covered_by(after: Mapping[str, Any], object_id: str) -> dict[tuple[str, str], dict[str, Decimal]]:
    """The volumes an earlier lot of the contract, as `read_lot` gives it, has covered: by the name and
    the unit of a position, then by its key."""
    if "Жребий" not in after:
        raise ValueError("The earlier lot has not been drawn yet")
    earlier = after["Список"]
    if earlier["ИдентификаторОбъекта"] != object_id:
        raise ValueError(
            f"The earlier lot is of object {earlier['ИдентификаторОбъекта']!r}, not {object_id!r}"
        )
    covered: dict[tuple[str, str], dict[str, Decimal]] = {}
    for row in earlier["Позиции"]:
        of_name = covered.setdefault((row["Наименование"], row["Единица"]), {})
        of_name[row["КодСметы"]] = Decimal(row["ОбъемСНачала"])
    return covered


def _limit(stakes: Sequence[int], rub: Decimal | None, measurements: int | None) -> int:
    if (rub is None) == (measurements is None):
        raise ValueError("State one of the two: --loss-limit or --measurements")
    if measurements is not None:
        if measurements < 1:
            raise ValueError("--measurements must be a whole number from 1")
        return limit_for(stakes, measurements)
    kopecks = read_figure(rub, "--loss-limit") * 100
    if kopecks < 1 or kopecks != kopecks.to_integral_value():
        raise ValueError("--loss-limit must be a positive amount of roubles in whole kopecks")
    return int(kopecks)


def _sealed(the_list: dict[str, Any]) -> dict[str, Any]:
    lot = {
        "ФорматОбмена": LOT_FORMAT,
        "ВерсияПрограммы": __version__,
        "Список": the_list,
        "ОтпечатокСпискаSHA256": fingerprint(the_list),
    }
    # In the file it stands with spaces, and a file the program itself refuses to read back is no use.
    if 2 * len(canonical_jcs_bytes(lot)) > MAX_JSON_BYTES:
        raise ValueError("The list of the lot is larger than the 8 MiB the program reads back")
    return lot


def fingerprint(the_list: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON (RFC 8785): the spaces and the order of fields in a file do not
    matter."""
    return hashlib.sha256(canonical_jcs_bytes(the_list)).hexdigest()


def _plain(volume: Decimal) -> str:
    return format(volume.normalize(), "f")


def _roubles(kopecks: int) -> str:
    return f"{kopecks // 100}.{kopecks % 100:02d}"


def _kopecks(roubles: str) -> int:
    return int(roubles.replace(".", ""))


# --- the draw -----------------------------------------------------------------------------------------------


def read_lot(text: str | bytes) -> dict[str, Any]:
    """A lot out of its file: the format, the fields and the SHA-256 in order, or an input error. The
    file may come from the other side, so nothing in it is taken for granted."""
    lot = loads_strict(text)
    if not isinstance(lot, dict) or lot.get("ФорматОбмена") != LOT_FORMAT:
        raise ValueError(f"The file is not a lot ({LOT_FORMAT})")
    if (answer := verify_lot_independently(text)).violations:
        raise ValueError(f"The lot does not pass its own check: {answer.violations[0]}")
    return lot


def chances_of(the_list: Mapping[str, Any]) -> list[int]:
    """The chance of every position of a list, in parts of WHOLE."""
    limit = _kopecks(the_list["ПределПотерьРуб"])
    return [chance(_kopecks(row["СуммаНаСловеРуб"]), limit) for row in the_list["Позиции"]]


def draw(lot: Mapping[str, Any], rates: Rates) -> dict[str, Any]:
    """A lot, as `make_list` or `read_lot` gives it, with its draw: the numbers of the positions to
    measure and the rates that chose them."""
    if "Жребий" in lot:
        raise ValueError("The lot has been drawn already: verify-lot checks it")
    registered = date.fromisoformat(lot["Список"]["ДатаРегистрации"])
    # A rate is in force from the calendar day after it is set: these ones were set after `registered`.
    wait = (rates.day - registered).days
    if wait < 2:
        if (date.max - registered).days < 2:
            raise ValueError(
                f"The rates in force from {rates.day} may have been known on {registered}, the day of the list"
            )
        earliest = registered + timedelta(days=2)
        raise ValueError(
            f"The rates in force from {rates.day} may have been known on {registered}, the day of the list: "
            f"the lot takes the first ones in force from {earliest} or later"
        )
    if wait > LONGEST_WAIT.days:
        earliest = registered + timedelta(days=2)
        raise ValueError(
            f"The rates in force from {rates.day} are too late for the list of {registered}: "
            f"the lot takes the first ones in force from {earliest} or later"
        )
    seed = ";".join(
        (lot["ОтпечатокСпискаSHA256"], rates.day.isoformat(), *(rates.rub[name] for name in CURRENCIES))
    )

    def coin(number: int, k: int, n: int) -> bool:
        toss = hashlib.sha256(f"{seed};{number}".encode()).hexdigest()[:COIN_DIGITS]
        return int(toss, 16) * n < k * 16**COIN_DIGITS

    # The days the Bank of Russia might have set rates on: a reader sees that none were passed over.
    waited = [registered + timedelta(days=n) for n in range(1, (rates.day - registered).days - 1)]
    return {
        **lot,
        "Жребий": {
            "ДатаКурсов": rates.day.isoformat(),
            "КурсыРуб": {name: rates.rub[name] for name in CURRENCIES},
            "БудниБезКурсов": [day.isoformat() for day in waited if day.weekday() < 5],
            "ПозицииКОбмеру": tournament(chances_of(lot["Список"]), coin),
        },
    }


def _rate_text(value: Decimal, nominal: Decimal, name: str) -> str:
    """Rate of one unit as 1C and the notary write it: 4 to 12 decimal places, trailing zeros trimmed."""
    ratio = Fraction(value) / Fraction(nominal)
    scaled = ratio * WHOLE
    if scaled.denominator != 1 or ratio >= 10**9:
        raise ValueError(f"The rate of {name} is not an official rate")
    whole, frac = divmod(scaled.numerator, WHOLE)
    decimals = f"{frac:012d}".rstrip("0")
    return f"{whole}.{decimals.ljust(4, '0')}"


@exact
def read_rates(xml_text: str) -> Rates:
    """The rates of a day from the file the Bank of Russia publishes (XML_daily.asp)."""
    root = parse_xml(xml_text)
    if local_tag(root.tag) != "ValCurs":
        raise ValueError("The file is not the official rates of the Bank of Russia for a day (XML_daily.asp)")
    rub: dict[str, str] = {}
    for node in root:
        name = child_text(node, "CharCode") if tag_key(node.tag) == "valute" else None
        if name in CURRENCIES:
            if name in rub:
                raise ValueError(f"The file of rates names {name} more than once")
            value = read_figure(child_text(node, "Value"), f"{name} Value")
            nominal = read_figure(child_text(node, "Nominal"), f"{name} Nominal")
            if value <= ZERO or nominal <= ZERO:
                raise ValueError(f"The rate of {name} must be above zero")
            rub[name] = _rate_text(value, nominal, name)
    if missing := [name for name in CURRENCIES if name not in rub]:
        raise ValueError(f"The file of rates has no {', '.join(missing)}")
    return Rates(parse_act_date(attribute(root, "Date") or "", "ValCurs"), rub)
