"""The report for the customer's finance director: Markdown and a printable offline HTML page.

It is built with the standard library from the JSON report of ProveroKernel and, when there is one,
the protocol for 1C. This module says what the report tells, once for both formats; how a format
writes it, and why no text of a contractor's file can act on the page, is in provero/page.py.

Amounts use the Russian decimal comma; the 1C protocol keeps its own machine format.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from provero.figures import exact
from provero.messages_ru import detail_ru
from provero.page import (
    Block,
    Code,
    Column,
    Figure,
    Html,
    Items,
    Markdown,
    Note,
    Page,
    Paragraph,
    Section,
    Summary,
    Table,
    Text,
    ru_day,
    rub,
)
from provero.rules import RULES

# --- the words ------------------------------------------------------------------------------------------

FINDING_LABELS = {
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
    "AMBIGUOUS_SECTION_CODE": "Строке подходит несколько позиций сметы",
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
# The number of each rule in docs/RULES.md: a refusal, a contract and 1C name the rule by it.
RULE_IDS = {finding_type: rule.number for finding_type, rule in RULES.items()}

# What no rule could look at, by the kind the core gives it (NotChecked.kind).
GAPS_RU = {
    "NO_JOURNAL": (
        "Журнал КС-6а не передан: объёмы прошлых актов не учтены, повторное предъявление уже "
        "оплаченных работ не проверено."
    ),
    "NO_ACCEPTED_ACTS": (
        "Список принятых актов не передан: если акт с таким номером уже приняли, программа этого не увидит."
    ),
    "NO_ACT_NUMBER": (
        "В шапке акта нет номера, и программа взяла его из имени файла. Не принят ли этот акт раньше под "
        "своим номером, сверьте по реестру принятых актов."
    ),
    "ESTIMATE_TOTAL_APART": (
        "Итог сметы не равен сумме её позиций: в нём есть затраты вне позиций, индекс или коэффициент к "
        "итогу. Акт сверен с ценами позиций, как они стоят в смете."
    ),
    "NO_ACT_DATE": (
        "В акте нет даты, а объёма на все акты пакета не хватает. Акт без даты проверен после датированных, "
        "по номеру. С датой отказ может перейти к другому акту: уточните её до отказа."
    ),
    "FIGURE_NOT_READ": (
        "В смете есть числа, которых программа не знает: {names}. Если это коэффициент, индекс или надбавка, "
        "цены позиций взяты без них."
    ),
    "GRADE_NOT_STATED": (
        "Смета называет марку материала, а строка акта молчит о ней или о её показателе: «Бетон В25» при "
        "сметной В25 W8 F200. Сверьте марку по документам о качестве."
    ),
    "NO_ACT_TOTAL": "В акте нет «Итого» и «Всего по акту»: строки проверены, итог сверить не с чем.",
    "NO_VAT_ROW": "НДС в акте не выделен: начисление налога не проверено.",
    "NO_VAT_RATE": (
        "НДС в акте есть, а ставки нет ни в смете, ни в параметрах проверки: сумма налога не проверена. "
        "Ставку задаёт ключ --vat-rate."
    ),
    "NO_VAT_DAY": (
        "Нет даты акта или даты акта, который он исправляет: НДС проверен по ставке сметы, а ставка зависит "
        "от дня приёмки работ."
    ),
}

# journal_sha256 of a journal without a volume, as --no-prior-acts gives it or as an empty list of rows.
EMPTY_JOURNALS = frozenset(hashlib.sha256(empty).hexdigest() for empty in (b"{}", b"[]"))
# The news that nothing is wrong, by what the check knew of the acts paid before.
NO_FINDINGS_RU = {
    "journal": "Расхождений не найдено: акты совпадают со сметой и с объёмами, уже оплаченными по КС-6а.",
    "no acts": (
        "Расхождений не найдено: акты совпадают со сметой. Прошлых актов по объекту, как указал заказчик, "
        "не было."
    ),
    "unknown": (
        "Расхождений со сметой не найдено. Журнал КС-6а не передан, поэтому объёмы прошлых актов не учтены: "
        "повторное предъявление уже оплаченных работ не проверено."
    ),
}
# What the report is, in law: advice to the person who decides (the customer's authorized officer).
ADVICE_NOTE = (
    "Это вывод проверки, а не решение об оплате: решает уполномоченное лицо заказчика. "
    "Отказ принять работы оформляют мотивированным отказом (ст. 753 ГК РФ); "
    "за просрочку оплаты принятых работ договор или закон может предусматривать неустойку."
)
JOURNAL_DAY_NOTE = (
    "В журнале КС-6а уже есть все работы этих актов в том же или большем объёме, и без второго счёта они "
    "укладываются в смету. Проверьте, на какой день взят журнал: нужен день до начала этих работ. Если день "
    "верный, посмотрите, не оплачены ли они по прошлым актам."
)
SCOPE_NOTE = (
    "Отчёт сверяет акты со сметой и с журналом КС-6а по документам и арифметике. Выполнены ли работы на "
    "самом деле и нет ли скрытых дефектов, проверяет строительный контроль на объекте."
)
MADE_NOTE = "Отчёт собрала программа «Проверо.Строй» без обращений к нейросети и без отправки файлов в сеть."
MODEL_NOTE = (
    "Позицию для строки без шифра в смете предложила модель (модуль provero_ai, версия 0.2). "
    "Деньги по ней считают правила. Пока человек не подтвердил позицию, она не меняет ни вердикт, ни суммы."
)
UNSIGNED_NOTE = (
    "Файл подтверждений не подписан ключом заказчика: программа не может проверить, кто его составил. "
    "Задайте ключ (PROVERO_SIGNING_KEY), и программа примет только подписанный файл."
)
FORMATS_RU = {
    "gge": "XML по схеме Минстроя",
    "xml": "XML с ценами позиций",
    "table": "таблица Excel или CSV",
}
# Findings about a file the check could not read. Such a file has no number of its own: the finding names
# it by its kind, an act by its place in the package, ACT-2.
UNREAD_FILE = frozenset({"MALFORMED_XML", "MALFORMED_KS6A", "EMPTY_PACKAGE"})
UNREAD_DOCUMENTS = {"ESTIMATE": "Смета", "KS6A": "Журнал КС-6а", "PACKAGE": "Акты"}


def _finding_label_ru(ftype: str) -> str:
    return FINDING_LABELS.get(ftype, ftype)


def _moment(value: object | None) -> str:
    """19.12.2026 19:34 UTC: the moment of the check as a Russian reader writes it."""
    if value is None:
        return datetime.now(UTC).strftime("%d.%m.%Y %H:%M UTC")
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC)
    return moment.strftime("%d.%m.%Y %H:%M UTC")


def _some(values: Sequence[object], limit: int = 12) -> str:
    """«3, 5, 8» of a short list, «3, 5, 8 и ещё 20» of a long one."""
    named = ", ".join(str(value) for value in values[:limit])
    return f"{named} и ещё {len(values) - limit}" if len(values) > limit else named


# --- what the report tells --------------------------------------------------------------------------------


def _verdict_ru(report: dict[str, Any]) -> tuple[str, str]:
    """The verdict in words and its tone: ok, stop or doubt."""
    verdict = str(report["final_verdict"])
    if verdict == "VERIFIED":
        return "Оплату можно провести", "ok"
    if verdict == "ESCALATED_HITL":
        reasons = []
        if (report.get("policy") or {}).get("requires_hitl"):
            reasons.append(_above_the_limit(report))
        if not report["audit"].get("prior_volumes_known", False):
            reasons.append("журнал КС-6а не передан")
        return f"Нужна подпись контролёра: {'; '.join(reasons) or 'сумма выше лимита'}", "doubt"
    if verdict == "BLOCKED_OVERPAYMENT":
        return "Оплату остановить: найдены расхождения", "stop"
    if verdict == "BLOCKED_MALFORMED":
        return "Оплату остановить: файл не прочитан", "stop"
    if verdict.startswith("BLOCKED_SECURITY"):
        return "Оплату остановить: сработала защита", "stop"
    return f"Оплату остановить ({verdict})", "stop"


def _above_the_limit(report: dict[str, Any]) -> str:
    """«к оплате 5 229 853,45 ₽, а без подписи проходит до 5 000 000,00 ₽», when that is the reason."""
    asked = Decimal(report["audit"].get("most_to_pay_rub", "0"))
    limit = Decimal((report.get("inputs") or {}).get("approval_limit_rub") or "Infinity")
    if asked <= limit:
        return "сумма выше лимита"
    return f"к оплате {rub(asked)}, а без подписи проходит до {rub(limit)}"


def _paid_before(report: dict[str, Any]) -> str:
    """What the check knew of the acts paid before: a «journal», «no acts» — the customer states that
    there were none, and the journal is empty — or «unknown»."""
    if not report["audit"].get("prior_volumes_known", False):
        return "unknown"
    empty = (report.get("inputs") or {}).get("ks6a_sha256") in EMPTY_JOURNALS
    return "no acts" if empty else "journal"


def _unread(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The findings about files the check could not read: their lines were not compared with anything."""
    return [f for f in report["audit"].get("findings", []) if f["finding_type"] in UNREAD_FILE]


