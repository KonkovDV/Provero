"""The reference model: the check worked out a second time, from the formulas of docs/FORMAL_MODEL.md.

The core reads the acts once and keeps running totals, because a call from 1C has to answer in
milliseconds. This module answers the same question the slow way: exact fractions, sums over whole
documents, a scan of the estimate for every line. The lab compares the two on every package it makes,
finding by finding and kopeck by kopeck, so a slip in either shows as a disagreement.

The documents are read by the core's own parsers, and codes, units and act numbers are compared by its
normal forms. Everything after that is worked out here again: which position a line means, whether its
grade is the approved one, what the journal gives it, which act comes first, which corrections count, how
much volume is above the estimate, every amount, and what was left unchecked.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction

from provero.act import KS2Line, ParsedKS2Act, parse_ks2_act_full
from provero.audit import ConstructionAuditResult
from provero.estimate import EstimateItem, ParsedEstimate, parse_estimate_full
from provero.figures import read_figure
from provero.grades import grade_figures, grade_key
from provero.journal import Journal, JournalRow
from provero.keys import (
    act_key,
    code_key,
    is_rate_code,
    name_key,
    names_agree,
    position_key,
)
from provero.order import number_order
from provero.strict_xml import text_sha256
from provero.unit_normalizer import parse_unit

KOPECK = Fraction(1, 100)
SUM_TOLERANCE = 2 * KOPECK  # a line's total, a printed total, a price on a whole line
ACT_TOLERANCE = Fraction(1)  # the drift of an act and its VAT row
# (act, line, type, money): what two findings must share to be one.
Finding = tuple[str, int, str, Fraction]
# (kind, act, lines): something no rule could look at, because a document does not say.
Gap = tuple[str, str, tuple[int, ...]]
# SHA-256 of an act -> the place of a line in it -> (its number, the position a person confirmed).
Matches = Mapping[str, Mapping[int, tuple[int, str]]]


def kopecks(rub: Fraction) -> Fraction:
    """To the kopeck, half to even."""
    return Fraction(round(rub * 100), 100)


def positive(rub: Fraction) -> Fraction:
    return max(rub, Fraction(0))


@dataclass
class Answer:
    findings: list[Finding] = field(default_factory=list)
    gaps: set[Gap] = field(default_factory=set)
    owed: Fraction = Fraction(0)  # by all the lines: what the documents bear out of the claim
    reserve: Fraction = Fraction(0)
    claimed: Fraction = Fraction(0)
    to_pay: Fraction = Fraction(0)  # the most the acts may be paid by, with VAT
    returned_lines: int = 0
    doubted: set[str] = field(default_factory=set)  # R-21 is one finding for each thing left unsaid
    # By position, in base units: what was billed before the package, and what is after it.
    before: dict[str, Fraction] = field(default_factory=dict)
    after: dict[str, Fraction] = field(default_factory=dict)

    def add(self, act: str, line: int, finding_type: str, rub: Fraction = Fraction(0)) -> None:
        self.findings.append((act, line, finding_type, kopecks(rub)))


@dataclass(frozen=True)
class Placed:
    """An act its number has not stopped, and the position of the estimate each of its lines means.

    `number` is the act whose volumes it moves: its own, or for a correction the one it corrects.
    """

    number: str
    act: ParsedKS2Act
    items: list[EstimateItem | None]


@dataclass(frozen=True)
class Reading:
    """A line of an act or of the estimate at its position, in base units."""

    item: EstimateItem
    volume: Fraction
    price: Fraction
    rounding: Fraction  # what a kopeck of the line's own price is per base unit
    line: int = 0  # its number in the act


def size_of(unit: str, other: str) -> Fraction | None:
    """The size of a unit in base units, when it measures the same as another one."""
    try:
        one, two = parse_unit(unit), parse_unit(other)
    except ValueError:
        return None
    return Fraction(one.scale_to_base) if one.dimension == two.dimension else None


class ReferenceModel:
    """An estimate and a journal, and the answer they give to a package of acts."""

    def __init__(
        self, estimate: ParsedEstimate, journal: Journal | None, vat_rate_pct: Decimal | None = None
    ) -> None:
        self.items = list(estimate.items.values())
        self.vat_rate = vat_rate_pct if estimate.vat_rate_pct is None else estimate.vat_rate_pct
        self.prior: dict[str, Fraction] = {}
        self.lost_codes: set[str] = set()
        self.lost_positions: set[str] = set()
        self.has_codes = any(i.code for i in self.items)
        self.nameless = False
        self.strangers: set[tuple[str, str, str]] = (
            set()
        )  # code, section, number of works not in the estimate
        for row in self._rows(journal or {}):
            item = self.position(row.code, row.section, row.position, row.name)
            volume = Fraction(row.qty)
            if item is not None:
                size = size_of(row.unit or item.unit, item.unit)
                if size is not None:
                    self.prior[item.key] = self.prior.get(item.key, Fraction(0)) + volume * size
                elif volume:
                    self.lost_positions.add(item.key)
            elif is_rate_code(row.code) and (alike := self._same_rate(row.code)):
                if volume:
                    self.lost_codes |= {code_key(i.code) for i in alike}
            else:
                named = row.code or ("" if row.position else row.name or "--")
                self.strangers.add((code_key(named), row.section, row.position))
                told_apart = is_rate_code(row.code) and self.has_codes
                self.nameless = self.nameless or (volume > 0 and not told_apart)

    # --- which position a code, a section, a number and a name mean ---

    def position(self, code: str, section: str, number: str, name: str) -> EstimateItem | None:
        number = position_key(number)
        by_number = [i for i in self._in_scope(section) if number and number in i.numbers]
        same_code = self._same_rate(code)
        if not same_code:
            meant = self._meant(code, section, number, name)
            return meant[0] if len(meant) == 1 else None
        here = [i for i in same_code if i.section == section] or same_code
        if len(here) == 1 and (is_rate_code(code) or not number):
            return here[0]
        cited = [i for i in here if number and number in i.numbers]
        if len(cited) == 1:
            return cited[0]
        if is_rate_code(code) or not number:
            return None
        return here[0] if len(here) == 1 and not by_number else None

    def _same_rate(self, code: str) -> list[EstimateItem]:
        """The positions of a rate: those with this very code and, when there are none, those whose code
        is this one with the letters of the rate base in front, or without them."""
        priced = [i for i in self.items if i.code]
        return [i for i in priced if code_key(i.code) == code_key(code)] or [
            i for i in priced if _base_left_out(code_key(i.code), code_key(code))
        ]

    def _rate_of(self, code: str, section: str, number: str) -> str:
        """What two entries of a mapping must share to be of one rate: the code of the estimate they
        both mean. Of several rates of one number, the position tells which it is."""
        cited = self.position(code, section, number, "") if is_rate_code(code) else None
        alike = {code_key(i.code) for i in ([cited] if cited else self._same_rate(code))}
        return alike.pop() if len(alike) == 1 else code_key(code)

    def _in_scope(self, section: str) -> list[EstimateItem]:
        """The positions of a section and those outside any; all of them when there is no such section."""
        known = section != "" and any(i.section == section for i in self.items)
        return [i for i in self.items if not known or i.section in (section, "")]

    def _meant(self, code: str, section: str, number: str, name: str) -> list[EstimateItem]:
        """What a line without a code of the estimate may mean: the only position of its number, if the
        names do not differ, and the positions without a code that have its very name (those of its
        number, when several have the name). A rate of another estimate fits no position with a code,
        and one without it only by the name."""
        words, rate = name_key(name), is_rate_code(code)
        scope = [i for i in self._in_scope(section) if not (rate and i.code)]
        if rate and not words:
            return []
        numbered = [i for i in scope if number and number in i.numbers]
        named = [i for i in scope if not i.code and words and name_key(i.name) == words]
        if len(named) > 1:
            named = [i for i in named if i in numbered] or named
        if len(numbered) == 1 and (numbered[0].code or names_agree(name_key(numbered[0].name), words)):
            named += [i for i in numbered if i not in named]
        return named

    def _rows(self, journal: Journal) -> Iterable[JournalRow]:
        """Rows as they are; a mapping by what each entry says beyond the entries inside it."""
        if not isinstance(journal, Mapping):
            return list(journal)
        entries: list[tuple[str, str, str, Fraction]] = []  # code, section, number, volume
        rates: list[str] = []  # the rate each of them speaks of
        for key, qty in journal.items():
            section, _, tail = str(key).rpartition("::")
            whole_code = "#" not in tail or bool(self._same_rate(tail))
            code, _, number = (tail, "", "") if whole_code else tail.rpartition("#")
            entries.append((code, section.strip(), number, Fraction(read_figure(qty, "ks6a"))))
            rates.append(self._rate_of(code, section.strip(), number))

        def stated(code: str, section: str) -> tuple[Fraction, Fraction]:
            """What is said of a rate in a section: in one sum, and by position numbers."""
            same = [e for e, of in zip(entries, rates, strict=True) if of == code and e[1] == section]
            return (
                sum((e[3] for e in same if not position_key(e[2])), Fraction(0)),
                sum((e[3] for e in same if position_key(e[2])), Fraction(0)),
            )

        summed = {
            (of, e[1])
            for e, of in zip(entries, rates, strict=True)
            if is_rate_code(e[0]) and not position_key(e[2])
        }

        rows = [
            JournalRow(code, _decimal(qty), section, number)
            for code, section, number, qty in entries
            if position_key(number) or not is_rate_code(code)
        ]
        for code, section in summed:
            one_sum, by_number = stated(code, section)
            rest = one_sum - by_number
            if not section and not any(not i.section for i in self._same_rate(code)):
                sections = {e[1] for e, of in zip(entries, rates, strict=True) if of == code and e[1]}
                rest -= sum((max(stated(code, s)) for s in sections), Fraction(0))
            if rest > 0 or not one_sum:  # a work written down with no volume is still named
                rows.append(JournalRow(code, _decimal(positive(rest)), section))
        return rows

    # --- the answer ---

    def answer(
        self,
        acts: Sequence[str],
        accepted_acts: Iterable[str] = (),
        accepted_on: date | None = None,
        risk_ratio: Decimal = Decimal("0.15"),
        matches: Matches | None = None,
    ) -> Answer:
        out = Answer()
        accepted = {act_key(number) for number in accepted_acts}
        corrections, ordinary = self._admitted(acts, accepted, matches or {}, out)
        before_package = dict(self.prior)  # less what corrections of earlier acts return
        returned: list[tuple[str, Reading]] = []  # what went back to the acts of this package, line by line
        sound: dict[str, Fraction] = {}
        for placed in corrections:
            number, act = placed.number, placed.act
            corrected = None if number in accepted else next(o for o in ordinary if o.number == number)
            for line, item in zip(act.lines, placed.items, strict=True):
                reading = self._read(act, line, item, out)
                if reading is None:
                    continue
                # The price this position was paid by: the dearest line of the act, or the estimate's. Of
                # two equal ones, the one a kopeck of rounding says less about.
                paid = self._lines_of(corrected, reading.item.key)
                back = [r for of, r in returned if of == number and r.item.key == reading.item.key]
                dearest = max(paid, key=lambda r: (r.price, r.rounding), default=_approved(reading.item))
                worth = kopecks(reading.volume * reading.price)
                due = worth
                # What the act bills at the price of this very line goes back at it, and no more: the
                # rest is what the other price can make a difference to.
                alike = [r.volume for r in (*paid, *back) if r.price == reading.price]
                own = min(positive(sum(alike, Fraction(0))), -reading.volume)
                rest = -reading.volume - own
                wrong_price = _dearer(reading, dearest, rest) or _dearer(dearest, reading, rest)
                if wrong_price:
                    due = kopecks((reading.volume + own) * dearest.price - own * reading.price)
                total = Fraction(line.claimed_total)
                wrong_sum = abs(total - worth) > SUM_TOLERANCE
                if wrong_sum:
                    out.add(
                        act.act_id, line.line_no, "ARITHMETIC_MISMATCH", positive(total - max(worth, due))
                    )
                elif not wrong_price:
                    sound[act.act_id] = sound.get(act.act_id, Fraction(0)) + total - worth
                if wrong_price:
                    asked = min(total, worth) if wrong_sum else total
                    out.add(act.act_id, line.line_no, "STORNO_PRICE_MISMATCH", positive(asked - due))
                    out.owed += min(total, due)
                    continue
                out.owed += min(total, worth) if wrong_sum else total
                if _grade_of(line, reading.item)[0] not in ("", "same"):
                    out.add(act.act_id, line.line_no, "STORNO_MATERIAL_MISMATCH")
                    continue
                key = reading.item.key
                if corrected is None:
                    if before_package.get(key, Fraction(0)) + reading.volume < 0:
                        out.add(act.act_id, line.line_no, "EXCESSIVE_STORNO")
                        continue
                    before_package[key] = before_package.get(key, Fraction(0)) + reading.volume
                else:
                    if sum((r.volume for r in (*paid, *back, reading)), Fraction(0)) < 0:
                        out.add(act.act_id, line.line_no, "STORNO_EXCEEDS_REF_ACT")
                        continue
                    returned.append((number, reading))
                out.returned_lines += 1
        volumes = dict(before_package)
        for _, reading in returned:
            volumes[reading.item.key] = volumes.get(reading.item.key, Fraction(0)) + reading.volume
        left = {
            i.key: max(_approved(i).volume, before_package.get(i.key, Fraction(0)))
            - volumes.get(i.key, Fraction(0))
            for i in self.items
        }
        out.gaps |= self._undated(ordinary, corrections, accepted, left)
        for placed in ordinary:
            act = placed.act
            for line, item in zip(act.lines, placed.items, strict=True):
                reading = self._read(act, line, item, out)
                if reading is None:
                    continue
                key, where = reading.item.key, (act.act_id, line.line_no)
                approved = _approved(reading.item)
                ceiling = max(approved.volume, before_package.get(key, Fraction(0)))
                before = volumes.get(key, Fraction(0))
                volumes[key] = after = before + reading.volume
                excess = positive(after - ceiling) - positive(before - ceiling)
                total, worth = Fraction(line.claimed_total), kopecks(reading.volume * reading.price)
                dear = _dearer(reading, approved, reading.volume)
                allowed = approved.price if dear else reading.price
                # What the line is owed after each rule; the money of a rule is the step down to it.
                owed = total
                steps = [
                    ("ARITHMETIC_MISMATCH", abs(total - worth) > SUM_TOLERANCE, worth),
                    ("PRICE_OVERCHARGE", dear, kopecks(reading.volume * approved.price)),
                    ("DOUBLE_BILLING", excess > 0, kopecks((reading.volume - excess) * allowed)),
                ]
                for finding_type, broken, worth_of_it in steps:
                    if broken:
                        out.add(*where, finding_type, positive(owed - worth_of_it))
                        owed = min(owed, worth_of_it)
                if not self._doubts(line, reading.item):
                    out.owed += owed
                if not any(broken for _, broken, _ in steps):
                    sound[act.act_id] = sound.get(act.act_id, Fraction(0)) + total - worth
                grade, _ = _grade_of(line, reading.item)
                if grade == "above":
                    out.add(*where, "GRADE_ABOVE_ESTIMATE")
                elif grade == "other":
                    reserve = kopecks(owed * Fraction(risk_ratio))
                    out.reserve += reserve
                    out.add(*where, "MATERIAL_SUBSTITUTION", reserve)
        out.before, out.after = before_package, volumes
        days: dict[str, date] = {}  # the day the VAT rate of an act is taken on; a correction has its act's
        for number, act in ((placed.number, placed.act) for placed in ordinary):
            known = [day for day in (act.act_date, accepted_on) if day is not None]
            if known:
                days[number] = max(known)
        for placed in corrections + ordinary:
            drift, day = sound.get(placed.act.act_id, Fraction(0)), days.get(placed.number)
            rate = None if self.vat_rate is None else Fraction(self.vat_rate)
            if rate in (20, 22) and day is not None:
                rate = Fraction(22 if day.year >= 2026 else 20)
            self._sums(placed.act, drift, rate, out)
            out.gaps |= self._gaps(placed, rate, day)
            out.to_pay += _paid_at_most(placed.act, rate)
        return out

    def counted_twice(self, answer: Answer) -> bool:
        """Whether a journal that holds the works of the acts already would explain every volume above
        the estimate: it has as much of each, and by itself no more than is approved."""
        if not any(finding_type == "DOUBLE_BILLING" for _, _, finding_type, _ in answer.findings):
            return False
        for item in self.items:
            had = answer.before.get(item.key, Fraction(0))
            new = answer.after.get(item.key, had) - had
            if new > 0 and (new > had or had > _approved(item).volume):
                return False
        return True

    def _admitted(
        self, texts: Sequence[str], accepted: set[str], matches: Matches, out: Answer
    ) -> tuple[list[Placed], list[Placed]]:
        """The corrections and the ordinary acts that no number stops (R-11, R-12)."""
        read: list[tuple[str, ParsedKS2Act]] = []
        for place, text in enumerate(texts, start=1):
            try:
                read.append((text, parse_ks2_act_full(text)))
            except ValueError:
                out.add(f"ACT-{place}", 0, "MALFORMED_XML")
        seen: dict[str, list[ParsedKS2Act]] = {}  # the acts with a number
        ordinary: list[Placed] = []
        corrections: list[Placed] = []
        for text, act in _in_turn(read):
            number, corrected = act_key(act.act_id), act_key(act.ref_act_id)
            earlier = seen.setdefault(number, [])
            earlier.append(act)
            if number in accepted or len(earlier) > 1:
                # All of a repeated act is asked for again; what says the same once more asks for nothing.
                asked = sum((Fraction(line.claimed_total) for line in act.lines), Fraction(0))
                copied = _contents(act) in map(_contents, earlier[:-1])
                again = Fraction(0) if copied else kopecks(positive(asked))
                out.add(act.act_id, 0, "DUPLICATE_ACT_ID", again)
                out.claimed += again
                continue
            confirmed = {at: key for at, (_, key) in matches.get(text_sha256(text), {}).items()}
            items = [
                self.position(line.code, line.section, line.estimate_position, line.name)
                or next((i for i in self.items if i.key == confirmed.get(at)), None)
                for at, line in enumerate(act.lines, start=1)
            ]
            if not act.is_storno:
                ordinary.append(Placed(number, act, items))
            elif corrected in accepted | {placed.number for placed in ordinary}:
                corrections.append(Placed(corrected, act, items))
            else:
                out.add(act.act_id, 0, "UNVERIFIED_STORNO_REF")
        return corrections, ordinary

    def _read(
        self, act: ParsedKS2Act, line: KS2Line, item: EstimateItem | None, out: Answer
    ) -> Reading | None:
        """The line at its position, or the finding that takes all of it: no position, no common unit."""
        total = Fraction(line.claimed_total)
        out.claimed += total
        if item is None:
            known = bool(self._same_rate(line.code))
            meant = self._meant(line.code, line.section, position_key(line.estimate_position), line.name)
            kind = "AMBIGUOUS_SECTION_CODE" if known or len(meant) > 1 else "UNKNOWN_CODE"
            out.add(act.act_id, line.line_no, kind, positive(total))
            out.owed += min(total, Fraction(0))
            return None
        size = size_of(line.unit, item.unit)
        if size is None:
            worth = kopecks(Fraction(line.billed_qty) * Fraction(line.unit_price))
            left = total
            if abs(total - worth) > SUM_TOLERANCE:
                out.add(act.act_id, line.line_no, "ARITHMETIC_MISMATCH", positive(total - worth))
                left = min(total, worth)
            out.add(act.act_id, line.line_no, "UNIT_MISMATCH", positive(left))
            out.owed += min(left, Fraction(0))
            return None
        for doubt in self._doubts(line, item):
            if doubt not in out.doubted:
                out.doubted.add(doubt)
                out.add("KS6A", 0, "KS6A_UNPLACED_VOLUME")
        return Reading(
            item,
            Fraction(line.billed_qty) * size,
            Fraction(line.unit_price) / size,
            KOPECK / size,
        )

    def _doubts(self, line: KS2Line, item: EstimateItem) -> list[str]:
        """R-21: what the journal says of this work and could not be placed or converted."""
        doubts = []
        if code_key(item.code) in self.lost_codes:
            doubts.append(code_key(item.code))
        if item.key in self.lost_positions:
            doubts.append(f"unit of {item.key}")
        if self.nameless and not (is_rate_code(line.code) and item.code):
            doubts.append("--")
        return doubts

    @staticmethod
    def _lines_of(placed: Placed | None, key: str) -> list[Reading]:
        """The lines of an act that bill one position."""
        found = []
        for line, item in zip(placed.act.lines, placed.items, strict=True) if placed is not None else ():
            size = size_of(line.unit, item.unit) if item is not None else None
            if item is not None and item.key == key and size is not None:
                volume, price = Fraction(line.billed_qty) * size, Fraction(line.unit_price) / size
                found.append(Reading(item, volume, price, KOPECK / size, line.line_no))
        return found

    def _undated(
        self, ordinary: list[Placed], corrections: list[Placed], accepted: set[str], left: dict[str, Fraction]
    ) -> set[Gap]:
        """The acts without a date, with their lines, that draw together with other acts on a volume
        too small for all of them: a date could give it to another. `left` is what the ordinary acts
        may bill of each position."""
        named: dict[str, set[int]] = {}

        def share(there: Fraction, asked: Iterable[tuple[ParsedKS2Act, Reading]]) -> None:
            draws = [(act, r) for act, r in asked if r.volume != 0]
            whole = sum((abs(r.volume) for _, r in draws), Fraction(0))
            if 0 < there < whole and len({act.act_id for act, _ in draws}) >= 2:
                for act, r in draws:
                    if act.act_date is None:
                        named.setdefault(act.act_id, set()).add(r.line)

        for key in (item.key for item in self.items):

            def lines(acts: Iterable[Placed], key: str = key) -> list[tuple[ParsedKS2Act, Reading]]:
                return [(placed.act, r) for placed in acts for r in self._lines_of(placed, key)]

            share(left[key], lines(ordinary))
            share(self.prior.get(key, Fraction(0)), lines(p for p in corrections if p.number in accepted))
            for act in ordinary:
                billed = self._lines_of(act, key)
                back = lines(p for p in corrections if p.number == act.number)
                share(sum((r.volume for r in billed), Fraction(0)), back)
                dearest = max(billed, key=lambda r: (r.price, r.rounding), default=None)
                for price in {r.price for r in billed}:
                    there = sum((r.volume for r in billed if r.price == price), Fraction(0))
                    alike = [(a, r) for a, r in back if r.price == price]
                    rest = -sum((r.volume for _, r in alike), there)
                    if dearest and any(
                        _dearer(r, dearest, rest) or _dearer(dearest, r, rest) for _, r in alike
                    ):
                        share(there, alike)
        return {("NO_ACT_DATE", act, tuple(sorted(lines))) for act, lines in named.items()}

    @staticmethod
    def _gaps(placed: Placed, rate: Fraction | None, day: date | None) -> set[Gap]:
        """What the act leaves unsaid of its lines' grades, its totals and its VAT."""
        act, gaps = placed.act, set()
        silent = [
            line.line_no
            for line, item in zip(act.lines, placed.items, strict=True)
            if item is not None and size_of(line.unit, item.unit) is not None
            and not _grade_of(line, item)[1]
        ]  # fmt: skip
        has_vat, has_gross = act.declared_vat_rub is not None, act.printed_gross is not None
        beside_price = tuple(
            line.line_no
            for line, item in zip(act.lines, placed.items, strict=True)
            if item is not None and item.unread and size_of(line.unit, item.unit) is not None
        )
        if beside_price:
            gaps.add(("FIGURE_NOT_READ", act.act_id, beside_price))
        for kind, unsaid in (
            ("NO_ACT_NUMBER", not act.numbered),
            ("GRADE_NOT_STATED", bool(silent)),
            ("NO_ACT_TOTAL", act.printed_total is None and not has_gross),
            ("NO_VAT_RATE", has_vat and rate is None),
            ("NO_VAT_DAY", has_vat and rate in (20, 22) and day is None),
            ("NO_VAT_ROW", rate is not None and not has_vat and not has_gross),
        ):
            if unsaid:
                gaps.add((kind, act.act_id, tuple(silent) if kind == "GRADE_NOT_STATED" else ()))
        return gaps

    @staticmethod
    def _sums(act: ParsedKS2Act, drift: Fraction, rate: Fraction | None, out: Answer) -> None:
        if abs(drift) > ACT_TOLERANCE:
            out.add(act.act_id, 0, "ACT_ARITHMETIC_DRIFT", positive(drift))
            out.owed -= positive(drift)
        lines = sum((Fraction(line.claimed_total) for line in act.lines), Fraction(0))
        if rate is not None and act.declared_vat_rub is not None:
            extra = Fraction(act.declared_vat_rub) - kopecks(lines * rate / 100)
            if abs(extra) > ACT_TOLERANCE:
                out.add(act.act_id, 0, "VAT_MISMATCH", positive(extra))
        if act.printed_total is not None:
            extra = Fraction(act.printed_total) - lines
            if abs(extra) > max(SUM_TOLERANCE, KOPECK / 2 * len(act.lines)):
                out.add(act.act_id, 0, "ACT_TOTAL_MISMATCH", positive(extra))
        if act.printed_gross is not None:
            net = lines if act.printed_total is None else Fraction(act.printed_total)
            if act.declared_vat_rub is not None:
                right = [net + Fraction(act.declared_vat_rub)]
            else:
                right = [net] if rate is None else [net, net + kopecks(net * rate / 100)]
            extras = [Fraction(act.printed_gross) - gross for gross in right]
            if all(abs(extra) > SUM_TOLERANCE for extra in extras):
                out.add(act.act_id, 0, "ACT_TOTAL_MISMATCH", positive(min(extras)))


