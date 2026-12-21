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


def test_a_correction_reverses_only_what_its_act_billed() -> None:
    # A correction takes its VAT rate from the act it names. Naming a 2025 act (20 %) to reverse
    # volume billed in 2026 (22 %) would refund less VAT than was paid on that volume: R-20 stops a
    # correction that reverses a position its act did not bill, or more of it than the act billed.
    gge = (
        '<GgeEstimate objectId="OBJ-R" vatRate="20">'
        '<Item code="GESN-01" name="Бетон" unit="м3" qty="1000" unitPrice="100.00"/>'
        '<Item code="GESN-02" name="Кладка" unit="м3" qty="1000" unitPrice="100.00"/>'
        "</GgeEstimate>"
    )

    def act(act_id: str, code: str, qty: int, head: str = "") -> str:
        line = f'<Line lineNo="1" code="{code}" unit="м3" qty="{qty}" unitPrice="100.00" total="{qty * 100}.00"/>'
        return f'<KS2Act actId="{act_id}" {head}>{line}</KS2Act>'

    old = act("KS2-2025", "GESN-01", 10, 'date="2025-12-20"')
    new = act("KS2-2026", "GESN-02", 50, 'date="2026-01-15"')

    def storno(act_id: str, code: str, qty: int) -> str:
        return act(act_id, code, -qty, 'actType="STORNO" refActId="KS2-2025"')

    def findings(*acts: str) -> list[tuple[str, str]]:
        result = audit_construction_package(
            gge, list(acts), prior_ks6a_cumulative={"GESN-01": Decimal("100")}
        )
        return [(f.act_id, f.finding_type) for f in result.findings]

    # Another act's position, and more than the named act billed: both stopped.
    assert findings(old, new, storno("ST-1", "GESN-02", 40)) == [("ST-1", "STORNO_EXCEEDS_REF_ACT")]
    assert findings(old, new, storno("ST-1", "GESN-01", 30)) == [("ST-1", "STORNO_EXCEEDS_REF_ACT")]
    # Exactly what it billed passes; two corrections together may not take more.
    assert findings(old, new, storno("ST-1", "GESN-01", 10)) == []
    assert findings(old, storno("ST-1", "GESN-01", 6), storno("ST-2", "GESN-01", 5)) == [
        ("ST-2", "STORNO_EXCEEDS_REF_ACT")
    ]
    # An act from an earlier package: the KS-6a journal bounds the correction, as before.
    earlier = audit_construction_package(
        gge,
        [storno("ST-1", "GESN-01", 30)],
        prior_ks6a_cumulative={"GESN-01": Decimal("100")},
        known_prior_act_ids={"KS2-2025"},
    )
    assert earlier.verdict == "VERIFIED"
    # The named act is in the package and also in the accepted list, and none of its lines found a
    # position. It billed nothing, so a correction may take nothing back from it: the same answer as
    # when one of its lines had found a position elsewhere in the estimate.
    for lines in (["GESN-99"], ["GESN-99", "GESN-02"]):
        named = "".join(
            f'<Line lineNo="{n}" code="{code}" unit="м3" qty="10" unitPrice="100.00" total="1000.00"/>'
            for n, code in enumerate(lines, start=1)
        )
        result = audit_construction_package(
            gge,
            [f'<KS2Act actId="KS2-2025" date="2025-12-20">{named}</KS2Act>', storno("ST-1", "GESN-01", 5)],
            prior_ks6a_cumulative={"GESN-01": Decimal("100")},
            known_prior_act_ids={"KS2-2025"},
        )
        assert [(f.act_id, f.finding_type) for f in result.findings] == [
            ("KS2-2025", "UNKNOWN_CODE"),
            ("ST-1", "STORNO_EXCEEDS_REF_ACT"),
        ]


def test_the_tolerances_add_up_to_the_stated_bound_and_no_more() -> None:
    # docs/RULES.md: an act passes if it exceeds the estimate by at most
    # sum(q * (0.01 + 0.01 / k)) + 1.00 + max(0.02, 0.005 * L). Build an act that takes every tolerance
    # to the kopeck: it passes at exactly the bound, and one kopeck more anywhere is stopped.
    lines_count, qty, approved_price = 200, 10, Decimal("100.00")
    gge = '<GgeEstimate objectId="OBJ-B"><Item code="X" unit="м3" qty="1000000" unitPrice="100.00"/></GgeEstimate>'
    price = approved_price + Decimal("0.02")  # R-02 at k = 1
    rows, claimed = [], Decimal("0")
    for n in range(lines_count):
        total = qty * price + (Decimal("0.02") if n < 50 else Decimal("0"))  # R-05 per line, R-06 per act
        claimed += total
        rows.append(
            f'<Line lineNo="{n + 1}" code="X" unit="м3" qty="{qty}" unitPrice="{price}" total="{total}"/>'
        )
    printed = claimed + Decimal("0.005") * lines_count  # R-07
    act = f'<KS2Act actId="A" actTotal="{printed}">{"".join(rows)}</KS2Act>'
    bound = lines_count * qty * Decimal("0.02") + Decimal("1.00") + Decimal("0.005") * lines_count

    def findings(text: str) -> list[str]:
        return [
            f.finding_type for f in audit_construction_package(gge, [text], prior_ks6a_cumulative={}).findings
        ]

    assert findings(act) == []
    assert printed - lines_count * qty * approved_price == bound == Decimal("42.00")
    # One kopeck more on the first line's price (its total follows), or on «Итого»: each is the one finding.
    first = rows[0]
    dearer_price = price + Decimal("0.01")
    dearer_line = first.replace(f'unitPrice="{price}"', f'unitPrice="{dearer_price}"').replace(
        f'total="{qty * price + Decimal("0.02")}"', f'total="{qty * dearer_price + Decimal("0.02")}"'
    )
    assert findings(act.replace(first, dearer_line)) == ["PRICE_OVERCHARGE"]
    higher_total = act.replace(f'actTotal="{printed}"', f'actTotal="{printed + Decimal("0.01")}"')
    assert findings(higher_total) == ["ACT_TOTAL_MISMATCH"]
