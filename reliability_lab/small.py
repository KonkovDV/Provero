"""Every package of a small world, none left out.

The proofs of docs/FORMAL_MODEL.md are about formulas, and random packages (reliability_lab/packages.py)
show the code only a sample. A world here is finite: an estimate of one or two positions with a limit
of a unit or two, a few journals, and acts whose every line, date and reference is one of a few. The
core answers all packages of it, so in that world nothing is left to chance: every answer is the one of
the reference model, and it is the same in whatever order the files lie.

A slip of logic rarely needs more than this to show. A limit is passed by one unit, an act is dated or
not, a correction names an accepted act, an act of the package, one that is itself a correction, or an
act nobody has seen. Units, grades and VAT are arithmetic of one line, and the random packages see to
them.

    python -m reliability_lab.small              # packages of one and two acts: under a minute
    python -m reliability_lab.small --acts 3     # and of three: a few minutes on four processors
"""

from __future__ import annotations

import argparse
import itertools
import multiprocessing
import os
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.journal import Journal
from reliability_lab.oracle import disagreements
from reliability_lab.properties import (
    contract_violations,
    line_money_violations,
    wherever_the_files_stand,
)

RATE = "ГЭСН06-01-001-01"
ACCEPTED = "0"  # the number of the one act accepted before the package
UNSEEN = "9"  # and of an act nobody has seen
EARLY, LATE = "2025-12-30", "2026-01-15"


@dataclass(frozen=True)
class World:
    """What the documents of every package are made of."""

    name: str
    estimate: str
    journals: tuple[Journal | None, ...]
    lines: tuple[str, ...]  # what stands in an act, with «{sign}» before its volume and its sum
    dates: tuple[str, ...] = ("",)
    numbers: tuple[str, ...] = ()  # the acts take any of these, and by default their place
    acts: tuple[int, ...] = (1, 2)  # how many of them a package may have


def _positions(*positions: tuple[str, str, str]) -> str:
    items = "".join(
        f'<Section number="{section}"><Item code="{RATE}" unit="м3" qty="{qty}" unitPrice="{price}"/></Section>'
        for section, qty, price in positions
    )
    return f'<Estimate objectId="SMALL">{items}</Estimate>'


def _line(qty: int, price: int, section: str = "1", number: int = 1) -> str:
    return (
        f'<Line lineNo="{number}" section="{section}" code="{RATE}" unit="м3" qty="{{sign}}{qty}" '
        f'unitPrice="{price}.00" total="{{sign}}{qty * price}.00"/>'
    )


_ONE = tuple(_line(qty, price) for qty in (1, 2) for price in (100, 101))
_PLACE = f"1::{RATE}"
WORLDS = (
    # One position of two units: its volume over the journal and the acts, in every order of dates.
    World(
        "volume and dates",
        _positions(("1", "2", "100")),
        (None, {}, {_PLACE: Decimal(1)}, {_PLACE: Decimal(2)}),
        _ONE,
        dates=("", EARLY, LATE),
    ),
    # One rate in two sections at two prices; a line and the journal may name the section or not.
    World(
        "sections",
        _positions(("1", "2", "100"), ("2", "1", "200")),
        (None, {}, {_PLACE: Decimal(1)}, {RATE: Decimal(1)}),
        tuple(_line(qty, price, place) for place in ("1", "2", "") for qty in (1, 2) for price in (100, 200)),
    ),
    # Acts of two lines at two prices: what a correction gives back, and at which of them.
    World(
        "two lines",
        _positions(("1", "3", "100")),
        ({}, {_PLACE: Decimal(1)}),
        tuple(
            first + _line(qty, price, number=2)
            for first in _ONE
            for qty, price in itertools.product((1, 2), (100, 101))
        ),
    ),
    # Two acts under one number, which only the date or the content tells apart.
    World(
        "numbers",
        _positions(("1", "2", "100")),
        ({}, {_PLACE: Decimal(1)}),
        _ONE,
        dates=("", LATE),
        numbers=("1", "2", ACCEPTED),
    ),
    # A correction of a correction, two of one act, an act between them.
    World(
        "three acts",
        _positions(("1", "2", "100")),
        ({}, {_PLACE: Decimal(1)}),
        _ONE,
        dates=("", LATE),
        acts=(3,),
    ),
)


