"""The check of a construction package: KS-2 acts against the approved estimate and the KS-6a journal.

One pass over the acts, no model calls. This module keeps the running totals: what every estimate
position has been billed so far, what the corrections have returned, and the sums of each act. Whether
a line breaks a rule is decided by the pure functions of provero/rules.py.

Volume is counted over the whole package. The corrections come first: a correction gives volume back,
and an act that bills it again is in order wherever the two files stand in the archive. Which act goes
above the estimate is decided by their dates (provero/order.py); where a date is missing and could
change that, the answer asks for it.
"""

from __future__ import annotations

import dataclasses
import functools
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from provero.act import KS2Line, ParsedKS2Act, parse_ks2_act_full
from provero.estimate import EstimateItem, ParsedEstimate, parse_estimate_full
from provero.figures import ZERO, ZERO_RUB, exact, to_kopeck
from provero.grades import Stated
from provero.journal import Journal, checked_journal, read_journal, volumes_text
from provero.keys import act_key, code_key, is_rate_code
from provero.linking import EstimateIndex
from provero.order import ActEntry, in_order_of_events
from provero.rules import (
    ABOVE_THE_LINES,
    GENERAL_VAT_RATES,
    RULES,
    Approved,
    Breach,
    Paid,
    Price,
    act_drift,
    act_gross,
    act_total,
    act_vat,
    correction_grade,
    correction_price,
    correction_within_its_act,
    correction_within_volume,
    dearest,
    grade_changed,
    grade_of,
    journal_unit_does_not_convert,
    journal_volume_nameless,
    journal_volume_unplaced,
    line_arithmetic,
    price_above,
    repeated_act,
    units_do_not_convert,
    vat_of,
    vat_rate_on,
    volume_above,
)
from provero.strict_xml import text_sha256
from provero.unit_normalizer import common_base


@dataclass(frozen=True)
class AuditFinding:
    """Concrete, citable discrepancy found during deterministic audit."""

    finding_type: str
    act_id: str
    line_no: int
    gge_code: str
    overpayment_rub: Decimal
    detail: str
    val_level: str = "VAL-2"


@dataclass(frozen=True)
class NotChecked:
    """What no rule could look at, because a document does not say. The kinds are in docs/RULES.md.

    A finding says that two documents disagree, an empty list of findings that they do not, and this
    list says about what: silence of the program is never to be read as «checked».
    """

    kind: str
    act_id: str = ""
    lines: tuple[int, ...] = ()
    names: tuple[str, ...] = ()  # of the figures of a document the program does not know


@dataclass
class ConstructionAuditResult:
    """Structured deterministic audit output for a construction package."""

    object_id: str
    verdict: str  # VERIFIED | BLOCKED_OVERPAYMENT | BLOCKED_MALFORMED
    acts_checked: int
    acts_clean: int
    findings: list[AuditFinding] = field(default_factory=list)
    total_overpayment_rub: Decimal = Decimal("0.00")
    confirmed_overpayment_rub: Decimal = Decimal("0.00")
    estimated_material_risk_rub: Decimal = Decimal("0.00")
    total_claimed_rub: Decimal = Decimal("0.00")
    # What the estimate and the journal bear out of the lines' sum: every line at its total less its
    # findings (the reserve for a changed grade aside), and nothing for a work whose volume in the
    # journal could not be counted (R-21).
    supported_rub: Decimal = Decimal("0.00")
    vat_rate_pct: Decimal | None = None
    total_claimed_vat_rub: Decimal | None = None
    total_claimed_gross_rub: Decimal | None = None
    # The most the checked acts can be paid by, VAT included, whatever their rates: for the limit above
    # which a person signs.
    most_to_pay_rub: Decimal = ZERO_RUB
    storno_adjustments_applied: int = 0
    estimate_format: str = "gge"
    # False when no KS-6a journal was given: the volumes of earlier acts are unknown, so a repeated
    # bill for work already paid could not be checked (an empty journal says «no earlier acts»).
    prior_volumes_known: bool = True
    # The acts bill above the estimate (R-01), the journal has each of their works in no smaller a volume,
    # and counted once all of it fits: the journal was taken after these works, or they are paid already.
    ks6a_may_hold_the_acts: bool = False
    # Journal rows that name nothing in the estimate: works of another estimate, or a slip in a code.
    # Their volumes take no part in the check, and the report says so.
    ks6a_not_in_estimate: list[str] = field(default_factory=list)
    not_checked: list[NotChecked] = field(default_factory=list)
    # Lines whose own code found nothing and which were checked against an estimate position a model
    # proposed and a person confirmed (provero_ai, version 0.2; see provero/model_matches.py).
    model_matches: list[dict[str, object]] = field(default_factory=list)
    # The documents the verdict is about, so a protocol cannot be carried over to another act:
    # SHA-256 of the estimate text, and for every act checked its number, date, sums and SHA-256.
    estimate_sha256: str = ""
    checked_acts: list[dict[str, object]] = field(default_factory=list)
    # What every position has been billed since the start of the works, the journal and these acts
    # together, by its key and in base units. For provero/lot.py; the answer does not print it.
    volumes: dict[str, Decimal] = field(default_factory=dict)
    llm_calls: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        out: dict = {
            "object_id": self.object_id,
            "estimate_format": self.estimate_format,
            "verdict": self.verdict,
            "acts_checked": self.acts_checked,
            "acts_clean": self.acts_clean,
            "total_claimed_rub": str(self.total_claimed_rub),
            "most_to_pay_rub": str(self.most_to_pay_rub),
            "supported_rub": str(self.supported_rub),
            "total_overpayment_rub": str(self.total_overpayment_rub),
            "confirmed_overpayment_rub": str(self.confirmed_overpayment_rub),
            "estimated_material_risk_rub": str(self.estimated_material_risk_rub),
            "storno_adjustments_applied": self.storno_adjustments_applied,
            "prior_volumes_known": self.prior_volumes_known,
            "ks6a_may_hold_the_acts": self.ks6a_may_hold_the_acts,
            "ks6a_not_in_estimate": list(self.ks6a_not_in_estimate),
            "not_checked": [
                {
                    "kind": gap.kind,
                    "act_id": gap.act_id,
                    "lines": list(gap.lines),
                    "names": list(gap.names),
                }
                for gap in self.not_checked
            ],
            "model_matches": list(self.model_matches),
            "estimate_sha256": self.estimate_sha256,
            "checked_acts": list(self.checked_acts),
            "llm_calls": self.llm_calls,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "findings": [
                {
                    "finding_type": f.finding_type,
                    "act_id": f.act_id,
                    "line_no": f.line_no,
                    "gge_code": f.gge_code,
                    "overpayment_rub": str(f.overpayment_rub),
                    "detail": f.detail,
                    "val_level": f.val_level,
                }
                for f in self.findings
            ],
        }
        if self.vat_rate_pct is not None:
            out["vat_rate_pct"] = str(self.vat_rate_pct)
            out["total_claimed_vat_rub"] = str(self.total_claimed_vat_rub)
            out["total_claimed_gross_rub"] = str(self.total_claimed_gross_rub)
        return out


