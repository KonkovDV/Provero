"""How the volume columns of a KS-6a journal make the volume of a row: all of it, or what was done before a day.

Each column has a time (`provero.periods`), and its figure is worth its own or the sum of the columns
inside it, whichever is larger: the months of a year may be filled and the year not yet. What no other
column holds adds up (`Volumes`). A journal goes on month by month, and by the time an act is checked it
may hold the volumes of that act too. `Cut` takes the ones done before a day.

A volume lost here lets the same work be paid for twice. So a figure that nobody can place is never passed
over: it counts as done before the day, or the row is refused.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from provero.figures import ZERO
from provero.periods import (
    APART,
    HOLDS,
    INSIDE,
    PART,
    PERIOD,
    SAME,
    SINCE,
    SPAN,
    UNTIL,
    WHOLE,
    Period,
    relation,
)

DONE = "done, no time named"  # «Выполнено», «Принято», «Факт»
PLAIN = "a quantity of nothing in particular"  # «Кол-во», «Объём»


def host_of(column: int, times: Mapping[int, Period]) -> int | None:
    """The column that «в том числе» speaks of: the nearest one on the left that is no such part."""
    return max((k for k, time in times.items() if k < column and not time.inside), default=None)


class DoubtError(ValueError):
    """What leaves the volume of a row open."""


@dataclass(frozen=True)
class _Node:
    """A column with a figure and the columns right inside it. `sure` are the sums among them that surely
    do not overlap, when the captions leave some pair open."""

    column: int
    inside: tuple[int, ...]
    sure: tuple[tuple[int, ...], ...] = ()


# What the cells of a row state: column -> figure, without the empty cells.
Stated = Mapping[int, Decimal]


class Volumes:
    """The columns that hold the volumes of work done, and how they make the volume of a row. `guessed` are
    the columns of a year with those before them that took their year from it
    (`provero.journal_table._with_years`)."""

    def __init__(
        self,
        times: Mapping[int, Period],
        shown: Mapping[int, str],
        guessed: Mapping[int, frozenset[int]] | None = None,
    ) -> None:
        self.times = times
        self.columns = sorted(times)
        self.shown = shown
        self._guessed = guessed or {}
        self.whole = [k for k in self.columns if times[k].kind == WHOLE]
        self._unnamed = [k for k in self.columns if times[k].kind in (DONE, PLAIN)]
        self._timed = [k for k in self.columns if k not in self._unnamed]
        self._holders, self._apart = _standing(self._timed, times)
        self._plans: dict[tuple[int, ...], tuple[list[_Node], tuple[int, ...]]] = {}

    def without_a_year(self, rows: Iterable[Stated]) -> frozenset[int]:
        """The columns that name a time of the year and not which year it is of. A guessed year counts when
        the figures of some row confirm it: there `of` finds the months equal to the year or refuses."""
        found = {k for k, t in self.times.items() if t.kind in (SPAN, SINCE, UNTIL) and not t.dated}
        read = list(rows)
        for year, given in self._guessed.items():
            if not any(stated.get(year) and any(map(stated.get, given)) for stated in read):
                found |= given
        return frozenset(found)

    def of(self, stated: Stated) -> Decimal:
        """The volume of a row out of the figures of its cells."""
        filled = tuple(k for k in self._timed if stated.get(k))  # a zero adds nothing
        if filled not in self._plans:
            self._plans[filled] = self._plan(filled)
        nodes, roots = self._plans[filled]
        worth: dict[int, Decimal] = {}
        for node in nodes:
            own = stated[node.column]
            if node.column in self._guessed:
                self._check_the_guess(node, own, worth)
            if node.sure:
                if own < max(sum((worth[k] for k in sure), ZERO) for sure in node.sure):
                    raise self._open(node.inside)
                worth[node.column] = own
            else:
                parts = sum((worth[k] for k in node.inside), ZERO)
                worth[node.column] = max(own, parts) if node.inside else own
        total = sum((worth[k] for k in roots), ZERO)
        for k in self._unnamed:
            if stated.get(k):
                total = self._with(k, stated[k], total, filled)
        return total

    def _check_the_guess(self, node: _Node, own: Decimal, worth: Mapping[int, Decimal]) -> None:
        """The months before a year belong to it when they come to its volume. Otherwise they may be the
        last ones of the year before."""
        before = [k for k in node.inside if k < node.column]
        parts = sum((worth[k] for k in before), ZERO)
        if before and own != parts:
            raise DoubtError(
                f"{self.shown[node.column]!r} is {own:f} and the columns before it come to {parts:f}: "
                f"name their year"
            )

    def _with(self, column: int, own: Decimal, total: Decimal, filled: Sequence[int]) -> Decimal:
        """The volume with that of a column that names no time taken into account."""
        done = self.times[column].kind == DONE
        if done and not filled:
            return own
        kinds = {self.times[k].kind for k in filled}
        if own == total and kinds & {SPAN, SINCE, PART, PERIOD}:
            return total
        if done and WHOLE in kinds:
            return max(own, total)
        apart = f"{self.shown[column]!r} is {own:f} and the other columns come to {total:f}"
        raise DoubtError(f"{apart}: name its time" if done else f"{apart}: name what it is of")

    def _plan(self, filled: tuple[int, ...]) -> tuple[list[_Node], tuple[int, ...]]:
        """The columns with figures as a tree, the inner ones first, and those that no other holds."""
        holders = {k: [h for h in filled if h in self._holders[k]] for k in filled}
        for k in filled:  # «декабрь | 2025 год | на 01.02.2025»: with a December the year is not in the day
            for year in holders[k]:
                holders[year] = [h for h in holders[year] if h not in self._apart[k]]
        inside: dict[int | None, list[int]] = {}
        for k in filled:
            nearest = max(holders[k], key=lambda h: len(holders[h]), default=None)
            inside.setdefault(nearest, []).append(k)
        roots = inside.get(None, [])
        if not self._all_apart(roots):
            raise self._open(roots)
        nodes = [
            _Node(k, tuple(within), () if self._all_apart(within) else self._sure_sums(within))
            for k in sorted(filled, key=lambda k: -len(holders[k]))
            for within in (inside.get(k, []),)
        ]
        return nodes, tuple(roots)

    def _all_apart(self, columns: Sequence[int]) -> bool:
        return all(b in self._apart[a] for n, a in enumerate(columns) for b in columns[n + 1 :])

    def _sure_sums(self, columns: Sequence[int]) -> tuple[tuple[int, ...], ...]:
        """Sets of columns that surely do not overlap, one grown from each column."""
        found = set()
        for first in columns:
            taken = [first]
            for k in columns:
                if k != first and all(k in self._apart[t] for t in taken):
                    taken.append(k)
            found.add(tuple(sorted(taken)))
        return tuple(sorted(found))

    def _open(self, columns: Sequence[int]) -> DoubtError:
        pairs = ((a, b) for n, a in enumerate(columns) for b in columns[n + 1 :])
        one, other = next(pair for pair in pairs if pair[1] not in self._apart[pair[0]])
        return DoubtError(
            f"the captions {self.shown[one]!r} and {self.shown[other]!r} do not tell whether one volume "
            f"is inside the other"
        )


def _standing(
    columns: Sequence[int], times: Mapping[int, Period]
) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    """For each column, those that hold its time and those apart from it."""
    holders: dict[int, set[int]] = {k: set() for k in columns}
    apart: dict[int, set[int]] = {k: set() for k in columns}
    hosts = {k: host_of(k, times) for k in columns if times[k].inside}
    open_pairs: list[tuple[int, int]] = []
    for n, one in enumerate(columns):
        for other in columns[n + 1 :]:
            found = INSIDE if hosts.get(one) == other else relation(times[one], times[other])
            if hosts.get(other) == one:
                found = HOLDS
            if found in (HOLDS, SAME):
                holders[other].add(one)
            elif found == INSIDE:
                holders[one].add(other)
            elif found == APART:
                apart[one].add(other)
                apart[other].add(one)
            else:
                open_pairs.append((one, other))
    for k in columns:  # what holds a holder holds the column too, unless their own times are apart
        reached = list(holders[k])
        while reached:
            further = holders[reached.pop()] - holders[k] - apart[k] - {k}
            holders[k] |= further
            reached += further
    for one, other in open_pairs:  # two parts of times that are apart are apart
        if one in holders[other] or other in holders[one]:
            continue
        around = {other, *holders[other]}
        if any(apart[k] & around for k in (one, *holders[one])):
            apart[one].add(other)
            apart[other].add(one)
    return holders, apart


class Cut:
    """The columns of a journal on the two sides of a day: what of a row was done before it. `rows` are what
    all the rows of the journal state: they tell which of the years are sure.

    `earlier` are the columns of the time before the day, `later` those of the day and after it. «С начала
    строительства» takes in both sides, and the later columns are taken off it. So a volume that nobody can
    place stays among the earlier ones, where it can only stop an act."""

    def __init__(self, volumes: Volumes, day: date, rows: Iterable[Stated]) -> None:
        self.day = day
        self.no_year = volumes.without_a_year(rows)
        self._volumes = volumes
        dated = {k: t for k, t in volumes.times.items() if t.dated and k not in self.no_year}
        ends = {k: time.end for k, time in dated.items() if time.kind in (SPAN, UNTIL, PERIOD)}
        up_to = {k: end for k, end in ends.items() if dated[k].kind == UNTIL}
        self.earlier = frozenset(k for k, end in ends.items() if end <= day)
        self.later = frozenset(k for k, t in dated.items() if t.kind != UNTIL and t.start >= day)
        self._up_to_it = frozenset(k for k, end in up_to.items() if end == day)
        self._up_to_later = frozenset(k for k, end in up_to.items() if end > day)
        self._parted = self._leaves_no_day_out([dated[k] for k in self.later], ends.values())

    def _leaves_no_day_out(self, later: Iterable[Period], ends: Iterable[date]) -> bool:
        """Whether the later columns take in all the time from the day to the last one the journal names."""
        reached = self.day
        for time in sorted(later, key=lambda time: time.start):
            if time.start <= reached:
                reached = date.max if time.kind == SINCE else max(reached, time.end)
        return max(ends, default=date.max) <= reached

    def of(self, stated: Stated) -> Decimal:
        """The volume of a row done before the day, out of the figures of its cells."""
        whole, earlier, later = self._sums(stated)
        if whole == earlier + later or self._up_to_it & stated.keys():
            return earlier
        if self._parted and whole >= later:
            return whole - later
        shown, times = self._volumes.shown, self._volumes.times
        open_ones = [k for k in sorted(stated) if stated[k] and k not in self.earlier | self.later]
        no_year = sorted(self.no_year.intersection(open_ones), key=lambda k: times[k].kind != SPAN)
        if no_year:
            raise DoubtError(
                f"{shown[no_year[0]]!r} names no year, and it takes one to tell what was done before "
                f"{self.day}"
            )
        column = next(iter(open_ones), min(stated))
        raise DoubtError(
            f"{shown[column]!r} is {stated[column]:f}, and no column tells how much of it was done before "
            f"{self.day}"
        )

    def _sums(self, stated: Stated) -> tuple[Decimal, Decimal, Decimal]:
        earlier, later = ({k: stated[k] for k in stated if k in side} for side in (self.earlier, self.later))
        return self._volumes.of(stated), self._volumes.of(earlier), self._volumes.of(later)

    def beyond(self, stated: Stated) -> set[int]:
        """The columns that surely state work done on the day or after it."""
        found = {k for k in self.later if stated.get(k)}
        if up_to_later := {k for k in self._up_to_later if stated.get(k)}:
            with contextlib.suppress(DoubtError):  # nobody can say, so it is not sure
                whole, earlier, _ = self._sums(stated)
                found |= up_to_later if whole != earlier else set()
        return found

    def after(self, columns: Iterable[int]) -> date:
        """The first of a month by which all that these columns state was done."""
        ends = [t.end if t.kind != SINCE else self.day for t in map(self._volumes.times.__getitem__, columns)]
        next_day = self.day if self.day == date.max else self.day + timedelta(days=1)
        last = max([*ends, next_day])
        if last.day == 1:
            return last
        if last.year == date.max.year and last.month == 12:
            return date.max
        return (last.replace(day=1) + timedelta(days=32)).replace(day=1)