def _acts(world: World, place: int, count: int) -> Iterator[str]:
    """Every act that may stand at this place of a package of so many."""
    others = [str(n) for n in range(1, count + 1) if n != place]
    for number, day, lines in itertools.product(world.numbers or (str(place),), world.dates, world.lines):
        dated = f' date="{day}"' if day else ""
        yield f'<KS2Act actId="{number}"{dated}>{lines.format(sign="")}</KS2Act>'
        for named in (ACCEPTED, *others, UNSEEN):
            yield (
                f'<KS2Act actId="{number}" actType="STORNO" refActId="{named}"{dated}>'
                f"{lines.format(sign='-')}</KS2Act>"
            )


def packages(world: World, acts: int) -> Iterator[tuple[tuple[str, ...], Journal | None]]:
    """Every package of the world with this many acts."""
    for files in itertools.product(*(tuple(_acts(world, n, acts)) for n in range(1, acts + 1))):
        for journal in world.journals:
            yield files, journal


def _ask(world: World, files: Sequence[str], journal: Journal | None) -> ConstructionAuditResult:
    return audit_construction_package(world.estimate, list(files), journal, known_prior_act_ids={ACCEPTED})


def problems(world: World, files: Sequence[str], journal: Journal | None) -> tuple[str, list[str]]:
    """The verdict on a package, and what is wrong with the answer."""
    res = _ask(world, files, journal)
    found = contract_violations(res, res, len(files)) + line_money_violations(files, res)
    found += disagreements(world.estimate, files, res, journal, known_prior_act_ids={ACCEPTED})
    answer = wherever_the_files_stand(res)
    if any(
        wherever_the_files_stand(_ask(world, order, journal)) != answer
        for order in {*itertools.permutations(files)} - {tuple(files)}
    ):
        found.append("the files in another order give another answer")
    return res.verdict, found


def _check(job: tuple[int, int, int, int]) -> tuple[Counter[str], list[str]]:
    """One share of the packages of a world: how many of each verdict, and what is wrong in them."""
    which, acts, share, shares = job
    world = WORLDS[which]
    verdicts: Counter[str] = Counter()
    wrong: list[str] = []
    for files, journal in itertools.islice(packages(world, acts), share, None, shares):
        verdict, found = problems(world, files, journal)
        verdicts[verdict] += 1
        if found:
            wrong.append(f"{world.name}: {found[0]}; journal {journal}, acts {' '.join(files)}")
    return verdicts, wrong


def run_small_worlds(most: int = 2, processes: int | None = None) -> dict[str, Any]:
    """Every package of up to so many acts in every world."""
    processes = processes or os.cpu_count() or 1
    jobs = [
        (which, acts, share, processes)
        for which, world in enumerate(WORLDS)
        for acts in world.acts
        if acts <= most
        for share in range(processes)
    ]
    if processes == 1:
        answers = [_check(job) for job in jobs]
    else:
        with multiprocessing.Pool(processes) as pool:
            answers = pool.map(_check, jobs, chunksize=1)
    verdicts: Counter[str] = sum((found for found, _ in answers), Counter())
    wrong = [line for _, lines in answers for line in lines]
    return {
        "packages": verdicts.total(),
        "most_acts": most,
        "worlds": len({which for which, *_ in jobs}),
        "packages_by_verdict": dict(sorted(verdicts.items())),
        "wrong_answers": len(wrong),
        "examples": wrong[:10],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The core on every package of a small world.")
    parser.add_argument("--acts", type=int, default=2, choices=(1, 2, 3), help="the most acts in a package")
    parser.add_argument("--processes", type=int, default=None, help="by default one for each processor")
    args = parser.parse_args(argv)
    suite = run_small_worlds(args.acts, args.processes)
    print(
        f"{suite['packages']} packages of up to {args.acts} acts, every one there is: "
        f"{suite['packages_by_verdict']}; wrong answers: {suite['wrong_answers']}"
    )
    for example in suite["examples"]:
        print("  ", example)
    return 1 if suite["wrong_answers"] else 0


if __name__ == "__main__":
    sys.exit(main())
