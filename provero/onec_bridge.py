"""1C:ERP / 1C:USO exchange bridge for Provero deterministic audit results.

Formats a verified Provero audit report and Merkle evidence proof into a
structured JSON exchange document consumable by 1C:Enterprise HTTP services,
external data processors, or message queues — without modifying 1C core configs.
"""

from __future__ import annotations

from typing import Any


def to_1c_protocol(kernel_report: dict[str, Any]) -> dict[str, Any]:
    """Convert a ProveroKernel construction audit report into a 1C:USO/ERP JSON protocol."""
    audit = kernel_report["audit"]
    evidence = kernel_report["evidence"]
    verdict = kernel_report["final_verdict"]

    payment_blocked = verdict != "VERIFIED"
    status_1c = "ПровереноБезРасхождений" if not payment_blocked else "БлокировкаОплатыРасхождения"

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

    return {
        "ФорматОбмена": "Provero.1C.ПротоколВерификацииКС2.v1",
        "ИдентификаторКонтрактаWDL": kernel_report["contract_id"],
        "ИдентификаторОбъекта": audit["object_id"],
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
