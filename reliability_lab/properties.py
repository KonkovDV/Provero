"""What must hold for any package, whatever is in it: the promises of docs/FORMAL_MODEL.md as checks.

`contract_violations`, `line_money_violations` and `tolerance_violations` look at one answer.
`estimate_violations` changes a figure of the estimate and sees who notices. `relation_violations` asks the core again in a way that must not matter: the files in another order,
a host program with decimal settings of its own, the acts month by month instead of all at once, dates
for the acts that have none. `copy_violations` asks it about the anonymized copy of the package. Such a
question needs no expected answer, so it holds the core to account where nobody has worked one out.
`lot_violations` draws what to measure of a package that is fine to pay, and has the notary repeat it.

`run_reference_suite` puts random packages (reliability_lab/packages.py) through all of this and
through the reference model (reliability_lab/oracle.py). Run it on its own for a longer check:

    python -m reliability_lab.properties --packages 100000 --seed 1
"""

from __future__ import annotations

import argparse
import decimal
import json
import random
import re
import sys
import xml.etree.ElementTree as ET  # nosec B405
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

from provero.act import ParsedKS2Act, parse_ks2_act_full
from provero.anonymizer import ConstructionAnonymizer, places_of
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.estimate import parse_estimate_full
from provero.grades import grade_figures, grade_key
from provero.journal import JournalRow, rows_of_mapping
from provero.keys import act_key
from provero.linking import EstimateIndex
from provero.lot import CURRENCIES, WHOLE, Rates, chances_of, draw, make_list
from provero.notary import verify_lot_independently
from provero.order import ActEntry, in_order_of_events
from provero.strict_xml import parse_xml, text_sha256
from provero.unit_normalizer import common_base, parse_unit
from reliability_lab.oracle import disagreements
from reliability_lab.packages import random_package

CONSTRUCTION_VERDICTS = {"VERIFIED", "BLOCKED_OVERPAYMENT", "BLOCKED_MALFORMED"}
# These findings name two grades in quotes: the one the act states, then the approved one.
_GRADE_FINDINGS = {"MATERIAL_SUBSTITUTION", "STORNO_MATERIAL_MISMATCH", "GRADE_ABOVE_ESTIMATE"}
# VAT and the totals an act prints sit on top of its lines, and so does their excess.
_ON_TOP = {"VAT_MISMATCH", "ACT_TOTAL_MISMATCH"}
_CENT = Decimal("0.01")
_ZERO = Decimal("0")
# The figures of an estimate that are labels and no part of a price.
_LABELS = {"number", "objectId", "code"}
# How a customer may multiply the prices and move the dates of a copy.
_PRICE_SCALES = tuple(map(Decimal, ("0.2", "0.5", "0.8", "1", "1.07", "1.5", "3")))
_PRICE_SPREADS = tuple(map(Decimal, (0, 5, 50)))
_DAYS = (0, 30, 90)
_FIRST_DAY = date(2025, 11, 1)  # of the acts that get a date to see what it changes
# A host program that rounds up to six digits and lets nothing be rounded in silence.
_HOST = decimal.Context(prec=6, rounding=decimal.ROUND_UP, traps=[decimal.Inexact, decimal.FloatOperation])


def answer_of(res: ConstructionAuditResult) -> dict[str, Any]:
    """The whole answer without the time it took."""
    out = res.to_dict()
    del out["elapsed_ms"]
    return out


# --- one answer -------------------------------------------------------------------------------------


