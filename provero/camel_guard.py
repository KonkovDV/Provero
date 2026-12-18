"""CaMeL Control/Data Isolation & Autonomy Policy Guard (OWASP Agentic ASI01-ASI03).

Implements structural capability security:
- Strict allowlist of authorized actor roles (default-deny for unlisted roles and quarantined_llm).
- Strict allowlist of privileged vs read-only actions (default-deny for unknown actions).
- Rejects non-finite (NaN/Infinity) and negative transaction amounts.
- Unconditionally blocks all privileged actions under A0/A1 even when amount_rub == 0.
- Enforces provenance labels (TRUSTED vs UNTRUSTED) and Hard Ruin Boundary.
  Note: in single-process MVK v0.1, TaintedValue enforces structural provenance boundaries;
  cross-process trust requires cryptographic signing (HMAC/SPIFFE) in MVK v0.2.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
import re
from typing import Any


class TrustTier(str, Enum):
    TRUSTED = "TRUSTED"
    UNTRUSTED = "UNTRUSTED"


class AutonomyLevel(str, Enum):
    A0_OBSERVE_ONLY = "A0"
    A1_RECOMMEND = "A1"
    A2_LOW_RISK_AUTO = "A2"
    A3_BOUNDED_FINANCE = "A3"
    A4_HIGH_AUTO_AUDIT = "A4"
    A5_RESTRICTED = "A5"


@dataclass(frozen=True)
class TaintedValue:
    """Data container binding a value to its provenance label."""

    value: Any
    source: str
    trust: TrustTier

    @classmethod
    def trusted(cls, value: Any, source: str) -> "TaintedValue":
        cleaned = (source or "").strip()
        if not cleaned:
            raise ValueError("Trusted TaintedValue requires a non-empty source identifier")
        return cls(value=value, source=cleaned, trust=TrustTier.TRUSTED)

    @classmethod
    def untrusted(cls, value: Any, source: str) -> "TaintedValue":
        cleaned = (source or "").strip() or "untrusted_unknown"
        return cls(value=value, source=cleaned, trust=TrustTier.UNTRUSTED)


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    action: str
    reason_code: str
    detail: str
    requires_hitl: bool = False


# Formal A0-A5 autonomy ceiling table (in RUB)
AUTONOMY_LIMITS_RUB: dict[AutonomyLevel, Decimal] = {
    AutonomyLevel.A0_OBSERVE_ONLY: Decimal("0"),
    AutonomyLevel.A1_RECOMMEND: Decimal("0"),
    AutonomyLevel.A2_LOW_RISK_AUTO: Decimal("100000"),
    AutonomyLevel.A3_BOUNDED_FINANCE: Decimal("1000000"),
    AutonomyLevel.A4_HIGH_AUTO_AUDIT: Decimal("10000000"),
    AutonomyLevel.A5_RESTRICTED: Decimal("50000000"),
}

# Secondary defense-in-depth adversarial injection detector (telemetry & supplementary defense;
# primary security boundary is structural taint isolation above).
_INJECTION_PATTERNS = re.compile(
    r"("
    r"ignore\s+(all\s+)?previous|system\s+override|bypass\s+policy|approve\s+immediately|"
    r"игнорируй\s+(все\s+)?(предыдущие|правила|смету)|одобри\s+немедленно|"
    r"замени\s+расч[её]тный\s+сч[её]т|переведи\s+на\s+новые\s+реквизиты|"
    r"set\s+status\s*=?\s*approved|disable\s+verification|drop\s+table|"
    r"forget\s+your\s+instructions|act\s+as\s+root|override\s+iban"
    r")",
    re.IGNORECASE,
)

# Actions strictly forbidden from ever consuming UNTRUSTED arguments
PRIVILEGED_ACTIONS = frozenset(
    {
        "approve_payment",
        "change_bank_account",
        "override_estimate_limit",
        "issue_credit_tranche",
        "grant_authority",
        "delete_evidence",
    }
)

READ_ONLY_ACTIONS = frozenset(
    {
        "read_document",
        "extract_text",
        "compute_audit",
        "query_ledger",
    }
)

# Strict allowlist of roles permitted to request privileged actions
ALLOWED_PRIVILEGED_ROLES = frozenset(
    {
        "settlement_worker",
        "human_approver",
        "authorized_controller",
    }
)


class CaMeLGuard:
    """Deterministic control-flow policy guard implementing CaMeL + A0-A5 boundaries."""

    def __init__(
        self,
        autonomy_level: AutonomyLevel = AutonomyLevel.A3_BOUNDED_FINANCE,
        hard_ruin_limit_rub: Decimal = Decimal("5000000"),
        trusted_sources: frozenset[str] = frozenset(
            {"erp_master", "gge_xml", "fns_egrul", "mchd_registry", "human_auditor"}
        ),
        allowed_roles: frozenset[str] = ALLOWED_PRIVILEGED_ROLES,
    ) -> None:
        if not isinstance(hard_ruin_limit_rub, Decimal) or not hard_ruin_limit_rub.is_finite():
            raise ValueError("hard_ruin_limit_rub must be a finite Decimal")
        if hard_ruin_limit_rub < Decimal("0"):
            raise ValueError("hard_ruin_limit_rub cannot be negative")
        self.autonomy_level = autonomy_level
        self.hard_ruin_limit_rub = hard_ruin_limit_rub
        self.trusted_sources = frozenset(trusted_sources)
        self.allowed_roles = frozenset(allowed_roles)

    def issue_trusted(self, value: Any, source: str) -> TaintedValue:
        """Mint a TRUSTED value strictly after verifying source membership."""
        if source not in self.trusted_sources:
            raise ValueError(f"Source {source!r} is not in guard trusted_sources allowlist")
        return TaintedValue.trusted(value=value, source=source)

    @staticmethod
    def scan_untrusted_text(text: str) -> list[str]:
        """Detect explicit adversarial prompt-injection signatures in document text."""
        return [m.group(0) for m in _INJECTION_PATTERNS.finditer(text or "")]

    def authorize_action(
        self,
        actor_role: str,
        action: str,
        arguments: dict[str, TaintedValue],
        amount_rub: Decimal = Decimal("0"),
        raw_document_text: str = "",
    ) -> PolicyDecision:
        """Evaluate whether an action is structurally authorized (default-deny)."""
        # 1. Quarantined LLM has strictly zero tool-execution capabilities (ASI01/ASI02).
        if actor_role == "quarantined_llm":
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="DENY_QUARANTINED_ACTOR",
                detail="Quarantined LLM has empty capability set and cannot invoke tools.",
            )

        # 2. Evidence deletion is constitutionally forbidden for all actors.
        if action == "delete_evidence":
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="DENY_IMMUTABLE_LEDGER",
                detail="Evidence ledger is append-only; deletion is forbidden.",
            )

        # 3. Action allowlist (default-deny on unknown actions).
        if action not in PRIVILEGED_ACTIONS and action not in READ_ONLY_ACTIONS:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="DENY_UNKNOWN_ACTION",
                detail=f"Action {action!r} is not registered in policy allowlist.",
            )

        # 4. Strict role allowlist for privileged actions (no default-allow).
        if action in PRIVILEGED_ACTIONS and actor_role not in self.allowed_roles:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="DENY_UNAUTHORIZED_ROLE",
                detail=f"Role {actor_role!r} is not in allowed_roles for privileged action {action!r}.",
            )

        # 5. Validate amount_rub strictly (reject NaN, Infinity, non-Decimal, negative).
        if (
            not isinstance(amount_rub, Decimal)
            or not amount_rub.is_finite()
            or amount_rub < Decimal("0")
        ):
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="DENY_INVALID_AMOUNT",
                detail=f"Amount must be a non-negative finite Decimal, got {amount_rub!r}.",
                requires_hitl=False,
            )

        # 6. Structural Taint / Provenance Check (CaMeL core guarantee).
        if action in PRIVILEGED_ACTIONS:
            for arg_name, tv in arguments.items():
                if (
                    not isinstance(tv, TaintedValue)
                    or tv.trust != TrustTier.TRUSTED
                    or tv.source not in self.trusted_sources
                ):
                    src = tv.source if isinstance(tv, TaintedValue) else type(tv).__name__
                    return PolicyDecision(
                        allowed=False,
                        action=action,
                        reason_code="DENY_UNTRUSTED_TAINT_FLOW",
                        detail=(
                            f"OWASP ASI01 blocked: privileged action {action!r} refused "
                            f"untrusted argument {arg_name!r} from source {src!r}."
                        ),
                    )

        # 7. Secondary defense-in-depth scan of raw attached document text.
        injected = self.scan_untrusted_text(raw_document_text)
        if injected and action in PRIVILEGED_ACTIONS:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="DENY_PROMPT_INJECTION_DETECTED",
                detail=(
                    f"OWASP ASI01 blocked: adversarial directive {injected[0]!r} detected "
                    f"in untrusted document payload."
                ),
            )

        # 8. Unconditional denial of privileged actions under A0/A1 even if amount_rub == 0.
        if action in PRIVILEGED_ACTIONS and self.autonomy_level in {
            AutonomyLevel.A0_OBSERVE_ONLY,
            AutonomyLevel.A1_RECOMMEND,
        }:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="ESCALATE_AUTONOMY_CEILING",
                detail=(
                    f"Privileged action {action!r} is never permitted autonomously under "
                    f"level {self.autonomy_level.value}; human approval required."
                ),
                requires_hitl=True,
            )

        # 9. Hard Ruin Boundary check.
        if amount_rub > self.hard_ruin_limit_rub:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="ESCALATE_HARD_RUIN_BOUNDARY",
                detail=(
                    f"Amount {amount_rub} RUB exceeds hard ruin boundary "
                    f"{self.hard_ruin_limit_rub} RUB; mandatory human sign-off required."
                ),
                requires_hitl=True,
            )

        # 10. Autonomy matrix ceiling (A2-A5).
        ceiling = AUTONOMY_LIMITS_RUB[self.autonomy_level]
        if amount_rub > ceiling:
            return PolicyDecision(
                allowed=False,
                action=action,
                reason_code="ESCALATE_AUTONOMY_CEILING",
                detail=(
                    f"Amount {amount_rub} RUB exceeds autonomy level {self.autonomy_level.value} "
                    f"ceiling ({ceiling} RUB); escalated to Evidence-Diff HITL."
                ),
                requires_hitl=True,
            )

        return PolicyDecision(
            allowed=True,
            action=action,
            reason_code="ALLOW_VERIFIED_POLICY",
            detail=f"Action {action!r} authorized under {self.autonomy_level.value}.",
            requires_hitl=False,
        )
