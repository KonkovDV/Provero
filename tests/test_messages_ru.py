"""Russian wording of findings in the CFO report and the 1C protocol (provero/messages_ru.py)."""

from __future__ import annotations

import argparse
import ast
import json
import random
import re
from collections.abc import Iterator, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

import provero.gge_parser as gge_parser
import reliability_lab.runner as lab
from provero.camel_guard import AutonomyLevel
from provero.cli import arguments
from provero.kernel import ProveroKernel
from provero.messages_ru import NOTARY_RU, detail_ru, printable
from provero.onec_bridge import to_1c_protocol
from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown
from provero.wdl import VerificationLevel, WDLContract

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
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
        gge_xml=(EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8"),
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
            "Некорректный XML акта КС-2: акт KS2-7-NEG, строка 1, объём меньше нуля (-100)",
        ),
        (
            "Invalid KS-2 XML: unclosed token: line 1, column 23",
            "Некорректный XML акта КС-2: ошибка синтаксиса XML (незакрытый тег): строка 1, позиция 23",
        ),
        (
            "Amount 6000000 RUB exceeds hard ruin boundary 5000000 RUB; mandatory human sign-off required.",
            "сумма 6 000 000 ₽ выше лимита 5 000 000 ₽: платёж подписывает ответственное лицо",
        ),
    ],
)
def test_detail_ru_rewrites_known_templates(english: str, russian: str) -> None:
    assert detail_ru(english) == russian


# Functions whose errors a customer's file or option never causes: a programmer who calls the library
# reads them. Everything else the program can refuse with must have its Russian words.
FOR_A_PROGRAMMER = {
    "__init__.py": {"__getattr__"},
    "camel_guard.py": {"__init__", "trusted", "issue_trusted"},
    "evidence_ledger.py": {"append", "inclusion_proof", "compact_inclusion_proof", "consistency_proof"},
    "onec_bridge.py": {"to_1c_protocol"},
    "strict_json.py": {"_utf16_sort_key", "_jcs_escape_string", "_jcs_number", "_emit"},
    "strict_xml.py": {"field_map"},
    "wdl.py": {"validate", "from_dict"},
}
# What stands in the braces of a message, where a plain number would not fit its words.
IN_BRACES = {
    "act_table.py": {"where": "KS-2 table акт.csv, row 7", "what": "unit price"},
    "anonymizer.py": {
        "_unlike(before, after)": "DOUBLE_BILLING in act 1, line 2; ACT_TOTAL_MISMATCH in act 3, line 0"
    },
    "audit.py": {"exc": "not well-formed (invalid token): line 1, column 0"},
    "cli.py": {"option": "--report-html", "other": "--ks6a"},
    "estimate_table.py": {
        "where": "Estimate table смета.csv, row 7",
        "table.where(i)": "Estimate table смета.csv, row 7",
        "_COLUMNS[kind][1]": "cost",
    },
    "journal_table.py": {
        "act.works_since": "2025-09-01",
        "begun": "2025-09-01",
        "doubt": "'Кол-во' is 1000 and the other columns come to 200: name what it is of",
        "where": "KS-6a journal журнал.csv, row 7",
    },
    "journal_volumes.py": {
        "apart": "'Кол-во' is 1000 and the other columns come to 200",
        "self.day": "2025-09-01",
    },
    "lot.py": {
        "rates.day": "2026-12-23",
        "registered": "2026-12-22",
        "earliest": "2026-12-24",
        "answer.violations[0]": "Position 7 of the list is damaged",
    },
    "strict_json.py": {"exc": "Expecting value: line 1 column 1 (char 0)"},
    "tabular_io.py": {"what": "a PDF", "wanted": "JSON"},
}


