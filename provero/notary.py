"""Independent check of a payment protocol for 1C («Нотариус»).

The notary shares nothing with the check of the acts: it reads the protocol alone and asks whether
the document agrees with its seal and with itself. An integrator of 1C, a CFO or an auditor runs it on
any `Provero.1C.ПротоколВерификацииКС2.v2` without trusting the program that wrote it. The one module
it may import is the strict JSON reader, and a test over the imports of this file keeps it so.

What a protocol must meet, one function each:

1. strict JSON (RFC 7493): no key twice, no NaN, no lone surrogates;
2. the format, the identifier that tells a repeated protocol, the time of issue;
3. the SHA-256 seal and, with a key, the HMAC-SHA256 signature;
4. sums that add up: every rouble stopped stands in a row, every act's VAT in its total;
5. the documents it is about: the SHA-256 of the estimate and of every checked act;
6. payment allowed only by VERIFIED, with nothing stopped and every act in order;
7. no language model behind the estimate check;
8. a place in the evidence ledger, and with a proof its inclusion there (RFC 9162, 2.1.3.2).

Sums are read as whole kopecks from the text of the protocol, so the answer depends neither on binary
fractions nor on the decimal settings of the program that calls the notary.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from provero.strict_json import StrictJsonError, canonical_jcs_bytes, loads_strict

_EXPECTED_FORMAT = "Provero.1C.ПротоколВерификацииКС2.v2"
# The status 1C shows for a verdict: worked out here on its own, as everything else.
_STATUS_OF = {
    "VERIFIED": "ПровереноБезРасхождений",
    "BLOCKED_OVERPAYMENT": "БлокировкаОплатыРасхождения",
    "BLOCKED_MALFORMED": "БлокировкаОплатыОшибкаФормата",
    "BLOCKED_SECURITY_INJECTION": "БлокировкаБезопасности",
    "BLOCKED_SECURITY_TAINT": "БлокировкаБезопасности",
    "BLOCKED_SECURITY_POLICY": "БлокировкаБезопасности",
    "ESCALATED_HITL": "ТребуетсяСогласованиеКонтролера",
}
_SEALS = {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
_TOTAL = "ИтогоВыявленоПереплатРуб"
_PROVEN = "ПодтвержденнаяПереплатаРуб"
_RESERVE = "ОценочныйРискПодменыМатериаловРуб"
_HEX64_CHARS = frozenset("0123456789abcdef")
# «рубли.копейки» in ASCII digits; the longest figure of a document has 40.
_AMOUNT = re.compile(r"-?[0-9]{1,60}\.[0-9]{2}")

Protocol = Mapping[str, Any]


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


def _kopecks(raw: Any) -> int | None:
    """A sum of the protocol in whole kopecks; None when its text is not «roubles.kopecks»."""
    if not isinstance(raw, str) or not _AMOUNT.fullmatch(raw):
        return None
    return int(raw.replace(".", ""))


def _rub(kopecks: int) -> str:
    return f"{'-' if kopecks < 0 else ''}{abs(kopecks) // 100}.{abs(kopecks) % 100:02d}"


def _whole_as_int(value: Any) -> Any:
    """1C writes the number 1.0 back as 1, so the seal is taken over whole numbers without a point."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _whole_as_int(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_whole_as_int(item) for item in value]
    return value


def _sealed_bytes(doc: Protocol) -> bytes:
    """The bytes the seal and the signature are taken over: everything but themselves, keys sorted."""
    body = {key: _whole_as_int(value) for key, value in doc.items() if key not in _SEALS}
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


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


# --- the checks: each names what is wrong, and a protocol in order gives nothing -----------------------


def _envelope(doc: Protocol) -> Iterator[str]:
    if doc.get("ФорматОбмена") != _EXPECTED_FORMAT:
        yield f"Unexpected ФорматОбмена: {doc.get('ФорматОбмена')!r}"
    number = doc.get("ИдентификаторПротокола")
    if not isinstance(number, str) or len(number.strip()) < 8:
        yield "Missing or too-short anti-replay ИдентификаторПротокола"


def _time_of_issue(doc: Protocol, max_age_seconds: int | None) -> Iterator[str]:
    stated = doc.get("ДатаФормированияUTC")
    if not isinstance(stated, str) or not stated.strip():
        yield "Missing ДатаФормированияUTC"
        return
    try:
        issued = datetime.fromisoformat(stated)
    except ValueError:
        yield f"Malformed ДатаФормированияUTC: {stated!r}"
        return
    if max_age_seconds is not None:
        age = (datetime.now(UTC) - (issued if issued.tzinfo else issued.replace(tzinfo=UTC))).total_seconds()
        if age > max_age_seconds or age < -60:
            yield f"Protocol timestamp outside allowed freshness window ({age:.1f}s)"


def _seal(doc: Protocol) -> Iterator[str]:
    stated = doc.get("КонтрольнаяСуммаПротоколаSHA256")
    counted = hashlib.sha256(_sealed_bytes(doc)).hexdigest()
    if not _is_hex64(stated) or not hmac.compare_digest(counted, str(stated).lower()):
        yield "Independent SHA-256 checksum mismatch (payload tampered)"


