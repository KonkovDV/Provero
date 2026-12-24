"""Which act of a package comes first. What the acts say of themselves decides, never the order of files.

When the approved volume runs out within a package, the act that comes last goes above it, and the
refusal is addressed to that act. Two archives with the same acts must not name two different ones.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from datetime import date

from provero.act import ParsedKS2Act
from provero.keys import act_key, code_key, position_key

# An act of a package: its place among the files from 1, its text, and what parsing gave: the act or
# the error that stopped it.
ActEntry = tuple[int, str, ParsedKS2Act | Exception]
_ReadEntry = tuple[int, str, ParsedKS2Act]
_DIGITS = re.compile(r"(\d+)")


def under_check(acts: Iterable[ParsedKS2Act], accepted: Collection[str] = ()) -> list[ParsedKS2Act]:
    """The acts of a package that bill new work: neither a correction nor an act accepted before."""
    known = set(map(act_key, accepted))
    return [act for act in acts if not act.is_storno and act_key(act.act_id) not in known]


def first_to_begin(acts: Iterable[ParsedKS2Act]) -> ParsedKS2Act | None:
    """The act whose works may have begun first; None when no act tells a day."""
    dated = [act for act in acts if act.works_since]
    return min(dated, key=lambda act: (act.works_since or date.max, number_order(act.act_id)), default=None)


def number_order(act_id: str) -> list[object]:
    """The place of an act number among others, as a person counts them: «КС2-9» before «КС2-10»."""
    parts = _DIGITS.split(act_key(act_id))
    # Every other part is a run of digits: without leading zeros, the longer one is the larger.
    return [(len(p.lstrip("0")), p.lstrip("0")) if i % 2 else p for i, p in enumerate(parts)]


def _event_key(entry: _ReadEntry) -> tuple[object, ...]:
    """The place of an act among the others, worked out from what it says and nothing else: its day,
    then its number. Two acts with one number and one day are told apart by the works and volumes they
    bill and then by their money, the cheaper first: an anonymized copy keeps both. At last by the text."""
    _, text, act = entry
    works = [
        (code_key(line.code), position_key(line.estimate_position), line.billed_qty) for line in act.lines
    ]
    money = [(line.claimed_total, line.unit_price) for line in act.lines]
    return act.act_date is None, act.act_date or date.max, number_order(act.act_id), works, money, text


def in_order_of_events(entries: list[ActEntry]) -> list[ActEntry]:
    """The acts of a package by their dates, a correction never before the act it corrects.

    An act without a date goes after the dated ones, by its number: a primary document has to bear a
    date, so the question is to the act that does not. Where another date could turn it to another act,
    the answer says so (NO_ACT_DATE, provero/audit.py). A file that is no act stands last.
    """
    acts = [(place, text, act) for place, text, act in entries if isinstance(act, ParsedKS2Act)]
    unread = [entry for entry in entries if not isinstance(entry[2], ParsedKS2Act)]
    return [*_corrections_after_their_acts(sorted(acts, key=_event_key)), *unread]


def _corrections_after_their_acts(acts: list[_ReadEntry]) -> list[_ReadEntry]:
    """The acts in the order given, except that a correction whose act comes later in the package
    moves to just after that act: met before it, the correction would name an unknown act (R-12)."""
    ordinary: dict[str, int] = {}
    for i, (_, _, act) in enumerate(acts):
        if not act.is_storno:
            ordinary.setdefault(act_key(act.act_id), i)

    def place(i: int) -> tuple[int, bool, int]:
        act = acts[i][2]
        corrected = ordinary.get(act_key(act.ref_act_id), i) if act.is_storno else i
        return max(i, corrected), corrected > i, i

    return [acts[i] for i in sorted(range(len(acts)), key=place)]
