"""docs/RULES.md lists every rule of the checking core with a stable number and the test that pins it.

The idea comes from the rule catalogues of European e-invoicing (EN 16931, the KoSIT validator): a
rule keeps its number from version to version, so a customer can cite it in a reasoned refusal, and
each rule has a test that reproduces it. These tests keep the catalogue, the code, the Russian report
and the tests in step: a new finding type cannot ship without all four.
"""

from __future__ import annotations

import ast
import re
from decimal import Decimal
from pathlib import Path

import pytest

from provero.gge_parser import audit_construction_package, grade_above
from provero.report_generator import _finding_label_ru

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = (ROOT / "docs" / "RULES.md").read_text(encoding="utf-8")
ROW = re.compile(r"^\| (R-\d\d) \| `([A-Z0-9_]+)` \| .+ \| `(tests/[\w./]+\.py)::(\w+)` \|$", re.MULTILINE)
RULES = ROW.findall(CATALOGUE)

GGE = (
    '<GgeEstimate objectId="OBJ-R">'
    '<Item code="GESN-01" name="Бетон" unit="м3" grade="B25" qty="100" unitPrice="3250.00"/>'
    "</GgeEstimate>"
)


def _emitted_types() -> set[str]:
    source = (ROOT / "provero" / "gge_parser.py").read_text(encoding="utf-8")
    return set(re.findall(r'finding_type="([A-Z0-9_]+)"', source)) | set(
        re.findall(r'ftype = "([A-Z0-9_]+)"', source)
    )


def test_every_rule_of_the_core_is_in_the_catalogue_once() -> None:
    catalogued = [ftype for _, ftype, _, _ in RULES]
    assert len(catalogued) == len(set(catalogued)), "a finding type is listed twice"
    assert set(catalogued) == _emitted_types()
    numbers = [number for number, _, _, _ in RULES]
    assert numbers == sorted(set(numbers)), "rule numbers must be unique and in order"


def test_every_rule_has_a_russian_name_in_the_report() -> None:
    for _, ftype, _, _ in RULES:
        assert _finding_label_ru(ftype) != ftype, f"{ftype} has no Russian name in the report"


def test_every_rule_names_a_test_that_reproduces_it() -> None:
    for number, ftype, path, name in RULES:
        source = (ROOT / path).read_text(encoding="utf-8")
        tests = {
            node.name: ast.get_source_segment(source, node) or ""
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.FunctionDef)
        }
        assert name in tests, f"{number}: {path}::{name} does not exist"
        assert f'"{ftype}"' in tests[name], f"{number}: {path}::{name} does not check {ftype}"


def test_a_line_that_does_not_add_up_is_a_finding() -> None:
    act = (
        '<KS2Act actId="R-05"><Line lineNo="1" code="GESN-01" unit="м3" grade="B25" '
        'qty="10" unitPrice="3250.00" total="33500.00"/></KS2Act>'
    )
    res = audit_construction_package(GGE, [act])
    assert {f.finding_type for f in res.findings} == {"ARITHMETIC_MISMATCH"}


def test_a_broken_journal_is_a_finding() -> None:
    act = (
        '<KS2Act actId="R-17"><Line lineNo="1" code="GESN-01" unit="м3" grade="B25" '
        'qty="10" unitPrice="3250.00" total="32500.00"/></KS2Act>'
    )
    res = audit_construction_package(GGE, [act], prior_ks6a_cumulative={"GESN-01": Decimal("-5")})
    assert [f.finding_type for f in res.findings] == ["MALFORMED_KS6A"]
    assert res.verdict == "BLOCKED_MALFORMED"


def test_an_empty_package_is_a_finding() -> None:
    res = audit_construction_package(GGE, [])
    assert [f.finding_type for f in res.findings] == ["EMPTY_PACKAGE"]
    assert res.verdict != "VERIFIED"


def test_a_better_grade_is_no_overpayment() -> None:
    # B30 instead of B25 at the estimate's price: no money at risk, but not the grade of the design.
    act = (
        '<KS2Act actId="R-19"><Line lineNo="1" code="GESN-01" unit="м3" grade="B30" '
        'qty="10" unitPrice="3250.00" total="32500.00"/></KS2Act>'
    )
    res = audit_construction_package(GGE, [act])
    assert [(f.finding_type, f.overpayment_rub) for f in res.findings] == [
        ("GRADE_ABOVE_ESTIMATE", Decimal("0.00"))
    ]
    assert res.total_overpayment_rub == 0 and res.verdict == "BLOCKED_OVERPAYMENT"
    # A lower one is still a risk to pay for: B15 instead of B25.
    lower = audit_construction_package(GGE, [act.replace('grade="B30"', 'grade="B15"')])
    assert [f.finding_type for f in lower.findings] == ["MATERIAL_SUBSTITUTION"]


@pytest.mark.parametrize(
    "billed, approved, better",
    [
        ("B30", "B25", True),
        ("B30 W8 F200", "B25 W8 F200", True),
        ("B30 W4 F100", "B25 W8 F200", False),  # stronger, but less water and frost resistant
        ("B30", "B25 W6", False),  # the estimate names water resistance, the act does not
        ("A500C", "A400", True),
        ("A500", "A400C", False),  # weldable rebar replaced by rebar that is not
        ("М400", "М300", True),
        ("D500", "D400", False),  # density is not an ordered kind
    ],
)
def test_a_grade_is_better_only_in_every_respect(billed: str, approved: str, better: bool) -> None:
    assert grade_above(billed, approved) is better