def _grade_of(line: KS2Line, item: EstimateItem) -> tuple[str, bool]:
    """How the grade a line states stands to the approved one («same», «above», «other», or "" when the
    line says nothing of it), and whether the line has said all there is to say."""
    if not item.material_grade:
        return "", True
    approved: dict[str, tuple[Decimal, frozenset[str]]] = {}
    for letter, number, make, _ in grade_figures(item.material_grade.upper()):
        approved.setdefault(letter, (number, make))

    def stands(letter: str, number: Decimal, make: frozenset[str]) -> str:
        asked, letters = approved[letter]
        if number == asked and make == letters:
            return "same"
        lower = number < asked or letters - make
        return "other" if lower or letter == "D" else "above"

    def answer(text: str, by_doubt: bool) -> tuple[str, bool]:
        """By every letter of the approved grade, of the two of a strength by one. A letter given twice
        is taken as the approved one if that is there; in a column of grades, as the one that is not."""
        said: dict[str, list[str]] = {}
        for letter, number, make, _ in grade_figures(text):
            if letter in approved:
                said.setdefault(letter, []).append(stands(letter, number, make))
        letters = set(approved)
        if {"B", "M"} <= letters:
            letters.remove("B" if "M" in said and "B" not in said else "M")
        taken = [
            next((s for s in said[letter] if (s != "same") == by_doubt), said[letter][0])
            for letter in letters & said.keys()
        ]
        # A grade with no figure to read («С245») is compared by a column of grades only.
        clear = bool(approved) and all(len(set(said.get(letter, ()))) == 1 for letter in letters)
        return next((s for s in ("other", "above", "same") if s in taken), ""), clear

    by_name = answer(line.name, by_doubt=False)
    if not (line.material_grade or line.grade_stated):
        return by_name
    in_column = line.material_grade.upper()
    if grade_key(in_column) == grade_key(item.material_grade):
        column = "same"
    else:
        column, _ = answer(in_column, by_doubt=True)
        spoken = {figure.letter for figure in grade_figures(in_column)}
        missing = {"B" if letter == "M" and "B" in spoken else letter for letter in approved} - spoken
        if not approved or missing - ({"B"} if "M" in spoken and "M" in approved else set()):
            column = "other"
    # The column speaks for the line, unless the name gives only another grade beside it.
    return (by_name[0], True) if column == "same" and by_name[0] in ("above", "other") else (column, True)


