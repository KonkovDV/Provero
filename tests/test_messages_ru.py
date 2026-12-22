"""Russian wording of findings in the CFO report and the 1C protocol (provero/messages_ru.py)."""

from __future__ import annotations

import json
import random
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import provero.gge_parser as gge_parser
import reliability_lab.runner as lab
from provero.camel_guard import AutonomyLevel
from provero.kernel import ProveroKernel
from provero.messages_ru import detail_ru, printable
from provero.onec_bridge import to_1c_protocol
from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown
from provero.wdl import VerificationLevel, WDLContract

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
# English words of the kernel templates: none of them may reach a Russian reader.
ENGLISH = re.compile(
    r"\b(?:billed|exceeds|approved|estimate|Cumulative|Storno|Declared|Invalid|substituted|"
    r"Duplicate|detected|blocked|references|Claimed|Incompatible|Negative|disallowed|"
    r"Disallowed|unclosed|token|column|line|refused|untrusted|authorized|Amount)\b"
)


def _demo_report() -> dict[str, Any]:
    """The demo package of the README: 1 365 000 ₽ double billing and 485 000,06 ₽ grade risk."""
    contract = WDLContract(
        contract_id="urn:provero:construction:ks2-audit:v1",
        intent="Deterministic KS-2 verification against Minstroy .gge",
        executor_id="contractor_submission_intake",
        verifier_id="provero_deterministic_verifier_v1",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    kernel = ProveroKernel(autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE)
    prior = json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8"))
    return kernel.run_construction_audit(
        contract,
        gge_xml=(EXAMPLES / "moscow_minstroy_rim_301.gge.xml").read_text(encoding="utf-8"),
        ks2_acts_xml=[(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={code: Decimal(str(qty)) for code, qty in prior.items()},
    )


@pytest.mark.parametrize(
    ("english", "russian"),
    [
        (
            "Cumulative billed 952 м3 exceeds approved estimate limit 659 м3 by +293",
            "Накопленный объём 952 м³ превышает лимит сметы 659 м³ на 293 м³",
        ),
        (
            "Cumulative billed 7 100 м3 exceeds approved estimate limit 6 100 м3 by +1",
            "Накопленный объём 7 × 100 м³ превышает лимит сметы 6 × 100 м³ на 1 × 100 м³",
        ),
        (
            "Material grade substituted: billed 'A400' vs approved .gge 'A500C' (estimated 15% risk reserve)",
            "Марка материала не совпадает со сметой: в акте «A400», в смете «A500C» (резерв риска — 15 % стоимости строки, оценка)",
        ),
        (
            "Scaled unit price 4620.00 / 100 м3 exceeds approved estimate 3276.00 / 100 м3",
            "Цена за единицу после пересчёта единиц 4620,00 ₽ за 100 м³ выше сметной 3276,00 ₽ за 100 м³",
        ),
        (
            "Declared VAT 999999.00 RUB != expected 82000.00 RUB at 22%",
            "НДС в акте 999 999,00 ₽ не равен расчётному 82 000,00 ₽ по ставке 22 %",
        ),
        (
            "Invalid KS-2 XML: Negative value disallowed for KS2-7-NEG:1.qty: -100",
            "Некорректный XML акта КС-2: отрицательное значение недопустимо: KS2-7-NEG:1.qty = -100",
        ),
        (
            "Invalid KS-2 XML: unclosed token: line 1, column 23",
            "Некорректный XML акта КС-2: ошибка синтаксиса XML (незакрытый тег): строка 1, позиция 23",
        ),
        (
            "Amount 6000000 RUB exceeds hard ruin boundary 5000000 RUB; mandatory human sign-off required.",
            "Сумма 6 000 000 ₽ выше жёсткого лимита 5 000 000 ₽: обязательна подпись ответственного лица",
        ),
    ],
)
def test_detail_ru_rewrites_known_templates(english: str, russian: str) -> None:
    assert detail_ru(english) == russian


def test_detail_ru_keeps_unknown_text() -> None:
    assert detail_ru("Новая находка без шаблона 42") == "Новая находка без шаблона 42"


@pytest.mark.parametrize(
    ("english", "russian"),
    [
        # A number of a document is a name, not a figure: «000123456» is not a hundred thousand.
        (
            "Duplicate actId '000123456' detected in package (replay blocked)",
            "Акт «000123456» повторяется в пакете: повторная подача заблокирована",
        ),
        (
            "Material grade substituted: billed '10705' vs approved .gge '10706.5' (estimated 12.5% risk reserve)",
            "Марка материала не совпадает со сметой: в акте «10705», в смете «10706.5» (резерв риска — 12,5 % "
            "стоимости строки, оценка)",
        ),
        (
            "Storno KS-2 act 12345 requires non-empty refActId attribute",
            "сторно-акт КС-2 12345 должен ссылаться на исходный акт (refActId)",
        ),
        # Negative figures and long ones are written like any other.
        (
            "Storno adjustment -12500.5 м3 (ref 7) exceeds previously billed cumulative 0 м3",
            "Сторно -12 500,5 м³ к акту 7 больше ранее предъявленного объёма 0 м³",
        ),
        (
            f"Claimed total {'9' * 5000}.00 != qty*price 1.00",
            f"Сумма строки {'99' + ' 999' * 1666},00 ₽ не равна произведению объёма на цену 1,00 ₽",
        ),
        # A position without a unit.
        (
            "Cumulative billed 3  exceeds approved estimate limit 2  by +1",
            "Накопленный объём 3 превышает лимит сметы 2 на 1",
        ),
        # Volumes of the journal, each with a unit of its own.
        (
            "KS-6a volume 12000.5 м3, 3 × 100 м3 of work code 'Г-10705' matches no estimate position of that "
            "code (1::Г-10705, 10706::Г-10705)",
            "В журнале КС-6а объём 12 000,5 м³, 3 × 100 м³ по шифру «Г-10705» не относится ни к одной позиции "
            "сметы с этим шифром (1::Г-10705, 10706::Г-10705): прошлый объём не учесть, повторное предъявление "
            "не проверить. Нужен журнал по разделам и номерам позиций сметы",
        ),
    ],
)
def test_only_figures_are_written_as_figures(english: str, russian: str) -> None:
    assert detail_ru(english) == russian


def test_a_quote_of_a_document_is_itself_and_what_cannot_be_seen_is_named() -> None:
    for code, shown in (
        ("О'Генри", "О'Генри"),
        ("a'b\"c", "a'b\"c"),
        ("диск\\папка", "диск\\папка"),
        ("ГЭСН\u200b06", "ГЭСН\\u200b06"),
        ("А\u202e001", "А\\u202e001"),
    ):
        text = detail_ru(f"Work code {code!r} is absent from approved estimate")
        assert text == f"Кода работ «{shown}» нет в утверждённой смете"
    # A number that is not in quotes gets the same care, and a text no rule knows.
    assert detail_ru("KS-2 act 7\u202e\x1b[2J contains zero <Line> entries") == (
        "в акте КС-2 7\\u202e\\u001b[2J нет ни одной строки <Line>"
    )
    assert printable("один\nдва\u00a0три\u00adчетыре\U000e0041") == "один два тричетыре\\U000e0041"


def test_every_finding_of_the_reliability_lab_reads_in_russian(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each finding the lab's 600 construction cases produce has a Russian wording, numbers kept."""
    details: list[str] = []
    audit = gge_parser.audit_construction_package

    def spy(*args: Any, **kwargs: Any) -> gge_parser.ConstructionAuditResult:
        result = audit(*args, **kwargs)
        details.extend(f.detail for f in result.findings)
        return result

    monkeypatch.setattr(lab, "audit_construction_package", spy)
    lab.run_construction_suite(random.Random(20261218))
    assert len(details) > 100
    for detail in details:
        russian = detail_ru(detail)
        assert russian != detail, detail
        assert not ENGLISH.search(russian), russian
        # Russian figures carry a decimal comma and thousands spaces; read them back to compare values.
        figures = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", russian).replace(",", ".")
        # A digit inside a word (м3, KS2) is part of a unit or a code, not a figure.
        for number in re.findall(r"(?<!\w)\d+(?:\.\d+)?", detail):
            assert number in figures, (detail, russian)


def test_cfo_report_and_1c_protocol_explain_findings_in_russian() -> None:
    report = _demo_report()
    markdown = render_shadow_audit_markdown(report)
    html = render_shadow_audit_html(report)
    protocol = to_1c_protocol(report, signing_key=b"test-key", require_hmac=True)
    assert "Накопленный объём 1560 м³ превышает лимит сметы 1140 м³ на 420 м³" in markdown
    assert "Марка материала не совпадает со сметой: в акте «A400», в смете «A500C»" in html.replace(
        "&laquo;", "«"
    ).replace("&raquo;", "»")
    reasons = [row["Обоснование"] for row in protocol["СтрокиРасхождений"]]
    assert reasons and all(not ENGLISH.search(reason) for reason in reasons), reasons
    assert not ENGLISH.search(markdown.split("## 2.", 1)[1].split("## 3.", 1)[0])