def contract_violations(
    res: ConstructionAuditResult, rerun: ConstructionAuditResult, acts_submitted: int
) -> list[str]:
    """Postconditions every audit result must meet, whatever the input.

    The idea comes from contract-checked code: a function states what it ensures, and the bench
    checks that promise on every generated package instead of trusting a few hand-picked examples.
    """
    found: list[str] = []
    money = [(f.finding_type, f.overpayment_rub) for f in res.findings]
    reserve = sum((rub for kind, rub in money if kind == "MATERIAL_SUBSTITUTION"), _ZERO)
    proven = sum((rub for _, rub in money), _ZERO) - reserve
    if res.total_overpayment_rub != res.confirmed_overpayment_rub + res.estimated_material_risk_rub:
        found.append("the amount stopped is not proven overpayment plus risk")
    if (res.confirmed_overpayment_rub, res.estimated_material_risk_rub) != (proven, reserve):
        found.append("the amounts are not the sums of their findings")
    if any(rub < 0 or rub != rub.quantize(_CENT) for _, rub in money):
        found.append("a finding with a negative amount or a part of a kopeck")
    if res.verdict not in CONSTRUCTION_VERDICTS:
        found.append(f"an unknown verdict {res.verdict}")
    if (res.verdict == "VERIFIED") != (not res.findings):
        found.append("the verdict disagrees with the findings")
    if res.verdict == "VERIFIED" and res.total_overpayment_rub != 0:
        found.append("fine to pay with money stopped")
    if not (0 <= res.acts_clean <= res.acts_checked == acts_submitted):
        found.append("act counts do not add up")
    if res.verdict == "VERIFIED" and res.acts_clean != res.acts_checked:
        found.append("fine to pay with an act that has findings")
    on_top = sum((rub for kind, rub in money if kind in _ON_TOP), _ZERO)
    # What the documents bear out is the rest of the claim. Only a work whose volume in the journal
    # could not be counted (R-21) is left out of it as well.
    rest = res.total_claimed_rub - (proven - on_top)
    in_doubt = any(kind == "KS6A_UNPLACED_VOLUME" for kind, _ in money)
    if res.checked_acts and (res.supported_rub > rest if in_doubt else res.supported_rub != rest):
        found.append("the sum the documents bear out is not the claim less the proven overpayment")
    # Silence is no answer: what no rule looked at is named once, and for an act of this package.
    gaps = [(gap.kind, gap.act_id, gap.lines) for gap in res.not_checked]
    known = {str(a["act_id"]) for a in res.checked_acts}
    if len(set(gaps)) != len(gaps) or any(act and act not in known for _, act, _ in gaps):
        found.append("a gap named twice or in an act that was not checked")
    if res.checked_acts and res.prior_volumes_known == any(kind == "NO_JOURNAL" for kind, _, _ in gaps):
        found.append("the answer does not say that no journal was given")
    # A correction lowers the claim, so only a package without one can be held to its own total.
    if not any(a["is_storno"] for a in res.checked_acts) and res.checked_acts:
        if res.total_overpayment_rub - on_top > res.total_claimed_rub + _CENT:
            found.append("more stopped than claimed, VAT aside")
    # One VAT rate for the package (425-FZ: by the date of the works) or none; totals follow it.
    if res.vat_rate_pct is None:
        if res.total_claimed_vat_rub is not None or res.total_claimed_gross_rub is not None:
            found.append("VAT totals without a VAT rate")
    elif res.total_claimed_vat_rub is None or res.total_claimed_gross_rub is None:
        found.append("a VAT rate without VAT totals")
    elif (
        abs(res.total_claimed_vat_rub - res.total_claimed_rub * res.vat_rate_pct / 100) > _CENT
        or abs(res.total_claimed_gross_rub - res.total_claimed_rub - res.total_claimed_vat_rub) > _CENT
    ):
        found.append("VAT totals disagree with the VAT rate")
    for f in res.findings:
        if f.finding_type == "GRADE_ABOVE_ESTIMATE" and f.overpayment_rub != 0:
            found.append("a better grade counted as overpayment")
        # A substitution needs a grade the act states, and two spellings of one (В25, B25) are no swap.
        if f.finding_type in _GRADE_FINDINGS:
            stated, approved = (re.findall(r"'([^']*)'", f.detail) + ["", ""])[:2]
            one, other = ({figure[:3] for figure in grade_figures(text)} for text in (stated, approved))
            if not stated or grade_key(stated) == grade_key(approved) or (one and one == other):
                found.append("a grade substitution without a different stated grade")
        if f.finding_type == "PRICE_OVERCHARGE":
            prices = re.findall(r"(-?\d+(?:\.\d+)?) / ", f.detail)
            if len(prices) < 2 or Decimal(prices[0]) <= Decimal(prices[1]):
                found.append("a price overcharge without a price above the estimate")
    # The protocol names the documents it is about: the estimate and every checked act, whose sums
    # add up to the claimed total, so a verdict cannot be carried over to another act.
    if not re.fullmatch(r"[0-9a-f]{64}", res.estimate_sha256):
        found.append("no SHA-256 of the estimate")
    if any(not re.fullmatch(r"[0-9a-f]{64}", str(a["sha256"])) for a in res.checked_acts):
        found.append("a checked act without its SHA-256")
    claimed = sum((Decimal(str(a["claimed_rub"])) for a in res.checked_acts), _ZERO)
    claimed += sum((rub for kind, rub in money if kind == "DUPLICATE_ACT_ID"), _ZERO)
    if abs(claimed - res.total_claimed_rub) > _CENT * max(1, len(res.checked_acts)):
        found.append("the checked and the repeated acts do not add up to the claimed total")
    if answer_of(res) != answer_of(rerun):
        found.append("a second run gave a different answer")
    return found


