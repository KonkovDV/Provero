"""Executive Shadow Audit report generator (Markdown + printable offline HTML).

Produces a boardroom-ready Russian financial control report for CFOs, technical
customers (ПТО/КРУ), and 214-FZ project-finance banks directly from a verified
ProveroKernel report and optional signed 1C protocol — using Python stdlib only.
"""

from __future__ import annotations

import html
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from provero.messages_ru import detail_ru


def _fmt_rub(val: str | Decimal | int | float) -> str:
    d = Decimal(str(val)).quantize(Decimal("0.01"))
    whole, frac = f"{d:,.2f}".split(".")
    return f"{whole.replace(',', ' ')}.{frac} ₽"


def _verdict_label_ru(verdict: str) -> tuple[str, str]:
    if verdict == "VERIFIED":
        return "ДОПУЩЕНО К ОПЛАТЕ", "verified"
    if verdict == "BLOCKED_OVERPAYMENT":
        return "ЗАПРЕТ ОПЛАТЫ: ВЫЯВЛЕНЫ РАСХОЖДЕНИЯ", "blocked"
    if verdict == "BLOCKED_MALFORMED":
        return "ЗАПРЕТ ОПЛАТЫ: ОШИБКА ФОРМАТА ДОКУМЕНТОВ", "blocked"
    if verdict.startswith("BLOCKED_SECURITY"):
        return "ЗАПРЕТ ОПЛАТЫ: БЛОКИРОВКА БЕЗОПАСНОСТИ", "blocked"
    if verdict == "ESCALATED_HITL":
        return "ТРЕБУЕТСЯ СОГЛАСОВАНИЕ КОНТРОЛЁРА (ЛИМИТ)", "hitl"
    return f"ЗАПРЕТ ОПЛАТЫ ({verdict})", "blocked"


def _finding_label_ru(ftype: str) -> str:
    labels = {
        "DOUBLE_BILLING": "Двойное актирование объёма",
        "MATERIAL_SUBSTITUTION": "Подмена марки материала",
        "UNIT_MISMATCH": "Несоответствие единиц измерения",
        "PRICE_OVERCHARGE": "Завышение единичной расценки",
        "ARITHMETIC_MISMATCH": "Арифметическая ошибка строки",
        "ACT_ARITHMETIC_DRIFT": "Накопленное расхождение итогов акта",
        "VAT_MISMATCH": "Расхождение расчёта НДС",
        "UNKNOWN_GGE_CODE": "Позиция отсутствует в смете",
        "AMBIGUOUS_SECTION_CODE": "Неоднозначный код без указания раздела",
        "EXCESSIVE_STORNO": "Сторно превышает ранее принятый объём",
        "UNVERIFIED_STORNO_REF": "Сторно ссылается на неподтверждённый акт",
        "STORNO_PRICE_MISMATCH": "Ценовой арбитраж в сторно-акте",
        "STORNO_MATERIAL_MISMATCH": "Подмена материала в сторно-акте",
        "DUPLICATE_ACT_ID": "Повторное предъявление номера акта",
        "MALFORMED_XML": "Некорректный или небезопасный файл",
        "MALFORMED_KS6A": "Некорректные данные накопительной КС-6а",
        "EMPTY_PACKAGE": "Пустой пакет актов КС-2",
    }
    return labels.get(ftype, ftype)


