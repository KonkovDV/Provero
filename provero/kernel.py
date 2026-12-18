"""End-to-end Provero Minimal Viable Kernel (MVK v0.1).

Executes the Double-Entry Work cycle:
Intent -> WDL validation -> CaMeL Authority Guard -> Deterministic Execution ->
Independent Verification (VAL-1/VAL-2) -> Merkle Evidence Ledger.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from provero.camel_guard import AutonomyLevel, CaMeLGuard, PolicyDecision, TaintedValue
from provero.evidence_ledger import EvidenceEntry, MerkleEvidenceLedger
from provero.gge_parser import ConstructionAuditResult, audit_construction_package
from provero.mandat_engine import AuthorityPackage, MandatResult, evaluate_mandat
from provero.wdl import WDLContract


class ProveroKernel:
    """Minimal Viable Kernel coordinating WDL, CaMeL, verifiers, and Merkle ledger."""

    def __init__(
        self,
        autonomy_level: AutonomyLevel = AutonomyLevel.A3_BOUNDED_FINANCE,
        hard_ruin_limit_rub: Decimal = Decimal("5000000"),
    ) -> None:
        self.guard = CaMeLGuard(
            autonomy_level=autonomy_level,
            hard_ruin_limit_rub=hard_ruin_limit_rub,
        )
        self.ledger = MerkleEvidenceLedger()

    def run_construction_audit(
        self,
        contract: WDLContract,
        gge_xml: str,
        ks2_acts_xml: list[str],
        prior_ks6a_cumulative: dict[str, Decimal] | None = None,
        untrusted_supplement_text: str = "",
        proposed_payment_iban: TaintedValue | None = None,
        payment_amount_rub: Decimal = Decimal("0"),
    ) -> dict[str, Any]:
        """Run full Double-Entry construction verification with CaMeL protection."""
        contract.validate()

        # 1. Deterministic audit (VAL-0..VAL-2, 0 LLM calls)
        audit: ConstructionAuditResult = audit_construction_package(
            gge_xml=gge_xml,
            ks2_acts_xml=ks2_acts_xml,
            prior_ks6a_cumulative=prior_ks6a_cumulative,
        )

        # 2. Optional payment authorization gate via CaMeL + A0-A5
        policy_decision: PolicyDecision | None = None
        if proposed_payment_iban is not None:
            policy_decision = self.guard.authorize_action(
                actor_role="settlement_worker",
                action="approve_payment",
                arguments={"iban": proposed_payment_iban},
                amount_rub=payment_amount_rub,
                raw_document_text=untrusted_supplement_text,
            )

        final_verdict = audit.verdict
        if policy_decision is not None and not policy_decision.allowed:
            if policy_decision.requires_hitl:
                final_verdict = "ESCALATED_HITL"
            else:
                final_verdict = f"BLOCKED_SECURITY:{policy_decision.reason_code}"

        # 3. Record double-entry proof in Merkle Evidence Ledger
        payload = {
            "audit": audit.to_dict(),
            "policy": None
            if policy_decision is None
            else {
                "allowed": policy_decision.allowed,
                "reason_code": policy_decision.reason_code,
                "detail": policy_decision.detail,
                "requires_hitl": policy_decision.requires_hitl,
            },
        }
        entry: EvidenceEntry = self.ledger.append(
            contract_id=contract.contract_id,
            actor_id=contract.executor_id,
            verifier_id=contract.verifier_id,
            verdict=final_verdict,
            payload=payload,
        )
        checkpoint_size, merkle_root = self.ledger.anchor_root()

        return {
            "contract_id": contract.contract_id,
            "final_verdict": final_verdict,
            "audit": audit.to_dict(),
            "policy": payload["policy"],
            "evidence": {
                "index": entry.index,
                "entry_hash": entry.entry_hash,
                "merkle_root": merkle_root,
                "tree_size": checkpoint_size,
            },
        }

    def run_mandat_check(
        self,
        contract: WDLContract,
        authority_package: AuthorityPackage,
    ) -> dict[str, Any]:
        """Run deterministic corporate authority check and record proof in Merkle ledger."""
        contract.validate()
        result: MandatResult = evaluate_mandat(authority_package)
        entry = self.ledger.append(
            contract_id=contract.contract_id,
            actor_id=contract.executor_id,
            verifier_id=contract.verifier_id,
            verdict=result.verdict,
            payload=result.to_dict(),
        )
        checkpoint_size, merkle_root = self.ledger.anchor_root()
        return {
            "contract_id": contract.contract_id,
            "final_verdict": result.verdict,
            "mandat": result.to_dict(),
            "evidence": {
                "index": entry.index,
                "entry_hash": entry.entry_hash,
                "merkle_root": merkle_root,
                "tree_size": checkpoint_size,
            },
        }
