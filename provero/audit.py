"""The check of a construction package: KS-2 acts against the approved estimate and the KS-6a journal.

One pass over the acts in the order of events, no model calls. This module keeps the running totals:
what every estimate position has been billed so far, what the corrections have returned, and the sums
of each act. Whether a line breaks a rule is decided by the pure functions of provero/rules.py.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from provero.act import ActEntry, KS2Line, ParsedKS2Act, corrections_after_their_acts, parse_ks2_act_full
from provero.estimate import EstimateItem, ParsedEstimate, parse_estimate_full
from provero.figures import KOPECK, MAX_FIGURE, ZERO, ZERO_RUB, price_rounding_slack, read_figure
from provero.journal import prior_volumes, read_journal
from provero.keys import act_key, code_key, is_rate_code
from provero.linking import EstimateIndex
from provero.rules import (
    RULES,
    Breach,
    act_drift,
    act_gross,
    act_total,
    act_vat,
    correction_grade,
    correction_price,
    correction_within_its_act,
    correction_within_volume,
    grade_changed,
    journal_volume_nameless,
    journal_volume_unplaced,
    line_arithmetic,
    price_above,
    to_kopeck,
    units_do_not_convert,
    units_out_of_range,
    vat_of,
    vat_rate_on,
    volume_above,
)
from provero.strict_xml import text_sha256
from provero.unit_normalizer import conversion_factor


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
    vat_rate_pct: Decimal | None = None
    total_claimed_vat_rub: Decimal | None = None
    total_claimed_gross_rub: Decimal | None = None
    storno_adjustments_applied: int = 0
    estimate_format: str = "gge"
    # False when no KS-6a journal was given: the volumes of earlier acts are unknown, so a repeated
    # bill for work already paid could not be checked (an empty journal says «no earlier acts»).
    prior_volumes_known: bool = True
    # Journal rows that name nothing in the estimate: works of another estimate, or a slip in a code.
    # Their volumes take no part in the check, and the report says so.
    ks6a_not_in_estimate: list[str] = field(default_factory=list)
    # Lines whose own code found nothing and which were checked against an estimate position a model
    # proposed and a person confirmed (provero_ai, version 0.2; see provero/model_matches.py).
    model_matches: list[dict[str, object]] = field(default_factory=list)
    # The documents the verdict is about, so a protocol cannot be carried over to another act:
    # SHA-256 of the estimate text, and for every act checked its number, date, sums and SHA-256.
    estimate_sha256: str = ""
    checked_acts: list[dict[str, object]] = field(default_factory=list)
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
            "total_overpayment_rub": str(self.total_overpayment_rub),
            "confirmed_overpayment_rub": str(self.confirmed_overpayment_rub),
            "estimated_material_risk_rub": str(self.estimated_material_risk_rub),
            "storno_adjustments_applied": self.storno_adjustments_applied,
            "prior_volumes_known": self.prior_volumes_known,
            "ks6a_not_in_estimate": list(self.ks6a_not_in_estimate),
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


class _Findings:
    """The findings of a run and their money, every rouble of a line counted once.

    Several rules may stop one line. Together they never count more than the line bills (`cap`), and
    the reserve for a changed material takes only what the proven overpayment leaves.
    """

    def __init__(self) -> None:
        self.found: list[AuditFinding] = []
        self._proven: dict[tuple[str, int], Decimal] = {}
        self._reserve: dict[tuple[str, int], Decimal] = {}
        self._cap: dict[tuple[str, int], Decimal] = {}

    def add(
        self,
        breach: Breach | None,
        act_id: str,
        code: str,
        line_no: int = 0,
        *,
        place: int = 0,
        cap: Decimal | None = None,
    ) -> bool:
        """Record a breach, if there is one, for a line (`place` counts lines from 1) or for a sum of
        the act (zero and below). True when a finding was recorded."""
        if breach is None:
            return False
        rub = max(breach.rub, ZERO_RUB).quantize(KOPECK)
        self.found.append(
            AuditFinding(
                finding_type=breach.finding_type,
                act_id=act_id,
                line_no=line_no,
                gge_code=code,
                overpayment_rub=rub,
                detail=breach.detail,
                val_level=RULES[breach.finding_type].level,
            )
        )
        key = (act_id, place)
        sums = self._reserve if breach.reserve else self._proven
        sums[key] = sums.get(key, ZERO_RUB) + rub
        if cap is not None:
            self._cap[key] = max(self._cap.get(key, ZERO_RUB), cap)
        return True

    def money(self) -> tuple[Decimal, Decimal]:
        """The proven overpayment and the reserve for changed materials, over the whole package."""
        proven = reserve = ZERO_RUB
        for key in self._proven.keys() | self._reserve.keys():
            line_proven = self._proven.get(key, ZERO_RUB)
            line_reserve = self._reserve.get(key, ZERO_RUB)
            cap = self._cap.get(key)
            if cap is not None:
                line_proven = min(line_proven, cap)
                line_reserve = min(line_reserve, max(ZERO_RUB, cap - line_proven))
            proven += line_proven
            reserve += line_reserve
        return proven, reserve

    @property
    def verdict(self) -> str:
        if any(RULES[f.finding_type].level == "VAL-0" for f in self.found):
            return "BLOCKED_MALFORMED"
        return "BLOCKED_OVERPAYMENT" if self.found else "VERIFIED"


@dataclass
class _ActInWork:
    """An act while its lines are read: its keys, its VAT rate and its sums so far."""

    act: ParsedKS2Act
    key: str
    ref_key: str
    vat_rate: Decimal | None
    # The day the VAT rate is taken on.
    vat_day: date | None
    matches: Mapping[int, tuple[int, str]]
    claimed: Decimal = ZERO_RUB
    expected: Decimal = ZERO_RUB
    # What the act bills per estimate position, in estimate units, and the highest price it bills it
    # at: this bounds the corrections that name it.
    billed: dict[str, tuple[Decimal, Decimal]] = field(default_factory=dict)


class _PackageAudit:
    """One run: the estimate, the journal, and what the acts read so far have billed."""

    def __init__(
        self,
        estimate: ParsedEstimate,
        prior: Mapping[str, Decimal],
        *,
        risk_ratio: Decimal,
        accepted_acts: Iterable[str],
        matches: Mapping[str, Mapping[int, tuple[int, str]]],
        accepted_on: date | None,
    ) -> None:
        self.estimate = estimate
        self.index = EstimateIndex(estimate.items)
        self.journal = read_journal(prior, self.index)
        self.risk_ratio = risk_ratio
        self.matches = matches
        self.accepted_on = accepted_on
        self.findings = _Findings()
        self.model_matches: list[dict[str, object]] = []
        self.checked_acts: list[dict[str, object]] = []
        self.total_claimed = ZERO_RUB
        self.acts_clean = 0
        self.storno_applied = 0
        # The volume of each estimate position so far, in its own unit: what the journal gives it, then
        # the acts of this package. `_placed` holds the codes whose journal volumes are already sorted
        # by position.
        self._volume: dict[str, Decimal] = {}
        self._placed: set[str] = set()
        # Computed once per pair of units, not once per line: an act repeats a few units.
        self._scales: dict[tuple[str, str], tuple[Decimal | None, Decimal]] = {}
        # Acts are told apart by `act_key`: a letter of the other alphabet makes no new act.
        self._accepted_acts = {act_key(number) for number in accepted_acts}
        self._acts_to_correct = set(self._accepted_acts)
        self._acts_seen: set[str] = set()
        self._vat_days: dict[str, date] = {}
        self._vat_rates: set[Decimal | None] = set()
        # What each act of this package billed per position and what its corrections have returned: a
        # correction undoes lines of the act it names, at the price that act was paid by.
        self._billed_by: dict[str, dict[str, tuple[Decimal, Decimal]]] = {}
        self._returned: dict[tuple[str, str], Decimal] = {}

    # --- an act ---

    def check_act(self, place: int, text: str, parsed: ParsedKS2Act | Exception) -> None:
        if isinstance(parsed, Exception):
            self.findings.add(Breach("MALFORMED_XML", f"Invalid KS-2 XML: {parsed}"), f"ACT-{place}", "N/A")
            return
        sha256 = text_sha256(text)
        found_before = len(self.findings.found)
        work = self._admit(parsed, self.matches.get(sha256, {}))
        if work is None:
            return
        for at, line in enumerate(parsed.lines, start=1):
            self._check_line(work, at, line)
        self._check_sums(work, sha256, found_before)
        # Clean means no finding of this act. A finding about the journal (R-21, «KS6A») is recorded
        # while the first act that bills the code is read, but it is not that act's fault.
        if not any(f.act_id == parsed.act_id for f in self.findings.found[found_before:]):
            self.acts_clean += 1
            if not parsed.is_storno:
                self._acts_to_correct.add(work.key)

    def _admit(self, act: ParsedKS2Act, matches: Mapping[int, tuple[int, str]]) -> _ActInWork | None:
        """The act ready for its lines, or None when its number alone stops it (R-11, R-12)."""
        key, ref_key = act_key(act.act_id), act_key(act.ref_act_id)
        # A repeated act (a correction too): one the customer has already accepted, or one that is in
        # this package twice. Its volume may still fit the estimate, so the number is the only thing
        # that tells a second payment for the same works from the next month's act.
        if key in self._accepted_acts or key in self._acts_seen:
            detail = (
                f"Act {act.act_id!r} is already among the accepted acts (replay blocked)"
                if key in self._accepted_acts
                else f"Duplicate actId {act.act_id!r} detected in package (replay blocked)"
            )
            self.findings.add(Breach("DUPLICATE_ACT_ID", detail), act.act_id, "ACT-ID")
            return None
        self._acts_seen.add(key)
        # The day the VAT rate is taken on: the day of acceptance when 1C gives it, else the act's.
        day = act.act_date
        if self.accepted_on is not None:
            day = self.accepted_on if day is None else max(day, self.accepted_on)
        if day is not None:
            self._vat_days[key] = day
        # A correction is taxed as the works it corrects: an act of 2025 keeps 20 % in 2026.
        vat_day = self._vat_days.get(ref_key) if act.is_storno else day
        if act.is_storno and ref_key not in self._acts_to_correct:
            detail = (
                f"Storno act {act.act_id!r} references unknown or unverified base act "
                f"{act.ref_act_id!r} (not in known_prior_act_ids or prior verified acts)"
            )
            self.findings.add(Breach("UNVERIFIED_STORNO_REF", detail), act.act_id, "STORNO-REF")
            return None
        rate = vat_rate_on(self.estimate.vat_rate_pct, vat_day)
        work = _ActInWork(act, key, ref_key, rate, vat_day, matches)
        if not act.is_storno:
            self._billed_by[key] = work.billed
        return work

    # --- a line ---

    def _check_line(self, work: _ActInWork, at: int, line: KS2Line) -> None:
        self.total_claimed += line.claimed_total
        work.claimed += line.claimed_total
        expected = to_kopeck(line.billed_qty * line.unit_price)
        work.expected += expected
        cap = max(line.claimed_total.copy_abs(), expected.copy_abs())

        def add(breach: Breach | None, most: Decimal = cap) -> bool:
            return self.findings.add(breach, line.act_id, line.code, line.line_no, place=at, cap=most)

        item = self._position(work, at, line)
        if item is None:
            finding_type, detail = self.index.why_not_found(line)
            add(Breach(finding_type, detail, line.claimed_total))
            return
        add(line_arithmetic(line, expected))

        scale, slack = self._scale(line.unit, item.unit)
        if scale is None:
            add(units_do_not_convert(line, item))
            return
        volume, price = line.billed_qty * scale, line.unit_price / scale
        if volume.copy_abs() >= MAX_FIGURE or price >= MAX_FIGURE:
            # Ten trillion «1000 м3» are ten quadrillion «м3». Money is counted to the kopeck only below
            # MAX_FIGURE, so such a line is not counted: it is stopped whole.
            add(units_out_of_range(line, item))
            return

        self._place_journal(line, item)
        before = self._volume[item.key]
        if line.is_storno:
            paid = self._billed_by.get(work.ref_key, {}).get(item.key)
            wrong_price = correction_price(
                work.act, item, price, None if paid is None else paid[1], volume, slack
            )
            if wrong_price is not None:
                add(wrong_price, max(wrong_price.rub, cap))
                return
            if add(correction_grade(line, item), ZERO_RUB):
                return
            returned_key = (work.ref_key, item.key)
            returned = self._returned.get(returned_key, ZERO) - volume
            in_package = work.ref_key in self._billed_by
            if in_package:
                billed = paid[0] if paid is not None else ZERO
                if add(correction_within_its_act(work.act, item, billed, returned), ZERO_RUB):
                    return
            if add(correction_within_volume(work.act, item, volume, before), ZERO_RUB):
                return
            self._volume[item.key] = before + volume
            self.storno_applied += 1
            if in_package:
                self._returned[returned_key] = returned
            return

        after = before + volume
        add(grade_changed(line, item, volume, self.risk_ratio))
        add(price_above(price, item, volume, slack))
        add(volume_above(item, before, after))
        self._volume[item.key] = after
        so_far, top_price = work.billed.get(item.key, (ZERO, ZERO))
        work.billed[item.key] = (so_far + volume, max(top_price, price))

    def _position(self, work: _ActInWork, at: int, line: KS2Line) -> EstimateItem | None:
        """The estimate position of a line: by its own code and number, else by a confirmed match."""
        item = self.index.find_line(line)
        if item is not None or at not in work.matches:
            return item
        # The act's own code links to nothing, and a person confirmed the position a model proposed.
        # Money is checked against it as against any other position.
        line_no, key = work.matches[at]
        if line_no != line.line_no or key not in self.estimate.items:
            raise ValueError("The model matches file does not fit this act and estimate")
        item = self.estimate.items[key]
        self.model_matches.append(
            {
                "act_id": line.act_id,
                "line_no": line.line_no,
                "code": line.code,
                "estimate_key": item.key,
                "estimate_name": item.name,
            }
        )
        return item

    def _scale(self, act_unit: str, estimate_unit: str) -> tuple[Decimal | None, Decimal]:
        """How many estimate units an act unit holds, None when they do not convert, and the rounding
        a price may carry between them."""
        units = (act_unit, estimate_unit)
        known = self._scales.get(units)
        if known is None:
            factor = conversion_factor(act_unit, estimate_unit)
            known = (None, ZERO) if not factor else (factor, price_rounding_slack(factor))
            self._scales[units] = known
        return known

    def _place_journal(self, line: KS2Line, item: EstimateItem) -> None:
        """Before the first line of a rate code, the journal's volume of it goes to the positions.

        Each section, and each price of a repeated rate, has a volume of its own. What no position
        takes stops the package (R-21): it would be missing from the running total.
        """
        code = code_key(item.code)
        if code not in self._placed:
            self._placed.add(code)
            same_code = self.index.by_code[code]
            volumes, unplaced = prior_volumes(same_code, self.journal.by_code.get(code, {}))
            self._volume.update(volumes)
            self.findings.add(journal_volume_unplaced(item, same_code, unplaced), "KS6A", item.code)
        # The same for a line that a position number alone links: journal rows without a code that no
        # position takes may be this very work.
        if self.journal.nameless and "" not in self._placed and not is_rate_code(line.code):
            self._placed.add("")
            self.findings.add(journal_volume_nameless(self.journal.nameless), "KS6A", "--")

    # --- the sums of an act ---

    def _check_sums(self, work: _ActInWork, sha256: str, found_before: int) -> None:
        act, claimed, rate = work.act, work.claimed, work.vat_rate
        add = self.findings.add
        own = [f for f in self.findings.found[found_before:] if f.act_id == act.act_id]
        if not any(f.finding_type == "ARITHMETIC_MISMATCH" for f in own):
            add(act_drift(claimed, work.expected), act.act_id, "ACT-TOTAL")
        self._vat_rates.add(rate)
        vat = vat_of(claimed, rate) if rate is not None else None
        self.checked_acts.append(
            {
                "act_id": act.act_id,
                "act_date": act.act_date.isoformat() if act.act_date is not None else "",
                "is_storno": act.is_storno,
                "claimed_rub": str(to_kopeck(claimed)),
                "vat_rub": "" if vat is None else str(vat),
                "gross_rub": "" if vat is None else str(to_kopeck(claimed + vat)),
                "sha256": sha256,
            }
        )
        if rate is not None and act.declared_vat_rub is not None:
            add(act_vat(act.declared_vat_rub, claimed, rate, work.vat_day), act.act_id, "ACT-VAT", place=-1)
        # The totals the act prints: payment follows them, not the lines (an «Итого» a million above
        # its lines would otherwise be paid with every line in order).
        if act.printed_total is not None:
            add(act_total(act.printed_total, claimed, len(act.lines)), act.act_id, "ACT-TOTAL", place=-2)
        if act.printed_gross is not None:
            base = act.printed_total if act.printed_total is not None else claimed
            if act.declared_vat_rub is not None:
                sums = [base + act.declared_vat_rub]
            else:  # no VAT row: the total holds no VAT, or the VAT at the act's rate
                sums = [base] if rate is None else [base, base + vat_of(base, rate)]
            add(act_gross(act.printed_gross, sums), act.act_id, "ACT-GROSS", place=-3)

    # --- the result ---

    def result(self, acts_checked: int) -> ConstructionAuditResult:
        proven, reserve = self.findings.money()
        # One VAT rate for the package, unless its acts fall on both sides of 1 January 2026.
        rates = self._vat_rates or {self.estimate.vat_rate_pct}
        rate = next(iter(rates)) if len(rates) == 1 else None
        vat = vat_of(self.total_claimed, rate) if rate is not None else None
        return ConstructionAuditResult(
            object_id=self.estimate.object_id,
            estimate_format=self.estimate.source_format,
            verdict=self.findings.verdict,
            acts_checked=acts_checked,
            acts_clean=self.acts_clean,
            findings=self.findings.found,
            total_overpayment_rub=to_kopeck(proven + reserve),
            confirmed_overpayment_rub=to_kopeck(proven),
            estimated_material_risk_rub=to_kopeck(reserve),
            total_claimed_rub=to_kopeck(self.total_claimed),
            vat_rate_pct=rate,
            total_claimed_vat_rub=vat,
            total_claimed_gross_rub=None if vat is None else to_kopeck(self.total_claimed + vat),
            storno_adjustments_applied=self.storno_applied,
            ks6a_not_in_estimate=list(self.journal.strangers),
            model_matches=self.model_matches,
            checked_acts=self.checked_acts,
        )


def _stopped(breach: Breach, act_id: str, **known: object) -> ConstructionAuditResult:
    """The result of a package that cannot be read: one finding and nothing checked."""
    findings = _Findings()
    findings.add(breach, act_id, "N/A")
    return ConstructionAuditResult(
        verdict=findings.verdict,
        acts_clean=0,
        findings=findings.found,
        **known,  # type: ignore[arg-type]
    )


def _checked(
    gge_xml: str,
    ks2_acts_xml: list[str],
    journal: Mapping[str, Decimal] | None,
    vat_rate_pct: Decimal | None,
    risk_ratio: Decimal,
    accepted_acts: Iterable[str],
    matches: Mapping[str, Mapping[int, tuple[int, str]]],
    accepted_on: date | None,
) -> ConstructionAuditResult:
    try:
        prior = {str(key): read_figure(qty, f"ks6a.{key}") for key, qty in (journal or {}).items()}
    except ValueError as exc:
        breach = Breach("MALFORMED_KS6A", f"Invalid KS-6a ledger value: {exc}")
        return _stopped(breach, "KS6A", object_id="MALFORMED-KS6A", acts_checked=len(ks2_acts_xml))
    try:
        estimate = parse_estimate_full(gge_xml)
    except ValueError as exc:
        breach = Breach("MALFORMED_XML", f"Invalid estimate XML: {exc}")
        return _stopped(breach, "ESTIMATE", object_id="MALFORMED-ESTIMATE", acts_checked=len(ks2_acts_xml))
    if estimate.vat_rate_pct is None and vat_rate_pct is not None:
        if not ZERO <= vat_rate_pct <= Decimal("100"):
            raise ValueError(f"VatRate must be in [0, 100], got {vat_rate_pct}")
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

    run = _PackageAudit(
        estimate,
        prior,
        risk_ratio=risk_ratio,
        accepted_acts=accepted_acts,
        matches=matches,
        accepted_on=accepted_on,
    )
    entries: list[ActEntry] = []
    for place, text in enumerate(ks2_acts_xml, start=1):
        try:
            entries.append((place, text, parse_ks2_act_full(text)))
        except ValueError as exc:
            entries.append((place, text, exc))
    for entry in corrections_after_their_acts(entries):
        run.check_act(*entry)
    result = run.result(acts_checked=len(ks2_acts_xml))
    result.prior_volumes_known = journal is not None
    return result


def audit_construction_package(
    gge_xml: str,
    ks2_acts_xml: list[str],
    prior_ks6a_cumulative: dict[str, Decimal] | None = None,
    material_substitution_risk_ratio: Decimal = Decimal("0.15"),
    known_prior_act_ids: set[str] | None = None,
    vat_rate_pct: Decimal | None = None,
    confirmed_matches: Mapping[str, Mapping[int, tuple[int, str]]] | None = None,
    accepted_on: date | None = None,
) -> ConstructionAuditResult:
    """Check KS-2 acts against the approved estimate and the KS-6a journal.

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
        known_prior_act_ids or (),
        confirmed_matches or {},
        accepted_on,
    )
    result.estimate_sha256 = text_sha256(gge_xml)
    result.elapsed_ms = (time.perf_counter() - started) * 1000.0
    return result