@dataclass
class _Position:
    """An estimate position during a run, its volumes in the base unit of its measure."""

    approved: Approved
    prior: Decimal  # billed before this package: the journal less the corrections of earlier acts
    # Billed so far: `prior` less the corrections of this package's acts, plus the lines read.
    volume: Decimal
    in_doubt: bool  # the journal states a volume for this work that could not be counted (R-21)
    doubt_reported: bool = False  # once, with the first line of the work


class _Reading(NamedTuple):
    """A line at the position it bills, in base units."""

    line: KS2Line
    position: _Position
    price: Price
    volume: Decimal
    worth: Decimal  # its quantity times its price, to the kopeck
    wrong_sum: Breach | None  # R-05: its total is not that
    grade: Stated | None  # the grade it states, where the estimate names one


class _Billed:
    """What an act that a correction of this package names bills of one position, and what has gone back.
    Volumes are in base units, and the two ledgers by the price of a base unit."""

    def __init__(self, lines: Sequence[tuple[Price, Decimal]] = ()) -> None:
        self.volume = sum((volume for _, volume in lines), ZERO)
        self.returned = ZERO
        self.prices = [price for price, _ in lines]
        self.at_price: dict[Decimal, Decimal] = {}
        self._returned_at: dict[Decimal, Decimal] = {}
        for price, volume in lines:
            self.at_price[price.each] = self.at_price.get(price.each, ZERO) + volume

    @functools.cached_property
    def highest(self) -> Price:
        """The highest price of the position in the act, which has one if it bills the position."""
        return dearest(self.prices)

    def paid(self, price: Price) -> Paid | None:
        """What a correction at this price is held to; None for a position the act does not bill."""
        if not self.prices:
            return None
        if (billed := self.at_price.get(price.each)) is None:
            return Paid(self.highest)
        return Paid(self.highest, max(billed - self._returned_at.get(price.each, ZERO), ZERO))

    def give_back(self, price: Price, volume: Decimal) -> None:
        """Count a correction's volume, a negative one, as returned."""
        self.returned -= volume
        self._returned_at[price.each] = self._returned_at.get(price.each, ZERO) - volume


class _Draw(NamedTuple):
    """A line that draws on a volume other acts of the package may draw on too."""

    work: _ActInWork
    line_no: int
    price: Price
    volume: Decimal  # in base units, and never negative: a correction draws what it returns


@dataclass
class _File:
    """A file of the package and what the check has found in it."""

    act_id: str
    findings: list[AuditFinding] = field(default_factory=list)
    claimed: Decimal = ZERO_RUB  # what it asks to pay, without VAT


