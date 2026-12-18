"""1C:ERP / 1C:USO exchange bridge for Provero deterministic audit results.

Formats a verified Provero audit report and RFC 6962 Merkle evidence proof into a
structured JSON exchange document consumable by 1C:Enterprise HTTP services,
external data processors, or message queues — without modifying 1C core configs.

Includes distinct status mapping (preserving overpayment vs malformed vs security vs HITL)
and canonical SHA-256 / optional HMAC-SHA256 integrity sealing so tampering with
`ЗапретОплаты` or findings in transit is immediately detectable.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any


def _canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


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
) -> dict[str, Any]:
    """Convert a ProveroKernel construction audit report into a sealed 1C:USO/ERP JSON protocol."""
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
                "Обоснование": f["detail"],
            }
        )

    body: dict[str, Any] = {
        "ФорматОбмена": "Provero.1C.ПротоколВерификацииКС2.v1",
        "ИдентификаторКонтрактаWDL": kernel_report["contract_id"],
        "ИдентификаторОбъекта": audit["object_id"],
        "ВнутреннийВердикт": verdict,
        "СтатусВерификации": status_1c,
        "ЗапретОплаты": payment_blocked,
        "ПровереноАктов": audit["acts_checked"],
        "АктовБезНарушений": audit["acts_clean"],
        "ИтогоВыявленоПереплатРуб": audit["total_overpayment_rub"],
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
) -> tuple[bool, str]:
    """Verify integrity checksum and optional HMAC-SHA256 signature of a 1C exchange protocol."""
    expected_sha = protocol.get("КонтрольнаяСуммаПротоколаSHA256")
    if not isinstance(expected_sha, str) or len(expected_sha) != 64:
        return False, "Missing or malformed КонтрольнаяСуммаПротоколаSHA256"

    unsigned = {
        k: v
        for k, v in protocol.items()
        if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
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