def render_shadow_audit_markdown(
    kernel_report: dict[str, Any],
    protocol_1c: dict[str, Any] | None = None,
    *,
    generated_at_utc: str | None = None,
) -> str:
    """Render an executive Russian Shadow Audit report in GitHub-flavored Markdown."""
    audit = kernel_report["audit"]
    evidence = kernel_report["evidence"]
    verdict = kernel_report["final_verdict"]
    label_ru, _ = _verdict_label_ru(verdict)
    ts = generated_at_utc or datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    confirmed = audit.get("confirmed_overpayment_rub", audit["total_overpayment_rub"])
    risk = audit.get("estimated_material_risk_rub", "0.00")
    total_block = audit["total_overpayment_rub"]
    claimed = audit["total_claimed_rub"]
    findings = audit.get("findings", [])

    lines: list[str] = [
        f"# Протокол предплатёжной проверки «Проверо.Строй» — объект `{audit['object_id']}`",
        "",
        f"> **Статус для 1С:** **{label_ru}** (`{verdict}`)  ",
        f"> **Формат сметы:** `{audit.get('estimate_format', 'gge')}` · **Дата формирования:** `{ts}` · **Вызовов LLM на смете:** `{audit['llm_calls']}`",
        "",
        "## 1. Финансовая сводка для CFO и СЭБ",
        "",
        "| Показатель | Значение |",
        "| :--- | ---: |",
        f"| Проверено актов КС-2 (без нарушений) | {audit['acts_checked']} ({audit['acts_clean']}) |",
        f"| Заявлено подрядчиком к оплате (без НДС) | **{_fmt_rub(claimed)}** |",
        f"| **Подтверждённая переплата (арифметика / объём / цена)** | **{_fmt_rub(confirmed)}** |",
        f"| **Оценочный риск подмены материалов (требует акта технадзора)** | **{_fmt_rub(risk)}** |",
        f"| **Итого заблокировано до устранения расхождений** | **{_fmt_rub(total_block)}** |",
        f"| Время детерминированной проверки ядром | {audit['elapsed_ms']} мс |",
    ]

    if audit.get("vat_rate_pct") is not None:
        lines.append(
            f"| НДС ({audit['vat_rate_pct']}%) / Итого с НДС | "
            f"{_fmt_rub(audit['total_claimed_vat_rub'])} / **{_fmt_rub(audit['total_claimed_gross_rub'])}** |"
        )

    lines.extend(["", "## 2. Реестр выявленных расхождений", ""])
    if not findings:
        lines.append(
            "Нарушений на детерминированном контуре не выявлено. Акты соответствуют утверждённой смете и накопительному лимиту КС-6а."
        )
    else:
        lines.extend(
            [
                "| Акт КС-2 | Строка | Код ГГЭ / ГЭСН | Тип нарушения | Сумма | Обоснование |",
                "| :--- | :---: | :--- | :--- | ---: | :--- |",
            ]
        )
        for f in findings:
            detail_safe = detail_ru(f["detail"]).replace("|", "/")
            lines.append(
                f"| `{f['act_id']}` | {f['line_no']} | `{f['gge_code']}` | "
                f"{_finding_label_ru(f['finding_type'])} | **{_fmt_rub(f['overpayment_rub'])}** | {detail_safe} |"
            )

    next_sec = 3
    policy = kernel_report.get("policy")
    if policy is not None:
        lines.extend(
            [
                "",
                f"## {next_sec}. Контур безопасности и лимитов",
                "",
                f"* **Разрешение политики:** `{'ALLOWED' if policy['allowed'] else 'BLOCKED / HITL'}` (`{policy['reason_code']}`)",
                f"* **Комментарий:** {detail_ru(policy['detail'])}",
            ]
        )
        next_sec += 1

    lines.extend(
        [
            "",
            f"## {next_sec}. Криптографическое подтверждение и обмен с 1С",
            "",
            f"* **Контракт проверки:** `{kernel_report['contract_id']}`",
            f"* **Хэш записи журнала (SHA-256):** `{evidence['entry_hash']}`",
            f"* **Корень дерева Меркла (RFC 6962):** `{evidence['merkle_root']}` (размер дерева: `{evidence['tree_size']}`)",
        ]
    )
    if protocol_1c is not None:
        hmac_status = (
            "подписан HMAC-SHA256" if "ПодписьHMACSHA256" in protocol_1c else "SHA-256 без HMAC-ключа"
        )
        lines.extend(
            [
                f"* **Протокол обмена 1С:** `{protocol_1c['ФорматОбмена']}` · ID `{protocol_1c['ИдентификаторПротокола']}`",
                f"* **Статус в 1С:** `{protocol_1c['СтатусВерификации']}` (`ЗапретОплаты = {protocol_1c['ЗапретОплаты']}`, {hmac_status})",
            ]
        )

    lines.extend(
        [
            "",
            "---",
            "*Примечание о границах проверки: настоящий отчёт подтверждает документальное и математическое соответствие актов КС-2, сметы и накопительной КС-6а (0 вызовов LLM). Физический факт выполнения работ на площадке и скрытые дефекты материалов подлежат проверке службой строительного контроля.*",
            "",
        ]
    )
    return "\n".join(lines)


