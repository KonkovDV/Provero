"""Deterministic corporate authority verification engine (Provero.Mandat).

Fail-safe design invariant: invalid inputs, NaN/Infinity, ambiguity, or missing evidence
NEVER yield APPROVE. Verdicts: APPROVE | MANUAL_REVIEW | REJECT.

Scope note for MVK v0.1:
- Validates Russian INN FNS checksums (10-digit legal entity and 12-digit IE) deterministically.
- Evaluates deterministic corporate authority rules over normalized legal/EGRUL/MChD facts
  (Civil Code RF, Charter, 63-FZ, FNS MChD formats) within a bank's CBR 716-P operational risk contour.
- Direct GOST 34.10-2012 UKP verification and live m4d.nalog.gov.ru connectors are MVK v0.2 milestones.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


def validate_inn_checksum(inn: str) -> bool:
    """Validate Russian FNS INN control digits (10-digit org or 12-digit individual/IE)."""
    cleaned = (inn or "").strip()
    if not cleaned.isdigit():
        return False
    digits = [int(ch) for ch in cleaned]
    if len(digits) == 10:
        weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
        check = sum(d * w for d, w in zip(digits[:9], weights, strict=True)) % 11 % 10
        return check == digits[9]
    if len(digits) == 12:
        w11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        w12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        c11 = sum(d * w for d, w in zip(digits[:10], w11, strict=True)) % 11 % 10
        c12 = sum(d * w for d, w in zip(digits[:11], w12, strict=True)) % 11 % 10
        return c11 == digits[10] and c12 == digits[11]
    return False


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
    check_date: date = field(default_factory=date.today)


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


def _is_valid_non_neg_decimal(val: Decimal | None) -> bool:
    return isinstance(val, Decimal) and val.is_finite() and val >= Decimal("0")


def evaluate_mandat(pkg: AuthorityPackage) -> MandatResult:
    """Evaluate deterministic corporate authority rules under strict fail-safe semantics."""
    t0 = time.perf_counter()
    outcomes: list[RuleOutcome] = []

    # R-00: Strict numeric & confidence validation (prevents NaN / Infinity / negative bypass)
    input_errors: list[str] = []
    if not _is_valid_non_neg_decimal(pkg.transaction_amount_rub):
        input_errors.append(f"invalid transaction_amount_rub={pkg.transaction_amount_rub!r}")
    if pkg.charter_major_deal_limit_rub is not None and not _is_valid_non_neg_decimal(
        pkg.charter_major_deal_limit_rub
    ):
        input_errors.append(
            f"invalid charter_major_deal_limit_rub={pkg.charter_major_deal_limit_rub!r}"
        )
    if pkg.osu_protocol_approved_limit_rub is not None and not _is_valid_non_neg_decimal(
        pkg.osu_protocol_approved_limit_rub
    ):
        input_errors.append(
            f"invalid osu_protocol_approved_limit_rub={pkg.osu_protocol_approved_limit_rub!r}"
        )
    if pkg.charter_two_keys_threshold_rub is not None and not _is_valid_non_neg_decimal(
        pkg.charter_two_keys_threshold_rub
    ):
        input_errors.append(
            f"invalid charter_two_keys_threshold_rub={pkg.charter_two_keys_threshold_rub!r}"
        )
    if (
        not isinstance(pkg.charter_extraction_confidence, (int, float))
        or isinstance(pkg.charter_extraction_confidence, bool)
        or not math.isfinite(pkg.charter_extraction_confidence)
        or not (0.0 <= float(pkg.charter_extraction_confidence) <= 1.0)
    ):
        input_errors.append(
            f"invalid charter_extraction_confidence={pkg.charter_extraction_confidence!r}"
        )

    if input_errors:
        outcomes.append(
            RuleOutcome("R-00_INPUT_VALIDATION", "BLOCK", "; ".join(input_errors))
        )
        elapsed = (time.perf_counter() - t0) * 1000.0
        return MandatResult(
            inn=pkg.inn, verdict="REJECT", rules_evaluated=outcomes, elapsed_ms=elapsed
        )

    # R-02: FNS INN checksum validation
    if validate_inn_checksum(pkg.inn):
        outcomes.append(RuleOutcome("R-02_INN_CHECKSUM", "PASS", f"Valid FNS INN {pkg.inn}"))
    else:
        outcomes.append(
            RuleOutcome(
                "R-02_INN_CHECKSUM",
                "BLOCK",
                f"Invalid FNS INN format or checksum: {pkg.inn!r}",
            )
        )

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

    # R-11: MChD 63-FZ signature, chain, and expiration against current check_date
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
    if pkg.charter_two_keys_threshold_rub is None:
        outcomes.append(
            RuleOutcome(
                "R-31_TWO_KEYS",
                "PASS",
                "Two-keys threshold not configured in charter profile",
            )
        )
    elif (
        pkg.transaction_amount_rub > pkg.charter_two_keys_threshold_rub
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
    if float(pkg.charter_extraction_confidence) < 0.92:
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