@dataclass(kw_only=True)
class _ActInWork(_File):
    """An act whose lines are checked, and what they have given so far."""

    act: ParsedKS2Act
    corrected: _ActInWork | None  # the act of this package that a correction names
    sha256: str
    vat_day: date | None  # the day the VAT rate is taken on
    vat_rate: Decimal | None
    matches: Mapping[int, tuple[int, str]]
    # The sums over the lines no rule has taken money from: the act's drift is counted on them.
    sound_claimed: Decimal = ZERO_RUB
    sound_expected: Decimal = ZERO_RUB
    # For an act a correction of this package names: what it bills, by position.
    bill: dict[str, _Billed] | None = None
    # The lines checked against a position a person confirmed, as the protocol names them.
    model_matches: list[dict[str, object]] = field(default_factory=list)
    # The lines that do not say all of the grade the estimate names, or say two of them.
    without_grade: list[int] = field(default_factory=list)
    # The lines of the positions whose price is taken without some figures of the estimate, with these.
    unread: dict[int, tuple[str, ...]] = field(default_factory=dict)
    # The lines of an act without a date whose findings its date could change.
    without_date: set[int] = field(default_factory=set)


class _PackageAudit:
    """One run: the estimate, the journal, and what the acts read so far have billed."""

    def __init__(
        self,
        estimate: ParsedEstimate,
        journal: Journal,
        *,
        risk_ratio: Decimal,
        accepted_acts: Iterable[str],
        matches: Mapping[str, Mapping[int, tuple[int, str]]],
        accepted_on: date | None,
        journal_given: bool,
    ) -> None:
        self.estimate = estimate
        self.index = EstimateIndex(estimate.items)
        self.journal = read_journal(journal, self.index)
        self.journal_given = journal_given
        self.risk_ratio = risk_ratio
        self.matches = matches
        self.accepted_on = accepted_on
        self.proven = ZERO_RUB
        self.reserve = ZERO_RUB
        self.doubtful = ZERO_RUB  # owed by the lines whose work the journal leaves in doubt
        self.storno_applied = 0
        self._positions: dict[str, _Position] = {}
        # What the journal could not place is reported once: for a rate code, and for its nameless rows.
        self._doubted_codes: set[str] = set()
        self._doubted_nameless = False
        # Acts are told apart by `act_key`: a letter of the other alphabet makes no new act.
        self._accepted_acts = {act_key(number) for number in accepted_acts}
        self._acts_seen: dict[str, list[ParsedKS2Act]] = {}  # by number, every act that has it
        # The ordinary acts of this package by number: a correction undoes lines of the act it names,
        # at the price that act was paid by.
        self._acts: dict[str, _ActInWork] = {}

    def run(self, entries: list[ActEntry]) -> ConstructionAuditResult:
        files = [self._admit(*entry) for entry in in_order_of_events(entries)]
        works = [file for file in files if isinstance(file, _ActInWork)]
        for work in sorted(works, key=lambda work: not work.act.is_storno):  # the corrections first
            for at, line in enumerate(work.act.lines, start=1):
                self._check_line(work, at, line)
        for work in works:
            self._check_sums(work)
        self._ask_for_dates(works)
        return self._result(files, works)

    def _add(
        self,
        file: _File,
        breach: Breach | None,
        code: str,
        line_no: int = 0,
        act_id: str | None = None,
    ) -> bool:
        """Record a breach, if there is one, among the findings of an act. True when it was.

        Its money is kept to the kopeck, as an act prints it: a total typed with more digits would
        otherwise leave a finding no protocol can state.
        """
        if breach is None:
            return False
        rub = to_kopeck(max(breach.rub, ZERO_RUB))
        file.findings.append(
            AuditFinding(
                finding_type=breach.finding_type,
                act_id=file.act_id if act_id is None else act_id,
                line_no=line_no,
                gge_code=code,
                overpayment_rub=rub,
                detail=breach.detail,
                val_level=RULES[breach.finding_type].level,
            )
        )
        if breach.reserve:
            self.reserve += rub
        else:
            self.proven += rub
        return True

    # --- an act ---

    def _refused(self, act_id: str, breach: Breach, code: str) -> _File:
        """A file whose lines are not checked."""
        file = _File(act_id)
        self._add(file, breach, code)
        # The money of a repeated act was asked for too, and all of it is stopped.
        file.claimed = to_kopeck(breach.rub)
        return file

    def _admit(self, place: int, text: str, parsed: ParsedKS2Act | Exception) -> _File:
        """The act ready for its lines, or stopped by its file (R-16) or its number (R-11, R-12)."""
        if isinstance(parsed, Exception):
            breach = Breach("MALFORMED_XML", f"Invalid KS-2 XML: {parsed}")
            return self._refused(f"ACT-{place}", breach, "N/A")
        key, ref_key = act_key(parsed.act_id), act_key(parsed.ref_act_id)
        same_number = self._acts_seen.setdefault(key, [])
        # A repeated act (a correction too): one the customer has already accepted, or one that is in
        # this package twice. Its volume may still fit the estimate, so the number is the only thing
        # that tells a second payment for the same works from the next month's act.
        if key in self._accepted_acts or same_number:
            breach = repeated_act(
                parsed.act_id,
                sum((line.claimed_total for line in parsed.lines), ZERO_RUB),
                accepted=key in self._accepted_acts,
                copy=any(map(parsed.says_the_same, same_number)),
            )
            same_number.append(parsed)
            return self._refused(parsed.act_id, breach, "ACT-ID")
        same_number.append(parsed)
        corrected = self._acts.get(ref_key)
        if parsed.is_storno and corrected is None and ref_key not in self._accepted_acts:
            detail = (
                f"Storno act {parsed.act_id!r} references unknown base act {parsed.ref_act_id!r} "
                f"(neither among the accepted acts nor an ordinary act of this package)"
            )
            return self._refused(parsed.act_id, Breach("UNVERIFIED_STORNO_REF", detail), "STORNO-REF")
        vat_day = self._vat_day(parsed, corrected)
        sha256 = text_sha256(text)
        work = _ActInWork(
            parsed.act_id,
            act=parsed,
            corrected=corrected,
            sha256=sha256,
            vat_day=vat_day,
            vat_rate=vat_rate_on(self.estimate.vat_rate_pct, vat_day),
            matches=self.matches.get(sha256, {}),
        )
        if not parsed.is_storno:
            self._acts[key] = work
        return work

    def _vat_day(self, act: ParsedKS2Act, corrected: _ActInWork | None) -> date | None:
        """The day an act's VAT rate is taken on: the day of acceptance when 1C gives it, else the
        act's own. A correction is taxed as the works it corrects, an act of 2025 at 20 % in 2026 too;
        the day of an act accepted before this package is not known here."""
        if act.is_storno:
            return None if corrected is None else corrected.vat_day
        return max((day for day in (act.act_date, self.accepted_on) if day is not None), default=None)

    # --- a line ---

    def _check_line(self, work: _ActInWork, at: int, line: KS2Line) -> None:
        asked = line.claimed_total
        work.claimed += asked
        item = self.index.find_line(line)
        if item is None and (item := self._confirmed(work, at, line)) is not None:
            work.model_matches.append(_match_record(line, item))
        if item is None:
            finding_type, detail = self.index.why_not_found(line)
            self._add(work, Breach(finding_type, detail, max(asked, ZERO_RUB)), line.work, line.line_no)
            return
        worth = to_kopeck(line.billed_qty * line.unit_price)
        wrong_sum = line_arithmetic(line, worth)
        sizes = common_base(line.unit, item.unit)
        if sizes is None:
            self._add(work, wrong_sum, line.work, line.line_no)
            left = asked if wrong_sum is None else asked - wrong_sum.rub
            self._add(work, units_do_not_convert(line, item, left), line.work, line.line_no)
            return
        reading = _Reading(
            line,
            position=self._positions.get(item.key) or self._open(item, sizes[1]),
            price=Price(line.unit_price, sizes[0]),
            volume=line.billed_qty * sizes[0],
            worth=worth,
            wrong_sum=wrong_sum,
            grade=grade_of(line, item),
        )
        if item.material_grade and (reading.grade is None or not reading.grade.whole):
            work.without_grade.append(line.line_no)
        if item.unread:
            work.unread[line.line_no] = item.unread
        if work.act.is_storno:
            self._check_correction(work, reading)
        else:
            self._check_billed(work, reading)

    def _check_billed(self, work: _ActInWork, reading: _Reading) -> None:
        """A line of an ordinary act: price, volume and grade, each on what the rules before it left."""
        line, position, price, volume, worth, wrong_sum, grade = reading
        approved, code, line_no = position.approved, line.work, line.line_no
        owed = line.claimed_total if wrong_sum is None else line.claimed_total - wrong_sum.rub
        dear = price_above(approved, price, volume, owed)
        if dear is not None:
            owed -= dear.rub
        allowed = price if dear is None else approved.price
        too_much = volume_above(approved, position.prior, position.volume, volume, allowed, owed)
        if too_much is not None:
            owed -= too_much.rub
        position.volume += volume
        if wrong_sum is None and dear is None and too_much is None:
            work.sound_claimed += line.claimed_total
            work.sound_expected += worth
        self._add(work, wrong_sum, code, line_no)
        if self._doubt_journal(work, line, position):
            self.doubtful += owed
        self._add(work, grade_changed(grade, approved.item, owed, self.risk_ratio), code, line_no)
        self._add(work, dear, code, line_no)
        self._add(work, too_much, code, line_no)

    def _check_correction(self, work: _ActInWork, reading: _Reading) -> None:
        """A line of a correction: it returns volume only when its price, grade and volume hold."""
        line, position, price, volume, worth, wrong_sum, grade = reading
        act, corrected, code, line_no = work.act, work.corrected, line.work, line.line_no
        approved, key = position.approved, position.approved.item.key
        billed = _Billed() if corrected is None else self._bill(corrected).setdefault(key, _Billed())
        paid = billed.paid(price)
        asked = line.claimed_total if wrong_sum is None else line.claimed_total - wrong_sum.rub
        wrong_price = correction_price(act, approved, price, paid, volume, asked)
        if wrong_price is None and wrong_sum is None:
            work.sound_claimed += line.claimed_total
            work.sound_expected += worth
        elif wrong_price is not None and wrong_sum is not None:
            # At a price above the one it was paid by, the line owes the return at the price paid.
            owed = max(worth, (paid or Paid(approved.price)).due(price, volume))
            wrong_sum = wrong_sum._replace(rub=max(line.claimed_total - owed, ZERO_RUB))
        self._add(work, wrong_sum, code, line_no)
        self._doubt_journal(work, line, position)
        if self._add(work, wrong_price, code, line_no):
            return
        if self._add(work, correction_grade(grade, approved.item), code, line_no):
            return
        if corrected is None:
            too_much = correction_within_volume(
                act, approved, volume, position.prior, journal_given=self.journal_given
            )
            if self._add(work, too_much, code, line_no):
                return
            position.prior += volume
        else:
            too_much = correction_within_its_act(act, approved, billed.volume, billed.returned - volume)
            if self._add(work, too_much, code, line_no):
                return
            billed.give_back(price, volume)
        position.volume += volume
        self.storno_applied += 1

    def _confirmed(self, work: _ActInWork, at: int, line: KS2Line) -> EstimateItem | None:
        """The position a person confirmed for a line whose own code links to nothing (a model
        proposed it, provero_ai). Money is checked against it as against any other position."""
        if at not in work.matches:
            return None
        line_no, key = work.matches[at]
        if line_no != line.line_no or key not in self.estimate.items:
            raise ValueError("The model matches file does not fit this act and estimate")
        return self.estimate.items[key]

    def _open(self, item: EstimateItem, unit_size: Decimal) -> _Position:
        """The running totals of a position, from the first line that bills it."""
        approved = Approved(item, Price(item.unit_price, unit_size), item.approved_qty * unit_size)
        prior = self.journal.volumes.get(item.key, ZERO)
        in_doubt = code_key(item.code) in self.journal.unplaced or item.key in self.journal.other_unit
        position = self._positions[item.key] = _Position(approved, prior, prior, in_doubt)
        return position

    def _bill(self, work: _ActInWork) -> dict[str, _Billed]:
        """What an act of this package bills, by position: read once, for the first correction of it."""
        if work.bill is None:
            lines: dict[str, list[tuple[Price, Decimal]]] = {}
            for line, item, size in self._placed(work):
                lines.setdefault(item.key, []).append((Price(line.unit_price, size), line.billed_qty * size))
            work.bill = {key: _Billed(of_position) for key, of_position in lines.items()}
        return work.bill

    def _placed(self, work: _ActInWork) -> Iterator[tuple[KS2Line, EstimateItem, Decimal]]:
        """The lines of an act that can be compared with the estimate: each with its position and the
        size of its unit in base units."""
        for at, line in enumerate(work.act.lines, start=1):
            item = self.index.find_line(line) or self._confirmed(work, at, line)
            sizes = common_base(line.unit, item.unit) if item is not None else None
            if item is not None and sizes is not None:
                yield line, item, sizes[0]

    def _doubt_journal(self, work: _ActInWork, line: KS2Line, position: _Position) -> bool:
        """R-21: the journal states a volume for the work this line bills, and it could not be counted.
        True for every such line; the finding is one for each thing the journal leaves unsaid."""
        item, journal = position.approved.item, self.journal
        if position.in_doubt and not position.doubt_reported:
            position.doubt_reported = True
            code = code_key(item.code)
            if code in journal.unplaced and code not in self._doubted_codes:
                self._doubted_codes.add(code)
                rows = volumes_text(journal.unplaced[code])
                breach = journal_volume_unplaced(item.code, rows, self.index.by_code[code])
                self._add(work, breach, item.code, act_id="KS6A")
            if item.key in journal.other_unit:
                breach = journal_unit_does_not_convert(item, volumes_text(journal.other_unit[item.key]))
                self._add(work, breach, item.code, act_id="KS6A")
        # Journal rows that no position takes may be this very work, unless rate codes tell them apart.
        nameless = bool(journal.nameless) and not (is_rate_code(line.code) and item.code)
        if nameless and not self._doubted_nameless:
            self._doubted_nameless = True
            self._add(work, journal_volume_nameless(volumes_text(journal.nameless)), "--", act_id="KS6A")
        return position.in_doubt or nameless

    # --- the sums of an act ---

    def _check_sums(self, work: _ActInWork) -> None:
        act, claimed, rate = work.act, work.claimed, work.vat_rate
        self._add(work, act_drift(work.sound_claimed, work.sound_expected), "ACT-TOTAL")
        if rate is not None and act.declared_vat_rub is not None:
            self._add(work, act_vat(act.declared_vat_rub, claimed, rate, work.vat_day), "ACT-VAT")
        # The totals the act prints: payment follows them, not the lines (an «Итого» a million above
        # its lines would otherwise be paid with every line in order).
        if act.printed_total is not None:
            self._add(work, act_total(act.printed_total, claimed, len(act.lines)), "ACT-TOTAL")
        if act.printed_gross is not None:
            base = act.printed_total if act.printed_total is not None else claimed
            if act.declared_vat_rub is not None:
                sums = [base + act.declared_vat_rub]
            else:  # no VAT row: the total holds no VAT, or the VAT at the act's rate
                sums = [base] if rate is None else [base, base + vat_of(base, rate)]
            self._add(work, act_gross(act.printed_gross, sums), "ACT-GROSS")

    # --- acts without a date ---

    def _ask_for_dates(self, works: Sequence[_ActInWork]) -> None:
        """Name the lines of undated acts whose findings a date could change.

        Acts of a package share volumes: the ordinary ones what the estimate has left of a position,
        the corrections what the act they name bills of it, or what the journal holds of it for an
        earlier act. While there is enough for all, their order decides nothing. When there is not, the
        later act goes without, and an undated one may be the later or the earlier (theorem 5 of
        docs/FORMAL_MODEL.md).
        """
        if all(work.act.act_date is not None for work in works):
            return
        # By position, and by the act whose volume the lines move: an ordinary act its own («»), a
        # correction that of the act it names.
        draws: dict[tuple[str, bool, str], list[_Draw]] = {}
        for work in works:
            of = "" if work.corrected is None else work.corrected.act_id
            for line, item, size in self._placed(work):
                volume = (line.billed_qty * size).copy_abs()
                draw = _Draw(work, line.line_no, Price(line.unit_price, size), volume)
                draws.setdefault((item.key, work.act.is_storno, of), []).append(draw)
        for (key, returns, _), asking in draws.items():
            position, corrected = self._positions[key], asking[0].work.corrected
            if not returns:
                before = position.volume - _volume_of(asking)
                _share(max(position.approved.limit, position.prior) - before, asking)
            elif corrected is None:
                _share(self.journal.volumes.get(key, ZERO), asking)
            else:
                billed = self._bill(corrected)[key]
                _share(billed.volume, asking)
                # At a price of its own the act has only so much, and the rest is held to the highest.
                for price, there in billed.at_price.items():
                    alike = [draw for draw in asking if draw.price.each == price]
                    rest = _volume_of(alike) - there
                    if any(draw.price.differs_from(billed.highest, rest) for draw in alike):
                        _share(there, alike)

    # --- the result ---

    def _result(self, files: Sequence[_File], works: Sequence[_ActInWork]) -> ConstructionAuditResult:
        claimed = to_kopeck(sum((file.claimed for file in files), ZERO_RUB))
        # One VAT rate for the package, unless its acts fall on both sides of 1 January 2026.
        rates = {work.vat_rate for work in works} or {self.estimate.vat_rate_pct}
        rate = next(iter(rates)) if len(rates) == 1 else None
        vat = vat_of(claimed, rate) if rate is not None else None
        findings = [finding for file in files for finding in file.findings]
        above = sum((f.overpayment_rub for f in findings if f.finding_type in ABOVE_THE_LINES), ZERO_RUB)
        return ConstructionAuditResult(
            object_id=self.estimate.object_id,
            estimate_format=self.estimate.source_format,
            verdict=_verdict(findings),
            acts_checked=len(files),
            # Clean means no finding of this act. A finding about the journal (R-21, «KS6A») is recorded
            # while the first act that bills the code is read, but it is not that act's fault.
            acts_clean=sum(all(f.act_id != work.act_id for f in work.findings) for work in works),
            findings=findings,
            total_overpayment_rub=self.proven + self.reserve,
            confirmed_overpayment_rub=self.proven,
            estimated_material_risk_rub=self.reserve,
            total_claimed_rub=claimed,
            supported_rub=claimed - (self.proven - above) - to_kopeck(self.doubtful),
            vat_rate_pct=rate,
            total_claimed_vat_rub=vat,
            total_claimed_gross_rub=None if vat is None else claimed + vat,
            most_to_pay_rub=sum((_most_to_pay(work) for work in works), ZERO_RUB),
            storno_adjustments_applied=self.storno_applied,
            ks6a_may_hold_the_acts=self._journal_may_hold_the_acts(findings),
            ks6a_not_in_estimate=list(self.journal.strangers),
            not_checked=[gap for work in works for gap in _not_checked(work)],
            model_matches=[match for work in works for match in work.model_matches],
            checked_acts=[_act_record(work) for work in works],
            volumes=self.journal.volumes | {key: place.volume for key, place in self._positions.items()},
        )

    def _journal_may_hold_the_acts(self, findings: Iterable[AuditFinding]) -> bool:
        billed = [place for place in self._positions.values() if place.volume > place.prior]
        return any(finding.finding_type == "DOUBLE_BILLING" for finding in findings) and all(
            place.volume - place.prior <= place.prior <= place.approved.limit for place in billed
        )