def line_money_violations(acts: Sequence[str], res: ConstructionAuditResult) -> list[str]:
    """No line loses more than it asks for: the money of its findings, the reserve included, is at
    most its total. A finding is kept to the kopeck, and a line has four of them at most."""
    read = {str(a["sha256"]) for a in res.checked_acts}
    asked = {
        (act.act_id, line.line_no): line.claimed_total
        for act in (parse_ks2_act_full(text) for text in acts if text_sha256(text) in read)
        for line in act.lines
    }
    taken: dict[tuple[str, int], Decimal] = {}
    for f in res.findings:
        if f.line_no:
            taken[(f.act_id, f.line_no)] = taken.get((f.act_id, f.line_no), _ZERO) + f.overpayment_rub
    return [
        f"act {act} line {n} asks for {asked[(act, n)]} and loses {rub}"
        for (act, n), rub in taken.items()
        if asked[(act, n)] > 0 and rub > asked[(act, n)] + 2 * _CENT
    ]


def tolerance_bound(sizes: Sequence[tuple[Decimal, Decimal, Decimal]]) -> Fraction:
    """How far an act may stand above the estimate and still be fine to pay (theorem 4).

    Each line of the act is its quantity and the sizes of the act's unit and the estimate's. A line may
    be dearer by a kopeck of each side a unit, or by two kopecks as a whole, and is kept to the kopeck;
    the lines together may be off by a rouble, and «Итого» by half a kopeck a line.
    """
    kopeck, lines = Fraction(1, 100), len(sizes)
    price = sum(
        (max(Fraction(qty) * (1 + Fraction(own) / Fraction(approved)) * kopeck, 2 * kopeck)
         for qty, own, approved in sizes),
        Fraction(0),
    )  # fmt: skip
    return price + lines * kopeck / 2 + 1 + max(2 * kopeck, lines * kopeck / 2)


def tolerance_violations(gge: str, acts: Sequence[str], res: ConstructionAuditResult) -> list[str]:
    """An act that is fine to pay asks for no more than its volume costs by the estimate and the
    tolerances of the rules add up to."""
    if res.verdict != "VERIFIED":
        return []
    index = EstimateIndex(parse_estimate_full(gge).items)
    found = []
    for act in map(parse_ks2_act_full, acts):
        if act.is_storno:
            continue
        cost, sizes = Fraction(0), []
        for line in act.lines:
            item = index.find_line(line)
            measure = common_base(line.unit, item.unit) if item is not None else None
            if item is None or measure is None:
                return [f"act {act.act_id} line {line.line_no} is fine to pay without an estimate position"]
            sizes.append((line.billed_qty, *measure))
            cost += (
                Fraction(line.billed_qty)
                * Fraction(measure[0])
                / Fraction(measure[1])
                * Fraction(item.unit_price)
            )
        asked = max(sum((line.claimed_total for line in act.lines), _ZERO), act.printed_total or _ZERO)
        above = Fraction(asked) - cost
        if above > tolerance_bound(sizes):
            found.append(f"act {act.act_id} is fine to pay {float(above):.2f} RUB above the estimate")
    return found