def _contents(act: ParsedKS2Act) -> list[object]:
    """All an act says besides its number."""
    of_act = [value for name, value in vars(act).items() if name not in ("act_id", "lines")]
    return [of_act, [[v for name, v in vars(line).items() if name != "act_id"] for line in act.lines]]


def _in_turn(acts: list[tuple[str, ParsedKS2Act]]) -> Iterator[tuple[str, ParsedKS2Act]]:
    """The acts by day, those without one after the rest; then by number, by the works they bill, by their
    money and by their text. A correction met before the act it corrects waits for it."""

    def turn(pair: tuple[str, ParsedKS2Act]) -> tuple[object, ...]:
        text, act = pair
        works = [
            (code_key(line.code), position_key(line.estimate_position), line.billed_qty) for line in act.lines
        ]
        money = [(line.claimed_total, line.unit_price) for line in act.lines]
        return act.act_date or date.max, act.act_date is None, number_order(act.act_id), works, money, text

    queue, waiting = sorted(acts, key=turn), []
    met: set[str] = set()
    while queue:
        text, act = queue.pop(0)
        number, corrected = act_key(act.act_id), act_key(act.ref_act_id)
        to_come = {act_key(other.act_id) for _, other in queue if not other.is_storno} - met
        if act.is_storno and corrected in to_come:
            waiting.append((text, act))
            continue
        yield text, act
        if not act.is_storno and number not in met:
            met.add(number)
            queue = [w for w in waiting if act_key(w[1].ref_act_id) == number] + queue
            waiting = [w for w in waiting if act_key(w[1].ref_act_id) != number]