def _volume_of(draws: Iterable[_Draw]) -> Decimal:
    return sum((draw.volume for draw in draws), ZERO)


def _share(there: Decimal, asking: Sequence[_Draw]) -> None:
    """Mark the undated acts among those that ask together for more of a volume than there is."""
    drawing = [draw for draw in asking if draw.volume]
    if len({draw.work.act_id for draw in drawing}) > 1 and ZERO < there < _volume_of(drawing):
        for work, line_no, *_ in drawing:
            if work.act.act_date is None:
                work.without_date.add(line_no)


def _match_record(line: KS2Line, item: EstimateItem) -> dict[str, object]:
    """What the report says of a line whose position a person confirmed."""
    return {
        "act_id": line.act_id,
        "line_no": line.line_no,
        "code": line.code,
        "estimate_key": item.key,
        "estimate_name": item.name,
    }


def _not_checked(work: _ActInWork) -> Iterator[NotChecked]:
    """What an act does not say, and so the rule that would have looked at it."""
    act, rate = work.act, work.vat_rate
    if not act.numbered:
        yield NotChecked("NO_ACT_NUMBER", act.act_id)
    if work.without_date:
        yield NotChecked("NO_ACT_DATE", act.act_id, tuple(sorted(work.without_date)))
    if work.unread:
        names = dict.fromkeys(name for of_line in work.unread.values() for name in of_line)
        yield NotChecked("FIGURE_NOT_READ", act.act_id, tuple(work.unread), tuple(names))
    if work.without_grade:
        yield NotChecked("GRADE_NOT_STATED", act.act_id, tuple(work.without_grade))
    if act.printed_total is None and act.printed_gross is None:
        yield NotChecked("NO_ACT_TOTAL", act.act_id)
    if act.declared_vat_rub is not None:
        if rate is None:
            yield NotChecked("NO_VAT_RATE", act.act_id)
        elif work.vat_day is None and rate in GENERAL_VAT_RATES:
            yield NotChecked("NO_VAT_DAY", act.act_id)
    elif rate is not None and act.printed_gross is None:
        yield NotChecked("NO_VAT_ROW", act.act_id)