def estimate_violations(gge: str, rng: random.Random) -> list[str]:
    """A figure of a plain estimate that could be any other, and nobody would be told (theorem 3).

    The figure gets another value. Then the volume or the price is another one, or the estimate is
    refused, or the figure is among those named as unread."""
    root = parse_xml(gge)
    places = [
        (element, name) for element in root.iter() for name, value in element.attrib.items()
        if re.fullmatch(r"\d+(\.\d+)? ?%?", value) and float(value.strip(" %")) not in (0, 1)
        # A base price beside the current one is of another level of prices: they do not compare.
        and name not in _LABELS and not (name == "basePrice" and "unitPrice" in element.attrib)
    ]  # fmt: skip
    if not places:
        return []
    element, name = rng.choice(places)
    before = parse_estimate_full(gge)
    named = {*before.unread, *(figure for item in before.items.values() for figure in item.unread)}
    if name in {figure.rpartition(".")[2] for figure in named}:
        return []
    element.set(name, str(2 * Decimal(element.attrib[name].strip(" %")) + 3))
    try:
        after = parse_estimate_full(ET.tostring(root, encoding="unicode"))
    except ValueError:
        return []
    return [f"the figure {name} of the estimate decides nothing and is not named"] if after == before else []


# --- one question asked in several ways ---------------------------------------------------------------


def relation_violations(
    gge: str, acts: Sequence[str], res: ConstructionAuditResult, rng: random.Random, **settings: Any
) -> list[str]:
    """Where another way to ask the same question gave another answer."""
    found: list[str] = []
    entries: list[ActEntry] = []
    for place, text in enumerate(acts, start=1):
        try:
            entries.append((place, text, parse_ks2_act_full(text)))
        except ValueError as exc:
            entries.append((place, text, exc))
    read = [act for _, _, act in entries if isinstance(act, ParsedKS2Act)]

    with decimal.localcontext(_HOST):
        if answer_of(audit_construction_package(gge, list(acts), **settings)) != answer_of(res):
            found.append("the answer depends on the decimal settings of the host program")

    # The order of files decides nothing: what the acts say of themselves does.
    order = list(acts)
    while order == list(acts) and len(set(acts)) > 1:
        rng.shuffle(order)
    other = audit_construction_package(gge, order, **settings)
    if other.verdict != res.verdict:
        found.append(f"the files in another order give {other.verdict} instead of {res.verdict}")
    elif wherever_the_files_stand(other) != wherever_the_files_stand(res):
        found.append("the files in another order give another answer")
    # Of two acts with one number the first is checked, and a date may make another one the first.
    if not any(f.finding_type == "DUPLICATE_ACT_ID" for f in res.findings):
        found += _date_violations(gge, entries, res, rng, settings)

    corrected = {act_key(act.ref_act_id) for act in read if act.is_storno}
    spare = [
        i for i, (_, _, act) in enumerate(entries) if isinstance(act, ParsedKS2Act) and not act.is_storno
        and act_key(act.act_id) not in corrected
    ]  # fmt: skip
    if res.verdict == "VERIFIED" and len(acts) > 1 and spare:
        out = rng.choice(spare)
        fewer = audit_construction_package(gge, [*acts[:out], *acts[out + 1 :]], **settings)
        if fewer.verdict != "VERIFIED":
            found.append("a package in order is stopped once an act is taken out of it")

    if res.checked_acts and len(read) == len(acts) and not corrected:
        found += _month_by_month(gge, entries, res, settings)
    return found


