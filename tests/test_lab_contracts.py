"""The postconditions the Reliability Lab checks on every package hold on the demo and catch a broken result."""

from __future__ import annotations

import dataclasses
import json
from decimal import Decimal
from pathlib import Path

from provero.gge_parser import ConstructionAuditResult, audit_construction_package
from reliability_lab.runner import contract_violations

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
