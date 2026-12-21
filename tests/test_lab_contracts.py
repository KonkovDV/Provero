"""The postconditions the Reliability Lab checks on every package hold on the demo and catch a broken result."""

from __future__ import annotations

import dataclasses
import json
from decimal import Decimal
from pathlib import Path

from provero.gge_parser import ConstructionAuditResult, audit_construction_package
from reliability_lab.runner import (
    conservation_violations,
    contract_violations,
    journal_violations,
    replay_violations,
    storno_violations,
)

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _demo() -> ConstructionAuditResult:
    ks6a = {
        code: Decimal(str(qty))
        for code, qty in json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8")).items()
    }
    return audit_construction_package(
        (EXAMPLES / "moscow_minstroy_rim_301.gge.xml").read_text(encoding="utf-8"),
        [(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative=ks6a,
    )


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

    lost_risk = dataclasses.replace(good, estimated_material_risk_rub=Decimal("0.00"))
    assert "the amount stopped is not proven overpayment plus risk" in contract_violations(
        lost_risk, lost_risk, 1
    )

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


def test_the_correction_check_reads_the_acts_as_the_audit_does() -> None:
    # A broken act and a repeated number do not switch the outside check of R-20 off: it reads the
    # acts one by one, as the audit does, and counts the first correction with a repeated number.
    gge = '<GgeEstimate objectId="OBJ-R"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'

    def act(act_id: str, qty: int, head: str = "") -> str:
        line = f'<Line lineNo="1" code="GESN-01" unit="м3" qty="{qty}" unitPrice="100.00" total="{qty * 100}.00"/>'
        return f'<KS2Act actId="{act_id}" {head}>{line}</KS2Act>'

    def storno(act_id: str, qty: int) -> str:
        return act(act_id, -qty, 'actType="STORNO" refActId="KS2-1"')

    acts = [
        act("KS2-1", 10),
        "<KS2Act actId='BROKEN'><Line",
        storno("ST-1", 6),
        storno("ST-1", 6),
        storno("ST-2", 5),
    ]
    res = audit_construction_package(gge, acts, prior_ks6a_cumulative={})
    assert sorted((f.act_id, f.finding_type) for f in res.findings) == [
        ("ACT-2", "MALFORMED_XML"),
        ("ST-1", "DUPLICATE_ACT_ID"),
        ("ST-2", "STORNO_EXCEEDS_REF_ACT"),
    ]
    assert storno_violations(gge, acts, res) == []
    missed = dataclasses.replace(
        res, findings=[f for f in res.findings if f.finding_type != "STORNO_EXCEEDS_REF_ACT"]
    )
    assert storno_violations(gge, acts, missed) == [
        "a correction reverses more of GESN-01 than act KS2-1 billed"
    ]


def test_the_correction_check_leaves_out_a_line_the_audit_stopped() -> None:
    # The first line of the correction is at another price and is stopped (R-14): it takes nothing
    # back, so the second one, for all the act billed, is within the act. The outside check agrees;
    # had the audit let both lines through, it would be caught.
    gge = '<GgeEstimate objectId="OBJ-R"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'
    act = (
        '<KS2Act actId="KS2-1">'
        '<Line lineNo="1" code="GESN-01" unit="м3" qty="10" unitPrice="100.00" total="1000.00"/>'
        "</KS2Act>"
    )
    storno = (
        '<KS2Act actId="ST-1" actType="STORNO" refActId="KS2-1">'
        '<Line lineNo="1" code="GESN-01" unit="м3" qty="-8" unitPrice="50.00" total="-400.00"/>'
        '<Line lineNo="2" code="GESN-01" unit="м3" qty="-10" unitPrice="100.00" total="-1000.00"/>'
        "</KS2Act>"
    )
    res = audit_construction_package(gge, [act, storno], prior_ks6a_cumulative={})
    assert [(f.act_id, f.line_no, f.finding_type) for f in res.findings] == [
        ("ST-1", 1, "STORNO_PRICE_MISMATCH"),
    ]
    assert storno_violations(gge, [act, storno], res) == []
    missed = dataclasses.replace(res, findings=[])
    assert storno_violations(gge, [act, storno], missed) == [
        "a correction reverses more of GESN-01 than act KS2-1 billed"
    ]


def test_the_replay_check_wants_r11_exactly_where_a_number_repeats() -> None:
    gge = '<GgeEstimate objectId="OBJ-D"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'
    act = (
        '<KS2Act actId="КС-7"><Line lineNo="1" code="GESN-01" unit="м3" qty="10" '
        'unitPrice="100.00" total="1000.00"/></KS2Act>'
    )
    # The accepted act is written «KC-7», in Latin letters.
    for acts, accepted, repeated in (
        ([act], None, False),
        ([act], {"KC-8"}, False),
        ([act], {"KC-7"}, True),
        ([act, act], None, True),
    ):
        res = audit_construction_package(gge, acts, prior_ks6a_cumulative={}, known_prior_act_ids=accepted)
        assert any(f.finding_type == "DUPLICATE_ACT_ID" for f in res.findings) is repeated
        assert replay_violations(acts, res, accepted) == []
    # An audit that let the accepted act through is caught.
    passed = audit_construction_package(gge, [act], prior_ks6a_cumulative={})
    assert replay_violations([act], passed, {"KC-7"}) == [
        "an accepted act KC-7 is checked again as a new one",
        "R-11 disagrees with the numbers of the acts",
    ]


def test_the_journal_check_wants_r21_exactly_where_volume_has_no_position() -> None:
    gge = (
        '<GgeEstimate objectId="OBJ-S">'
        '<Section Number="1"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
        '<Section Number="2"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
        "</GgeEstimate>"
    )
    acts = [
        '<KS2Act actId="KS2-9"><Line lineNo="1" section="2" code="GESN-01" unit="м3" qty="10" '
        'unitPrice="100.00" total="1000.00"/></KS2Act>'
    ]
    for journal, expected in (({"GESN-01": Decimal(200)}, True), ({"2::GESN-01": Decimal(20)}, False)):
        res = audit_construction_package(gge, acts, prior_ks6a_cumulative=journal)
        assert any(f.finding_type == "KS6A_UNPLACED_VOLUME" for f in res.findings) is expected
        assert journal_violations(gge, acts, res, journal) == []
    # An audit that lost the finding, or raised it without cause, is caught.
    unplaced = {"GESN-01": Decimal(200)}
    res = audit_construction_package(gge, acts, prior_ks6a_cumulative=unplaced)
    lost = dataclasses.replace(
        res, findings=[f for f in res.findings if f.finding_type != "KS6A_UNPLACED_VOLUME"]
    )
    assert journal_violations(gge, acts, lost, unplaced) == [
        "the journal holds volume of GESN-01 that no estimate position takes, and no R-21"
    ]
    placed = {"2::GESN-01": Decimal(20)}
    assert journal_violations(gge, acts, res, placed) == [
        "R-21 on GESN-01, though every unit of its journal volume has a position"
    ]


def test_the_correction_check_reads_a_correction_after_its_act() -> None:
    gge = '<GgeEstimate objectId="OBJ-O"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'
    base = (
        '<KS2Act actId="KS2-1"><Line lineNo="1" code="GESN-01" unit="м3" qty="10" '
        'unitPrice="100.00" total="1000.00"/></KS2Act>'
    )
    storno = (
        '<KS2Act actId="ST-1" actType="STORNO" refActId="KS2-1"><Line lineNo="1" code="GESN-01" '
        'unit="м3" qty="-12" unitPrice="100.00" total="-1200.00"/></KS2Act>'
    )
    acts = [storno, base]  # the correction first in the archive
    res = audit_construction_package(gge, acts, prior_ks6a_cumulative={})
    assert [f.finding_type for f in res.findings] == ["STORNO_EXCEEDS_REF_ACT"]
    assert storno_violations(gge, acts, res) == []
    missed = dataclasses.replace(res, findings=[])
    assert storno_violations(gge, acts, missed) == [
        "a correction reverses more of GESN-01 than act KS2-1 billed"
    ]


def test_fine_to_pay_never_pays_beyond_the_estimate() -> None:
    gge = '<GgeEstimate objectId="OBJ-C"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></GgeEstimate>'

    def act(act_id: str, qty: int) -> str:
        return (
            f'<KS2Act actId="{act_id}"><Line lineNo="1" code="GESN-01" unit="м3" qty="{qty}" '
            f'unitPrice="100.00" total="{qty * 100}.00"/></KS2Act>'
        )

    # Ten acts of 10 m3 after 5 m3 in the journal: 105 of 100. The audit stops it, and an audit that
    # said «fine to pay» would be caught however the acts were split.
    acts = [act(f"A-{n}", 10) for n in range(10)]
    journal = {"GESN-01": Decimal(5)}
    res = audit_construction_package(gge, acts, prior_ks6a_cumulative=journal)
    assert res.verdict == "BLOCKED_OVERPAYMENT"
    assert conservation_violations(gge, acts, res, journal) == []
    said_fine = dataclasses.replace(res, verdict="VERIFIED", findings=[])
    assert conservation_violations(gge, acts, said_fine, journal) == [
        "VERIFIED pays 105 of GESN-01, the estimate approves 100"
    ]
    within = audit_construction_package(gge, acts, prior_ks6a_cumulative={})
    assert within.verdict == "VERIFIED" and conservation_violations(gge, acts, within, {}) == []
