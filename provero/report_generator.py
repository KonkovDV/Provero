"""Shadow audit report for the customer's finance director: Markdown and a printable offline HTML page.

Built from a ProveroKernel report and the optional signed 1C protocol with the standard library only.
Amounts use the Russian decimal comma; the 1C protocol keeps its own machine format.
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
    return f"{whole.replace(',', ' ')},{frac} ₽"


def _fmt_ms(val: float | str) -> str:
    return f"{val} мс".replace(".", ",")


def _fmt_when(value: str | None) -> str:
    """19.12.2026 19:34 UTC: the moment of the check as a Russian reader writes it."""
    if value is None:
        return datetime.now(UTC).strftime("%d.%m.%Y %H:%M UTC")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC)
    return moment.strftime("%d.%m.%Y %H:%M UTC")


def _hitl_reasons_ru(kernel_report: dict[str, Any]) -> str:
    """Why a controller must sign: the amount is above the limit, the KS-6a journal is missing, or both."""
    reasons = []
    policy = kernel_report.get("policy") or {}
    if policy.get("requires_hitl"):
        reasons.append("сумма выше лимита")
    if not kernel_report["audit"].get("prior_volumes_known", False):
        reasons.append("журнал КС-6а не передан")
    return ", ".join(reasons) or "сумма выше лимита"


def _verdict_label_ru(verdict: str, kernel_report: dict[str, Any] | None = None) -> tuple[str, str]:
    if verdict == "VERIFIED":
        return "Оплату можно провести", "verified"
    if verdict == "BLOCKED_OVERPAYMENT":
        return "Оплату остановить: найдены расхождения", "blocked"
    if verdict == "BLOCKED_MALFORMED":
        return "Оплату остановить: файл не прочитан", "blocked"
    if verdict.startswith("BLOCKED_SECURITY"):
        return "Оплату остановить: сработала защита", "blocked"
    if verdict == "ESCALATED_HITL":
        reasons = _hitl_reasons_ru(kernel_report) if kernel_report is not None else "сумма выше лимита"
        return f"Нужна подпись контролёра: {reasons}", "hitl"
    return f"Оплату остановить ({verdict})", "blocked"


NO_FINDINGS_RU = "Расхождений не найдено: акты совпадают со сметой и с объёмами, уже оплаченными по КС-6а."
NO_FINDINGS_NO_KS6A_RU = (
    "Расхождений со сметой не найдено. Журнал КС-6а не передан, поэтому объёмы прошлых актов не учтены: "
    "повторное предъявление уже оплаченных работ не проверено."
)

# What the report is, in law: advice to the person who decides (the customer's authorized officer).
ADVICE_NOTE = (
    "Это вывод проверки, а не решение об оплате: решает уполномоченное лицо заказчика. "
    "Отказ принять работы оформляют мотивированным отказом (ст. 753 ГК РФ); "
    "за просрочку оплаты принятых работ договор или закон может предусматривать неустойку."
)


# The number of each rule in docs/RULES.md: a refusal, a contract and 1C name the rule by it.
RULE_IDS = {
    "DOUBLE_BILLING": "R-01",
    "PRICE_OVERCHARGE": "R-02",
    "UNIT_MISMATCH": "R-03",
    "MATERIAL_SUBSTITUTION": "R-04",
    "ARITHMETIC_MISMATCH": "R-05",
    "ACT_ARITHMETIC_DRIFT": "R-06",
    "ACT_TOTAL_MISMATCH": "R-07",
    "VAT_MISMATCH": "R-08",
    "UNKNOWN_CODE": "R-09",
    "AMBIGUOUS_SECTION_CODE": "R-10",
    "DUPLICATE_ACT_ID": "R-11",
    "UNVERIFIED_STORNO_REF": "R-12",
    "EXCESSIVE_STORNO": "R-13",
    "STORNO_PRICE_MISMATCH": "R-14",
    "STORNO_MATERIAL_MISMATCH": "R-15",
    "MALFORMED_XML": "R-16",
    "MALFORMED_KS6A": "R-17",
    "EMPTY_PACKAGE": "R-18",
    "GRADE_ABOVE_ESTIMATE": "R-19",
    "STORNO_EXCEEDS_REF_ACT": "R-20",
    "KS6A_UNPLACED_VOLUME": "R-21",
}


def _rule_summary(findings: list[dict[str, Any]]) -> list[tuple[str, str, int, Decimal]]:
    """Findings grouped by rule, the largest sum first: a hundred lines of one kind are one decision
    about one sum, not a hundred alarms to click through."""
    groups: dict[str, tuple[int, Decimal]] = {}
    for f in findings:
        count, total = groups.get(f["finding_type"], (0, Decimal("0")))
        groups[f["finding_type"]] = (count + 1, total + Decimal(str(f["overpayment_rub"])))
    rows = [
        (RULE_IDS.get(ftype, ""), _finding_label_ru(ftype), count, total)
        for ftype, (count, total) in groups.items()
    ]
    return sorted(rows, key=lambda r: (-r[3], r[0]))


def _vat_day_note(kernel_report: dict[str, Any]) -> str | None:
    """A warning when the VAT rate was taken by the date of an act of 2025 and 1C gave no day of
    acceptance: works accepted from 1 January 2026 are taxed at 22 %, and a check before acceptance
    cannot read that day from the act (--accepted-on gives it)."""
    audit = kernel_report["audit"]
    if (kernel_report.get("inputs") or {}).get("accepted_on"):
        return None
    if audit.get("vat_rate_pct") not in (None, "20", "22"):
        return None  # a reduced rate does not change on 1 January 2026
    early = [
        a["act_id"]
        for a in audit.get("checked_acts", [])
        if not a.get("is_storno") and a.get("vat_rub") and "" < a.get("act_date", "") < "2026-01-01"
    ]
    if not early:
        return None
    return (
        f"Ставка НДС взята по дате акта: {', '.join(early)} — 2025 года. Работы, принятые с 1 января "
        "2026 года, облагаются по ставке 22 %. Если заказчик примет акт в 2026 году, передайте день "
        "приёмки ключом --accepted-on, и программа пересчитает НДС."
    )


def _journal_note(kernel_report: dict[str, Any]) -> str | None:
    """The journal's rate codes that the estimate does not have. The journal of a building covers all
    its estimates, so such a code is no reason to stop; a slip in a code of this estimate looks the
    same and leaves accepted volume out of the check, so a person reads the list."""
    rows = kernel_report["audit"].get("ks6a_not_in_estimate") or []
    if not rows:
        return None
    shown = ", ".join(str(row) for row in rows[:8])
    more = f" и ещё {len(rows) - 8}" if len(rows) > 8 else ""
    return (
        f"В журнале КС-6а есть шифры, которых нет в этой смете: {shown}{more}. Их объёмы в проверку не "
        "вошли. Убедитесь, что это работы по другой смете, а не опечатка в шифре."
    )


def _model_matches_rows(kernel_report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Lines checked by a position a person confirmed, and proposals still waiting for a person."""
    applied = list(kernel_report["audit"].get("model_matches") or [])
    pending = list((kernel_report.get("model_matches") or {}).get("pending") or [])
    return applied, pending