def _verdict(findings: Sequence[AuditFinding]) -> str:
    if any(RULES[f.finding_type].level == "VAL-0" for f in findings):
        return "BLOCKED_MALFORMED"
    return "BLOCKED_OVERPAYMENT" if findings else "VERIFIED"


def _most_to_pay(work: _ActInWork) -> Decimal:
    """The most an act can be paid by: its lines with VAT at its rate or by its own row, or the «Всего по
    акту» it prints. A correction returns its sum with VAT as far as that is known."""
    act, net = work.act, to_kopeck(work.claimed)
    vat = None if work.vat_rate is None else vat_of(net, work.vat_rate)
    if act.is_storno:
        return net + (vat if vat is not None else act.declared_vat_rub or ZERO_RUB)
    return max(
        net, net + (vat or ZERO_RUB), net + (act.declared_vat_rub or ZERO_RUB), act.printed_gross or net
    )


def _act_record(work: _ActInWork) -> dict[str, object]:
    """What the protocol says of a checked act, so that 1C can tell it from any other. Its sums are in
    whole kopecks and add up."""
    act, net = work.act, to_kopeck(work.claimed)
    vat = vat_of(net, work.vat_rate) if work.vat_rate is not None else None
    return {
        "act_id": act.act_id,
        "act_date": act.act_date.isoformat() if act.act_date is not None else "",
        "is_storno": act.is_storno,
        "claimed_rub": str(net),
        "vat_rub": "" if vat is None else str(vat),
        "gross_rub": "" if vat is None else str(net + vat),
        "sha256": work.sha256,
    }