def _estimate_read(report: dict[str, Any]) -> bool:
    """False when the check stopped at the estimate, or at the journal, which it reads first."""
    return not any(f["act_id"] in {"ESTIMATE", "KS6A"} for f in _unread(report))


def _not_read(report: dict[str, Any]) -> Section | None:
    """Which files were not read and why. Without them there is nothing to compare, so this comes first."""
    rows: list[Text] = []
    for f in _unread(report):
        # «Некорректный XML сметы: почему»: the list names the file itself.
        what, _, reason = detail_ru(f["detail"]).partition(": ")
        place, why = str(f["act_id"]), f": {reason or what} ({RULE_IDS[f['finding_type']]})"
        if document := UNREAD_DOCUMENTS.get(place):
            rows.append(document + why)
        else:
            rows.append(("Акт ", Code(place), f", файл № {place.removeprefix('ACT-')} в списке актов{why}"))
    if not rows:
        return None
    sums = (
        "Суммы ниже относятся к прочитанным актам."
        if report["audit"].get("checked_acts")
        else "Ни один акт не проверен, поэтому сумм в отчёте нет."
    )
    return Section("Что не прочитано", [Items(rows), Paragraph(f"{sums} Исправьте файл и проверьте снова.")])


def _summary(report: dict[str, Any]) -> Section | None:
    audit = report["audit"]
    if not audit.get("checked_acts") and _unread(report):
        return None
    figures = [Figure("Предъявлено к оплате, без НДС", rub(audit["total_claimed_rub"]), main=True)]
    if "supported_rub" in audit:
        journal = _paid_before(report) == "journal"
        by = "подтверждают смета и журнал КС-6а" if journal else "подтверждает смета"
        # The reserve is part of it: until the grade is checked on the site, the line is owed in full.
        waits = Decimal(audit.get("estimated_material_risk_rub", "0")) > 0
        label = f"Из них {by}{', считая с резервом' if waits else ''}"
        figures.append(Figure(label, rub(audit["supported_rub"]), main=True))
    stopped = audit["total_overpayment_rub"]
    for label, amount, tone in (
        (
            "Переплата по расчёту: объём, цена, арифметика",
            audit.get("confirmed_overpayment_rub", stopped),
            "stop",
        ),
        (
            "Резерв: марка материала не та, оценка до проверки на объекте",
            audit.get("estimated_material_risk_rub", "0.00"),
            "doubt",
        ),
        ("Остановлено до устранения расхождений", stopped, "stop"),
    ):
        # Nothing found is no alarm: a zero stands in the plain colour.
        figures.append(Figure(label, rub(amount), tone if Decimal(str(amount)) > 0 else "", main=True))
    figures += [
        Figure("Проверено актов КС-2", f"{audit['acts_checked']}, без замечаний: {audit['acts_clean']}"),
    ]
    if audit.get("vat_rate_pct") is not None:
        rate = str(audit["vat_rate_pct"]).replace(".", ",")
        vat, gross = rub(audit["total_claimed_vat_rub"]), rub(audit["total_claimed_gross_rub"])
        figures.append(Figure(f"НДС {rate} % и итого с НДС", f"{vat} и {gross}"))
    figures.append(Figure("Время проверки", f"{audit['elapsed_ms']} мс".replace(".", ",")))
    blocks: list[Block] = [Summary(figures)]
    if day := _vat_day_note(report):
        blocks.append(Note(day))
    blocks.append(Paragraph(ADVICE_NOTE))
    return Section("Итог", blocks)


