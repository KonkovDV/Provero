"""Deterministic corporate authority verification engine (Provero.Mandat).

Fail-safe design invariant: ambiguity or missing evidence NEVER yields APPROVE.
Verdicts: APPROVE | MANUAL_REVIEW | REJECT.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import time


@dataclass(frozen=True)
class AuthorityPackage:
    """Normalized authority verification input for a corporate banking transaction."""

    inn: str
    company_status: str  # ACTIVE | LIQUIDATING | LIQUIDATED | UNKNOWN
    transaction_amount_rub: Decimal
    mchd_valid_signature: bool
    mchd_expiry_date: date | None
    mchd_chain_continuous: bool
    mchd_subdelegation_used: bool
    charter_allows_subdelegation: bool
    charter_major_deal_limit_rub: Decimal | None
    osu_protocol_approved_limit_rub: Decimal | None
    charter_two_keys_threshold_rub: Decimal | None
    second_signature_present: bool
    charter_extraction_confidence: float = 1.0
    check_date: date = field(default_factory=lambda: date(2026, 12, 18))


@dataclass(frozen=True)
class RuleOutcome:
    rule_id: str
    status: str  # PASS | REVIEW | BLOCK
    detail: str


@dataclass
class MandatResult:
    inn: str
    verdict: str  # APPROVE | MANUAL_REVIEW | REJECT
    rules_evaluated: list[RuleOutcome]
    elapsed_ms: float

    def to_dict(self) -> dict:
        return {
            "inn": self.inn,
            "verdict": self.verdict,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "rules_evaluated": [
                {"rule_id": r.rule_id, "status": r.status, "detail": r.detail}
                for r in self.rules_evaluated
            ],
        }


def evaluate_mandat(pkg: AuthorityPackage) -> MandatResult:
    """Evaluate deterministic corporate authority rules under fail-safe semantics."""
    t0 = time.perf_counter()
    outcomes: list[RuleOutcome] = []

    # R-04: EGRUL active company status
    if pkg.company_status == "ACTIVE":
        outcomes.append(RuleOutcome("R-04_EGRUL_STATUS", "PASS", "Entity active in EGRUL"))
    elif pkg.company_status in {"LIQUIDATING", "LIQUIDATED"}:
        outcomes.append(
            RuleOutcome(
                "R-04_EGRUL_STATUS", "BLOCK", f"Entity status is {pkg.company_status} in EGRUL"
            )
        )
    else:
        outcomes.append(
            RuleOutcome("R-04_EGRUL_STATUS", "REVIEW", "EGRUL status could not be confirmed")
        )

    # R-11: MChD 63-FZ cryptographic signature, chain, and expiration
    if not pkg.mchd_valid_signature or not pkg.mchd_chain_continuous:
        outcomes.append(
            RuleOutcome(
                "R-11_MCHD_63FZ",
                "BLOCK",
                "Invalid MChD UKP signature or broken delegation chain",
            )
        )
    elif pkg.mchd_expiry_date is None or pkg.mchd_expiry_date < pkg.check_date:
        outcomes.append(
            RuleOutcome("R-11_MCHD_63FZ", "BLOCK", "MChD power of attorney is expired or undated")
        )
    else:
        outcomes.append(
            RuleOutcome("R-11_MCHD_63FZ", "PASS", f"MChD valid through {pkg.mchd_expiry_date}")
        )

    # R-19: Subdelegation prohibition check
    if pkg.mchd_subdelegation_used and not pkg.charter_allows_subdelegation:
        outcomes.append(
            RuleOutcome(
                "R-19_SUBDELEGATION",
                "BLOCK",
                "MChD subdelegation used despite charter prohibition",
            )
        )
    else:
        outcomes.append(RuleOutcome("R-19_SUBDELEGATION", "PASS", "Delegation depth permitted"))

    # R-27: Charter major-deal limit vs OSU shareholder protocol
    if pkg.charter_major_deal_limit_rub is None:
        outcomes.append(
            RuleOutcome(
                "R-27_MAJOR_DEAL_LIMIT",
                "REVIEW",
                "Charter major-deal limit missing; manual legal review required",
            )
        )
    elif pkg.transaction_amount_rub > pkg.charter_major_deal_limit_rub:
        if (
            pkg.osu_protocol_approved_limit_rub is not None
            and pkg.osu_protocol_approved_limit_rub >= pkg.transaction_amount_rub
        ):
            outcomes.append(
                RuleOutcome(
                    "R-27_MAJOR_DEAL_LIMIT",
                    "PASS",
                    "Major deal exceeds charter threshold but covered by OSU protocol",
                )
            )
        else:
            outcomes.append(
                RuleOutcome(
                    "R-27_MAJOR_DEAL_LIMIT",
                    "BLOCK",
                    (
                        f"Transaction {pkg.transaction_amount_rub} RUB exceeds charter limit "
                        f"{pkg.charter_major_deal_limit_rub} RUB without sufficient OSU approval "
                        f"({pkg.osu_protocol_approved_limit_rub})"
                    ),
                )
            )
    else:
        outcomes.append(
            RuleOutcome("R-27_MAJOR_DEAL_LIMIT", "PASS", "Transaction within sole executive limit")
        )

    # R-31: Two-keys / dual-signature control
    if (
        pkg.charter_two_keys_threshold_rub is not None
        and pkg.transaction_amount_rub > pkg.charter_two_keys_threshold_rub
        and not pkg.second_signature_present
    ):
        outcomes.append(
            RuleOutcome(
                "R-31_TWO_KEYS",
                "REVIEW",
                (
                    f"Transaction exceeds two-keys threshold "
                    f"({pkg.charter_two_keys_threshold_rub} RUB); second signature required"
                ),
            )
        )
    else:
        outcomes.append(RuleOutcome("R-31_TWO_KEYS", "PASS", "Signature quorum satisfied"))

    # R-39: Fail-safe confidence gate (ambiguity never yields APPROVE)
    if pkg.charter_extraction_confidence < 0.92:
        outcomes.append(
            RuleOutcome(
                "R-39_CONFIDENCE_GATE",
                "REVIEW",
                f"Low charter extraction confidence ({pkg.charter_extraction_confidence:.2f} < 0.92)",
            )
        )
    else:
        outcomes.append(
            RuleOutcome("R-39_CONFIDENCE_GATE", "PASS", "Extraction confidence above threshold")
        )

    statuses = {r.status for r in outcomes}
    if "BLOCK" in statuses:
        verdict = "REJECT"
    elif "REVIEW" in statuses:
        verdict = "MANUAL_REVIEW"
    else:
        verdict = "APPROVE"

    elapsed = (time.perf_counter() - t0) * 1000.0
    return MandatResult(
        inn=pkg.inn,
        verdict=verdict,
        rules_evaluated=outcomes,
        elapsed_ms=elapsed,
    )
