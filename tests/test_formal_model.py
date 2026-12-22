"""docs/FORMAL_MODEL.md speaks of this code: the tests, the functions and the tolerances it names exist.

A model written once and left alone soon describes another program. Whether its theorems hold is for
the reliability lab; here only that the text and the code are still about one thing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from provero import figures
from provero.report_generator import GAPS_RU
from provero.rules import RULES, VAT_22_FROM
from reliability_lab import mutation, oracle, properties

ROOT = Path(__file__).resolve().parents[1]
MODEL = (ROOT / "docs" / "FORMAL_MODEL.md").read_text(encoding="utf-8")
CATALOGUE = (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8")


def test_every_test_and_function_the_model_names_exists() -> None:
    tests = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "tests").glob("test_*.py")))
    defined = set(re.findall(r"^def (test_\w+)\(", tests, re.MULTILINE))
    named = set(re.findall(r"`(test_\w+)`", MODEL))
    assert len(named) >= 7 and named <= defined, named - defined
    checks = set(re.findall(r"`(\w+_violations|disagreements)`", MODEL))
    assert len(checks) >= 4
    assert all(hasattr(properties, name) or hasattr(oracle, name) for name in checks)
    assert mutation.EQUIVALENT  # the list the model points to
    paths = re.findall(r"`((?:provero|reliability_lab|tests)/[\w./]+)`", MODEL)
    assert paths and all((ROOT / path).is_file() for path in paths)


def test_the_theorems_are_all_checked_in_the_table() -> None:
    stated = [int(n) for n in re.findall(r"^### Теорема (\d+)\.", MODEL, re.MULTILINE)]
    assert stated == list(range(1, len(stated) + 1))
    table = MODEL[MODEL.index("## 9.") : MODEL.index("## 10.")]
    checked: set[int] = set()
    for first, last in re.findall(r"^\| Теорем[аы] (\d+)(?:–(\d+))? \|", table, re.MULTILINE):
        checked |= set(range(int(first), int(last or first) + 1))
    assert checked == set(stated)
    # Every rule that looks at a line or an act has its formula; the rest are about files and numbers.
    formulas = MODEL[MODEL.index("## 2.") : MODEL.index("## 8.")]
    left_out = {rule.number for rule in RULES.values()} - set(re.findall(r"R-\d\d", formulas))
    assert left_out == {"R-11", "R-12", "R-16", "R-17", "R-18"}


def test_the_tolerances_of_the_model_are_those_of_the_code() -> None:
    assert str(figures.LINE_ARITHMETIC_TOLERANCE_RUB) == "0.02" and "больше 0,02 ₽ |" in MODEL
    assert str(figures.PRICE_ROUNDING_RUB) == "0.01" and "> 0,01 × (a + e)" in MODEL
    assert str(figures.HALF_KOPECK) == "0.005" and "0,005 ₽ × число строк" in MODEL
    assert str(figures.ACT_DRIFT_TOLERANCE_RUB) == "1.00" and "больше 1 ₽ по модулю" in MODEL
    assert str(figures.VAT_TOLERANCE_RUB) == "1.00" and "/ 100) больше чем на 1 ₽" in MODEL
    assert VAT_22_FROM.isoformat() == "2026-01-01" and "22 % с 1 января 2026 года" in MODEL
    assert f"в своём контексте из {figures.PRECISION} десятичных знаков" in MODEL
    assert figures.MAX_FIGURE == 10**13 and "меньше 10¹³" in MODEL
    assert figures.MAX_DIGITS == 40 and "не младше 10⁻⁴⁰" in MODEL


def test_the_catalogue_explains_every_kind_of_gap() -> None:
    of_gaps = CATALOGUE[CATALOGUE.index("## Что осталось непроверенным") :]
    assert re.findall(r"^\| `([A-Z_]+)` \|", of_gaps, re.MULTILINE) == list(GAPS_RU)
    schema = json.loads((ROOT / "schemas" / "evidence_bundle.schema.json").read_text(encoding="utf-8"))
    gap = schema["properties"]["audit"]["properties"]["not_checked"]["items"]["properties"]
    assert gap["kind"]["enum"] == list(GAPS_RU)
    formula = "Σ max(q × (0,01 + 0,01 × k); 0,02) + 0,005 × n + 1 + max(0,02; 0,005 × n) ₽"
    assert formula in CATALOGUE and formula in MODEL