def _vat_day_note(report: dict[str, Any]) -> str | None:
    """A warning when the VAT rate was taken by the date of an act of 2025 and 1C gave no day of
    acceptance: works accepted from 1 January 2026 are taxed at 22 %, and a check before acceptance
    cannot read that day from the act (--accepted-on gives it)."""
    audit = report["audit"]
    if (report.get("inputs") or {}).get("accepted_on"):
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
        f"Ставка НДС взята по дате акта: {_some(early)} — 2025 года. Работы, принятые с 1 января "
        "2026 года, облагаются по ставке 22 %. Если заказчик примет акт в 2026 году, передайте день "
        "приёмки ключом --accepted-on, и программа пересчитает НДС."
    )


def _by_rule(findings: Iterable[dict[str, Any]]) -> list[tuple[Text, ...]]:
    """Findings grouped by rule, the largest sum first: a hundred lines of one kind are one decision
    about one sum, not a hundred alarms to click through."""
    groups: dict[str, tuple[int, Decimal]] = {}
    for f in findings:
        count, total = groups.get(f["finding_type"], (0, Decimal("0")))
        groups[f["finding_type"]] = (count + 1, total + Decimal(str(f["overpayment_rub"])))
    ranked = sorted(groups.items(), key=lambda group: (-group[1][1], RULE_IDS.get(group[0], "")))
    return [
        (RULE_IDS.get(ftype, ""), _finding_label_ru(ftype), str(count), rub(total))
        for ftype, (count, total) in ranked
    ]


