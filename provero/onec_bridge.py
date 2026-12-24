"""1C:ERP / 1C:USO exchange bridge for Provero deterministic audit results.

Formats a verified Provero audit report and RFC 6962 Merkle evidence proof into a
structured JSON exchange document consumable by 1C:Enterprise HTTP services,
external data processors, or message queues — without modifying 1C core configs.

Security & integrity guarantees:
- Distinct status mapping preserving overpayment vs malformed vs security vs HITL.
- Anti-replay metadata: unique `ИдентификаторПротокола` (UUID4 nonce) and `ДатаФормированияUTC`.
- Bound to its documents (format v2): SHA-256 of the estimate, and for every checked act its number,
  date, sums and SHA-256, so a protocol issued for one act cannot unlock the payment of another. The
  SHA-256 of the files themselves stand beside: 1C counts them for the files it keeps with a document.
- Rejects empty HMAC keys (`b""`); seals payload with SHA-256 + optional/required HMAC-SHA256.
- `verify_1c_protocol()` verifies integrity, HMAC signature, and optional freshness window.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from typing import Any, TypeGuard

from provero import __version__
from provero.messages_ru import detail_ru


def _whole_floats_as_ints(obj: Any) -> Any:
    """1C reads JSON numbers as decimals and writes 1.0 back as 1, so a whole float is hashed as an int.

    The one float of the protocol, ВремяПроверкиМс, carries at most 3 decimals, so its repr never
    takes an exponent and the canonical text stays reproducible by integrations/1c/provero_client.bsl.
    """
    if isinstance(obj, float) and obj.is_integer():
        return int(obj)
    if isinstance(obj, dict):
        return {key: _whole_floats_as_ints(value) for key, value in obj.items()}
    if isinstance(obj, list):
        return [_whole_floats_as_ints(value) for value in obj]
    return obj


def _canonical_bytes(obj: Any) -> bytes:
    canonical = _whole_floats_as_ints(obj)
    return json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


PROTOCOL_FORMAT = "Provero.1C.ПротоколВерификацииКС2.v2"


def _is_hex(value: Any, length: int) -> TypeGuard[str]:
    """A hex digest of the given length, ASCII only."""
    return (
        isinstance(value, str) and len(value) == length and all(c in "0123456789abcdefABCDEF" for c in value)
    )


def _map_1c_status(verdict: str) -> str:
    if verdict == "VERIFIED":
        return "ПровереноБезРасхождений"
    if verdict == "BLOCKED_OVERPAYMENT":
        return "БлокировкаОплатыРасхождения"
    if verdict == "BLOCKED_MALFORMED":
        return "БлокировкаОплатыОшибкаФормата"
    if verdict.startswith("BLOCKED_SECURITY"):
        return "БлокировкаБезопасности"
    if verdict == "ESCALATED_HITL":
        return "ТребуетсяСогласованиеКонтролера"
    return "БлокировкаОплатыПрочее"


def _check_parameters(inputs: dict[str, Any] | None) -> dict[str, Any]:
    """What the answer depends on besides the estimate and the acts, inside the sealed body: the code
    that checked, the KS-6a journal and the day it was read up to, the acts accepted earlier, a VAT rate
    given by hand, the day of acceptance the VAT rate was taken on, and the sum above which a person signs."""
    if not inputs:
        return {}
    return {
        "ПараметрыПроверки": {
            "КонтрольнаяСуммаКодаЯдраSHA256": inputs.get("core_sha256", ""),
            "КонтрольнаяСуммаЖурналаКС6аSHA256": inputs.get("ks6a_sha256", ""),
            "ЖурналКС6аДо": inputs.get("ks6a_before", ""),
            "РанееПринятыеАкты": list(inputs.get("known_prior_act_ids", [])),
            "СтавкаНДСЗаданаВручнуюПроцент": inputs.get("vat_rate_pct", ""),
            "ДатаПриемки": inputs.get("accepted_on", ""),
            "ЛимитБезПодписиРуб": inputs.get("approval_limit_rub", ""),
        }
    }


def to_1c_protocol(
    kernel_report: dict[str, Any],
    signing_key: bytes | None = None,
    *,
    require_hmac: bool = False,
    protocol_id: str | None = None,
) -> dict[str, Any]:
    """Convert a ProveroKernel construction audit report into a sealed 1C:USO/ERP JSON protocol."""
    if signing_key is not None and len(signing_key) == 0:
        raise ValueError("signing_key must be non-empty bytes")
    if require_hmac and signing_key is None:
        raise ValueError("require_hmac=True demands a non-empty signing_key")

    audit = kernel_report["audit"]
    evidence = kernel_report["evidence"]
    verdict = kernel_report["final_verdict"]

    payment_blocked = verdict != "VERIFIED"
    status_1c = _map_1c_status(verdict)

    rows = []
    for f in audit.get("findings", []):
        rows.append(
            {
                "НомерАктаКС2": f["act_id"],
                "НомерСтроки": f["line_no"],
                "КодСметыГГЭ": f["gge_code"],
                "ТипНарушения": f["finding_type"],
                "УровеньПроверки": f["val_level"],
                "СуммаПереплатыРуб": f["overpayment_rub"],
                "Обоснование": detail_ru(f["detail"]),
            }
        )

    matches = kernel_report.get("model_matches") or {}
    files = kernel_report.get("files") or []
    of_act = {file["text_sha256"]: file["sha256"] for file in files if file["kind"] == "act"}
    one_of = {file["kind"]: file["sha256"] for file in files if file["kind"] != "act"}
    acts = [
        {
            "НомерАкта": a["act_id"],
            "ДатаАкта": a["act_date"],
            "Сторно": a["is_storno"],
            "СуммаБезНДСРуб": a["claimed_rub"],
            "СуммаНДСРуб": a["vat_rub"],
            "СуммаСНДСРуб": a["gross_rub"],
            "КонтрольнаяСуммаАктаSHA256": a["sha256"],
            "КонтрольнаяСуммаФайлаSHA256": of_act.get(a["sha256"], ""),
        }
        for a in audit.get("checked_acts", [])
    ]
    body: dict[str, Any] = {
        "ФорматОбмена": PROTOCOL_FORMAT,
        "ВерсияПрограммы": __version__,
        # What the verdict is about: a protocol for one act cannot unlock the payment of another.
        "КонтрольнаяСуммаСметыSHA256": audit.get("estimate_sha256", ""),
        "КонтрольнаяСуммаФайлаСметыSHA256": one_of.get("estimate", ""),
        "КонтрольнаяСуммаФайлаЖурналаSHA256": one_of.get("journal", ""),
        "ПроверенныеАкты": acts,
        # Fail closed: a report without the field does not claim that the journal was given.
        "ЖурналКС6аПередан": bool(audit.get("prior_volumes_known", False)),
        "ФайлСопоставленийМоделиSHA256": matches.get("file_sha256") or "",
        **_check_parameters(kernel_report.get("inputs")),
        **(
            {"ПричиныЗапретаОплаты": list(kernel_report["stop_reasons"])}
            if "stop_reasons" in kernel_report
            else {}
        ),
        "СтрокПоПозициямМодели": len(audit.get("model_matches") or []),
        "ИдентификаторПротокола": protocol_id or str(uuid.uuid4()),
        "ДатаФормированияUTC": datetime.now(UTC).isoformat(),
        "ИдентификаторКонтрактаWDL": kernel_report["contract_id"],
        "ИдентификаторОбъекта": audit["object_id"],
        "ВнутреннийВердикт": verdict,
        "СтатусВерификации": status_1c,
        "ЗапретОплаты": payment_blocked,
        "ПровереноАктов": audit["acts_checked"],
        "АктовБезНарушений": audit["acts_clean"],
        "ИтогоВыявленоПереплатРуб": audit["total_overpayment_rub"],
        "ПодтвержденнаяПереплатаРуб": audit.get("confirmed_overpayment_rub", audit["total_overpayment_rub"]),
        "ОценочныйРискПодменыМатериаловРуб": audit.get("estimated_material_risk_rub", "0.00"),
        "ВызововLLMНаСмете": audit["llm_calls"],
        # A whole number of milliseconds goes out as it is sealed, without «.0».
        "ВремяПроверкиМс": _whole_floats_as_ints(audit["elapsed_ms"]),
        "СтрокиРасхождений": rows,
        "РегистрДоказательств": {
            "ИндексЗаписи": evidence["index"],
            "ХэшЗаписиSHA256": evidence["entry_hash"],
            "КореньМерклаRFC6962": evidence["merkle_root"],
            "РазмерДерева": evidence["tree_size"],
        },
    }

    if signing_key is not None:
        body["ОтпечатокКлючаHMAC"] = key_fingerprint(signing_key)
    raw_bytes = _canonical_bytes(body)
    body["КонтрольнаяСуммаПротоколаSHA256"] = hashlib.sha256(raw_bytes).hexdigest()
    if signing_key is not None:
        body["ПодписьHMACSHA256"] = hmac.new(signing_key, raw_bytes, hashlib.sha256).hexdigest()

    return body


def key_fingerprint(signing_key: bytes) -> str:
    """16 hex characters that name a key without giving it away: SHA-256 of a fixed label and the key.

    The protocol carries it inside the signed body. When a customer replaces the key, old protocols
    stay verifiable with the old one: the fingerprint says which key signed, and a protocol checked
    with another key is reported as such, not as tampered.
    """
    return hashlib.sha256(b"provero-hmac-key/v1\x00" + signing_key).hexdigest()[:16]


def verify_1c_protocol(
    protocol: dict[str, Any],
    signing_key: bytes | None = None,
    *,
    seal_only: bool = False,
    max_age_seconds: int | None = None,
) -> tuple[bool, str]:
    """Verify integrity checksum, anti-replay metadata, and HMAC-SHA256 signature.

    Without a key there is nothing to tell a forged protocol by, so the answer is no; `seal_only` asks
    for the checksum alone.
    """
    if signing_key is not None and len(signing_key) == 0:
        return False, "signing_key must be non-empty bytes"
    if signing_key is None and not seal_only:
        return False, "HMAC verification required but no signing_key provided"

    if (
        not isinstance(protocol.get("ИдентификаторПротокола"), str)
        or not protocol["ИдентификаторПротокола"].strip()
    ):
        return False, "Missing anti-replay ИдентификаторПротокола"

    ts_raw = protocol.get("ДатаФормированияUTC")
    if not isinstance(ts_raw, str) or not ts_raw.strip():
        return False, "Missing anti-replay ДатаФормированияUTC"
    try:
        issued_at = datetime.fromisoformat(ts_raw)
    except ValueError:
        return False, "Malformed ДатаФормированияUTC timestamp"

    if max_age_seconds is not None:
        now_utc = datetime.now(UTC)
        if issued_at.tzinfo is None:
            issued_at = issued_at.replace(tzinfo=UTC)
        age = (now_utc - issued_at).total_seconds()
        if age > max_age_seconds or age < -60:
            return False, f"Protocol timestamp outside allowed freshness window ({age:.1f}s)"

    expected_sha = protocol.get("КонтрольнаяСуммаПротоколаSHA256")
    if not _is_hex(expected_sha, 64):
        return False, "Missing or malformed КонтрольнаяСуммаПротоколаSHA256"

    unsigned = {
        k: v for k, v in protocol.items() if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
    }
    raw_bytes = _canonical_bytes(unsigned)
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if not hmac.compare_digest(actual_sha, expected_sha.lower()):
        return False, "Protocol payload tampered (SHA-256 checksum mismatch)"

    if signing_key is not None:
        sig = protocol.get("ПодписьHMACSHA256")
        expected_sig = hmac.new(signing_key, raw_bytes, hashlib.sha256).hexdigest()
        # compare_digest raises TypeError on non-ASCII text: a forged value must be a refusal, not a crash.
        if not _is_hex(sig, 64) or not hmac.compare_digest(sig.lower(), expected_sig):
            # The code decides. The fingerprint only hints which key to try next: whoever forges a
            # protocol can write any fingerprint, so it never turns a refusal into another one.
            stated = protocol.get("ОтпечатокКлючаHMAC")
            hint = (
                f"; the protocol names key {stated!r}, this key is {key_fingerprint(signing_key)!r}"
                if stated is not None and stated != key_fingerprint(signing_key)
                else ""
            )
            return False, "Protocol HMAC-SHA256 signature invalid or missing" + hint

    return True, "OK"
