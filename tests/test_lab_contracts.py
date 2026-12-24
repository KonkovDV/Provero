"""The lab's checks hold on the demo and catch an audit that is wrong.

Three of them stand behind every number of the bench: the promises of one answer, the reference model
that works the answer out a second time, and the relations between answers to the same question asked
in several ways (reliability_lab/properties.py, oracle.py). Each is shown here a broken answer or a
broken core, since a check that has never failed proves nothing.
"""

from __future__ import annotations

import dataclasses
import json
import random
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal, getcontext
from pathlib import Path
from typing import Any

import pytest

from provero import lot
from provero.act import parse_ks2_act_full
from provero.audit import AuditFinding, ConstructionAuditResult, NotChecked, audit_construction_package
from provero.estimate import parse_estimate_full
from provero.rules import RULES
from provero.unit_normalizer import parse_unit
from reliability_lab import properties
from reliability_lab.oracle import disagreements
from reliability_lab.packages import random_package
from reliability_lab.properties import (
    contract_violations,
    line_money_violations,
    model_match_violations,
    relation_violations,
    run_reference_suite,
)

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
ESTIMATE = (
    '<GgeEstimate objectId="OBJ-1"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/>'
    "</GgeEstimate>"
)
TWO_SECTIONS = (
    '<GgeEstimate objectId="OBJ-S">'
    '<Section Number="1"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
    '<Section Number="2"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
    "</GgeEstimate>"
)


def _act(number: str, qty: int, head: str = "", place: str = "") -> str:
    """An act of one line at the estimate's price; a negative quantity makes it a correction."""
    return (
        f'<KS2Act actId="{number}" {head}><Line lineNo="1" {place} code="GESN-01" unit="м3" qty="{qty}" '
        f'unitPrice="100.00" total="{qty * 100}.00"/></KS2Act>'
    )