def _findings(report: dict[str, Any]) -> Section | None:
    audit = report["audit"]
    findings = [f for f in audit.get("findings", []) if f["finding_type"] not in UNREAD_FILE]
    if not findings:
        if not _unread(report):
            return Section("Расхождения", [Note(NO_FINDINGS_RU[_paid_before(report)], "ok")])
        if not audit.get("checked_acts"):
            return None
        return Section("Расхождения", [Note("В прочитанных актах расхождений не найдено.", "ok")])
    rows: list[tuple[Text, ...]] = [
        (
            Code(f["act_id"]),
            str(f["line_no"] or "—"),
            Code(f["gge_code"]),
            f"{RULE_IDS.get(f['finding_type'], '')} {_finding_label_ru(f['finding_type'])}",
            rub(f["overpayment_rub"]),
            detail_ru(f["detail"]),
        )
        for f in findings
    ]
    return Section(
        "Расхождения",
        [
            *([Note(JOURNAL_DAY_NOTE)] if audit.get("ks6a_may_hold_the_acts") else []),
            Paragraph(
                "Сводка по правилам: одно решение на правило, а не на строку. Номер правила — в каталоге "
                "правил и в основаниях отказа."
            ),
            Table(
                "Сводка по правилам",
                (
                    Column("Правило"),
                    Column("Что не так"),
                    Column("Строк", "right"),
                    Column("Сумма", "right", "stop"),
                ),
                _by_rule(findings),
            ),
            Table(
                "Реестр расхождений",
                (
                    Column("Акт КС-2"),
                    Column("Строка", "center"),
                    Column("Код по смете"),
                    Column("Правило и что не так"),
                    Column("Сумма", "right", "stop"),
                    Column("Пояснение"),
                ),
                rows,
            ),
        ],
    )