def wherever_the_files_stand(res: ConstructionAuditResult) -> dict[str, Any]:
    """The whole answer, except that a file that is no act is named by its place among the files."""
    out = answer_of(res)
    unread = [f for f in out["findings"] if f["finding_type"] == "MALFORMED_XML"]
    out["findings"] = [f for f in out["findings"] if f not in unread]
    return out | {"unread": sorted(f["detail"] for f in unread)}


def _date_violations(
    gge: str,
    entries: list[ActEntry],
    res: ConstructionAuditResult,
    rng: random.Random,
    settings: Mapping[str, Any],
) -> list[str]:
    """Where a date would change the findings and the answer does not ask for it, or asks in vain.

    The VAT rate follows the date by law, so the VAT row and the total with VAT are left aside.
    """
    in_turn = [(text, act) for _, text, act in in_order_of_events(entries) if isinstance(act, ParsedKS2Act)]
    asked = {gap.act_id for gap in res.not_checked if gap.kind == "NO_ACT_DATE"}

    def findings_on(days: Sequence[date | None]) -> ConstructionAuditResult:
        texts = [_on_day(text, day) for (text, _), day in zip(in_turn, days, strict=True)]
        return audit_construction_package(gge, texts, **settings)

    def of_the_lines(answer: ConstructionAuditResult) -> Counter[tuple[str, int, str, Decimal]]:
        return Counter(
            (f.act_id, f.line_no, f.finding_type, f.overpayment_rub)
            for f in answer.findings if f.gge_code not in ("ACT-VAT", "ACT-GROSS", "N/A")
        )  # fmt: skip

    if not asked and any(act.act_date is None for _, act in in_turn):
        days = [act.act_date or _FIRST_DAY + timedelta(rng.randint(0, 120)) for _, act in in_turn]
        if of_the_lines(findings_on(days)) != of_the_lines(res):
            return ["a date changes the findings, and the answer does not ask for it"]
    ordinary = [act for _, act in in_turn if act.act_id in asked and not act.is_storno]
    if not ordinary:
        return []
    # The first of the acts takes what the estimate has left, and the last one what the others leave.
    one, excess = rng.choice(ordinary), []
    for end in (0, len(in_turn) + 1):
        turns = [end if act is one else turn for turn, (_, act) in enumerate(in_turn, start=1)]
        answer = findings_on([_FIRST_DAY + timedelta(turn) for turn in turns])
        excess.append({
            (f.line_no, f.detail.partition(" by +")[2])
            for f in answer.findings if f.act_id == one.act_id and f.finding_type == "DOUBLE_BILLING"
        })  # fmt: skip
    return ["the answer asks for a date that changes nothing"] if excess[0] == excess[1] else []


def _on_day(text: str, day: date | None) -> str:
    """The same XML act drawn up on this day, or without a day."""
    before, tag, rest = text.partition("<KS2Act")
    root, end, lines = rest.partition(">")
    root = re.sub(' date="[^"]*"', "", root)
    return before + tag + (f' date="{day}"' if day is not None else "") + root + end + lines


def _month_by_month(
    gge: str, entries: list[ActEntry], whole: ConstructionAuditResult, settings: Mapping[str, Any]
) -> list[str]:
    """Acts checked one at a time get the findings they get together, as long as each one in order is
    accepted: its lines go to the journal, and its number to the accepted acts."""
    journal = settings.get("prior_ks6a_cumulative") or {}
    if isinstance(journal, Mapping):
        journal = rows_of_mapping(journal, EstimateIndex(parse_estimate_full(gge).items))
    rows, accepted = list(journal), set(settings.get("known_prior_act_ids") or ())
    for _, text, act in in_order_of_events(entries):
        if not isinstance(act, ParsedKS2Act):
            continue
        now = {**settings, "prior_ks6a_cumulative": rows, "known_prior_act_ids": accepted}
        month = audit_construction_package(gge, [text], **now)
        alone, together = (
            Counter(
                (f.line_no, f.finding_type, f.overpayment_rub) for f in r.findings if f.act_id == act.act_id
            )
            for r in (month, whole)
        )
        # A number that comes twice: the package names both acts by it.
        if alone != together and not any(f.finding_type == "DUPLICATE_ACT_ID" for f in whole.findings):
            return [f"act {act.act_id} checked in its month gets other findings than in the package"]
        if month.verdict != "VERIFIED":
            break  # it is not accepted, and the package counts its volume
        rows += [
            JournalRow(line.code, line.billed_qty, line.section, line.estimate_position, line.name, line.unit)
            for line in act.lines
        ]
        accepted.add(act.act_id)
    return []


