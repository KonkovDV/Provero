"""The table «Что программа находит» of the README is what the program answers.

Every row but the first two is the clean act of the examples with one thing changed, the way a
contractor would change it; the first two are the demo act. The program checks each act, and the
sum the README quotes has to be the sum of the finding it names.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from provero.cli import main as cli_main

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
TOTAL = Decimal("4286764.90")
VAT = Decimal("0.22")


def _rub(value: Decimal) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")


def _act(replace: dict[str, str], added: str = "0") -> str:
    """The act of the examples with the given words changed and its totals brought in line."""
    text = (EXAMPLES / "ks2_unified_form.csv").read_text(encoding="utf-8-sig")
    total = TOTAL + Decimal(added)
    vat = (total * VAT).quantize(Decimal("0.01"))
    totals = {
        f";;Итого;;;;;{_rub(TOTAL)}": f";;Итого;;;;;{_rub(total)}",
        ";;НДС 22%;;;;;943 088,28": f";;НДС 22%;;;;;{_rub(vat)}",
        ";;Всего с НДС;;;;;5 229 853,18": f";;Всего с НДС;;;;;{_rub(total + vat)}",
    }
    for old, new in (replace | totals).items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


SECTION_2 = "Раздел 2. Типовой этаж;;;;;;;"
CLADDING = "2а;3;Облицовка стен плиткой;ГЭСН 15-01-019-05;м2;100;1 850,00;185 000,00"
MADE_ACTS = {
    "Завышенная цена": (
        _act({"м3;200;4 100,00;820 000,00": "м3;200;4 250,00;850 000,00"}, "30000"),
        "PRICE_OVERCHARGE",
    ),
    "Ошибка в строке": (_act({"1 711 764,90": "1 811 764,90"}, "100000"), "ARITHMETIC_MISMATCH"),
    "Чужая ставка НДС": (
        _act({"7;31.01.2026;01.01.2026;31.01.2026;": "7;31.12.2025;01.12.2025;31.12.2025;"}),
        "VAT_MISMATCH",
    ),
    "Работа вне сметы": (_act({SECTION_2: f"{CLADDING}\n{SECTION_2}"}, "185000"), "UNKNOWN_CODE"),
    "Повторный акт": (_act({}), "DUPLICATE_ACT_ID"),
}


def _findings(capsys: pytest.CaptureFixture[str], *args: str) -> list[tuple[str, str]]:
    assert cli_main(["audit", *args, "--format", "1c-json"]) == 2
    protocol = json.loads(capsys.readouterr().out)
    assert protocol["ЗапретОплаты"] is True
    return [(row["ТипНарушения"], row["СуммаПереплатыРуб"]) for row in protocol["СтрокиРасхождений"]]


def test_the_readme_table_shows_the_answers_of_this_program(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    table = readme[readme.index("## Что программа находит") : readme.index("## Жребий:")]
    rows = dict(re.findall(r"^\| ([А-Я][^|]+) \| [^|]+ \| ([^|]+) \|$", table, re.MULTILINE))
    rows.pop("Что не так")
    assert set(rows) == {"Объём сверх сметы", "Другая марка", *MADE_ACTS}

    demo = dict(
        _findings(
            capsys,
            *("--gge", str(EXAMPLES / "demo_estimate.gge")),
            *("--ks2", str(EXAMPLES / "ks2_07_overpayment.xml")),
            *("--ks6a", str(EXAMPLES / "ks6a_prior.json")),
        )
    )
    answers = {
        "Объём сверх сметы": demo["DOUBLE_BILLING"],
        "Другая марка": demo["MATERIAL_SUBSTITUTION"],
    }
    for name, (text, kind) in MADE_ACTS.items():
        act = tmp_path / "act.csv"
        act.write_text(text, encoding="utf-8")
        accepted = ["--known-acts", "7"] if name == "Повторный акт" else []
        estimate = str(EXAMPLES / "simple_estimate_sections.xml")
        found = _findings(capsys, "--gge", estimate, "--ks2", str(act), "--no-prior-acts", *accepted)
        assert [row[0] for row in found] == [kind], name
        answers[name] = found[0][1]

    assert rows.pop("Повторный акт") == "оплату остановить"
    assert answers.pop("Повторный акт") == "0.00"
    for name, answer in answers.items():
        assert rows[name].startswith(f"{_rub(Decimal(answer))} ₽"), (name, answer, rows[name])