def _not_checked(report: dict[str, Any]) -> Section | None:
    """What the documents left no rule to look at. A reader must not take silence for «checked»."""
    audit = report["audit"]
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for gap in audit.get("not_checked") or []:
        by_kind.setdefault(str(gap["kind"]), []).append(gap)
    rows: list[Text] = [(*_gap(kind, gaps), *_places(gaps)) for kind, gaps in by_kind.items()]
    # The journal of a building covers all its estimates, so a code this estimate does not have is no
    # reason to stop; a slip in a code looks the same, so a person reads the list.
    if before := (report.get("inputs") or {}).get("ks6a_before"):
        rows.append(
            f"Журнал КС-6а взят до {ru_day(before)}: сделанное в этот день и позже к прошлым объёмам не "
            "отнесено. Акты, принятые после этого дня, передавайте вместе с проверяемыми: без них программа "
            "этих объёмов не увидит."
        )
    if strangers := audit.get("ks6a_not_in_estimate") or []:
        rows.append(
            f"В журнале КС-6а есть шифры, которых нет в этой смете: {_some(strangers, 8)}. Их объёмы в "
            "проверку не вошли. Убедитесь, что это работы по другой смете, а не опечатка в шифре."
        )
    if not rows:
        return None
    intro = "Программа сверяет то, что записано в документах. Чего в них нет, проверьте сами:"
    return Section("Что осталось непроверенным", [Paragraph(intro), Items(rows)])


def _gap(kind: str, gaps: Sequence[dict[str, Any]], limit: int = 8) -> list[str]:
    """What a gap says, with the names of the figures it is about."""
    before, _, after = GAPS_RU.get(kind, kind).partition("{names}")
    names = list(dict.fromkeys(name for gap in gaps for name in gap.get("names") or ()))
    shown = [piece for name in names[:limit] for piece in (", ", Code(name))][1:]
    if len(names) > limit:
        shown.append(f" и ещё {len(names) - limit}")
    return [before, *shown, after]


def _places(gaps: Sequence[dict[str, Any]], limit: int = 8) -> list[str]:
    """« Акт 7, строки 3, 5; акт 8, строка 1.» The numbers of acts and lines a gap is about."""
    spans: list[str] = []
    for gap in [gap for gap in gaps if gap["act_id"]][:limit]:
        spans += ["; акт " if spans else " Акт ", Code(gap["act_id"])]
        if lines := gap["lines"]:
            spans.append(f", {'строка' if len(lines) == 1 else 'строки'} {_some(lines)}")
    if spans:
        spans.append(f" и ещё {len(gaps) - limit}." if len(gaps) > limit else ".")
    return spans


def _model(report: dict[str, Any]) -> Section | None:
    """Lines checked by a position a person confirmed, and proposals that still wait for a person."""
    matches = report.get("model_matches") or {}
    applied, pending = report["audit"].get("model_matches") or [], matches.get("pending") or []
    if not applied and not pending:
        return None
    blocks: list[Block] = [Paragraph(MODEL_NOTE)]
    if applied and not matches.get("signed"):
        blocks.append(Note(UNSIGNED_NOTE))
    if applied:
        confirmed = {
            (c.get("act_id"), c.get("line_no")): (
                f"{c.get('confirmed_by') or 'не указано'}, "
                f"{_moment(c['confirmed_at']) if c.get('confirmed_at') else 'не указано'}"
            )
            for c in matches.get("confirmations") or []
        }
        blocks += [
            Paragraph("Проверено по позиции, которую подтвердил человек:"),
            Table(
                "Подтверждённые позиции",
                (
                    Column("Акт"),
                    Column("Строка", "center"),
                    Column("Шифр в акте"),
                    Column("Подтверждённая позиция сметы"),
                    Column("Кто и когда подтвердил"),
                ),
                [
                    (
                        Code(m["act_id"]),
                        str(m["line_no"]),
                        Code(m["code"]),
                        (f"{m['estimate_name']} (", Code(m["estimate_key"]), ")"),
                        confirmed.get((m["act_id"], m["line_no"]), "не указано"),
                    )
                    for m in applied
                ],
            ),
        ]
    if pending:
        blocks += [
            Paragraph("Ждут подтверждения. До него их проверяют как строки, чей шифр не найден в смете:"),
            Table(
                "Предложения модели",
                (
                    Column("Акт"),
                    Column("Строка", "center"),
                    Column("Наименование в акте"),
                    Column("Что предлагает модель, сходство"),
                ),
                [
                    (Code(m["act_id"]), str(m["line_no"]), str(m["name"] or ""), _proposals(m.get("top")))
                    for m in pending
                ],
            ),
        ]
    return Section("Позиции, которые предложила модель", blocks)