def render_shadow_audit_html(
    kernel_report: dict[str, Any],
    protocol_1c: dict[str, Any] | None = None,
    *,
    generated_at_utc: str | None = None,
) -> str:
    """Render a standalone, printable, XSS-escaped offline HTML Shadow Audit report."""
    audit = kernel_report["audit"]
    evidence = kernel_report["evidence"]
    verdict = kernel_report["final_verdict"]
    label_ru, badge_cls = _verdict_label_ru(verdict)
    ts = generated_at_utc or datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731

    confirmed = audit.get("confirmed_overpayment_rub", audit["total_overpayment_rub"])
    risk = audit.get("estimated_material_risk_rub", "0.00")
    total_block = audit["total_overpayment_rub"]
    claimed = audit["total_claimed_rub"]
    findings = audit.get("findings", [])

    if not findings:
        findings_html = (
            "<p class='ok-note'>Нарушений на детерминированном контуре не выявлено. "
            "Акты КС-2 соответствуют утверждённой смете и лимитам КС-6а.</p>"
        )
    else:
        rows_html = []
        for f in findings:
            rows_html.append(
                "<tr>"
                f"<td class='mono'>{esc(f['act_id'])}</td>"
                f"<td class='center'>{esc(f['line_no'])}</td>"
                f"<td class='mono'>{esc(f['gge_code'])}</td>"
                f"<td>{esc(_finding_label_ru(f['finding_type']))}</td>"
                f"<td class='num red'>{esc(_fmt_rub(f['overpayment_rub']))}</td>"
                f"<td>{esc(detail_ru(f['detail']))}</td>"
                "</tr>"
            )
        findings_html = (
            # On a phone the table scrolls inside its frame instead of widening the page.
            "<div class='table-wrap' role='region' aria-label='Реестр расхождений' tabindex='0'>"
            "<table><thead><tr>"
            "<th scope='col'>Акт КС-2</th><th scope='col'>Стр.</th><th scope='col'>Код ГГЭ</th>"
            "<th scope='col'>Нарушение</th><th scope='col' class='num'>Сумма</th><th scope='col'>Обоснование</th>"
            "</tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>"
        )

    proto_block = ""
    if protocol_1c is not None:
        hmac_label = (
            "HMAC-SHA256 подтверждён" if "ПодписьHMACSHA256" in protocol_1c else "SHA-256 (без HMAC-ключа)"
        )
        proto_block = (
            f"<div><strong>Протокол 1С:</strong> <span class='mono'>{esc(protocol_1c['СтатусВерификации'])}</span> "
            f"(ЗапретОплаты={esc(protocol_1c['ЗапретОплаты'])}, ID <span class='mono'>{esc(protocol_1c['ИдентификаторПротокола'])}</span>, {esc(hmac_label)})</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';">
  <title>Проверо.Строй — Протокол проверки {esc(audit["object_id"])}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 28px; }}
    .page {{ max-width: 980px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 32px 36px; }}
    .top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 16px; border-bottom: 2px solid #0f172a; padding-bottom: 16px; margin-bottom: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 22px; }}
    h2 {{ margin: 24px 0 12px; font-size: 16px; text-transform: uppercase; letter-spacing: 0.04em; color: #334155; }}
    .meta {{ color: #64748b; font-size: 13px; }}
    .badge {{ padding: 8px 14px; border-radius: 999px; font-size: 13px; font-weight: 800; }}
    .badge.verified {{ background: #dcfce7; color: #166534; }}
    .badge.blocked {{ background: #fee2e2; color: #991b1b; }}
    .badge.hitl {{ background: #fef3c7; color: #92400e; }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(190px, 100%), 1fr)); gap: 12px; margin-bottom: 18px; }}
    .kpi {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; }}
    .kpi-v {{ font-size: 20px; font-weight: 800; margin-bottom: 4px; }}
    .kpi-v.red {{ color: #b91c1c; }}
    .kpi-v.amber {{ color: #b45309; }}
    .kpi-l {{ font-size: 12px; color: #475569; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
    th, td {{ border-bottom: 1px solid #e2e8f0; padding: 10px 8px; text-align: left; vertical-align: top; }}
    th {{ background: #0f172a; color: #fff; font-size: 12px; }}
    .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .center {{ text-align: center; }}
    .red {{ color: #b91c1c; font-weight: 700; }}
    .mono {{ font-family: Consolas, 'Courier New', monospace; font-size: 12px; overflow-wrap: anywhere; }}
    .table-wrap {{ overflow-x: auto; }}
    .proof {{ background: #f1f5f9; border-radius: 10px; padding: 14px 16px; font-size: 12.5px; line-height: 1.7; }}
    .ok-note {{ background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; padding: 14px; border-radius: 10px; font-weight: 600; }}
    .foot {{ margin-top: 22px; padding-top: 12px; border-top: 1px solid #e2e8f0; font-size: 11.5px; color: #64748b; }}
    @media (max-width: 640px) {{ body {{ padding: 8px; }} .page {{ padding: 18px 14px; border-radius: 10px; }} h1 {{ font-size: 19px; }} }}
    @media print {{ body {{ background: #fff; padding: 0; }} .page {{ border: none; padding: 0; }} }}
  </style>
</head>
<body>
  <div class="page">
    <div class="top">
      <div>
        <h1>Проверо.Строй — Протокол предплатёжного аудита КС-2</h1>
        <div class="meta">Объект: <strong class="mono">{esc(audit["object_id"])}</strong> · Формат: {esc(audit.get("estimate_format", "gge"))} · Дата: {esc(ts)} · Вызовов LLM: {esc(audit["llm_calls"])}</div>
      </div>
      <div class="badge {badge_cls}">{esc(label_ru)}</div>
    </div>

    <div class="kpis">
      <div class="kpi"><div class="kpi-v">{esc(_fmt_rub(claimed))}</div><div class="kpi-l">Заявлено по КС-2 ({esc(audit["acts_checked"])} акт.)</div></div>
      <div class="kpi"><div class="kpi-v red">{esc(_fmt_rub(confirmed))}</div><div class="kpi-l">Подтверждённая переплата</div></div>
      <div class="kpi"><div class="kpi-v amber">{esc(_fmt_rub(risk))}</div><div class="kpi-l">Оценочный риск подмены материалов</div></div>
      <div class="kpi"><div class="kpi-v red">{esc(_fmt_rub(total_block))}</div><div class="kpi-l">Итого заблокировано до оплаты</div></div>
    </div>

    <h2>Реестр выявленных расхождений</h2>
    {findings_html}

    <h2>Криптографическое подтверждение (RFC 6962 / SHA-256)</h2>
    <div class="proof">
      <div><strong>Контракт:</strong> <span class="mono">{esc(kernel_report["contract_id"])}</span></div>
      <div><strong>SHA-256 записи:</strong> <span class="mono">{esc(evidence["entry_hash"])}</span></div>
      <div><strong>Корень Меркла (RFC 6962):</strong> <span class="mono">{esc(evidence["merkle_root"])}</span> (размер дерева: {esc(evidence["tree_size"])})</div>
      {proto_block}
    </div>

    <div class="foot">
      Сформировано детерминированным ядром «Проверо.Строй» в изолированном on-premise контуре (0 вызовов LLM на смете). Отчёт подтверждает документально-сметное соответствие и не заменяет физический контроль объёмов на площадке.
    </div>
  </div>
</body>
</html>
"""