def _demo() -> ConstructionAuditResult:
    journal = json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8"), parse_float=Decimal)
    return audit_construction_package(
        (EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8"),
        [(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={code: Decimal(qty) for code, qty in journal.items()},
    )


def _without(res: ConstructionAuditResult, kind: str) -> ConstructionAuditResult:
    return dataclasses.replace(res, findings=[f for f in res.findings if f.finding_type != kind])


# --- the promises of one answer ---


def test_demo_package_meets_every_contract() -> None:
    first, second = _demo(), _demo()
    assert first.verdict == "BLOCKED_OVERPAYMENT"
    assert contract_violations(first, second, acts_submitted=1) == []


def test_contracts_catch_a_broken_result() -> None:
    good = _demo()
    said_fine = dataclasses.replace(good, verdict="VERIFIED")
    problems = contract_violations(said_fine, said_fine, acts_submitted=1)
    assert "the verdict disagrees with the findings" in problems
    assert "fine to pay with money stopped" in problems
    assert "fine to pay with an act that has findings" in problems

    lost_risk = dataclasses.replace(good, estimated_material_risk_rub=Decimal("0.00"))
    problems = contract_violations(lost_risk, lost_risk, 1)
    assert "the amount stopped is not proven overpayment plus risk" in problems
    assert "the amounts are not the sums of their findings" in problems

    half = dataclasses.replace(good.findings[0], overpayment_rub=Decimal("0.005"))
    split = dataclasses.replace(good, findings=[half, *good.findings[1:]])
    assert "a finding with a negative amount or a part of a kopeck" in contract_violations(split, split, 1)

    assert "a second run gave a different answer" in contract_violations(good, lost_risk, 1)


def test_contracts_catch_vat_totals_and_false_substitutions() -> None:
    good = _demo()
    no_rate = dataclasses.replace(good, vat_rate_pct=None, total_claimed_vat_rub=Decimal("1.00"))
    assert "VAT totals without a VAT rate" in contract_violations(no_rate, no_rate, 1)

    rated = dataclasses.replace(
        good,
        vat_rate_pct=Decimal("22"),
        total_claimed_vat_rub=Decimal("1.00"),
        total_claimed_gross_rub=good.total_claimed_rub + Decimal("1.00"),
    )
    assert "VAT totals disagree with the VAT rate" in contract_violations(rated, rated, 1)

    swap = next(f for f in good.findings if f.finding_type == "MATERIAL_SUBSTITUTION")
    same = dataclasses.replace(swap, detail=swap.detail.replace("'A400'", "'А500С'"))  # Cyrillic A500C
    look_alike = dataclasses.replace(good, findings=[same if f is swap else f for f in good.findings])
    assert "a grade substitution without a different stated grade" in contract_violations(
        look_alike, look_alike, 1
    )


def test_contracts_catch_a_wrong_sum_borne_out_and_a_silent_gap() -> None:
    good = _demo()
    generous = dataclasses.replace(good, supported_rub=good.total_claimed_rub)
    assert contract_violations(generous, generous, 1) == [
        "the sum the documents bear out is not the claim less the proven overpayment"
    ]
    [accepted, total] = good.not_checked
    assert (accepted.kind, total.kind) == ("NO_ACCEPTED_ACTS", "NO_ACT_TOTAL")
    for gaps in ([accepted, total, total], [dataclasses.replace(total, act_id="KS2-08")]):
        told = dataclasses.replace(good, not_checked=gaps)
        assert contract_violations(told, told, 1) == ["a gap named twice or in an act that was not checked"]
    silent = dataclasses.replace(good, prior_volumes_known=False)
    assert contract_violations(silent, silent, 1) == ["the answer does not say that no journal was given"]


def test_the_reference_model_works_out_what_was_not_checked() -> None:
    acts = [_act("KS2-1", 10)]
    res = audit_construction_package(ESTIMATE, acts)
    assert [gap.kind for gap in res.not_checked] == ["NO_JOURNAL", "NO_ACCEPTED_ACTS", "NO_ACT_TOTAL"]
    assert disagreements(ESTIMATE, acts, res) == []
    [problem] = disagreements(ESTIMATE, acts, dataclasses.replace(res, not_checked=res.not_checked[:2]))
    assert problem.startswith("not checked: [('NO_ACCEPTED_ACTS', '', ()), ('NO_JOURNAL', '', ())], ")


def test_a_line_cannot_lose_more_than_it_asks() -> None:
    acts = [_act("KS2-1", 110)]
    res = audit_construction_package(ESTIMATE, acts, prior_ks6a_cumulative={})
    assert [(f.finding_type, f.overpayment_rub) for f in res.findings] == [
        ("DOUBLE_BILLING", Decimal("1000.00"))
    ]
    assert line_money_violations(acts, res) == []
    again = AuditFinding("PRICE_OVERCHARGE", "KS2-1", 1, "GESN-01", Decimal("10500.00"), "")
    greedy = dataclasses.replace(res, findings=[*res.findings, again])
    assert line_money_violations(acts, greedy) == ["act KS2-1 line 1 asks for 11000.00 and loses 11500.00"]


# --- the reference model ---


def test_the_reference_model_names_a_correction_that_returns_too_much() -> None:
    # A broken act and a repeated number do not hide R-20, and the correction stands first in the
    # archive: the acts are read as the core reads them, by their dates and numbers.
    head = 'actType="STORNO" refActId="KS2-1"'
    acts = [
        _act("ST-1", -6, head),
        _act("KS2-1", 10),
        "<KS2Act actId='BROKEN'><Line",
        _act("ST-1", -6, head),
        _act("ST-2", -5, head),
    ]
    res = audit_construction_package(ESTIMATE, acts, prior_ks6a_cumulative={})
    assert sorted((f.act_id, f.finding_type) for f in res.findings) == [
        ("ACT-3", "MALFORMED_XML"),
        ("ST-1", "DUPLICATE_ACT_ID"),
        ("ST-2", "STORNO_EXCEEDS_REF_ACT"),
    ]
    assert disagreements(ESTIMATE, acts, res, {}) == []
    assert disagreements(ESTIMATE, acts, _without(res, "STORNO_EXCEEDS_REF_ACT"), {}) == [
        "the core missed STORNO_EXCEEDS_REF_ACT of 0.00 RUB in act ST-2 line 1"
    ]


def test_the_reference_model_leaves_a_stopped_line_of_a_correction_out() -> None:
    # The first line of the correction is at another price and is stopped (R-14): it takes nothing
    # back, so the second one, for all the act billed, stays within the act.
    storno = (
        '<KS2Act actId="ST-1" actType="STORNO" refActId="KS2-1">'
        '<Line lineNo="1" code="GESN-01" unit="м3" qty="-8" unitPrice="50.00" total="-400.00"/>'
        '<Line lineNo="2" code="GESN-01" unit="м3" qty="-10" unitPrice="100.00" total="-1000.00"/>'
        "</KS2Act>"
    )
    acts = [_act("KS2-1", 10), storno]
    res = audit_construction_package(ESTIMATE, acts, prior_ks6a_cumulative={})
    assert [(f.act_id, f.line_no, f.finding_type, f.overpayment_rub) for f in res.findings] == [
        ("ST-1", 1, "STORNO_PRICE_MISMATCH", Decimal("400.00")),
    ]
    assert disagreements(ESTIMATE, acts, res, {}) == []
    # An audit that let the first line through would have returned one line more.
    passed = dataclasses.replace(
        _without(res, "STORNO_PRICE_MISMATCH"),
        verdict="VERIFIED",
        total_overpayment_rub=Decimal("0.00"),
        confirmed_overpayment_rub=Decimal("0.00"),
        storno_adjustments_applied=2,
    )
    assert disagreements(ESTIMATE, acts, passed, {}) == [
        "the core missed STORNO_PRICE_MISMATCH of 400.00 RUB in act ST-1 line 1",
        "the overpayment is 0.00, the reference model gives 400",
        "the lines returned is 2, the reference model gives 1",
    ]


@pytest.mark.parametrize(
    ("copies", "accepted", "repeated"),
    [(1, None, False), (1, {"KC-8"}, False), (1, {"KC-7"}, True), (2, None, True)],
)
def test_the_reference_model_wants_r11_exactly_where_a_number_repeats(
    copies: int, accepted: set[str] | None, repeated: bool
) -> None:
    acts = [_act("КС-7", 10)] * copies  # Cyrillic here, Latin among the accepted acts
    res = audit_construction_package(ESTIMATE, acts, known_prior_act_ids=accepted)
    assert any(f.finding_type == "DUPLICATE_ACT_ID" for f in res.findings) is repeated
    assert disagreements(ESTIMATE, acts, res, known_prior_act_ids=accepted) == []


def test_the_reference_model_catches_an_accepted_act_let_through() -> None:
    acts = [_act("КС-7", 10)]
    passed = audit_construction_package(ESTIMATE, acts)
    found = disagreements(ESTIMATE, acts, passed, known_prior_act_ids={"KC-7"})
    assert found[0] == "the core missed DUPLICATE_ACT_ID of 1000.00 RUB in act КС-7"


@pytest.mark.parametrize(
    ("journal", "doubted"), [({"GESN-01": Decimal(200)}, True), ({"2::GESN-01": Decimal(20)}, False)]
)
def test_the_reference_model_wants_r21_exactly_where_volume_has_no_position(
    journal: dict[str, Decimal], doubted: bool
) -> None:
    acts = [_act("KS2-9", 10, place='section="2"')]
    res = audit_construction_package(TWO_SECTIONS, acts, prior_ks6a_cumulative=journal)
    assert any(f.finding_type == "KS6A_UNPLACED_VOLUME" for f in res.findings) is doubted
    assert disagreements(TWO_SECTIONS, acts, res, journal) == []
    # The same answer to the other journal is wrong: a finding lost, or one without cause.
    other = {"2::GESN-01": Decimal(20)} if doubted else {"GESN-01": Decimal(200)}
    # With it goes what the documents bear out: nothing for a work whose volumes are in doubt.
    finding = "KS6A_UNPLACED_VOLUME of 0.00 RUB in act KS6A"
    assert disagreements(TWO_SECTIONS, acts, res, other) == (
        [f"the core reports {finding} without cause", "the documents bear out 1000.00, the core says 0.00"]
        if doubted
        else [
            f"the core missed {finding}",
            "the documents bear out 0.00, the core says 1000.00",
            "30 of 2::GESN-01 billed in all, not 10",
        ]
    )


def test_the_reference_model_sees_a_kopeck() -> None:
    acts = [_act("KS2-1", 110)]
    res = audit_construction_package(ESTIMATE, acts)
    off = dataclasses.replace(res.findings[0], overpayment_rub=Decimal("1000.01"))
    assert disagreements(ESTIMATE, acts, dataclasses.replace(res, findings=[off])) == [
        "the core missed DOUBLE_BILLING of 1000.00 RUB in act KS2-1 line 1",
        "the core reports DOUBLE_BILLING of 1000.01 RUB in act KS2-1 line 1 without cause",
    ]


def test_fine_to_pay_never_pays_beyond_the_estimate() -> None:
    # Ten acts of 10 m3 after 5 m3 in the journal: 105 of 100. The audit stops it, and an audit that
    # said «fine to pay» would be caught however the acts were split.
    acts = [_act(f"A-{n}", 10) for n in range(10)]
    journal = {"GESN-01": Decimal(5)}
    res = audit_construction_package(ESTIMATE, acts, prior_ks6a_cumulative=journal)
    assert res.verdict == "BLOCKED_OVERPAYMENT"
    assert disagreements(ESTIMATE, acts, res, journal) == []
    said_fine = dataclasses.replace(res, verdict="VERIFIED", findings=[])
    assert "VERIFIED pays 105 of GESN-01, the estimate approves 100" in disagreements(
        ESTIMATE, acts, said_fine, journal
    )
    within = audit_construction_package(ESTIMATE, acts, prior_ks6a_cumulative={})
    assert within.verdict == "VERIFIED" and disagreements(ESTIMATE, acts, within, {}) == []


# --- one question asked in several ways ---


def _relations(core: Any, monkeypatch: pytest.MonkeyPatch, acts: list[str], **settings: Any) -> list[str]:
    """What the relations say of a core put in place of the real one."""
    monkeypatch.setattr(properties, "audit_construction_package", core)
    return relation_violations(ESTIMATE, acts, core(ESTIMATE, acts, **settings), random.Random(5), **settings)


def test_relations_hold_on_the_core(monkeypatch: pytest.MonkeyPatch) -> None:
    acts = [_act("A-1", 60, 'date="2026-02-01"'), _act("A-2", 60, 'date="2026-03-01"')]
    assert _relations(audit_construction_package, monkeypatch, acts, prior_ks6a_cumulative={}) == []


def test_relations_catch_a_core_that_depends_on_the_order_of_files(monkeypatch: pytest.MonkeyPatch) -> None:
    def first_act_is_never_wrong(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        rest = audit_construction_package(gge, acts[1:], **settings)
        return dataclasses.replace(rest, acts_checked=len(acts))

    acts = [_act("A-1", 101), _act("A-2", 10)]
    found = _relations(first_act_is_never_wrong, monkeypatch, acts)
    assert "the files in another order give BLOCKED_OVERPAYMENT instead of VERIFIED" in found


def test_relations_catch_a_core_that_asks_for_no_date_or_asks_in_vain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def asks(*acts_asked: str) -> Any:
        def core(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
            gaps = [NotChecked("NO_ACT_DATE", act_id, (1,)) for act_id in acts_asked]
            return dataclasses.replace(audit_construction_package(gge, acts, **settings), not_checked=gaps)

        return core

    silent = "a date changes the findings, and the answer does not ask for it"
    in_vain = "the answer asks for a date that changes nothing"
    # 60 and 60 of 100: a date would turn the refusal to the first act.
    acts = [_act("A-1", 60), _act("A-2", 60)]
    assert silent in _relations(asks(), monkeypatch, acts)
    assert _relations(asks("A-1", "A-2"), monkeypatch, acts) == []
    # 60 and 40: there is enough for both, whatever their dates.
    acts = [_act("A-1", 60), _act("A-2", 40)]
    assert _relations(asks(), monkeypatch, acts) == []
    assert _relations(asks("A-2"), monkeypatch, acts) == [in_vain]


def test_relations_catch_a_core_that_names_the_act_by_its_place(monkeypatch: pytest.MonkeyPatch) -> None:
    def last_file_is_named(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        res = audit_construction_package(gge, acts, **settings)
        last = parse_ks2_act_full(acts[-1]).act_id
        return dataclasses.replace(res, findings=[dataclasses.replace(f, act_id=last) for f in res.findings])

    acts = [_act("A-1", 60, 'date="2026-02-01"'), _act("A-2", 60, 'date="2026-03-01"')]
    found = _relations(last_file_is_named, monkeypatch, acts)
    assert "the files in another order give another answer" in found


def test_relations_catch_a_core_that_depends_on_the_host_program(monkeypatch: pytest.MonkeyPatch) -> None:
    def counts_as_the_host_does(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        res = audit_construction_package(gge, acts, **settings)
        return dataclasses.replace(res, acts_clean=getcontext().prec)

    found = _relations(counts_as_the_host_does, monkeypatch, [_act("A-1", 10)])
    assert "the answer depends on the decimal settings of the host program" in found


def test_relations_catch_a_core_that_forgets_the_journal(monkeypatch: pytest.MonkeyPatch) -> None:
    # Together the two acts bill 120 of 100. Month by month the second one is stopped only when the
    # first has reached the journal, and this core never opens it.
    def journal_unread(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        return audit_construction_package(gge, acts, **{**settings, "prior_ks6a_cumulative": {}})

    acts = [_act("A-1", 60, 'date="2026-02-01"'), _act("A-2", 60, 'date="2026-03-01"')]
    assert _relations(journal_unread, monkeypatch, acts) == [
        "act A-2 checked in its month gets other findings than in the package"
    ]


def test_relations_catch_a_core_that_likes_more_acts(monkeypatch: pytest.MonkeyPatch) -> None:
    def few_acts_are_suspect(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        # Ten more of the work when the package is small: it stops what a larger one lets through.
        more = [] if len(acts) > 2 else [_act("EXTRA", 101)]
        return audit_construction_package(gge, [*acts, *more], **settings)

    acts = [_act(f"A-{n}", 10) for n in range(3)]
    found = _relations(few_acts_are_suspect, monkeypatch, acts)
    assert "a package in order is stopped once an act is taken out of it" in found


def _lot(monkeypatch: pytest.MonkeyPatch, **wrong: Any) -> str:
    """What the lab says of the lots of two acts when a function of provero/lot.py does another thing.
    The penalty is small beside the acts, so both positions are nearly sure to be drawn."""
    acts = [_act("A-1", 10, place='section="1"'), _act("A-2", 5, place='section="2"')]
    res = audit_construction_package(TWO_SECTIONS, acts, prior_ks6a_cumulative={})
    with monkeypatch.context() as patched:
        for name, function in wrong.items():
            patched.setattr(lot, name, function)
        found = properties.lot_violations(TWO_SECTIONS, acts, res, random.Random(2), prior_ks6a_cumulative={})
    return "; ".join(found)


def test_a_lot_holds_on_the_core_and_a_wrong_one_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _lot(monkeypatch) == ""
    assert "0 drawn" in _lot(monkeypatch, tournament=lambda chances, coin: [])
    # A chance a millionth of a millionth lower, and the estimate's money a kopeck short.
    lower = _lot(monkeypatch, chance=lambda u, limit: u * lot.WHOLE // (u + limit), tournament=_marked)
    assert "ПозицииКОбмеру do not follow" in lower
    assert "roubles on the word" in _lot(monkeypatch, _roubles=lambda kopecks: f"{kopecks // 100 - 1}.99")
    assert "twice or never" in _lot(monkeypatch, _covered_by=lambda after, object_id: {})


def _marked(chances: Any, coin: Any) -> list[int]:
    """The last digit of the chances, as positions: any other chance gives another draw."""
    return [sum(chances) % 10]


def test_model_matches_change_only_what_the_code_did_not_find(monkeypatch: pytest.MonkeyPatch) -> None:
    acts = [_act("A-1", 10), _act("A-2", 5).replace("GESN-01", "OTHER-9")]
    res = audit_construction_package(ESTIMATE, acts)
    assert [f.finding_type for f in res.findings] == ["UNKNOWN_CODE"]
    assert model_match_violations(ESTIMATE, acts, res) == []

    def matches_first(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        res = audit_construction_package(gge, acts, **settings)
        if not settings.get("confirmed_matches"):
            return res
        used: Iterable[tuple[str, int]] = [("A-1", 1), ("A-2", 1)]
        return dataclasses.replace(res, model_matches=[{"act_id": a, "line_no": n} for a, n in used])

    monkeypatch.setattr(properties, "audit_construction_package", matches_first)
    assert "a model match replaced a position the act's own code found" in model_match_violations(
        ESTIMATE, acts, res
    )


# --- random packages ---


def test_random_packages_agree_with_the_reference_model() -> None:
    suite = run_reference_suite(random.Random(20261221), 600)
    assert suite["examples"] == [] and suite["packages_with_disagreements"] == 0
    assert suite["right_packages"] > 100 and suite["right_packages_stopped"] == 0
    # Every rule is met but two that stop a package before anything is counted (an unreadable journal,
    # a package without acts): there is nothing there for a second calculation to compare.
    assert set(suite["packages_by_finding_type"]) == set(RULES) - {"MALFORMED_KS6A", "EMPTY_PACKAGE"}


def test_a_journal_with_the_acts_in_it_agrees_with_the_reference_model() -> None:
    # The same packages with the journal of a later day: it holds the volumes of the acts as well.
    told: Counter[bool] = Counter()
    for seed in range(120):
        package = random_package(random.Random(f"late/{seed}"))
        acts, settings = list(package.acts), package.settings()
        first = audit_construction_package(package.estimate, acts, **settings)
        items = parse_estimate_full(package.estimate).items if first.volumes else {}
        settings["prior_ks6a_cumulative"] = {
            key: volume / parse_unit(items[key].unit).scale_to_base
            for key, volume in first.volumes.items()
            if volume > 0
        }
        late = audit_construction_package(package.estimate, acts, **settings)
        if late.verdict != "BLOCKED_MALFORMED":
            assert disagreements(package.estimate, acts, late, **settings) == []
            told[late.ks6a_may_hold_the_acts] += 1
    assert told[True] > 40 and told[False] > 20  # of 120


def test_the_suite_reports_a_core_that_is_wrong(monkeypatch: pytest.MonkeyPatch) -> None:
    def price_unchecked(gge: str, acts: list[str], **settings: Any) -> ConstructionAuditResult:
        res = audit_construction_package(gge, acts, **settings)
        return _without(res, "PRICE_OVERCHARGE")

    monkeypatch.setattr(properties, "audit_construction_package", price_unchecked)
    suite = run_reference_suite(random.Random(1), 60)
    assert suite["packages_with_disagreements"] > 0
    assert any("the core missed PRICE_OVERCHARGE" in example for example in suite["examples"])