def _proposals(top: Sequence[dict[str, Any]] | None) -> str:
    return "; ".join(
        f"{t.get('name') or '—'} ({str(t.get('score', '')).replace('.', ',')})" for t in (top or [])[:3]
    )


def _policy(report: dict[str, Any]) -> Section | None:
    policy = report.get("policy")
    if policy is None:
        return None
    refused = "нужна подпись контролёра" if policy.get("requires_hitl") else "оплата остановлена"
    decision = "оплата разрешена" if policy["allowed"] else refused
    rows: list[Text] = [
        (f"Решение: {decision} (", Code(policy["reason_code"]), ")"),
        f"Почему: {detail_ru(policy['detail'])}",
    ]
    return Section("Защита и лимиты", [Items(rows)])


def _documents(report: dict[str, Any]) -> Section | None:
    """The documents the verdict is about, by their checksums: it cannot be carried over to another act.

    The checksum of a file is the one any computer gives for it. A check that was not given files names
    the texts the core read."""
    audit, files = report["audit"], report.get("files") or []
    checked = audit.get("checked_acts") or []
    if not (checked or files):
        return None
    of_kind = {file["kind"]: file for file in files}
    acts = [file for file in files if file["kind"] == "act"]

    def row(title: Text, sha256: str, file: dict[str, str] | None, *about: str) -> tuple[Text, ...]:
        day, net, gross = about or ("", "", "")
        if not files:
            return title, day, net, gross, Code(sha256)
        name, seal = (Code(file["name"]), Code(file["sha256"])) if file else ("", "")
        return title, name, day, net, gross, seal

    rows = [row("Смета", audit["estimate_sha256"], of_kind.get("estimate"))]
    if journal := (report.get("inputs") or {}).get("ks6a_sha256"):
        none_paid = _paid_before(report) == "no acts"
        title = "Журнал КС-6а: прошлых актов не было" if none_paid else "Журнал КС-6а"
        before = (report.get("inputs") or {}).get("ks6a_before")
        read_to = f"до {ru_day(before)}" if before else ""
        rows.append(row(title, journal, of_kind.get("journal"), read_to, "", ""))
    for act in checked:
        file = next((file for file in acts if file["text_sha256"] == act["sha256"]), None)
        if file is not None:
            acts.remove(file)
        gross = rub(act["gross_rub"]) if act["gross_rub"] else "—"
        about = ru_day(act["act_date"]), rub(act["claimed_rub"]), gross
        rows.append(row(("Акт ", Code(act["act_id"])), act["sha256"], file, *about))
    rows += [row("Акт не проверен", "", file) for file in acts]

    title = "Проверенные документы"
    named = [Column("Документ"), *([Column("Файл")] if files else []), Column("Дата")]
    sealed = Column("Контрольная сумма файла, SHA-256" if files else "Контрольная сумма SHA-256")
    columns = (*named, Column("Без НДС", "right"), Column("С НДС", "right"), sealed)
    if not files:
        return Section(title, [Table(title, columns, rows)])
    how: Text = (
        "Контрольная сумма подтверждает, что проверили именно этот файл. Её посчитает любой компьютер: "
        "в Windows ",
        Code("certutil -hashfile файл SHA256"),
        ", в Linux ",
        Code("sha256sum файл"),
        ".",
    )
    return Section(title, [Table(title, columns, rows), Paragraph(how)])