def _stopped(breach: Breach, act_id: str, **known: object) -> ConstructionAuditResult:
    """The result of a package that cannot be read: one finding and nothing checked."""
    level = RULES[breach.finding_type].level
    findings = [AuditFinding(breach.finding_type, act_id, 0, "N/A", breach.rub, breach.detail, level)]
    return ConstructionAuditResult(
        verdict=_verdict(findings),
        acts_clean=0,
        findings=findings,
        **known,  # type: ignore[arg-type]
    )


def _checked(
    gge_xml: str,
    ks2_acts_xml: list[str],
    journal: Journal | None,
    vat_rate_pct: Decimal | None,
    risk_ratio: Decimal,
    accepted_acts: Iterable[str] | None,
    matches: Mapping[str, Mapping[int, tuple[int, str]]],
    accepted_on: date | None,
) -> ConstructionAuditResult:
    try:
        prior = checked_journal({} if journal is None else journal)
    except ValueError as exc:
        breach = Breach("MALFORMED_KS6A", f"Invalid KS-6a ledger value: {exc}")
        return _stopped(breach, "KS6A", object_id="MALFORMED-KS6A", acts_checked=len(ks2_acts_xml))
    try:
        estimate = parse_estimate_full(gge_xml)
    except ValueError as exc:
        breach = Breach("MALFORMED_XML", f"Invalid estimate XML: {exc}")
        return _stopped(breach, "ESTIMATE", object_id="MALFORMED-ESTIMATE", acts_checked=len(ks2_acts_xml))
    if vat_rate_pct is not None:
        if not vat_rate_pct.is_finite() or not ZERO <= vat_rate_pct <= Decimal("100"):
            raise ValueError(f"VatRate must be in [0, 100], got {vat_rate_pct}")
        if estimate.vat_rate_pct is None:
            estimate = dataclasses.replace(estimate, vat_rate_pct=vat_rate_pct)
    if not ks2_acts_xml:
        breach = Breach("EMPTY_PACKAGE", "No KS-2 acts supplied; empty package cannot be marked VERIFIED")
        return _stopped(
            breach,
            "PACKAGE",
            object_id=estimate.object_id,
            estimate_format=estimate.source_format,
            acts_checked=0,
        )

    entries: list[ActEntry] = []
    for place, text in enumerate(ks2_acts_xml, start=1):
        try:
            entries.append((place, text, parse_ks2_act_full(text)))
        except ValueError as exc:
            entries.append((place, text, exc))
    result = _PackageAudit(
        estimate,
        prior,
        risk_ratio=risk_ratio,
        accepted_acts=accepted_acts or (),
        matches=matches,
        accepted_on=accepted_on,
        journal_given=journal is not None,
    ).run(entries)
    result.prior_volumes_known = journal is not None
    result.not_checked[:0] = _not_checked_in_any(estimate, journal, accepted_acts)
    return result


