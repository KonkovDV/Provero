"""The KS-6a journal: the volume every estimate position had before this package.

A row of the journal finds its position the way a line of an act does (`EstimateIndex.find`): the
journal records acts, and the two must not read one work differently. Its volume counts in the unit
the row states. What finds no position is not dropped: rows of a rate the estimate has, and rows
without a rate, stop a package that bills such works (R-21); rows of other rates are named in the
report as not taking part. An estimate without rate codes cannot tell another rate from its own work
written down by another document, so there every such row stops the package.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from provero.figures import ZERO, amount, read_figure, shown
from provero.keys import code_key, is_rate_code, position_key
from provero.linking import EstimateIndex, listed
from provero.unit_normalizer import common_base


@dataclass(frozen=True)
class JournalRow:
    """A work of the journal and its volume accepted before this package.

    `unit` is the row's own; "" means the unit of the estimate position the row belongs to.
    """

    code: str
    qty: Decimal
    section: str = ""
    position: str = ""
    name: str = ""
    unit: str = ""

    @property
    def key(self) -> str:
        """What the row names: «section::code#position number», with its name in place of the code when
        it has neither a code nor a number."""
        work = self.code or ("" if self.position else self.name or "--")
        place = f"{self.section}::{work}" if self.section else work
        return f"{place}#{self.position}" if self.position else place


# A journal comes as rows, or as the mapping 1C sends: «[section::]code[#position number]» -> volume
# in the unit of the estimate.
Journal = Mapping[str, Decimal] | Sequence[JournalRow]

# The fields of a row in a JSON journal.
ROW_FIELDS = ("code", "qty", "section", "position", "name", "unit")


@dataclass(frozen=True)
class Ks6aJournal:
    """The journal as the check uses it.

    `volumes` are the volumes the estimate's positions take, by position key, in base units.
    `unplaced` holds, by rate code, the rows of a rate the estimate has that name no one position of
    it; `other_unit`, by position key, the rows whose unit does not convert to the estimate's;
    `nameless`, the rows that no position takes and no rate code tells from the works of this estimate.
    `strangers` are the works that are not in this estimate, as the journal names them.
    """

    volumes: dict[str, Decimal]
    unplaced: dict[str, list[JournalRow]]
    other_unit: dict[str, list[JournalRow]]
    nameless: list[JournalRow]
    strangers: tuple[str, ...] = ()


def read_journal(journal: Journal, index: EstimateIndex) -> Ks6aJournal:
    """Every row of the journal at its position of the estimate, or in the list that says why not."""
    volumes: dict[str, Decimal] = {}
    unplaced: dict[str, list[JournalRow]] = {}
    other_unit: dict[str, list[JournalRow]] = {}
    nameless: list[JournalRow] = []
    strangers: list[str] = []
    for row in rows_of_mapping(journal, index) if isinstance(journal, Mapping) else journal:
        item = index.find(row.code, row.section, row.position, row.name)
        if item is not None:
            sizes = common_base(row.unit or item.unit, item.unit)
            if sizes is not None:
                volumes[item.key] = volumes.get(item.key, ZERO) + row.qty * sizes[0]
            elif row.qty:
                other_unit.setdefault(item.key, []).append(row)
        elif is_rate_code(row.code) and (known := index.known(row.code)) in index.by_code:
            codes = dict.fromkeys(code_key(item.code) for item in index.by_code[known])
            for code in codes if row.qty else ():
                unplaced.setdefault(code, []).append(row)
        else:
            strangers.append(row.key)
            if row.qty and not (is_rate_code(row.code) and index.by_code):
                nameless.append(row)
    return Ks6aJournal(volumes, unplaced, other_unit, nameless, tuple(strangers))


def rows_of_mapping(volumes: Mapping[str, Decimal], index: EstimateIndex) -> list[JournalRow]:
    """The rows of a journal written as «[section::]code[#position number]» -> volume.

    The official form prints positions, sections and their sums side by side, so one volume may be
    stated more than once: «1::X» is the sum of «1::X#3» and «1::X#7», and «X» is the sum over the
    sections. A sum counts only by what its parts leave of it. The estimate may hold a rate outside
    any section: then «X» names that position and is no sum.
    """
    rows: list[JournalRow] = []
    # (rate code, section) -> what the numbered keys state, and what the key without a number does.
    parts: dict[tuple[str, str], Decimal] = {}
    sums: dict[tuple[str, str], tuple[JournalRow, Decimal]] = {}
    for raw_key, qty in volumes.items():
        section, _, tail = raw_key.rpartition("::")
        section, code, number = section.strip(), tail, ""
        if index.known(tail) not in index.by_code and "#" in tail:
            code, _, number = tail.rpartition("#")
        row = JournalRow(code, qty, section, number.strip())
        # A rate number without its base may be of several rates: then the position it cites tells which.
        item = index.find(code, section, number) if is_rate_code(code) and number else None
        place = (index.known(code) if item is None else code_key(item.code), section)
        if position_key(number) or not is_rate_code(code):
            rows.append(row)
            parts[place] = parts.get(place, ZERO) + qty
        elif place in sums:  # two spellings of one key: two entries of it
            sums[place] = (sums[place][0], sums[place][1] + qty)
        else:
            sums[place] = (row, qty)
    in_sections: dict[str, Decimal] = {}
    for code, section in dict.fromkeys((*parts, *sums)):
        if section:
            stated = sums[(code, section)][1] if (code, section) in sums else ZERO
            whole = max(stated, parts.get((code, section), ZERO))
            in_sections[code] = in_sections.get(code, ZERO) + whole
    for (code, section), (row, qty) in sums.items():
        rest = qty - parts.get((code, section), ZERO)
        if not section and (code, "") not in index.in_section:
            rest -= in_sections.get(code, ZERO)
        if rest > ZERO or qty == ZERO:
            rows.append(JournalRow(row.code, max(rest, ZERO), row.section))
    return rows


def checked_journal(journal: Journal) -> Journal:
    """The journal with every volume read as a figure, or the input error that names its row."""
    if isinstance(journal, Mapping):
        return {str(key): read_figure(qty, f"ks6a.{key}") for key, qty in journal.items()}
    return [dataclasses.replace(row, qty=read_figure(row.qty, f"ks6a.{row.key}")) for row in journal]


def journal_of_json(payload: object) -> Journal:
    """A journal out of JSON: an object of volumes by work, or an array of rows."""
    if isinstance(payload, dict):
        return checked_journal(payload)
    if not isinstance(payload, list):
        raise ValueError("KS-6a JSON must be an object of volumes by work code or an array of rows")
    return rows_of_json(payload)


def rows_of_json(payload: Sequence[object]) -> list[JournalRow]:
    """The rows of a JSON journal: objects with the fields of ROW_FIELDS, «qty» and a name of the
    work («code», «position» or «name») among them."""
    rows: list[JournalRow] = []
    for place, raw in enumerate(payload, start=1):
        if not isinstance(raw, dict) or not set(raw) <= set(ROW_FIELDS):
            raise ValueError(f"KS-6a row {place} must be an object with the fields {', '.join(ROW_FIELDS)}")
        text = {name: str(raw.get(name) or "").strip() for name in ROW_FIELDS if name != "qty"}
        if not (text["code"] or text["position"] or text["name"]):
            raise ValueError(f"KS-6a row {place} names no work: it needs a code, a position or a name")
        qty = raw.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, (str, int, float, Decimal)):
            raise ValueError(f"KS-6a row {place} has no volume in the field qty")
        rows.append(JournalRow(qty=read_figure(qty, f"ks6a:{place}.qty"), **text))
    return rows


def volumes_text(rows: Sequence[JournalRow]) -> str:
    """The volumes of rows for a message, added up by unit: «5.5 × 100 м3, 3 м3»."""
    by_unit: dict[str, Decimal] = {}
    for row in rows:
        by_unit[row.unit] = by_unit.get(row.unit, ZERO) + row.qty
    return listed(amount(shown(qty), unit) for unit, qty in by_unit.items())
