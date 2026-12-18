"""Executable Work Definition Language (WDL 1.0-rc) contract validator.

Enforces three core constitutional invariants at contract compile time:
1. Separation of Duties: executor_id and verifier_id must be non-empty and distinct.
2. Minimum Verification Assurance Level (VAL 0-4) for financial thresholds (finite non-negative).
3. Explicit Autonomy Budget (A0-A5), Hard Ruin Boundary ceiling, and strict boolean flags.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import IntEnum
from typing import Any


class VerificationLevel(IntEnum):
    """Independent verification hierarchy (VAL 0-4)."""

    VAL_0_SCHEMA = 0  # Format and required field validation
    VAL_1_DETERMINISTIC = 1  # Exact rules, Decimal math, invariants
    VAL_2_SOURCE_REGISTRY = 2  # Cross-check with primary source (.gge / EGRUL / MChD)
    VAL_3_INDEPENDENT_MODEL = 3  # Independent algorithm or diversified cross-verifier
    VAL_4_EXPERT_SIGNOFF = 4  # Accountable human expert sign-off (Evidence-Diff HITL)


class WDLValidationError(ValueError):
    """Raised when a WDL contract violates constitutional safety invariants."""


@dataclass(frozen=True)
class WDLContract:
    """Declarative specification of a verifiable corporate work unit."""

    contract_id: str
    intent: str
    executor_id: str
    verifier_id: str
    min_val: VerificationLevel
    autonomy_level: str  # A0..A5
    hard_ruin_limit_rub: Decimal
    allowed_trusted_sources: tuple[str, ...] = field(
        default_factory=lambda: ("gge_xml", "erp_master", "fns_egrul", "mchd_registry")
    )
    require_merkle_proof: bool = True

    def validate(self) -> None:
        """Validate contract invariants prior to execution."""
        if not self.contract_id or not self.contract_id.strip().startswith("urn:provero:"):
            raise WDLValidationError(
                f"contract_id must use urn:provero: namespace, got {self.contract_id!r}"
            )
        if not self.intent or not self.intent.strip():
            raise WDLValidationError("intent must be non-empty")
        if not self.executor_id or not self.executor_id.strip():
            raise WDLValidationError("executor_id must be non-empty")
        if not self.verifier_id or not self.verifier_id.strip():
            raise WDLValidationError("verifier_id must be non-empty")
        # Constitutional Invariant 1: Executor cannot verify its own output.
        if self.executor_id.strip().lower() == self.verifier_id.strip().lower():
            raise WDLValidationError(
                "Separation of duties violated: executor_id and verifier_id must be distinct"
            )
        if self.autonomy_level not in {"A0", "A1", "A2", "A3", "A4", "A5"}:
            raise WDLValidationError(f"Invalid autonomy_level: {self.autonomy_level!r}")
        if (
            not isinstance(self.hard_ruin_limit_rub, Decimal)
            or not self.hard_ruin_limit_rub.is_finite()
        ):
            raise WDLValidationError(
                f"hard_ruin_limit_rub must be a finite Decimal, got {self.hard_ruin_limit_rub!r}"
            )
        if self.hard_ruin_limit_rub < Decimal("0"):
            raise WDLValidationError("hard_ruin_limit_rub cannot be negative")
        if not isinstance(self.require_merkle_proof, bool):
            raise WDLValidationError("require_merkle_proof must be a strict boolean")
        if not self.allowed_trusted_sources or any(
            not str(s).strip() for s in self.allowed_trusted_sources
        ):
            raise WDLValidationError("allowed_trusted_sources must contain non-empty source names")
        # Financial operations above 1M RUB require at least VAL-2 source verification.
        if (
            self.hard_ruin_limit_rub >= Decimal("1000000")
            and self.min_val < VerificationLevel.VAL_2_SOURCE_REGISTRY
        ):
            raise WDLValidationError(
                "Contracts with hard_ruin_limit_rub >= 1,000,000 require min_val >= VAL-2"
            )
        # Autonomous execution A4-A5 is disallowed without Merkle evidence anchoring.
        if self.autonomy_level in {"A4", "A5"} and not self.require_merkle_proof:
            raise WDLValidationError("Autonomy levels A4-A5 require Merkle evidence proofs")

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "WDLContract":
        raw_merkle = payload.get("require_merkle_proof", True)
        if not isinstance(raw_merkle, bool):
            raise WDLValidationError(
                f"require_merkle_proof must be a boolean, got {type(raw_merkle).__name__}"
            )
        try:
            limit = Decimal(str(payload["hard_ruin_limit_rub"]))
        except (InvalidOperation, KeyError) as exc:
            raise WDLValidationError(f"Invalid hard_ruin_limit_rub: {exc}") from exc

        contract = cls(
            contract_id=str(payload["contract_id"]),
            intent=str(payload["intent"]),
            executor_id=str(payload["executor_id"]),
            verifier_id=str(payload["verifier_id"]),
            min_val=VerificationLevel(int(payload["min_val"])),
            autonomy_level=str(payload["autonomy_level"]),
            hard_ruin_limit_rub=limit,
            allowed_trusted_sources=tuple(
                payload.get(
                    "allowed_trusted_sources",
                    ("gge_xml", "erp_master", "fns_egrul", "mchd_registry"),
                )
            ),
            require_merkle_proof=raw_merkle,
        )
        contract.validate()
        return contract