def _top_ru(top: list[dict[str, Any]]) -> str:
    return "; ".join(f"{t.get('name', '')} ({str(t.get('score', '')).replace('.', ',')})" for t in top[:3])


MODEL_NOTE = (
    "Позицию для строки без шифра в смете предложила модель (модуль provero_ai, версия 0.2). "
    "Деньги по ней считают правила. Пока человек не подтвердил позицию, она не меняет ни вердикт, ни суммы."
)
UNSIGNED_NOTE = (
    "Файл подтверждений не подписан ключом заказчика: программа не может проверить, кто его составил. "
    "Задайте ключ (PROVERO_SIGNING_KEY), и программа примет только подписанный файл."
)


def _model_note(kernel_report: dict[str, Any]) -> str:
    matches = kernel_report.get("model_matches") or {}
    applied = kernel_report["audit"].get("model_matches") or []
    return MODEL_NOTE + (" " + UNSIGNED_NOTE if applied and not matches.get("signed") else "")


def _confirmed_by(kernel_report: dict[str, Any], act_id: Any, line_no: Any) -> str:
    for c in (kernel_report.get("model_matches") or {}).get("confirmations") or []:
        if c.get("act_id") == act_id and c.get("line_no") == line_no:
            who, when = c.get("confirmed_by") or "не указано", c.get("confirmed_at") or "не указано"
            return f"{who}, {when}"
    return "не указано"