def _proof(report: dict[str, Any], protocol: dict[str, Any] | None) -> Section:
    evidence = report["evidence"]
    rows: list[Text] = [
        ("Правило проверки: ", Code(report["contract_id"])),
        ("Хеш записи в журнале проверок, SHA-256: ", Code(evidence["entry_hash"])),
        (
            "Корень дерева Меркла по RFC 6962: ",
            Code(evidence["merkle_root"]),
            f", записей в журнале: {evidence['tree_size']}",
        ),
    ]
    if core := (report.get("inputs") or {}).get("core_sha256"):
        rows.append(("Код ядра, которым проверяли, SHA-256: ", Code(core)))
    if protocol is not None:
        sealed = (
            "защищён кодом HMAC-SHA256 (это не электронная подпись)"
            if "ПодписьHMACSHA256" in protocol
            else "без кода HMAC, только SHA-256"
        )
        rows += [
            (
                "Протокол для 1С: ",
                Code(protocol["ФорматОбмена"]),
                ", номер ",
                Code(protocol["ИдентификаторПротокола"]),
            ),
            (
                "Статус в 1С: ",
                Code(protocol["СтатусВерификации"]),
                f", запрет оплаты: {'да' if protocol['ЗапретОплаты'] else 'нет'}, {sealed}",
            ),
            (
                "Контрольная сумма протокола, SHA-256: ",
                Code(protocol["КонтрольнаяСуммаПротоколаSHA256"]),
                ". Решение по отчёту подписывает уполномоченное лицо своей электронной подписью: подпись "
                "относится к этому протоколу",
            ),
        ]
    return Section("Как проверить, что отчёт не меняли", [Items(rows)])


@exact
def report_page(
    report: dict[str, Any], protocol: dict[str, Any] | None = None, *, generated_at_utc: str | None = None
) -> Page:
    """What the report tells, block by block. The two formats below write all of it out; the demo page of
    the site lays the same blocks out in its own look."""
    audit = report["audit"]
    label, tone = _verdict_ru(report)
    estimate = str(audit.get("estimate_format", "gge"))
    read = _estimate_read(report)
    made = f"{_moment(generated_at_utc)} · обращений к нейросети: {audit['llm_calls']}"
    sections = (
        _not_read(report),
        _summary(report),
        _policy(report),
        _findings(report),
        _not_checked(report),
        _model(report),
        _documents(report),
        _proof(report, protocol),
    )
    return Page(
        title="Проверка актов КС-2 перед оплатой",
        object_id=str(audit["object_id"]) if read else "",
        label=label,
        tone=tone,
        verdict=str(report["final_verdict"]),
        about=f"Формат сметы: {FORMATS_RU.get(estimate, estimate)} · сформирован {made}"
        if read
        else f"Сформирован {made}",
        sections=[section for section in sections if section is not None],
        closing=[SCOPE_NOTE, MADE_NOTE],
    )


@exact
def render_shadow_audit_markdown(
    kernel_report: dict[str, Any],
    protocol_1c: dict[str, Any] | None = None,
    *,
    generated_at_utc: str | None = None,
) -> str:
    """The report as GitHub-flavoured Markdown."""
    return Markdown().page(report_page(kernel_report, protocol_1c, generated_at_utc=generated_at_utc))


@exact
def render_shadow_audit_html(
    kernel_report: dict[str, Any],
    protocol_1c: dict[str, Any] | None = None,
    *,
    generated_at_utc: str | None = None,
) -> str:
    """The same report as a standalone printable HTML page."""
    return Html().page(report_page(kernel_report, protocol_1c, generated_at_utc=generated_at_utc))