def _base_left_out(one: str, other: str) -> bool:
    """Whether two code keys are one rate that only one of the documents names the base of:
    «ГЭСН06-01-001-01» and «06-01-001-01». The number of a rate has several parts."""
    short, long = sorted((one, other), key=len)
    base, parts = long.removesuffix(short), short.replace(".", "-").split("-")
    several = len(parts) > 1 and parts[0].isdigit() and parts[1][:1].isdigit()
    return several and base.isalpha() and long.endswith(short)


def _decimal(value: Fraction) -> Decimal:
    """A sum of decimals back as a decimal: its denominator is a power of ten."""
    return Decimal(value.numerator) / Decimal(value.denominator)


def _paid_at_most(act: ParsedKS2Act, rate: Fraction | None) -> Fraction:
    """The largest sum an act can be paid by: what its lines ask with VAT, by the rate or by its own row,
    or its «Всего по акту». A correction takes its sum back, with the VAT that is known of it."""
    lines = kopecks(sum((Fraction(line.claimed_total) for line in act.lines), Fraction(0)))
    by_rate = None if rate is None else kopecks(lines * rate / 100)
    by_row = Fraction(act.declared_vat_rub or 0)
    if act.is_storno:
        return lines + (by_row if by_rate is None else by_rate)
    return max(lines + vat for vat in (Fraction(0), by_rate or Fraction(0), by_row, *_beyond(act, lines)))


