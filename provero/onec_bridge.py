"""1C:ERP / 1C:USO exchange bridge for Provero deterministic audit results.

Formats a verified Provero audit report and RFC 6962 Merkle evidence proof into a
structured JSON exchange document consumable by 1C:Enterprise HTTP services,
external data processors, or message queues — without modifying 1C core configs.

Security & integrity guarantees:
- Distinct status mapping preserving overpayment vs malformed vs security vs HITL.
- Anti-replay metadata: unique `ИдентификаторПротокола` (UUID4 nonce) and `ДатаФормированияUTC`.
- Rejects empty HMAC keys (`b""`); seals payload with SHA-256 + optional/required HMAC-SHA256.
- `verify_1c_protocol()` verifies integrity, HMAC signature, and optional freshness window.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from typing import Any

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


def _map_1c_status(verdict: str) -> str:
    if verdict == "VERIFIED":
        return "ПровереноБезРасхождений"
    if verdict == "BLOCKED_OVERPAYMENT":
        return "БлокировкаОплатыРасхождения"
    if verdict == "BLOCKED_MALFORMED":
        return "БлокировкаОплатыОшибкаФормата"
    if verdict.startswith("BLOCKED_SECURITY"):
        return "БлокировкаБезопасностиИИ"
    if verdict == "ESCALATED_HITL":
        return "ТребуетсяСогласованиеКонтролера"
    return "БлокировкаОплатыПрочее"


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

    body: dict[str, Any] = {
        "ФорматОбмена": "Provero.1C.ПротоколВерификацииКС2.v1",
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
        "ВремяПроверкиМс": audit["elapsed_ms"],
        "СтрокиРасхождений": rows,
        "РегистрДоказательств": {
            "ИндексЗаписи": evidence["index"],
            "ХэшЗаписиSHA256": evidence["entry_hash"],
            "КореньМерклаRFC6962": evidence["merkle_root"],
            "РазмерДерева": evidence["tree_size"],
        },
    }

    raw_bytes = _canonical_bytes(body)
    body["КонтрольнаяСуммаПротоколаSHA256"] = hashlib.sha256(raw_bytes).hexdigest()
    if signing_key is not None:
        body["ПодписьHMACSHA256"] = hmac.new(signing_key, raw_bytes, hashlib.sha256).hexdigest()

    return body


def verify_1c_protocol(
    protocol: dict[str, Any],
    signing_key: bytes | None = None,
    *,
    require_hmac: bool = False,
    max_age_seconds: int | None = None,
) -> tuple[bool, str]:
    """Verify integrity checksum, anti-replay metadata, and HMAC-SHA256 signature."""
    if signing_key is not None and len(signing_key) == 0:
        return False, "signing_key must be non-empty bytes"
    if require_hmac and signing_key is None:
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
    if not isinstance(expected_sha, str) or len(expected_sha) != 64:
        return False, "Missing or malformed КонтрольнаяСуммаПротоколаSHA256"

    unsigned = {
        k: v for k, v in protocol.items() if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
    }
    raw_bytes = _canonical_bytes(unsigned)
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if not hmac.compare_digest(actual_sha, expected_sha):
        return False, "Protocol payload tampered (SHA-256 checksum mismatch)"

    if signing_key is not None:
        sig = protocol.get("ПодписьHMACSHA256")
        expected_sig = hmac.new(signing_key, raw_bytes, hashlib.sha256).hexdigest()
        if not isinstance(sig, str) or not hmac.compare_digest(sig, expected_sig):
            return False, "Protocol HMAC-SHA256 signature invalid or missing"

    return True, "OK"