def copy_violations(
    gge: str, acts: Sequence[str], res: ConstructionAuditResult, rng: random.Random, **settings: Any
) -> list[str]:
    """Where the anonymized copy of a package gets other findings than the package (theorem 10)."""
    accepted = sorted(settings.get("known_prior_act_ids") or ())
    scale = rng.choice(_PRICE_SCALES)
    draw = random.Random(gge)  # apart from `rng`: the packages of a seed stay what they were
    spread = draw.choice(_PRICE_SPREADS)
    anonymizer = ConstructionAnonymizer(
        price_scale=scale, price_spread=spread, draw=draw, shift_days=rng.choice(_DAYS)
    )
    try:
        estimate, copies, known = anonymizer.anonymize_texts(gge, acts, accepted)
    except ValueError:
        # A file that is no XML has no copy, and the check names it.
        unread = any(f.finding_type == "MALFORMED_XML" for f in res.findings)
        return [] if unread else ["a package that reads has no anonymized copy"]
    if "known_prior_act_ids" in settings and settings["known_prior_act_ids"] is not None:
        settings["known_prior_act_ids"] = set(known)
    copy = audit_construction_package(estimate, copies, **settings)
    # The rate and the day of acceptance that only 1C knows are not in the copy: the VAT row and the total
    # with VAT of an act of a few roubles may then get another answer.
    known_to_1c = settings.get("vat_rate_pct") or settings.get("accepted_on")
    aside = {"ACT-VAT", "ACT-GROSS"} if known_to_1c else set()
    place = places_of(acts) | places_of(copies)
    ids = {act_key(str(a["act_id"])): place[str(a["sha256"])] for r in (res, copy) for a in r.checked_acts}

    def shape(answer: ConstructionAuditResult) -> Counter[tuple[str, int, int, str]]:
        return Counter(
            (f.finding_type, ids.get(act_key(f.act_id), 0), f.line_no, f.gge_code)
            for f in answer.findings if f.gge_code not in aside
        )  # fmt: skip

    lost, new = shape(res) - shape(copy), shape(copy) - shape(res)
    found = [f"the anonymized copy (x{scale} ±{spread} %) loses {key[0]}" for key in lost]
    found += [f"the anonymized copy (x{scale} ±{spread} %) has a new {key[0]}" for key in new]
    gaps = [
        sorted((g.kind, ids.get(act_key(g.act_id), 0), g.lines) for g in r.not_checked) for r in (res, copy)
    ]
    if gaps[0] != gaps[1]:
        found.append("the anonymized copy leaves other things unchecked")
    return found


def model_match_violations(
    gge: str, acts: Sequence[str], res: ConstructionAuditResult, **settings: Any
) -> list[str]:
    """What the core promises about positions a model proposed (provero_ai, version 0.2).

    1. No confirmed position, no change: an empty confirmation gives exactly the answer without one.
    2. A confirmed position is used only for a line the act's own code could not place. To try it,
       every line of every act gets a confirmed match to one estimate position.
    3. With confirmed positions the core still agrees with the reference model, to the kopeck.
    """
    found: list[str] = []
    empty = audit_construction_package(gge, list(acts), **settings, confirmed_matches={})
    if answer_of(empty) != answer_of(res):
        found.append("an empty confirmation changed the answer")
    try:
        target = min(parse_estimate_full(gge).items)
    except ValueError:
        return found
    mapping: dict[str, dict[int, tuple[int, str]]] = {}
    for text in acts:
        try:
            act = parse_ks2_act_full(text)
        except ValueError:
            continue
        mapping[text_sha256(text)] = {i: (line.line_no, target) for i, line in enumerate(act.lines, start=1)}
    settings = {**settings, "confirmed_matches": mapping}
    matched = audit_construction_package(gge, list(acts), **settings)
    unplaced = {
        (f.act_id, f.line_no)
        for f in res.findings
        if f.finding_type in {"UNKNOWN_CODE", "AMBIGUOUS_SECTION_CODE"}
    }
    if any((m["act_id"], m["line_no"]) not in unplaced for m in matched.model_matches):
        found.append("a model match replaced a position the act's own code found")
    problems = contract_violations(matched, matched, len(acts)) + disagreements(
        gge, acts, matched, **settings
    )
    return found + [f"with confirmed matches: {problem}" for problem in problems]