def _model_matches_html(kernel_report: dict[str, Any], esc: Any) -> str:
    """The model's part of the report: what a person confirmed and what still waits for one."""
    applied, pending = _model_matches_rows(kernel_report)
    if not applied and not pending:
        return ""
    out = [f"<h2>Позиции, которые предложила модель</h2><p>{esc(_model_note(kernel_report))}</p>"]
    if applied:
        rows = "".join(
            f"<tr><td class='mono'>{esc(m['act_id'])}</td><td>{esc(m['line_no'])}</td>"
            f"<td class='mono'>{esc(m['code'] or '—')}</td><td>{esc(m['estimate_name'])}</td>"
            f"<td>{esc(_confirmed_by(kernel_report, m['act_id'], m['line_no']))}</td></tr>"
            for m in applied
        )
        out.append(
            "<p>Проверено по позиции, которую подтвердил человек:</p><div class='table-wrap'><table><thead><tr>"
            "<th>Акт</th><th>Строка</th><th>Шифр в акте</th><th>Подтверждённая позиция сметы</th>"
            f"<th>Кто и когда подтвердил</th></tr></thead><tbody>{rows}</tbody></table></div>"
        )
    if pending:
        rows = "".join(
            f"<tr><td class='mono'>{esc(m['act_id'])}</td><td>{esc(m['line_no'])}</td><td>{esc(m['name'])}</td>"
            f"<td>{esc(_top_ru(m.get('top') or []))}</td></tr>"
            for m in pending
        )
        out.append(
            "<p>Ждут подтверждения. Пока их проверяют как строки, чей шифр не найден в смете:</p>"
            "<div class='table-wrap'><table><thead><tr><th>Акт</th><th>Строка</th><th>Наименование в акте</th>"
            f"<th>Три позиции сметы, которые предлагает модель (сходство)</th></tr></thead><tbody>{rows}</tbody>"
            "</table></div>"
        )
    return "".join(out)


def _finding_label_ru(ftype: str) -> str:
    labels = {
        "DOUBLE_BILLING": "Объём сверх сметы с учётом прошлых актов",
        "MATERIAL_SUBSTITUTION": "Марка материала не совпадает со сметой",
        "GRADE_ABOVE_ESTIMATE": "Марка выше сметной, переплаты нет",
        "UNIT_MISMATCH": "Несоответствие единиц измерения",
        "PRICE_OVERCHARGE": "Завышение единичной расценки",
        "ARITHMETIC_MISMATCH": "Арифметическая ошибка строки",
        "ACT_ARITHMETIC_DRIFT": "Накопленное расхождение итогов акта",
        "ACT_TOTAL_MISMATCH": "Итог акта не сходится со строками",
        "VAT_MISMATCH": "Расхождение расчёта НДС",
        "UNKNOWN_CODE": "Позиции нет в смете",
        "AMBIGUOUS_SECTION_CODE": "Неоднозначный код без указания раздела",
        "EXCESSIVE_STORNO": "Сторно превышает ранее принятый объём",
        "STORNO_EXCEEDS_REF_ACT": "Сторно снимает больше, чем было в исправляемом акте",
        "KS6A_UNPLACED_VOLUME": "Объём журнала КС-6а не относится ни к одной позиции сметы",
        "UNVERIFIED_STORNO_REF": "Сторно ссылается на неподтверждённый акт",
        "STORNO_PRICE_MISMATCH": "Сторно по другой цене",
        "STORNO_MATERIAL_MISMATCH": "Марка в сторно-акте не совпадает со сметой",
        "DUPLICATE_ACT_ID": "Повторное предъявление номера акта",
        "MALFORMED_XML": "Некорректный или небезопасный файл",
        "MALFORMED_KS6A": "Некорректные данные журнала КС-6а",
        "EMPTY_PACKAGE": "Пустой пакет актов КС-2",
    }
    return labels.get(ftype, ftype)