def _signature(doc: Protocol, signing_key: bytes) -> Iterator[str]:
    stated = doc.get("ПодписьHMACSHA256")
    counted = hmac.new(signing_key, _sealed_bytes(doc), hashlib.sha256).hexdigest()
    if _is_hex64(stated) and hmac.compare_digest(counted, str(stated).lower()):
        return
    # The code decides. The fingerprint, counted here as provero/onec_bridge.py counts it, only hints
    # which key to try next: a forger can write any fingerprint.
    this_key = hashlib.sha256(b"provero-hmac-key/v1\x00" + signing_key).hexdigest()[:16]
    named = doc.get("ОтпечатокКлючаHMAC")
    hint = (
        "" if named in (None, this_key) else f"; the protocol names key {named!r}, this key is {this_key!r}"
    )
    yield "Independent HMAC-SHA256 signature invalid or missing" + hint


def _sums(doc: Protocol) -> Iterator[str]:
    """The sum stopped is the proven overpayment and the reserve, and each is the sum of its rows."""
    stated: dict[str, int] = {}
    for name in (_TOTAL, _PROVEN, _RESERVE):
        amount = _kopecks(doc.get(name))
        if amount is None or amount < 0:
            yield f"{name}: must be a non-negative kopeck amount (0.01), got {doc.get(name)!r}"
        else:
            stated[name] = amount
    if len(stated) == 3 and stated[_PROVEN] + stated[_RESERVE] != stated[_TOTAL]:
        yield (
            f"Arithmetic split mismatch: confirmed ({_rub(stated[_PROVEN])}) + "
            f"risk ({_rub(stated[_RESERVE])}) != total ({_rub(stated[_TOTAL])})"
        )
    rows = doc.get("СтрокиРасхождений")
    if not isinstance(rows, list):
        yield "СтрокиРасхождений must be a JSON array"
        return
    added = {_PROVEN: 0, _RESERVE: 0}
    for at, row in enumerate(rows):
        amount = _kopecks(row.get("СуммаПереплатыРуб")) if isinstance(row, dict) else None
        if amount is None or amount < 0:
            yield f"СтрокиРасхождений[{at}].СуммаПереплатыРуб must be a non-negative kopeck amount (0.01)"
            return
        added[_RESERVE if row.get("ТипНарушения") == "MATERIAL_SUBSTITUTION" else _PROVEN] += amount
    for name, amount in added.items():
        if stated.get(name, amount) != amount:
            yield f"{name} ({_rub(stated[name])}) does not equal the sum of its rows ({_rub(amount)})"


def _documents(doc: Protocol) -> Iterator[str]:
    """What the verdict is about (format v2): a protocol of one act cannot pay for another."""
    acts = doc.get("ПроверенныеАкты")
    if not isinstance(acts, list) or not _is_hex64(doc.get("КонтрольнаяСуммаСметыSHA256")):
        yield "ПроверенныеАкты must be a list and КонтрольнаяСуммаСметыSHA256 a SHA-256"
        return
    for act in acts:
        if (
            not isinstance(act, dict)
            or not isinstance(act.get("НомерАкта"), str)
            or not _is_hex64(act.get("КонтрольнаяСуммаАктаSHA256"))
        ):
            yield "Every checked act needs its НомерАкта and КонтрольнаяСуммаАктаSHA256"
            return
        stated = [act.get(name) for name in ("СуммаБезНДСРуб", "СуммаНДСРуб", "СуммаСНДСРуб")]
        net, vat, gross = map(_kopecks, stated)
        # Without a VAT rate the last two are empty, and the act is paid by its sum without VAT.
        if net is None or (stated[1:] != ["", ""] and (vat is None or net + vat != gross)):
            yield f"The sums of act {act.get('НомерАкта')!r} do not add up: " + " / ".join(map(repr, stated))


def _payment(doc: Protocol) -> Iterator[str]:
    """Payment is allowed by one verdict only, and by a protocol with nothing against it."""
    verdict, status, stopped = (
        doc.get(name) for name in ("ВнутреннийВердикт", "СтатусВерификации", "ЗапретОплаты")
    )
    expected = _STATUS_OF.get(verdict) if isinstance(verdict, str) else None
    if expected is None:
        yield f"Unknown ВнутреннийВердикт: {verdict!r}"
    elif status != expected:
        yield f"{verdict} verdict must map to {expected}, got {status!r}"
    if not isinstance(stopped, bool):
        yield "ЗапретОплаты must be a strict boolean"
    elif stopped and verdict == "VERIFIED":
        yield "VERIFIED verdict cannot have ЗапретОплаты=True"
    elif not stopped and verdict != "VERIFIED":
        yield f"Fail-closed violation: non-VERIFIED verdict {verdict!r} has ЗапретОплаты=False"
    if stopped is True and verdict != "VERIFIED":
        return
    # Whatever says «pay», the verdict or the flag, is held to all of this.
    if _kopecks(doc.get(_TOTAL)) != 0 or doc.get("СтрокиРасхождений") != []:
        yield "VERIFIED verdict cannot contain overpayments or discrepancy rows"
    if doc.get("ПричиныЗапретаОплаты", []) != []:
        yield "A protocol that allows payment states reasons to stop it"
    if doc.get("ЖурналКС6аПередан") is not True:
        yield "A protocol that allows payment was made without the KS-6a journal"
    acts = doc.get("ПроверенныеАкты")
    if not acts:
        yield "A protocol that allows payment names no checked act"
    elif isinstance(acts, list) and any(
        type(doc.get(name)) is not int or doc.get(name) != len(acts)
        for name in ("ПровереноАктов", "АктовБезНарушений")
    ):
        yield "A protocol that allows payment counts an act that is not in order"