def lot_violations(
    gge: str, acts: Sequence[str], res: ConstructionAuditResult, rng: random.Random, **settings: Any
) -> list[str]:
    """Where a lot of the package breaks what theorems 11-13 rest on.

    1. Only a package that is fine to pay, with its journal, goes to a lot.
    2. The money on the contractor's word is that of the volumes billed since the start of the works.
    3. The notary draws the same positions by code of its own, and as many of them as the chances give.
    4. Acts billed one after another, with a lot for each, put every volume on the word once.
    """
    journal = settings.pop("prior_ks6a_cumulative")
    limit = Decimal(rng.choice((1, 50, 1_000, 100_000)))
    terms: dict[str, Any] = {"registered": _FIRST_DAY, "limit_rub": limit}
    try:
        lot = make_list(gge, list(acts), journal, **terms, **settings)
    except ValueError as refusal:
        lots = "journal has volumes the lot cannot place", "leave no new money"
        fit = res.verdict == "VERIFIED" and journal is not None
        return [f"no lot of a package fine to pay: {refusal}"] if fit and not any(
            words in str(refusal) for words in lots
        ) else []  # fmt: skip
    if res.verdict != "VERIFIED" or journal is None:
        return ["a lot of a package that is not fine to pay"]
    found: list[str] = []
    items = parse_estimate_full(gge).items
    worth = sum(
        Fraction(volume)
        / Fraction(parse_unit(items[key].unit).scale_to_base)
        * Fraction(items[key].unit_price)
        for key, volume in res.volumes.items()
    )
    rows = lot["Список"]["Позиции"]
    if not 0 <= Fraction(lot["Список"]["ИтогоНаСловеРуб"]) - worth < Fraction(len(rows), 100):
        found.append(f"{lot['Список']['ИтогоНаСловеРуб']} roubles on the word, and billed {float(worth):.4f}")
    found += _draw_violations(lot, rng)
    entries = [(place, text, parse_ks2_act_full(text)) for place, text in enumerate(acts, start=1)]
    if not found and not any(act.is_storno for _, _, act in entries):
        found += _lot_by_lot(gge, entries, journal, terms, settings, rng)
    return found


def _draw_violations(lot: dict[str, Any], rng: random.Random) -> list[str]:
    """The lot drawn by rates made up here: what the notary has against it."""
    rub = {name: f"{rng.randrange(10**4, 2 * 10**6) / 10**4:.4f}" for name in CURRENCIES}
    drawn = draw(lot, Rates(_FIRST_DAY + timedelta(days=rng.randint(2, 12)), rub))
    answer = verify_lot_independently(json.dumps(drawn, ensure_ascii=False))
    mean = Fraction(sum(chances_of(lot["Список"])), WHOLE)
    taken = len(drawn["Жребий"]["ПозицииКОбмеру"])
    found = [f"the notary against a lot: {problem}" for problem in answer.violations]
    return found if abs(taken - mean) < 1 else [*found, f"{taken} drawn, {float(mean):.3f} on average"]