def render_shadow_audit_markdown(
    kernel_report: dict[str, Any],
    protocol_1c: dict[str, Any] | None = None,
    *,
    generated_at_utc: str | None = None,
) -> str:
    """Render the shadow audit report in GitHub-flavored Markdown."""
    audit = kernel_report["audit"]
    evidence = kernel_report["evidence"]
    verdict = kernel_report["final_verdict"]
    label_ru, _ = _verdict_label_ru(verdict, kernel_report)
    ts = _fmt_when(generated_at_utc)

    confirmed = audit.get("confirmed_overpayment_rub", audit["total_overpayment_rub"])
    risk = audit.get("estimated_material_risk_rub", "0.00")
    total_block = audit["total_overpayment_rub"]
    claimed = audit["total_claimed_rub"]
    findings = audit.get("findings", [])

    lines: list[str] = [
        f"# Проверка актов КС-2 перед оплатой, объект `{audit['object_id']}`",
        "",
        f"> Вывод проверки для 1С: **{label_ru}** (`{verdict}`)  ",
        f"> Формат сметы: `{audit.get('estimate_format', 'gge')}` · сформирован {ts} · обращений к нейросети: {audit['llm_calls']}",
        "",
        "## 1. Итог",
        "",
        "| Показатель | Значение |",
        "| :--- | ---: |",
        f"| Проверено актов КС-2 | {audit['acts_checked']}, без замечаний: {audit['acts_clean']} |",
        f"| Предъявлено подрядчиком к оплате, без НДС | {_fmt_rub(claimed)} |",
        f"| Переплата по расчёту: объём, цена, арифметика | **{_fmt_rub(confirmed)}** |",
        f"| Резерв: марка материала не совпадает, оценка, нужна проверка на объекте | **{_fmt_rub(risk)}** |",
        f"| Остановлено до устранения расхождений | **{_fmt_rub(total_block)}** |",
        f"| Время проверки | {_fmt_ms(audit['elapsed_ms'])} |",
    ]

    if audit.get("vat_rate_pct") is not None:
        lines.append(
            f"| НДС {audit['vat_rate_pct']} % и итого с НДС | "
            f"{_fmt_rub(audit['total_claimed_vat_rub'])} и {_fmt_rub(audit['total_claimed_gross_rub'])} |"
        )

    for note in (_vat_day_note(kernel_report), _journal_note(kernel_report)):
        if note:
            lines.extend(["", f"> {note}"])
    lines.extend(["", f"{ADVICE_NOTE}", "", "## 2. Расхождения", ""])
    if not findings:
        lines.append(NO_FINDINGS_RU if audit.get("prior_volumes_known", False) else NO_FINDINGS_NO_KS6A_RU)
    else:
        lines.extend(
            [
                "Сводка по правилам: одно решение на правило, а не на строку. Номер правила — в каталоге "
                "правил и в основаниях отказа.",
                "",
                "| Правило | Что не так | Строк | Сумма |",
                "| :--- | :--- | ---: | ---: |",
            ]
        )
        for rule, label, count, total in _rule_summary(findings):
            lines.append(f"| {rule} | {label} | {count} | {_fmt_rub(total)} |")
        lines.extend(
            [
                "",
                "| Акт КС-2 | Строка | Код по смете | Правило и что не так | Сумма | Пояснение |",
                "| :--- | :---: | :--- | :--- | ---: | :--- |",
            ]
        )
        for f in findings:
            detail_safe = detail_ru(f["detail"]).replace("|", "/")
            rule = RULE_IDS.get(f["finding_type"], "")
            lines.append(
                f"| `{f['act_id']}` | {f['line_no']} | `{f['gge_code']}` | "
                f"{rule} {_finding_label_ru(f['finding_type'])} | {_fmt_rub(f['overpayment_rub'])} | {detail_safe} |"
            )

    next_sec = 3
    applied, pending = _model_matches_rows(kernel_report)
    if applied or pending:
        lines.extend(
            ["", f"## {next_sec}. Позиции, которые предложила модель", "", _model_note(kernel_report)]
        )
        if applied:
            lines.extend(
                [
                    "",
                    "Проверено по позиции, которую подтвердил человек:",
                    "",
                    "| Акт | Строка | Шифр в акте | Подтверждённая позиция сметы | Кто и когда подтвердил |",
                    "| :--- | ---: | :--- | :--- | :--- |",
                ]
            )
            for m in applied:
                who = _confirmed_by(kernel_report, m["act_id"], m["line_no"]).replace("|", "/")
                lines.append(
                    f"| `{m['act_id']}` | {m['line_no']} | `{m['code'] or '—'}` | {m['estimate_name']} "
                    f"(`{m['estimate_key']}`) | {who} |"
                )
        if pending:
            lines.extend(
                [
                    "",
                    "Ждут подтверждения. Пока их проверяют как строки, чей шифр не найден в смете:",
                    "",
                    "| Акт | Строка | Наименование в акте | Три позиции сметы, которые предлагает модель (сходство) |",
                    "| :--- | ---: | :--- | :--- |",
                ]
            )
            for m in pending:
                name = str(m["name"]).replace("|", "/")
                lines.append(
                    f"| `{m['act_id']}` | {m['line_no']} | {name} | {_top_ru(m.get('top') or []).replace('|', '/')} |"
                )
        next_sec += 1

    policy = kernel_report.get("policy")
    if policy is not None:
        lines.extend(
            [
                "",
                f"## {next_sec}. Защита и лимиты",
                "",
                f"* Решение политики: {'разрешено' if policy['allowed'] else 'остановлено или нужна подпись контролёра'} (`{policy['reason_code']}`)",
                f"* Пояснение: {detail_ru(policy['detail'])}",
            ]
        )
        next_sec += 1

    lines.extend(
        [
            "",
            f"## {next_sec}. Как проверить, что отчёт не меняли",
            "",
            f"* Правило проверки: `{kernel_report['contract_id']}`",
            f"* Хеш записи в журнале, SHA-256: `{evidence['entry_hash']}`",
            f"* Корень дерева Меркла по RFC 6962: `{evidence['merkle_root']}`, записей в журнале: {evidence['tree_size']}",
        ]
    )
    if protocol_1c is not None:
        hmac_status = (
            "защищён кодом HMAC-SHA256 (это не электронная подпись)"
            if "ПодписьHMACSHA256" in protocol_1c
            else "без кода HMAC, только SHA-256"
        )
        lines.extend(
            [
                f"* Протокол для 1С: `{protocol_1c['ФорматОбмена']}`, номер `{protocol_1c['ИдентификаторПротокола']}`",
                f"* Статус в 1С: `{protocol_1c['СтатусВерификации']}`, запрет оплаты: {'да' if protocol_1c['ЗапретОплаты'] else 'нет'}, {hmac_status}",
                f"* Контрольная сумма протокола, SHA-256: `{protocol_1c['КонтрольнаяСуммаПротоколаSHA256']}`. "
                "Решение по отчёту подписывает уполномоченное лицо своей электронной подписью: подпись относится "
                "к этому протоколу",
            ]
        )

    lines.extend(
        [
            "",
            "---",
            "_Отчёт сверяет акты со сметой и с журналом КС-6а по документам и арифметике. Выполнены ли работы на самом деле и нет ли скрытых дефектов, проверяет строительный контроль на объекте._",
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
    """Render the same report as a standalone printable HTML page; every value is escaped."""
    audit = kernel_report["audit"]
    evidence = kernel_report["evidence"]
    verdict = kernel_report["final_verdict"]
    label_ru, badge_cls = _verdict_label_ru(verdict, kernel_report)
    ts = _fmt_when(generated_at_utc)
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731

    confirmed = audit.get("confirmed_overpayment_rub", audit["total_overpayment_rub"])
    risk = audit.get("estimated_material_risk_rub", "0.00")
    total_block = audit["total_overpayment_rub"]
    claimed = audit["total_claimed_rub"]
    findings = audit.get("findings", [])

    if not findings:
        findings_html = (
            "<p class='ok-note'>"
            + esc(NO_FINDINGS_RU if audit.get("prior_volumes_known", False) else NO_FINDINGS_NO_KS6A_RU)
            + "</p>"
        )
    else:
        rows_html = []
        for f in findings:
            rows_html.append(
                "<tr>"
                f"<td class='mono'>{esc(f['act_id'])}</td>"
                f"<td class='center'>{esc(f['line_no'])}</td>"
                f"<td class='mono'>{esc(f['gge_code'])}</td>"
                f"<td>{esc(RULE_IDS.get(f['finding_type'], ''))} {esc(_finding_label_ru(f['finding_type']))}</td>"
                f"<td class='num red'>{esc(_fmt_rub(f['overpayment_rub']))}</td>"
                f"<td>{esc(detail_ru(f['detail']))}</td>"
                "</tr>"
            )
        summary_rows = "".join(
            f"<tr><td class='mono'>{esc(rule)}</td><td>{esc(label)}</td>"
            f"<td class='num'>{count}</td><td class='num red'>{esc(_fmt_rub(total))}</td></tr>"
            for rule, label, count, total in _rule_summary(findings)
        )
        findings_html = (
            "<p>Сводка по правилам: одно решение на правило, а не на строку.</p>"
            "<div class='table-wrap' role='region' aria-label='Сводка по правилам' tabindex='0'>"
            "<table><thead><tr><th scope='col'>Правило</th><th scope='col'>Что не так</th>"
            "<th scope='col' class='num'>Строк</th><th scope='col' class='num'>Сумма</th></tr></thead>"
            "<tbody>" + summary_rows + "</tbody></table></div>"
            # On a phone the table scrolls inside its frame instead of widening the page.
            "<div class='table-wrap' role='region' aria-label='Реестр расхождений' tabindex='0'>"
            "<table><thead><tr>"
            "<th scope='col'>Акт КС-2</th><th scope='col'>Стр.</th><th scope='col'>Код по смете</th>"
            "<th scope='col'>Правило и что не так</th><th scope='col' class='num'>Сумма</th><th scope='col'>Пояснение</th>"
            "</tr></thead><tbody>" + "".join(rows_html) + "</tbody></table></div>"
        )

    notes = (_vat_day_note(kernel_report), _journal_note(kernel_report))
    notes_html = "".join(f"<p class='note'>{esc(note)}</p>" for note in notes if note)

    proto_block = ""
    if protocol_1c is not None:
        hmac_label = (
            "защищён кодом HMAC-SHA256 (это не электронная подпись)"
            if "ПодписьHMACSHA256" in protocol_1c
            else "без кода HMAC, только SHA-256"
        )
        proto_block = (
            f"<div><strong>Протокол для 1С:</strong> <span class='mono'>{esc(protocol_1c['СтатусВерификации'])}</span>, "
            f"запрет оплаты: {'да' if protocol_1c['ЗапретОплаты'] else 'нет'}, номер <span class='mono'>{esc(protocol_1c['ИдентификаторПротокола'])}</span>, {esc(hmac_label)}, "
            f"контрольная сумма SHA-256 <span class='mono'>{esc(protocol_1c['КонтрольнаяСуммаПротоколаSHA256'])}</span></div>"
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';">
  <title>Проверо.Строй: проверка КС-2, объект {esc(audit["object_id"])}</title>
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
        <h1>Проверка актов КС-2 перед оплатой</h1>
        <div class="meta">Объект <strong class="mono">{esc(audit["object_id"])}</strong> · формат сметы {esc(audit.get("estimate_format", "gge"))} · {esc(ts)} · обращений к нейросети: {esc(audit["llm_calls"])}</div>
      </div>
      <div class="badge {badge_cls}">{esc(label_ru)}</div>
    </div>

    <div class="kpis">
      <div class="kpi"><div class="kpi-v">{esc(_fmt_rub(claimed))}</div><div class="kpi-l">Предъявлено по актам КС-2</div></div>
      <div class="kpi"><div class="kpi-v red">{esc(_fmt_rub(confirmed))}</div><div class="kpi-l">Переплата по расчёту</div></div>
      <div class="kpi"><div class="kpi-v amber">{esc(_fmt_rub(risk))}</div><div class="kpi-l">Резерв: марка не совпадает, оценка</div></div>
      <div class="kpi"><div class="kpi-v red">{esc(_fmt_rub(total_block))}</div><div class="kpi-l">Остановлено до оплаты</div></div>
    </div>

    {notes_html}
    <h2>Расхождения</h2>
    {findings_html}
    {_model_matches_html(kernel_report, esc)}

    <h2>Как проверить, что отчёт не меняли</h2>
    <div class="proof">
      <div><strong>Правило проверки:</strong> <span class="mono">{esc(kernel_report["contract_id"])}</span></div>
      <div><strong>Хеш записи, SHA-256:</strong> <span class="mono">{esc(evidence["entry_hash"])}</span></div>
      <div><strong>Корень дерева Меркла, RFC 6962:</strong> <span class="mono">{esc(evidence["merkle_root"])}</span>, записей в журнале: {esc(evidence["tree_size"])}</div>
      {proto_block}
    </div>

    <div class="foot">
      {esc(ADVICE_NOTE)}<br>
      Отчёт собран «Проверо.Строй» без обращений к нейросети и без отправки файлов в сеть. Он сверяет документы со сметой и не заменяет проверку объёмов на площадке.
    </div>
  </div>
</body>
</html>
"""