def _beyond(act: ParsedKS2Act, lines: Fraction) -> list[Fraction]:
    return [] if act.printed_gross is None else [Fraction(act.printed_gross) - lines]


def _approved(item: EstimateItem) -> Reading:
    """The estimate's own line: its volume, and its price per base unit with a kopeck of rounding."""
    size = Fraction(parse_unit(item.unit).scale_to_base)
    return Reading(item, Fraction(item.approved_qty) * size, Fraction(item.unit_price) / size, KOPECK / size)


def _dearer(one: Reading, other: Reading, volume: Fraction) -> bool:
    """Whether a volume costs more at one price than at another beyond the rounding of both."""
    gap = one.price - other.price
    return gap > one.rounding + other.rounding and gap * abs(volume) > SUM_TOLERANCE


def disagreements(
    gge: str,
    acts: Sequence[str],
    res: ConstructionAuditResult,
    prior_ks6a_cumulative: Journal | None = None,
    material_substitution_risk_ratio: Decimal = Decimal("0.15"),
    known_prior_act_ids: Iterable[str] | None = None,
    vat_rate_pct: Decimal | None = None,
    confirmed_matches: Matches | None = None,
    accepted_on: date | None = None,
) -> list[str]:
    """Where the core and the reference model differ on one package; nothing when they agree.

    Everything after `res` is what `audit_construction_package` was called with, under the same names.
    A package the core cannot read as a whole (its estimate, its journal, no acts) has one finding and
    nothing to work out.
    """
    try:
        if isinstance(prior_ks6a_cumulative, Mapping):
            for qty in prior_ks6a_cumulative.values():
                read_figure(qty, "ks6a")
        estimate = parse_estimate_full(gge)
        model = ReferenceModel(estimate, prior_ks6a_cumulative, vat_rate_pct)
    except ValueError:
        return [] if res.verdict == "BLOCKED_MALFORMED" else ["an unreadable document was checked"]
    if not acts:
        return [] if res.verdict == "BLOCKED_MALFORMED" else ["an empty package was checked"]
    answer = model.answer(
        acts,
        known_prior_act_ids or (),
        accepted_on,
        material_substitution_risk_ratio,
        confirmed_matches,
    )
    mine = Counter(answer.findings)
    core = Counter((f.act_id, f.line_no, f.finding_type, Fraction(f.overpayment_rub)) for f in res.findings)
    found = [f"the core missed {_named(finding)}" for finding in sorted(mine - core)]
    found += [f"the core reports {_named(finding)} without cause" for finding in sorted(core - mine)]
    proven = sum((rub for *_, rub in answer.findings), Fraction(0)) - answer.reserve
    for what, core_says, model_says in (
        ("the overpayment", res.confirmed_overpayment_rub, proven),
        ("the reserve", res.estimated_material_risk_rub, answer.reserve),
        ("the sum claimed", res.total_claimed_rub, kopecks(answer.claimed)),
        ("the most to pay", res.most_to_pay_rub, answer.to_pay),
        ("the lines returned", res.storno_adjustments_applied, answer.returned_lines),
        ("the journal with the acts in it", res.ks6a_may_hold_the_acts, model.counted_twice(answer)),
    ):
        if Fraction(core_says) != model_says:
            found.append(f"{what} is {core_says}, the reference model gives {_decimal(Fraction(model_says))}")
    # A total typed with parts of a kopeck leaves findings rounded to the kopeck, each by half of one.
    if abs(Fraction(res.supported_rub) - answer.owed) > KOPECK / 2 * (len(answer.findings) + 1):
        found.append(f"the documents bear out {float(answer.owed):.2f}, the core says {res.supported_rub}")
    gaps = {(kind, act, lines) for kind, act, lines in answer.gaps}
    if prior_ks6a_cumulative is None:
        gaps.add(("NO_JOURNAL", "", ()))
    if known_prior_act_ids is None and (prior_ks6a_cumulative is None or len(prior_ks6a_cumulative)):
        gaps.add(("NO_ACCEPTED_ACTS", "", ()))
    for kind, stated in (
        ("ESTIMATE_TOTAL_APART", estimate.total_apart),
        ("FIGURE_NOT_READ", estimate.unread),
    ):
        if stated:
            gaps.add((kind, "", ()))
    if (listed := Counter((gap.kind, gap.act_id, gap.lines) for gap in res.not_checked)) != Counter(gaps):
        found.append(f"not checked: {sorted(listed)}, the reference model gives {sorted(gaps)}")
    if (strangers := {_place(name) for name in res.ks6a_not_in_estimate}) != model.strangers:
        found.append(f"journal works not in the estimate: {strangers} against {model.strangers}")
    if res.verdict == "VERIFIED":
        billed = {key: Fraction(volume) for key, volume in res.volumes.items()}
        for key in sorted(billed.keys() | answer.after.keys()):
            core_has, model_has = billed.get(key, Fraction(0)), answer.after.get(key, Fraction(0))
            if core_has != model_has:
                found.append(f"{float(core_has):g} of {key} billed in all, not {float(model_has):g}")
        # «Fine to pay» never adds volume above the estimate, whatever the acts were split into.
        for approved in map(_approved, model.items):
            key, before = approved.item.key, answer.before.get(approved.item.key, Fraction(0))
            after = answer.after.get(key, before)
            if after > max(approved.volume, before):
                own = Fraction(parse_unit(approved.item.unit).scale_to_base)
                found.append(
                    f"VERIFIED pays {float(after / own):g} of {key}, "
                    f"the estimate approves {approved.item.approved_qty}"
                )
    return found


def _place(name: str) -> tuple[str, str, str]:
    """«section::code#number» of a journal row back in its parts."""
    section, _, tail = name.rpartition("::")
    code, _, number = tail.partition("#")
    return code_key(code), section, number


def _named(finding: Finding) -> str:
    act, line, finding_type, rub = finding
    where = f"act {act} line {line}" if line else f"act {act}"
    return f"{finding_type} of {_decimal(rub):.2f} RUB in {where}"
