"""Independent double-check verifier ("Нотариус") for Provero 1C payment protocols.

Architectural isolation pattern from KonkovDV/Poruchenie (checker.py) and KonkovDV/SynAPS:
This module INTENTIONALLY DOES NOT import `provero.gge_parser`, `provero.kernel`,
`provero.onec_bridge`, `provero.tabular_io`, `provero.unit_normalizer`, or `provero.camel_guard`.
Its isolation is enforced by an AST import-boundary test in `tests/test_provero_mvk.py`.

A 1C integrator, CFO, or external auditor can run this independent checker on any
`Provero.1C.ПротоколВерификацииКС2.v2` JSON payload to verify:
1. Strict I-JSON integrity (RFC 7493: zero duplicate keys, zero NaN/Inf, zero lone surrogates).
2. SHA-256 payload seal and optional/required HMAC-SHA256 signature + UTC freshness window.
3. Exact kopeck Decimal arithmetic invariants across all reported findings and summary totals.
4. Fail-closed payment gate invariant (`ЗапретОплаты` vs verdict, status, and overpayments).
5. Zero LLM calls on the deterministic estimate path (`ВызововLLMНаСмете == 0`).
6. Optional RFC 9162 section 2.1.3.2 direction-free Merkle inclusion proof verification.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from provero.strict_json import StrictJsonError, canonical_jcs_bytes, loads_strict

_KOPECK = Decimal("0.01")
_EXPECTED_FORMAT = "Provero.1C.ПротоколВерификацииКС2.v2"
_ALLOWED_STATUSES = {
    "ПровереноБезРасхождений",
    "БлокировкаОплатыРасхождения",
    "БлокировкаОплатыОшибкаФормата",
    "БлокировкаБезопасностиИИ",
    "ТребуетсяСогласованиеКонтролера",
    "БлокировкаОплатыПрочее",
}
_HEX64_CHARS = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class NotaryCheckResult:
    ok: bool
    verdict_code: str
    checks_passed: int
    violations: tuple[str, ...]
    certificate_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "verdict_code": self.verdict_code,
            "checks_passed": self.checks_passed,
            "violations": list(self.violations),
            "certificate_sha256": self.certificate_sha256,
        }


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX64_CHARS for c in value.lower())


def _parse_kopecks(raw: Any, field_name: str, violations: list[str]) -> Decimal | None:
    if not isinstance(raw, str):
        violations.append(f"{field_name}: expected decimal string, got {type(raw).__name__}")
        return None
    try:
        val = Decimal(raw)
    except InvalidOperation:
        violations.append(f"{field_name}: malformed decimal string {raw!r}")
        return None
    if not val.is_finite() or val < Decimal("0") or val != val.quantize(_KOPECK):
        violations.append(f"{field_name}: must be non-negative kopeck amount (0.01), got {raw!r}")
        return None
    return val


def _hash_merkle_node(left_hex: str, right_hex: str) -> str:
    return hashlib.sha256(b"\x01" + bytes.fromhex(left_hex) + bytes.fromhex(right_hex)).hexdigest()


def _verify_rfc9162_inclusion_independent(
    leaf_hex: str,
    index: int,
    tree_size: int,
    proof_hashes: Sequence[str],
    expected_root_hex: str,
) -> bool:
    """Independent RFC 9162 section 2.1.3.2 inclusion proof verifier."""
    if not (_is_hex64(leaf_hex) and _is_hex64(expected_root_hex)):
        return False
    if tree_size <= 0 or not (0 <= index < tree_size):
        return False
    fn = index
    sn = tree_size - 1
    acc = leaf_hex.lower()
    for sibling in proof_hashes:
        if not _is_hex64(sibling) or sn == 0:
            return False
        sib = sibling.lower()
        if (fn & 1) or (fn == sn):
            acc = _hash_merkle_node(sib, acc)
            if not (fn & 1):
                while (fn & 1) == 0 and fn != 0:
                    fn >>= 1
                    sn >>= 1
        else:
            acc = _hash_merkle_node(acc, sib)
        fn >>= 1
        sn >>= 1
    return sn == 0 and hmac.compare_digest(acc, expected_root_hex.lower())


def _seal_certificate(ok: bool, verdict_code: str, checks_passed: int, violations: Sequence[str]) -> str:
    payload = {
        "ok": ok,
        "verdict_code": verdict_code,
        "checks_passed": checks_passed,
        "violations": list(violations),
    }
    return hashlib.sha256(canonical_jcs_bytes(payload)).hexdigest()


def verify_1c_protocol_independently(
    protocol_raw: str | bytes,
    *,
    signing_key: bytes | None = None,
    require_hmac: bool = False,
    max_age_seconds: int | None = None,
    expected_merkle_root: str | None = None,
    compact_inclusion_proof: Sequence[str] | None = None,
) -> NotaryCheckResult:
    """Independently verify a serialized 1C protocol JSON without sharing primary parser state."""
    violations: list[str] = []
    checks_passed = 0

    if signing_key is not None and len(signing_key) == 0:
        violations.append("signing_key must be non-empty bytes")
        return NotaryCheckResult(
            ok=False,
            verdict_code="NOTARY_INVALID_KEY",
            checks_passed=0,
            violations=tuple(violations),
            certificate_sha256=_seal_certificate(False, "NOTARY_INVALID_KEY", 0, violations),
        )
    if require_hmac and signing_key is None:
        violations.append("require_hmac=True requires a non-empty signing_key")
        return NotaryCheckResult(
            ok=False,
            verdict_code="NOTARY_MISSING_KEY",
            checks_passed=0,
            violations=tuple(violations),
            certificate_sha256=_seal_certificate(False, "NOTARY_MISSING_KEY", 0, violations),
        )

    # 1. Strict RFC 7493 I-JSON parse (blocks duplicate keys, NaN/Inf, lone surrogates)
    try:
        doc = loads_strict(protocol_raw)
    except StrictJsonError as exc:
        violations.append(f"Strict I-JSON check failed: {exc}")
        return NotaryCheckResult(
            ok=False,
            verdict_code="NOTARY_REJECTED_STRICT_JSON",
            checks_passed=0,
            violations=tuple(violations),
            certificate_sha256=_seal_certificate(False, "NOTARY_REJECTED_STRICT_JSON", 0, violations),
        )
    if not isinstance(doc, dict):
        violations.append("Protocol root must be a JSON object")
        return NotaryCheckResult(
            ok=False,
            verdict_code="NOTARY_REJECTED_SCHEMA",
            checks_passed=0,
            violations=tuple(violations),
            certificate_sha256=_seal_certificate(False, "NOTARY_REJECTED_SCHEMA", 0, violations),
        )
    checks_passed += 1

    # 2. Format & anti-replay envelope check
    if doc.get("ФорматОбмена") != _EXPECTED_FORMAT:
        violations.append(f"Unexpected ФорматОбмена: {doc.get('ФорматОбмена')!r}")
    else:
        checks_passed += 1

    proto_id = doc.get("ИдентификаторПротокола")
    if not isinstance(proto_id, str) or len(proto_id.strip()) < 8:
        violations.append("Missing or too-short anti-replay ИдентификаторПротокола")
    else:
        checks_passed += 1

    ts_raw = doc.get("ДатаФормированияUTC")
    if not isinstance(ts_raw, str) or not ts_raw.strip():
        violations.append("Missing ДатаФормированияUTC")
    else:
        try:
            issued_at = datetime.fromisoformat(ts_raw)
            if issued_at.tzinfo is None:
                issued_at = issued_at.replace(tzinfo=UTC)
            if max_age_seconds is not None:
                age = (datetime.now(UTC) - issued_at).total_seconds()
                if age > max_age_seconds or age < -60:
                    violations.append(f"Protocol timestamp outside allowed freshness window ({age:.1f}s)")
                else:
                    checks_passed += 1
            else:
                checks_passed += 1
        except ValueError:
            violations.append(f"Malformed ДатаФормированияUTC: {ts_raw!r}")

    # 3. Independent cryptographic payload seal (SHA-256 + optional HMAC-SHA256)
    expected_sha = doc.get("КонтрольнаяСуммаПротоколаSHA256")
    unsigned = {
        k: v for k, v in doc.items() if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
    }
    # Match canonical UTF-8 sorted-key serialization used by 1C exchange protocol
    canonical_bytes = json.dumps(unsigned, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    actual_sha = hashlib.sha256(canonical_bytes).hexdigest()
    if not _is_hex64(expected_sha) or not hmac.compare_digest(actual_sha, str(expected_sha).lower()):
        violations.append("Independent SHA-256 checksum mismatch (payload tampered)")
    else:
        checks_passed += 1

    if signing_key is not None:
        # The same fingerprint as onec_bridge.key_fingerprint, computed here on its own.
        sig = doc.get("ПодписьHMACSHA256")
        expected_sig = hmac.new(signing_key, canonical_bytes, hashlib.sha256).hexdigest()
        if not _is_hex64(sig) or not hmac.compare_digest(str(sig).lower(), expected_sig):
            # The code decides; the fingerprint (computed here as onec_bridge.key_fingerprint does)
            # only hints which key to try next, since a forger can write any fingerprint.
            this_key = hashlib.sha256(b"provero-hmac-key/v1\x00" + signing_key).hexdigest()[:16]
            stated = doc.get("ОтпечатокКлючаHMAC")
            hint = (
                f"; the protocol names key {stated!r}, this key is {this_key!r}"
                if stated is not None and stated != this_key
                else ""
            )
            violations.append("Independent HMAC-SHA256 signature invalid or missing" + hint)
        else:
            checks_passed += 1

    # 4. Independent arithmetic & fail-closed verdict invariants
    total_rub = _parse_kopecks(doc.get("ИтогоВыявленоПереплатРуб"), "ИтогоВыявленоПереплатРуб", violations)
    confirmed_rub = _parse_kopecks(
        doc.get("ПодтвержденнаяПереплатаРуб"), "ПодтвержденнаяПереплатаРуб", violations
    )
    risk_rub = _parse_kopecks(
        doc.get("ОценочныйРискПодменыМатериаловРуб"),
        "ОценочныйРискПодменыМатериаловРуб",
        violations,
    )

    if total_rub is not None and confirmed_rub is not None and risk_rub is not None:
        if confirmed_rub + risk_rub != total_rub:
            violations.append(
                f"Arithmetic split mismatch: confirmed ({confirmed_rub}) + risk ({risk_rub}) != total ({total_rub})"
            )
        else:
            checks_passed += 1

    # 5. Binding to the documents (v2): a protocol that allows payment names the acts it allows.
    acts = doc.get("ПроверенныеАкты")
    if not isinstance(acts, list) or not _is_hex64(doc.get("КонтрольнаяСуммаСметыSHA256")):
        violations.append("ПроверенныеАкты must be a list and КонтрольнаяСуммаСметыSHA256 a SHA-256")
    elif doc.get("ЗапретОплаты") is False and not acts:
        violations.append("A protocol that allows payment names no checked act")
    elif not all(isinstance(a, dict) and _is_hex64(a.get("КонтрольнаяСуммаАктаSHA256")) for a in acts):
        violations.append("Every checked act needs its КонтрольнаяСуммаАктаSHA256")
    else:
        checks_passed += 1

    rows = doc.get("СтрокиРасхождений")
    if not isinstance(rows, list):
        violations.append("СтрокиРасхождений must be a JSON array")
        rows = []
    else:
        raw_confirmed_sum = Decimal("0.00")
        raw_risk_sum = Decimal("0.00")
        row_errors = 0
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                violations.append(f"СтрокиРасхождений[{idx}]: expected object")
                row_errors += 1
                continue
            amt = _parse_kopecks(
                row.get("СуммаПереплатыРуб"),
                f"СтрокиРасхождений[{idx}].СуммаПереплатыРуб",
                violations,
            )
            if amt is None:
                row_errors += 1
                continue
            if row.get("ТипНарушения") == "MATERIAL_SUBSTITUTION":
                raw_risk_sum += amt
            else:
                raw_confirmed_sum += amt
        if row_errors == 0 and confirmed_rub is not None and risk_rub is not None:
            # Because per-line cap can bound cumulative confirmed overpayment <= sum of individual findings,
            # confirmed_rub must never exceed raw_confirmed_sum, and if raw_confirmed_sum > 0, confirmed_rub >= 0.
            if confirmed_rub > raw_confirmed_sum:
                violations.append(
                    f"Confirmed overpayment ({confirmed_rub}) exceeds sum of confirmed rows ({raw_confirmed_sum})"
                )
            elif risk_rub != raw_risk_sum:
                violations.append(
                    f"Material risk reserve ({risk_rub}) does not equal sum of risk rows ({raw_risk_sum})"
                )
            else:
                checks_passed += 1

    # 5. Fail-closed payment gate & zero-LLM determinism invariant
    verdict = doc.get("ВнутреннийВердикт")
    status_1c = doc.get("СтатусВерификации")
    payment_blocked = doc.get("ЗапретОплаты")
    llm_calls = doc.get("ВызововLLMНаСмете")

    if not isinstance(payment_blocked, bool):
        violations.append("ЗапретОплаты must be a strict boolean")
    if status_1c not in _ALLOWED_STATUSES:
        violations.append(f"Unknown СтатусВерификации: {status_1c!r}")
    if llm_calls != 0 or isinstance(llm_calls, bool):
        violations.append(
            f"Deterministic construction firewall invariant broken: ВызововLLMНаСмете={llm_calls!r}"
        )
    else:
        checks_passed += 1

    if isinstance(payment_blocked, bool):
        if verdict == "VERIFIED":
            if payment_blocked:
                violations.append("VERIFIED verdict cannot have ЗапретОплаты=True")
            elif status_1c != "ПровереноБезРасхождений":
                violations.append(f"VERIFIED verdict must map to ПровереноБезРасхождений, got {status_1c!r}")
            elif (total_rub is not None and total_rub > Decimal("0.00")) or len(rows) > 0:
                violations.append("VERIFIED verdict cannot contain overpayments or discrepancy rows")
            else:
                checks_passed += 1
        else:
            if not payment_blocked:
                violations.append(
                    f"Fail-closed violation: non-VERIFIED verdict {verdict!r} has ЗапретОплаты=False"
                )
            elif status_1c == "ПровереноБезРасхождений":
                violations.append(
                    f"Fail-closed violation: non-VERIFIED verdict {verdict!r} mapped to clean 1C status"
                )
            else:
                checks_passed += 1

    # 6. Evidence ledger metadata & optional independent RFC 9162 Merkle inclusion check
    ev = doc.get("РегистрДоказательств")
    if not isinstance(ev, dict):
        violations.append("Missing РегистрДоказательств object")
    else:
        ev_idx = ev.get("ИндексЗаписи")
        ev_size = ev.get("РазмерДерева")
        ev_hash = ev.get("ХэшЗаписиSHA256")
        ev_root = ev.get("КореньМерклаRFC6962")
        if (
            not isinstance(ev_idx, int)
            or isinstance(ev_idx, bool)
            or not isinstance(ev_size, int)
            or isinstance(ev_size, bool)
            or ev_idx < 0
            or ev_size <= ev_idx
            or not isinstance(ev_hash, str)
            or not isinstance(ev_root, str)
            or not _is_hex64(ev_hash)
            or not _is_hex64(ev_root)
        ):
            violations.append("Malformed РегистрДоказательств Merkle metadata")
        else:
            checks_passed += 1
            if expected_merkle_root is not None:
                if not _is_hex64(expected_merkle_root) or not hmac.compare_digest(
                    ev_root.lower(), expected_merkle_root.lower()
                ):
                    violations.append("Protocol Merkle root does not match expected anchored root")
                else:
                    checks_passed += 1
            if compact_inclusion_proof is not None:
                root_target = expected_merkle_root or ev_root
                if not _verify_rfc9162_inclusion_independent(
                    leaf_hex=ev_hash,
                    index=ev_idx,
                    tree_size=ev_size,
                    proof_hashes=compact_inclusion_proof,
                    expected_root_hex=root_target,
                ):
                    violations.append("Independent RFC 9162 Merkle inclusion proof verification failed")
                else:
                    checks_passed += 1

    ok = len(violations) == 0
    verdict_code = "NOTARY_VERIFIED" if ok else "NOTARY_REJECTED"
    cert = _seal_certificate(ok, verdict_code, checks_passed, violations)
    return NotaryCheckResult(
        ok=ok,
        verdict_code=verdict_code,
        checks_passed=checks_passed,
        violations=tuple(violations),
        certificate_sha256=cert,
    )
