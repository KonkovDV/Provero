"""The KS-6a journal: the volume every estimate position had before this package."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from provero.estimate import EstimateItem
from provero.figures import ZERO
from provero.keys import code_key, is_rate_code, position_key
from provero.linking import EstimateIndex


@dataclass(frozen=True)
class Ks6aJournal:
    """The KS-6a journal as the check reads it: volumes accepted before this package.

    A key of the journal is «[section::]code[#position number]». `by_code` holds, for each rate code
    of the estimate, what the journal states for a section and a position number, with "" where a key
    names none. `strangers` are the keys that name nothing in the estimate, as the journal writes them:
    their volume takes no part in the check, and the report names them. `nameless` is the volume of
    those of them that name no rate either («--», «дог. цена»).
    """

    by_code: dict[str, dict[tuple[str, str], Decimal]]
    strangers: tuple[str, ...] = ()
    nameless: Decimal = ZERO


def read_journal(volumes: Mapping[str, Decimal], index: EstimateIndex) -> Ks6aJournal:
    """Sort the journal's volumes by the estimate's rate codes.

    Two keys that name one place, «1::ГЭСН06-01-001-01» and «1::ГЭСН 06-01-001-01», are two entries of
    it, and their volumes add up: keeping only the last one would forget work already paid for.
    """
    by_code: dict[str, dict[tuple[str, str], Decimal]] = {}
    strangers: list[str] = []
    nameless = ZERO
    for raw_key, qty in volumes.items():
        section, _, tail = raw_key.rpartition("::")
        section, code, number = section.strip(), tail, ""
        if code_key(tail) not in index.by_code and "#" in tail:
            code, _, raw_number = tail.rpartition("#")
            number = position_key(raw_number)
        key = code_key(code)
        placed = key in index.by_code
        if not is_rate_code(code):
            # «--» or «дог. цена» names no rate: the estimate position number says whose volume it is.
            item = index.find(code, section, number)
            if item is not None:
                key, section = code_key(item.code), item.section
            placed = item is not None or (placed and not number)
            nameless += ZERO if placed else qty
        if not placed:
            strangers.append(raw_key)
            continue
        places = by_code.setdefault(key, {})
        places[(section, number)] = places.get((section, number), ZERO) + qty
    return Ks6aJournal(by_code, tuple(strangers), nameless)


def prior_volumes(
    items: list[EstimateItem], stated: Mapping[tuple[str, str], Decimal]
) -> tuple[dict[str, Decimal], Decimal]:
    """The volume every estimate position of one rate code had before this package, and the volume of
    that code no position takes (R-21).

    `items` are all positions with the code, `stated` what the journal says of it. A position takes
    the volume the journal gives its section; where the estimate has the code several times in that
    section, the volume of its own position numbers; a code in a single position takes everything
    said without a section. The journal may say more: a bare code while the estimate holds it in
    several places, or a section the estimate does not have. That volume would be left out of the
    check without a word, and work already paid for could be billed again unseen. The official KS-6a
    form writes positions, sections and their sums side by side, so a sum counts once, and only what
    exceeds the volume the positions take is unplaced.
    """
    sums: dict[str, Decimal] = {}  # section -> the volume stated for it, by itself or by its positions
    numbered: dict[str, Decimal] = {}
    for (section, number), qty in stated.items():
        if number:
            numbered[section] = numbered.get(section, ZERO) + qty
        else:
            sums[section] = qty
    for section, qty in numbered.items():
        sums[section] = max(sums.get(section, ZERO), qty)
    whole = sums.pop("", ZERO)
    total = max(whole, sum(sums.values(), ZERO))

    in_section = Counter(item.section for item in items)
    # A number two positions share says nothing about either.
    owners = Counter((item.section, n) for item in items for n in item.numbers)
    owners_anywhere = Counter(n for item in items for n in item.numbers)
    taken: dict[str, Decimal] = {}
    for item in items:
        if item.section and item.section in sums:
            if in_section[item.section] == 1:
                taken[item.key] = sums[item.section]
            else:
                own = (n for n in item.numbers if owners[(item.section, n)] == 1)
                taken[item.key] = sum((stated.get((item.section, n), ZERO) for n in own), ZERO)
        elif len(items) == 1 or (not item.section and in_section[""] == 1):
            taken[item.key] = whole
        else:
            own = (n for n in item.numbers if owners_anywhere[n] == 1)
            taken[item.key] = sum((stated.get(("", n), ZERO) for n in own), ZERO)
    return taken, max(total - sum(taken.values(), ZERO), ZERO)