def _lot_by_lot(
    gge: str,
    entries: Sequence[tuple[int, str, ParsedKS2Act]],
    journal: Any,
    terms: Mapping[str, Any],
    settings: Mapping[str, Any],
    rng: random.Random,
) -> list[str]:
    """Each act with a lot of its own, after the lot of the act before it."""
    if isinstance(journal, Mapping):
        journal = rows_of_mapping(journal, EstimateIndex(parse_estimate_full(gge).items))
    rows, accepted = list(journal), set(settings.get("known_prior_act_ids") or ())
    lot: dict[str, Any] | None = None
    on_word: Counter[str] = Counter()
    for _, text, act in in_order_of_events(list(entries)):
        assert isinstance(act, ParsedKS2Act)
        now = {**settings, "known_prior_act_ids": accepted}
        try:
            this = make_list(gge, [text], rows, after=lot, **terms, **now)
        except ValueError as refusal:
            if "leave no new money" not in str(refusal):
                return [f"no lot of act {act.act_id} in its month: {refusal}"]
        else:
            for row in this["Список"]["Позиции"]:
                on_word[row["КодСметы"]] += Fraction(row["ОбъемНаСлове"])  # type: ignore[assignment]
            lot = draw(this, Rates(_FIRST_DAY + timedelta(days=2), dict.fromkeys(CURRENCIES, "1.0000")))
        rows += [
            JournalRow(line.code, line.billed_qty, line.section, line.estimate_position, line.name, line.unit)
            for line in act.lines
        ]
        accepted.add(act.act_id)
    billed = {} if lot is None else {
        row["КодСметы"]: Fraction(row["ОбъемСНачала"]) for row in lot["Список"]["Позиции"]
    }  # fmt: skip
    return (
        []
        if on_word == billed
        else ["the lots of the acts one by one put a volume on the word twice or never"]
    )


def run_reference_suite(rng: random.Random, packages: int) -> dict[str, Any]:
    """Random packages through the core, the reference model and every promise above."""
    right = right_stopped = findings = broken = 0
    kinds: Counter[str] = Counter()
    examples: list[str] = []
    for n in range(packages):
        package = random_package(rng)
        gge, acts, settings = package.estimate, package.acts, package.settings()
        res = audit_construction_package(gge, acts, **settings)
        rerun = audit_construction_package(gge, acts, **settings)
        problems = (
            contract_violations(res, rerun, len(acts))
            + line_money_violations(acts, res)
            + tolerance_violations(gge, acts, res)
            + estimate_violations(gge, rng)
            + disagreements(gge, acts, res, **settings)
            + relation_violations(gge, acts, res, rng, **settings)
            + copy_violations(gge, acts, res, rng, **settings)
            + model_match_violations(gge, acts, res, **settings)
            + lot_violations(gge, acts, res, rng, **settings)
        )
        if package.right and res.findings:
            right_stopped += 1
            problems.append(f"a package with nothing wrong is stopped: {res.findings[0].detail}")
        right += package.right
        findings += len(res.findings)
        kinds.update({f.finding_type for f in res.findings})
        broken += bool(problems)
        examples += [f"package {n}: {problem}" for problem in problems][: max(0, 10 - len(examples))]
    return {
        "packages": packages,
        "right_packages": right,
        "right_packages_stopped": right_stopped,
        "findings_compared": findings,
        "packages_by_finding_type": dict(sorted(kinds.items())),
        "packages_with_disagreements": broken,
        "examples": examples,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The core against the reference model on random packages.")
    parser.add_argument("--packages", type=int, default=20_000)
    parser.add_argument("--seed", type=int, default=20261221)
    args = parser.parse_args(argv)
    suite = run_reference_suite(random.Random(args.seed), args.packages)
    print(
        f"{suite['packages']} random packages of seed {args.seed}, {suite['right_packages']} of them right; "
        f"{suite['findings_compared']} findings of {len(suite['packages_by_finding_type'])} types compared; "
        f"packages with a disagreement: {suite['packages_with_disagreements']}"
    )
    for example in suite["examples"]:
        print("  ", example)
    if suite["packages_with_disagreements"]:
        print(
            "The same packages again: "
            f"python -m reliability_lab.properties --packages {args.packages} --seed {args.seed}"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