def _models(doc: Protocol) -> Iterator[str]:
    """No model behind the estimate check; a position a model proposed has a person's confirmation."""
    calls, lines = doc.get("ВызововLLMНаСмете"), doc.get("СтрокПоПозициямМодели", 0)
    if type(calls) is not int or calls != 0:
        yield f"Deterministic construction firewall invariant broken: ВызововLLMНаСмете={calls!r}"
    if type(lines) is not int or lines < 0:
        yield f"СтрокПоПозициямМодели must be a count, got {lines!r}"
    elif lines and not _is_hex64(doc.get("ФайлСопоставленийМоделиSHA256")):
        yield "Lines checked by model matches, and no SHA-256 of the file that confirms them"


def _evidence(doc: Protocol, expected_root: str | None, proof: Sequence[str] | None) -> Iterator[str]:
    entry = doc.get("РегистрДоказательств")
    if not isinstance(entry, dict):
        yield "Missing РегистрДоказательств object"
        return
    index, size = entry.get("ИндексЗаписи"), entry.get("РазмерДерева")
    leaf, root = entry.get("ХэшЗаписиSHA256"), entry.get("КореньМерклаRFC6962")
    if (
        type(index) is not int
        or type(size) is not int
        or not 0 <= index < size
        or not isinstance(leaf, str)
        or not isinstance(root, str)
        or not (_is_hex64(leaf) and _is_hex64(root))
    ):
        yield "Malformed РегистрДоказательств Merkle metadata"
        return
    if expected_root is not None:
        if not _is_hex64(expected_root) or not hmac.compare_digest(root.lower(), expected_root.lower()):
            yield "Protocol Merkle root does not match expected anchored root"
    if proof is not None:
        if not _verify_rfc9162_inclusion_independent(leaf, index, size, proof, expected_root or root):
            yield "Independent RFC 9162 Merkle inclusion proof verification failed"


# --- the answer ----------------------------------------------------------------------------------------


def _answer(verdict_code: str, checks_passed: int, violations: Sequence[str]) -> NotaryCheckResult:
    """The result with a SHA-256 of its own, so that a filed answer can be told from an edited one."""
    said = {
        "ok": not violations,
        "verdict_code": verdict_code,
        "checks_passed": checks_passed,
        "violations": list(violations),
    }
    return NotaryCheckResult(
        ok=not violations,
        verdict_code=verdict_code,
        checks_passed=checks_passed,
        violations=tuple(violations),
        certificate_sha256=hashlib.sha256(canonical_jcs_bytes(said)).hexdigest(),
    )


def verify_1c_protocol_independently(
    protocol_raw: str | bytes,
    *,
    signing_key: bytes | None = None,
    require_hmac: bool = False,
    max_age_seconds: int | None = None,
    expected_merkle_root: str | None = None,
    compact_inclusion_proof: Sequence[str] | None = None,
) -> NotaryCheckResult:
    """Check a protocol as it is written, bytes or text. Never raises on its content: whatever is in
    the file, the answer is a list of what is wrong with it."""
    if signing_key is not None and len(signing_key) == 0:
        return _answer("NOTARY_INVALID_KEY", 0, ["signing_key must be non-empty bytes"])
    if require_hmac and signing_key is None:
        return _answer("NOTARY_MISSING_KEY", 0, ["require_hmac=True requires a non-empty signing_key"])
    try:
        doc = loads_strict(protocol_raw)
    except StrictJsonError as exc:
        return _answer("NOTARY_REJECTED_STRICT_JSON", 0, [f"Strict I-JSON check failed: {exc}"])
    if not isinstance(doc, dict):
        return _answer("NOTARY_REJECTED_SCHEMA", 0, ["Protocol root must be a JSON object"])

    checks = [
        _envelope(doc),
        _time_of_issue(doc, max_age_seconds),
        _seal(doc),
        *([] if signing_key is None else [_signature(doc, signing_key)]),
        _sums(doc),
        _documents(doc),
        _payment(doc),
        _models(doc),
        _evidence(doc, expected_merkle_root, compact_inclusion_proof),
    ]
    passed, violations = 1, []  # strict JSON is the first one
    for check in checks:
        found = list(check)
        passed += not found
        violations += found
    return _answer("NOTARY_REJECTED" if violations else "NOTARY_VERIFIED", passed, violations)
