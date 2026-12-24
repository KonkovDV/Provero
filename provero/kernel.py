"""End-to-end Provero Minimal Viable Kernel (MVK v0.1).

Executes the Double-Entry Work cycle:
Intent -> WDL validation -> Contract-enforced CaMeL Authority Guard -> Deterministic Execution ->
Independent Verification (VAL-1/VAL-2) -> RFC 6962 Merkle Evidence Ledger.

Hardening guarantees:
- CaMeLGuard is derived directly from WDLContract (autonomy_level, hard_ruin_limit_rub,
  allowed_trusted_sources) so contract policies are actively enforced at runtime.
- Strict Verdict Severity Lattice prevents downgrading a blocking audit verdict
  (BLOCKED_MALFORMED / BLOCKED_OVERPAYMENT) to ESCALATED_HITL.
- Both Provero.Stroy and Provero.Mandat enforce WDL contracts and CaMeL policy bounds.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from provero.camel_guard import AutonomyLevel, CaMeLGuard, PolicyDecision, TaintedValue
from provero.evidence_ledger import EvidenceEntry, MerkleEvidenceLedger
from provero.figures import exact
from provero.gge_parser import ConstructionAuditResult, audit_construction_package
from provero.journal import Journal, checked_journal
from provero.wdl import VerificationLevel, WDLContract

if TYPE_CHECKING:
    from provero.mandat_engine import AuthorityPackage, MandatResult
    from provero.model_matches import ModelMatches


@functools.cache
def core_sha256() -> str:
    """SHA-256 of the checking code as it runs: every module of the provero package by name, line ends
    as LF. The protocol names it, so the same check can be run again on the same code. Empty when the
    package is not read from files (a zip import)."""
    files = sorted(Path(__file__).resolve().parent.glob("*.py"))
    if not files:
        return ""
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode("utf-8") + b"\x00")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\x00")
    return digest.hexdigest()


@exact
def journal_sha256(journal: Journal | None) -> str:
    """SHA-256 of a KS-6a journal as the check read it, so that anyone can check with the same one.

    Volumes by work are hashed as a JSON object with sorted keys, rows as an array of objects in their
    order without the empty fields; a volume is plain text without trailing zeros. Empty when no
    journal was given, or when it cannot be read and the audit says so (R-17).
    """
    if journal is None:
        return ""
    try:
        journal = checked_journal(journal)
    except ValueError:
        return ""

    def plain(qty: Decimal) -> str:
        return format(qty.normalize(), "f")

    stated: object
    if isinstance(journal, Mapping):
        stated = {key: plain(qty) for key, qty in journal.items()}
    else:
        rows = [{**dataclasses.asdict(row), "qty": plain(row.qty)} for row in journal]
        stated = [{name: text for name, text in row.items() if text} for row in rows]
    canonical = json.dumps(stated, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# The level each check reaches. The construction audit cross-checks every act line against the
# approved estimate and the KS-6a journal (VAL-2). The authority check applies rules to facts the
# package states about itself: it queries neither ЕГРЮЛ nor the МЧД register (VAL-1).
CONSTRUCTION_LEVEL = VerificationLevel.VAL_2_SOURCE_REGISTRY
MANDAT_LEVEL = VerificationLevel.VAL_1_DETERMINISTIC

# A refusal of the payment guard, as the protocol for 1C names it (the schema's three codes).
_SECURITY_VERDICTS = {
    "DENY_UNTRUSTED_TAINT_FLOW": "BLOCKED_SECURITY_TAINT",
    "DENY_PROMPT_INJECTION_DETECTED": "BLOCKED_SECURITY_INJECTION",
}


def security_verdict(reason_code: str) -> str:
    """The verdict of a payment the guard refused: tainted data, an injected directive, or policy."""
    return _SECURITY_VERDICTS.get(reason_code, "BLOCKED_SECURITY_POLICY")


def assurance_verdicts(contract: WDLContract, reached: VerificationLevel) -> list[str]:
    """ESCALATED_HITL when the contract asks for a higher level than the check reaches: a person
    signs instead (VAL-4 is an accountable expert's sign-off, which no program gives)."""
    return ["ESCALATED_HITL"] if contract.min_val > reached else []


def _verdict_severity(verdict: str) -> int:
    # A security refusal outranks a broken file: both stop the payment, and the status 1C shows is
    # the one a person acts on first (call the security service, not ask for the file again).
    if verdict.startswith("BLOCKED_SECURITY"):
        return 50
    if verdict == "BLOCKED_MALFORMED":
        return 40
    if verdict in {"BLOCKED_OVERPAYMENT", "REJECT"}:
        return 30
    if verdict in {"ESCALATED_HITL", "MANUAL_REVIEW"}:
        return 20
    return 10  # VERIFIED / APPROVE


def _combine_verdicts(*verdicts: str) -> str:
    """Return the strictest (highest-severity) verdict; blocking verdicts never downgrade."""
    return max(verdicts, key=_verdict_severity)


class ProveroKernel:
    """Minimal Viable Kernel coordinating WDL, CaMeL, verifiers, and RFC 6962 Merkle ledger."""

    def __init__(
        self,
        autonomy_level: AutonomyLevel = AutonomyLevel.A3_BOUNDED_FINANCE,
        hard_ruin_limit_rub: Decimal = Decimal("5000000"),
        ledger_storage_path: Path | None = None,
        ledger_anchor_path: Path | None = None,
        ledger_signing_key: bytes | None = None,
    ) -> None:
        self.default_autonomy_level = autonomy_level
        self.default_hard_ruin_limit_rub = hard_ruin_limit_rub
        self.guard = CaMeLGuard(
            autonomy_level=autonomy_level,
            hard_ruin_limit_rub=hard_ruin_limit_rub,
        )
        self.ledger = MerkleEvidenceLedger(
            storage_path=ledger_storage_path,
            anchor_path=ledger_anchor_path,
            signing_key=ledger_signing_key,
        )

    def _guard_for_contract(self, contract: WDLContract) -> CaMeLGuard:
        """Instantiate a CaMeLGuard strictly honoring WDLContract parameters."""
        contract_level = AutonomyLevel(contract.autonomy_level)
        # Never exceed the kernel's configured hard ruin limit or the contract's hard ruin limit
        effective_ruin = min(self.default_hard_ruin_limit_rub, contract.hard_ruin_limit_rub)
        return CaMeLGuard(
            autonomy_level=contract_level,
            hard_ruin_limit_rub=effective_ruin,
            trusted_sources=frozenset(contract.allowed_trusted_sources),
        )

    def run_construction_audit(
        self,
        contract: WDLContract,
        gge_xml: str,
        ks2_acts_xml: list[str],
        prior_ks6a_cumulative: Journal | None = None,
        untrusted_supplement_text: str = "",
        proposed_payment_iban: TaintedValue | None = None,
        payment_amount_rub: Decimal | None = None,
        actor_role: str = "settlement_worker",
        known_prior_act_ids: set[str] | None = None,
        vat_rate_pct: Decimal | None = None,
        model_matches: ModelMatches | None = None,
        accepted_on: date | None = None,
        ks6a_before: date | None = None,
        files: Sequence[Mapping[str, str]] = (),
    ) -> dict[str, Any]:
        """Run full Double-Entry construction verification with contract-enforced CaMeL guard.

        `ks6a_before` is the day up to which the journal was read (`provero.journal_table.Cut`). The volumes
        come here without the later ones, and the day goes into the record of the check. So do `files`: for
        each file the documents were read from its `kind` (estimate, act, journal), `name`, `sha256`, and the
        `text_sha256` of what the core read out of it."""
        contract.validate()
        active_guard = self._guard_for_contract(contract)

        # 1. Deterministic audit (VAL-0..VAL-2, 0 LLM calls)
        audit: ConstructionAuditResult = audit_construction_package(
            gge_xml=gge_xml,
            ks2_acts_xml=ks2_acts_xml,
            prior_ks6a_cumulative=prior_ks6a_cumulative,
            known_prior_act_ids=known_prior_act_ids,
            vat_rate_pct=vat_rate_pct,
            # Only positions a person confirmed reach the rules; a bare proposal changes nothing.
            confirmed_matches=model_matches.confirmed if model_matches is not None else None,
            accepted_on=accepted_on,
        )

        # What the answer depends on besides the files: a third party reruns the check with the same
        # code, journal, list of accepted acts and VAT rate and gets the same answer.
        inputs = {
            "core_sha256": core_sha256(),
            "approval_limit_rub": f"{active_guard.hard_ruin_limit_rub:.2f}",
            "ks6a_sha256": journal_sha256(prior_ks6a_cumulative),
            "ks6a_before": "" if ks6a_before is None else ks6a_before.isoformat(),
            "known_prior_act_ids": sorted(known_prior_act_ids or ()),
            "vat_rate_pct": "" if vat_rate_pct is None else format(vat_rate_pct, "f"),
            "accepted_on": "" if accepted_on is None else accepted_on.isoformat(),
        }

        # 2. CaMeL payment/document authorization gate + mandatory Hard Ruin Boundary check (N-10)
        # The amount to pay carries VAT: an act of 4,9 million plus 22 % is a payment of 6 million. When
        # the rate is not known or the acts have two, the sums they print say it.
        effective_amount = audit.most_to_pay_rub if payment_amount_rub is None else payment_amount_rub
        exceeds_hard_ruin = (
            effective_amount.is_finite() and effective_amount > active_guard.hard_ruin_limit_rub
        )
        policy_decision: PolicyDecision | None = None
        if proposed_payment_iban is not None or untrusted_supplement_text or exceeds_hard_ruin:
            args: dict[str, TaintedValue] = {}
            if proposed_payment_iban is not None:
                args["iban"] = proposed_payment_iban
            policy_decision = active_guard.authorize_action(
                actor_role=actor_role,
                action="approve_payment",
                arguments=args,
                amount_rub=effective_amount,
                raw_document_text=untrusted_supplement_text,
            )

        candidates = [audit.verdict]
        if policy_decision is not None and not policy_decision.allowed:
            if policy_decision.requires_hitl:
                candidates.append("ESCALATED_HITL")
            else:
                candidates.append(security_verdict(policy_decision.reason_code))
        # No journal, no «fine to pay»: without the KS-6a journal the volumes of earlier acts are
        # unknown, so work already paid could be billed again unseen. A person signs off instead.
        if not audit.prior_volumes_known:
            candidates.append("ESCALATED_HITL")
        candidates += assurance_verdicts(contract, CONSTRUCTION_LEVEL)

        final_verdict = _combine_verdicts(*candidates)
        # Every reason the payment does not go through, not only the strictest one: a broken file
        # must not hide an attempt to change the payee.
        stop_reasons = sorted({c for c in candidates if c != "VERIFIED"})

        # 3. Record double-entry proof in RFC 6962 Merkle Evidence Ledger
        payload = {
            "audit": audit.to_dict(),
            "inputs": inputs,
            "files": [dict(file) for file in files],
            "stop_reasons": stop_reasons,
            "security_guard_invoked": policy_decision is not None,
            "policy": None
            if policy_decision is None
            else {
                "allowed": policy_decision.allowed,
                "reason_code": policy_decision.reason_code,
                "detail": policy_decision.detail,
                "requires_hitl": policy_decision.requires_hitl,
            },
        }
        if model_matches is not None:
            # The record names the confirmation file and who confirmed what, so it cannot be swapped later.
            payload["model_matches_file_sha256"] = model_matches.sha256
            payload["model_matches_signed"] = model_matches.signed
            payload["model_matches_confirmations"] = model_matches.confirmations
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
            "security_guard_invoked": policy_decision is not None,
            "audit": audit.to_dict(),
            "inputs": inputs,
            "files": payload["files"],
            "stop_reasons": stop_reasons,
            "assurance": {
                "required": f"VAL-{int(contract.min_val)}",
                "reached": f"VAL-{int(CONSTRUCTION_LEVEL)}",
            },
            "model_matches": None
            if model_matches is None
            else {
                "model": model_matches.model,
                "file_sha256": model_matches.sha256,
                "signed": model_matches.signed,
                "confirmations": model_matches.confirmations,
                "pending": model_matches.pending,
            },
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
        actor_role: str = "settlement_worker",
    ) -> dict[str, Any]:
        """Run deterministic corporate authority check under WDL + CaMeL bounds and Merkle proof."""
        contract.validate()
        active_guard = self._guard_for_contract(contract)

        from provero.mandat_engine import evaluate_mandat  # the construction audit does not need it

        result: MandatResult = evaluate_mandat(authority_package)

        # Enforce CaMeL autonomy & Hard Ruin policy on credit tranche issuance. The INN comes from the
        # package as its author wrote it: labelling it «from ЕГРЮЛ» here would be a label the checked
        # party issues to itself. The guard checks role, amount and autonomy; the register is not
        # queried, so the level reached is VAL-1 and a contract asking VAL-2 sends it to a person.
        policy_decision = active_guard.authorize_action(
            actor_role=actor_role,
            action="issue_credit_tranche",
            arguments={},
            amount_rub=authority_package.transaction_amount_rub,
        )

        candidates = [result.verdict]
        if not policy_decision.allowed:
            if policy_decision.requires_hitl:
                candidates.append("ESCALATED_HITL")
            else:
                candidates.append(security_verdict(policy_decision.reason_code))
        candidates += assurance_verdicts(contract, MANDAT_LEVEL)

        final_verdict = _combine_verdicts(*candidates)

        payload = {
            "mandat": result.to_dict(),
            "security_guard_invoked": True,
            "policy": {
                "allowed": policy_decision.allowed,
                "reason_code": policy_decision.reason_code,
                "detail": policy_decision.detail,
                "requires_hitl": policy_decision.requires_hitl,
            },
        }
        entry = self.ledger.append(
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
            "security_guard_invoked": True,
            "mandat": result.to_dict(),
            "policy": payload["policy"],
            "evidence": {
                "index": entry.index,
                "entry_hash": entry.entry_hash,
                "merkle_root": merkle_root,
                "tree_size": checkpoint_size,
            },
        }