def _not_checked_in_any(
    estimate: ParsedEstimate, journal: Journal | None, accepted_acts: Iterable[str] | None
) -> Iterator[NotChecked]:
    """What the documents of the package leave unsaid for all its acts."""
    if journal is None:
        yield NotChecked("NO_JOURNAL")
    if accepted_acts is None and (journal is None or len(journal)):
        # An empty journal says that there were no earlier acts, and then there is no list to ask for.
        yield NotChecked("NO_ACCEPTED_ACTS")
    if estimate.total_apart:
        yield NotChecked("ESTIMATE_TOTAL_APART")
    if estimate.unread:
        yield NotChecked("FIGURE_NOT_READ", names=estimate.unread)


@exact
def audit_construction_package(
    gge_xml: str,
    ks2_acts_xml: list[str],
    prior_ks6a_cumulative: Journal | None = None,
    material_substitution_risk_ratio: Decimal = Decimal("0.15"),
    known_prior_act_ids: set[str] | None = None,
    vat_rate_pct: Decimal | None = None,
    confirmed_matches: Mapping[str, Mapping[int, tuple[int, str]]] | None = None,
    accepted_on: date | None = None,
) -> ConstructionAuditResult:
    """Check KS-2 acts against the approved estimate and the KS-6a journal.

    `prior_ks6a_cumulative` is the journal as it stood before this package: rows with their units
    (`provero.journal.JournalRow`), or a mapping «[section::]code[#position number]» -> volume in the
    estimate's units. None says that no journal was given, an empty one that there were no acts.

    `accepted_on` is the day the customer accepts the acts, from 1C. VAT follows the day works are
    handed over and accepted (п. 1 ст. 167 НК РФ), and a check made before acceptance cannot read it
    from the act: an act drawn up on 30 December 2025 and signed on 20 January 2026 is taxed at
    22 %. Without it the act's own date stands; acceptance cannot come before it, so the later of
    the two counts.

    `vat_rate_pct` is the contractor's VAT rate for an estimate that states none: the Minstroy local
    estimate schema carries no VAT, and a contractor on the simplified system may charge 5 or 7 %.

    `confirmed_matches` holds the estimate positions a person confirmed for act lines whose rate code
    finds nothing: SHA-256 of the act text -> the line's place in the act (from 1) -> (its line
    number, the estimate key). A line whose own code finds its position ignores them. The file they
    come from is checked by `provero.model_matches.load_model_matches`.
    """
    started = time.perf_counter()
    result = _checked(
        gge_xml,
        ks2_acts_xml,
        prior_ks6a_cumulative,
        vat_rate_pct,
        material_substitution_risk_ratio,
        known_prior_act_ids,
        confirmed_matches or {},
        accepted_on,
    )
    result.estimate_sha256 = text_sha256(gge_xml)
    result.elapsed_ms = (time.perf_counter() - started) * 1000.0
    return result