def _raised(node: ast.AST, samples: Mapping[str, str], function: str = "") -> Iterator[tuple[str, str]]:
    """Every message raised under a node with samples in its braces, and the function it is raised in."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        function = node.name
    if isinstance(node, ast.Call) and getattr(node.func, "id", "").endswith("Error") and node.args:
        text = node.args[0]
        message = _filled(text, samples)
        if " " in message:
            yield function, message
    for child in ast.iter_child_nodes(node):
        yield from _raised(child, samples, function)


def _filled(text: ast.AST, samples: Mapping[str, str]) -> str:
    """The text a string of the code gives with samples in its braces."""
    message = ""
    for part in text.values if isinstance(text, ast.JoinedStr) else [text]:
        if isinstance(part, ast.FormattedValue):
            sample = samples.get(ast.unparse(part.value), "7")
            message += repr(sample) if part.conversion == ord("r") else sample
        elif isinstance(part, ast.Constant) and isinstance(part.value, str):
            message += part.value
    return message


def _in_english_still(message: str) -> bool:
    """Whether the Russian wording of a message is the message itself or keeps two English words together.
    Names of fields, options and formats stay as they are written: refActId, --price-scale, <Line>."""
    russian = detail_ru(message)
    plain = re.sub(r"«[^»]*»|--[a-z-]+|<\w+>|python -c .+|PROVERO_SIGNING_KEY", "", russian)
    return russian == message or re.search(r"[a-z]{2,} [a-z]{2,}", plain) is not None


def test_every_refusal_of_the_program_has_russian_words() -> None:
    # A message without a rule goes to the accountant in English: found by hand, one at a time, before.
    unread, raised = [], 0
    for path in sorted((ROOT / "provero").glob("*.py")):
        tree, samples = ast.parse(path.read_text(encoding="utf-8")), IN_BRACES.get(path.name, {})
        for function, message in _raised(tree, samples):
            if function in FOR_A_PROGRAMMER.get(path.name, ()):
                continue
            raised += 1
            if _in_english_still(message):
                unread.append(f"{path.name}, {function}: {message} -> {detail_ru(message)}")
    assert not unread, "\n".join(unread)
    assert raised > 100


def test_every_command_explains_itself_in_russian() -> None:
    # A percent sign of a help text is a format for argparse. Left as it is, it breaks `--help`, and on
    # Python 3.14 the whole command line.
    parser = arguments()
    commands = next(a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert len(commands) == 7
    for name, command in {"provero": parser, **commands}.items():
        assert "Показать эту справку и выйти" in command.format_help(), name
        unsaid = [a.dest for a in command._actions if not re.search("[а-яё]{3}", a.help or "")]
        assert unsaid in ([], ["command"]), name


# Values of the notary's braces that are neither «7» nor a text in quotes, which every «_written» gives.
IN_BRACES_OF_THE_NOTARY = {
    "exc": "Malformed JSON input: Expecting ':' delimiter: line 1 column 5 (char 4)",
    "', '.join((_written(amount) for amount in stated))": "'100.00', nothing, 22.5",
    "stated": "'99.00'",
    "again": "[2, 3]",
    "_written(stopped)": "a list or an object",
    "_written(calls)": "true",
    "facts['ДатаКурсов']": "2026-12-22",
    "lot['Список']['ДатаРегистрации']": "2026-12-18",
    "day": "2026-12-22",
}


def test_every_word_of_the_notary_is_said_in_russian() -> None:
    # verify-protocol and verify-lot are read by a person who decides whether to pay.
    tree = ast.parse((ROOT / "provero" / "notary.py").read_text(encoding="utf-8"))
    texts = [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr)]
    pieces = {id(piece) for text in texts for piece in ast.walk(text) if piece is not text}
    about_the_code = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}  # docstrings
    samples = {
        ast.unparse(call): "'вчера'"
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "_written"
    } | IN_BRACES_OF_THE_NOTARY
    said = {
        _filled(node, samples)
        for node in ast.walk(tree)
        if isinstance(node, (ast.JoinedStr, ast.Constant)) and id(node) not in pieces | about_the_code
    }
    of_words = {text for text in said if re.search(r"[a-z]{2,} [a-z]{2,}", text)} - {"a list or an object"}
    unread = sorted(f"{text} -> {detail_ru(text)}" for text in of_words if _in_english_still(text))
    assert not unread, "\n".join(unread)
    assert len(of_words) > 45


def test_every_answer_of_the_notary_has_its_verdict_in_russian() -> None:
    source = (ROOT / "provero" / "notary.py").read_text(encoding="utf-8")
    codes = set(re.findall(r'"(NOTARY_[A-Z_]+)"', source))
    assert codes == set(NOTARY_RU) and len(codes) == 9


@pytest.mark.parametrize(
    ("english", "russian"),
    [
        (
            "KS-2 table акт.csv does not state the unit price: 'Цена с НДС' is with VAT, "
            "'Цена, тыс. руб.' is not in roubles",
            "акт.csv: в акте нет нужной графы. Программе нужны количество, цена и стоимость работ по договору: "
            "в рублях, без НДС, не в базисных ценах и не нарастающим итогом («Цена с НДС» с НДС, "
            "«Цена, тыс. руб.» не в рублях)",
        ),
        (
            "KS-6a journal журнал.xlsx has several columns for the volume done: 'Кол-во', 'Объём работ'",
            "журнал.xlsx: подходят сразу несколько граф («Кол-во», «Объём работ»). Оставьте одну",
        ),
        (
            "Evidence ledger /дата/журнал.jsonl fails its own check: Payload tampered at index 3 (hash mismatch)",
            "Журнал проверок /дата/журнал.jsonl не проходит собственную проверку (запись 3 изменена). Новую "
            "запись программа в него не добавит: восстановите журнал из копии",
        ),
        ("Missing field 'inn'", "в файле нет поля «inn»"),
        (
            "The copy would not get the answer of the original: DOUBLE_BILLING in act 1, line 2; "
            "UNKNOWN_CODE in act 1, line 2; ACT_TOTAL_MISMATCH in act 3, line 0; NO_JOURNAL in act None, line ",
            "копия получила бы не тот ответ, что оригинал (акт 1, строка 2; акт 3; журнал и смета). Файлы не "
            "записаны. Повторите без --salt или с другим --price-scale",
        ),
        # The figures of the documents are named as a person names them.
        ("Missing decimal value for КС-2/14:3.unitPrice", "акт КС-2/14, строка 3, цена: число не указано"),
        ("Invalid decimal value for 7:2.total: '12 т'", "акт 7, строка 2, сумма: вместо числа стоит «12 т»"),
        ("Non-finite decimal value for 7.vatTotal: 'NaN'", "акт 7, НДС: вместо числа стоит «NaN»"),
        (
            "Value out of range for 7.actTotalWithVat: '1E+30'",
            "акт 7, всего с НДС больше десяти триллионов («1E+30»)",
        ),
        (
            "Value out of range for ГЭСН06-01.Totals.Current: 5.00 / 1E-20",
            "позиция сметы ГЭСН06-01, стоимость больше десяти триллионов (5.00 / 1E-20)",
        ),
        ("More than 40 digits in ГЭСН06-01.PerUnit.Current", "позиция сметы ГЭСН06-01, цена длиннее 40 цифр"),
        ("Negative value disallowed for ks6a:4.qty: -1", "журнал КС-6а, строка 4, объём меньше нуля (-1)"),
        ("Negative value disallowed for ks6a.1::Г-10: -1", "журнал КС-6а, 1::Г-10, объём меньше нуля (-1)"),
        (
            "Price index must be strictly positive for priceIndex, got 0",
            "индекс сметы priceIndex не больше нуля (0)",
        ),
        ("Missing decimal value for vatRate", "ставка НДС в смете: число не указано"),
        ("Invalid decimal value for USD Value: 'курс'", "курс USD: вместо числа стоит «курс»"),
        ("Negative value disallowed for --loss-limit: -5", "--loss-limit меньше нуля (-5)"),
        (
            "Invalid KS-2 XML: XML declaration not well-formed: line 1, column 35",
            "Некорректный XML акта КС-2: ошибка синтаксиса XML (первая строка с версией и кодировкой записана "
            "неверно): строка 1, позиция 35",
        ),
        (
            # A protocol or a lot cut off half-way: the most ordinary damage of a file.
            "Strict I-JSON check failed: Malformed JSON input: Expecting ':' delimiter: line 1 column 5 (char 4)",
            "файл JSON повреждён: пропущено двоеточие, строка 1, позиция 5",
        ),
        (
            "Invalid \\escape: line 1 column 10 (char 9)",
            "после обратной черты стоит не тот знак, строка 1, позиция 10",
        ),
        (
            "Model matches file: confirmed position 0 is not in the estimate",
            "Файл сопоставлений модели: подтверждённой позиции 0 нет в смете",
        ),
        (
            "Invalid date of --accepted-on: '31 января'",
            "--accepted-on: дата «31 января» не читается, нужен вид 31.01.2026 или 2026-01-31",
        ),
        (
            "Value out of range for KS-6a quantity of 'ГЭСН06': '1E20'",
            "в журнале КС-6а объём для «ГЭСН06» больше десяти триллионов: «1E20»",
        ),
    ],
)
def test_a_refusal_of_a_file_says_what_to_do_with_it(english: str, russian: str) -> None:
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
            "Storno adjustment -5 м3 (ref 8) has nothing to be held against: no KS-6a journal was given",
            "Сторно -5 м³ к акту 8: передайте журнал КС-6а, по нему видно, сколько было принято",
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
