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

from provero.gge_parser import audit_construction_package, grade_above, parse_ks2_act_full
from provero.report_generator import _finding_label_ru
from provero.rules import RULES as REGISTRY
from provero.unit_normalizer import common_base
from reliability_lab.properties import tolerance_bound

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
    """Every finding type the core can answer with, read from the code that builds the findings."""

    def named(module: str, by: str) -> set[str]:
        return set(re.findall(by, (ROOT / "provero" / f"{module}.py").read_text(encoding="utf-8")))

    breach = r'Breach\(\s*"([A-Z0-9_]+)"'
    return named("rules", breach) | named("audit", breach) | named("linking", r'return "([A-Z0-9_]{6,})"')


def test_every_rule_of_the_core_is_in_the_catalogue_once() -> None:
    catalogued = [ftype for _, ftype, _, _ in RULES]
    assert len(catalogued) == len(set(catalogued)), "a finding type is listed twice"
    assert set(catalogued) == _emitted_types()
    numbers = [number for number, _, _, _ in RULES]
    assert numbers == sorted(set(numbers)), "rule numbers must be unique and in order"
    assert {ftype: number for number, ftype, _, _ in RULES} == {t: r.number for t, r in REGISTRY.items()}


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
    assert [(f.finding_type, f.act_id, f.line_no) for f in res.findings] == [("MALFORMED_KS6A", "KS6A", 0)]
    assert (res.verdict, res.acts_checked, res.acts_clean) == ("BLOCKED_MALFORMED", 1, 0)


def test_an_unreadable_estimate_is_a_finding() -> None:
    res = audit_construction_package("<GgeEstimate/>", ["<KS2Act/>", "<KS2Act/>"])
    assert [(f.finding_type, f.act_id, f.line_no) for f in res.findings] == [("MALFORMED_XML", "ESTIMATE", 0)]
    assert (res.verdict, res.acts_checked, res.acts_clean) == ("BLOCKED_MALFORMED", 2, 0)


def test_an_empty_package_is_a_finding() -> None:
    res = audit_construction_package(GGE, [])
    assert [(f.finding_type, f.act_id, f.line_no) for f in res.findings] == [("EMPTY_PACKAGE", "PACKAGE", 0)]
    assert (res.verdict, res.acts_checked, res.acts_clean) == ("BLOCKED_MALFORMED", 0, 0)


@pytest.mark.parametrize("rate", ["-0.01", "100.01"])
def test_a_vat_rate_from_1c_is_a_share_of_the_price(rate: str) -> None:
    with pytest.raises(ValueError, match=r"VatRate must be in \[0, 100\]"):
        audit_construction_package(GGE, [], vat_rate_pct=Decimal(rate))


@pytest.mark.parametrize("rate", ["0", "100"])
def test_the_ends_of_the_range_of_vat_rates_are_rates(rate: str) -> None:
    assert audit_construction_package(GGE, [], vat_rate_pct=Decimal(rate)).acts_checked == 0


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
    # The named act is in the package and also in the accepted list: it is not billed again (R-11), and
    # the journal bounds the correction as for any accepted act.
    result = audit_construction_package(
        gge,
        [old, storno("ST-1", "GESN-01", 5)],
        prior_ks6a_cumulative={"GESN-01": Decimal("100")},
        known_prior_act_ids={"KS2-2025"},
    )
    assert [(f.act_id, f.finding_type) for f in result.findings] == [("KS2-2025", "DUPLICATE_ACT_ID")]
    assert result.storno_adjustments_applied == 1
    # The named act billed a work the estimate does not have: there is no position to give back.
    unknown = act("KS2-2025", "GESN-99", 10, 'date="2025-12-20"')
    assert findings(unknown, storno("ST-1", "GESN-01", 5)) == [
        ("KS2-2025", "UNKNOWN_CODE"),
        ("ST-1", "STORNO_EXCEEDS_REF_ACT"),
    ]


def test_the_order_of_files_does_not_decide_a_correction() -> None:
    # An archive lists files in any order. A correction met before the act it corrects is checked
    # after that act, so the answer is the same in every order: no false R-12.
    gge = '<GgeEstimate objectId="OBJ-O"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'

    def act(act_id: str, qty: int, head: str = "") -> str:
        line = f'<Line lineNo="1" code="GESN-01" unit="м3" qty="{qty}" unitPrice="100.00" total="{qty * 100}.00"/>'
        return f'<KS2Act actId="{act_id}" {head}>{line}</KS2Act>'

    base = act("KS2-1", 10)
    for back, expected in ((4, []), (12, [("ST-1", "STORNO_EXCEEDS_REF_ACT")])):
        storno = act("ST-1", -back, 'actType="STORNO" refActId="KS2-1"')
        answers = []
        for acts in ([base, storno], [storno, base]):
            res = audit_construction_package(gge, acts, prior_ks6a_cumulative={})
            answers.append(([(f.act_id, f.finding_type) for f in res.findings], res.verdict))
        assert answers[0] == answers[1] == (expected, "VERIFIED" if not expected else "BLOCKED_OVERPAYMENT")
    # A correction of an act from outside the package and the accepted list is still refused.
    stray = act("ST-2", -1, 'actType="STORNO" refActId="KS2-404"')
    res = audit_construction_package(gge, [stray, base], prior_ks6a_cumulative={})
    assert [(f.act_id, f.finding_type) for f in res.findings] == [("ST-2", "UNVERIFIED_STORNO_REF")]


def test_journal_volume_that_no_estimate_position_takes_stops_the_package() -> None:
    # The estimate holds GESN-01 in two sections. A journal that gives its volume by code alone, or
    # under a section the estimate does not have, leaves the paid volume out of the check: all 200 m3
    # already billed, and 10 more pass as fine to pay. R-21 stops the package instead.
    gge = (
        '<GgeEstimate objectId="OBJ-S">'
        '<Section Number="1"><Item code="GESN-01" name="Бетон" unit="м3" qty="100" unitPrice="100.00"/></Section>'
        '<Section Number="2"><Item code="GESN-01" name="Бетон" unit="м3" qty="100" unitPrice="100.00"/></Section>'
        "</GgeEstimate>"
    )

    def act(section: str, qty: int) -> str:
        line = f'<Line lineNo="1" section="{section}" code="GESN-01" unit="м3" qty="{qty}" unitPrice="100.00" total="{qty * 100}.00"/>'
        return f'<KS2Act actId="KS2-9">{line}</KS2Act>'

    def findings(journal: dict[str, int], section: str = "2", qty: int = 10) -> list[tuple[str, str]]:
        ks6a = {key: Decimal(value) for key, value in journal.items()}
        result = audit_construction_package(gge, [act(section, qty)], prior_ks6a_cumulative=ks6a)
        return [(f.act_id, f.finding_type) for f in result.findings]

    unplaced = [("KS6A", "KS6A_UNPLACED_VOLUME")]
    assert findings({"GESN-01": 200}) == unplaced
    assert findings({"Раздел 1::GESN-01": 100, "GESN-01": 100}, section="1") == unplaced
    assert findings({"1::GESN-01": 100, "GESN-01": 150}) == unplaced  # 50 m3 in no section
    # The official form: the sections and their sum by code. Every cubic metre has its place.
    assert findings({"1::GESN-01": 100, "2::GESN-01": 50, "GESN-01": 150}) == []
    assert findings({"1::GESN-01": 100, "2::GESN-01": 100, "GESN-01": 200}) == [("KS2-9", "DOUBLE_BILLING")]
    assert findings({"GESN-01": 0}) == []  # nothing to place
    # A code in one position takes the volume by code alone, as before.
    single = audit_construction_package(
        GGE, [act("", 10).replace(' section=""', "")], prior_ks6a_cumulative={"GESN-01": Decimal(95)}
    )
    assert [f.finding_type for f in single.findings] == ["DOUBLE_BILLING"]
    # Quantities stay in their section: 150 m3 in section 1 over its 100 is an overpayment.
    split = audit_construction_package(gge, [act("1", 150)], prior_ks6a_cumulative={})
    assert [f.finding_type for f in split.findings] == ["DOUBLE_BILLING"]


def _findings(gge: str, act: str) -> list[str]:
    return [f.finding_type for f in audit_construction_package(gge, [act], prior_ks6a_cumulative={}).findings]


def _above_the_estimate(gge: str, act: str, approved_price: str) -> tuple[Decimal, Decimal]:
    """How far «Итого» stands above the cost of the act's volume, and how far theorem 4 lets it."""
    parsed = parse_ks2_act_full(act)
    [measure] = {common_base(line.unit, "м3") for line in parsed.lines}
    assert measure is not None and parsed.printed_total is not None
    volume = sum(line.billed_qty for line in parsed.lines) * measure[0]
    bound = tolerance_bound([(line.billed_qty, *measure) for line in parsed.lines])
    return parsed.printed_total - volume * Decimal(approved_price), Decimal(
        bound.numerator
    ) / bound.denominator


def test_the_tolerances_add_up_to_the_stated_bound_and_no_more() -> None:
    # Theorem 4 of docs/FORMAL_MODEL.md: an act passes if «Итого» exceeds the estimate by at most
    # sum(max(q * (0.01 + 0.01 * k), 0.02)) + 0.005 * L + 1.00 + max(0.02, 0.005 * L). Build an act that
    # takes every tolerance to the kopeck: it passes, and one kopeck more anywhere is stopped.
    lines_count, qty, approved_price = 200, 10, Decimal("100.00")
    gge = '<GgeEstimate objectId="OBJ-B"><Item code="X1" unit="м3" qty="1000000" unitPrice="100.00"/></GgeEstimate>'
    price = approved_price + Decimal("0.02")  # R-02 at k = 1
    rows, claimed = [], Decimal("0")
    for n in range(lines_count):
        total = qty * price + (Decimal("0.02") if n < 50 else Decimal("0"))  # R-05 per line, R-06 per act
        claimed += total
        rows.append(
            f'<Line lineNo="{n + 1}" code="X1" unit="м3" qty="{qty}" unitPrice="{price}" total="{total}"/>'
        )
    printed = claimed + Decimal("0.005") * lines_count  # R-07
    act = f'<KS2Act actId="A" actTotal="{printed}">{"".join(rows)}</KS2Act>'
    assert _findings(gge, act) == []
    # Whole kopecks leave nothing to round, so the half a kopeck a line of the bound stays unused.
    above, bound = _above_the_estimate(gge, act, "100.00")
    assert (above, bound) == (Decimal("42.00"), Decimal("43.00"))
    # One kopeck more on the first line's price (its total follows), or on «Итого»: each is the one finding.
    first = rows[0]
    dearer_price = price + Decimal("0.01")
    dearer_line = first.replace(f'unitPrice="{price}"', f'unitPrice="{dearer_price}"').replace(
        f'total="{qty * price + Decimal("0.02")}"', f'total="{qty * dearer_price + Decimal("0.02")}"'
    )
    assert _findings(gge, act.replace(first, dearer_line)) == ["PRICE_OVERCHARGE"]
    higher_total = act.replace(f'actTotal="{printed}"', f'actTotal="{printed + Decimal("0.01")}"')
    assert _findings(gge, higher_total) == ["ACT_TOTAL_MISMATCH"]


@pytest.mark.parametrize(
    "unit, qty, price, dearer",
    [
        # A kopeck of the estimate counts a hundred times in the price of «100 м3»: k = 100.
        ("100 м3", "3.0005", "10001.01", "10001.02"),
        # A small volume of a dear unit: not the price but two kopecks on the whole line.
        ("м3", "0.0523", "100.38", "100.39"),
        # Lines whose cost is rounded up by almost half a kopeck each.
        ("м3", "1.0000498", "100.02", "100.03"),
    ],
)
def test_the_bound_is_reached_in_other_units_and_with_rounding(
    unit: str, qty: str, price: str, dearer: str
) -> None:
    gge = '<GgeEstimate objectId="OBJ-B"><Item code="X1" unit="м3" qty="1000000" unitPrice="100.00"/></GgeEstimate>'

    def act(price: str) -> str:
        cost = (Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))
        totals = [cost + (Decimal("0.02") if n < 50 else 0) for n in range(400)]
        rows = "".join(
            f'<Line lineNo="{n}" code="X1" unit="{unit}" qty="{qty}" unitPrice="{price}" total="{total}"/>'
            for n, total in enumerate(totals, start=1)
        )
        return f'<KS2Act actId="A" actTotal="{sum(totals) + 2}">{rows}</KS2Act>'

    assert _findings(gge, act(price)) == []
    above, bound = _above_the_estimate(gge, act(price), "100.00")
    # Four hundred lines reach the bound to within the parts of a kopeck nobody can bill.
    assert bound - Decimal("0.01") * 400 < above <= bound
    assert set(_findings(gge, act(dearer))) == {"PRICE_OVERCHARGE"}


def test_a_journal_finding_does_not_make_the_act_unclean() -> None:
    # R-21 is about the journal. It is recorded while the first act that bills the code is read,
    # but the act itself is clean: it stays accepted, and a correction of it is checked, not refused.
    gge = (
        '<GgeEstimate objectId="OBJ-S">'
        '<Section Number="1"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
        '<Section Number="2"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
        "</GgeEstimate>"
    )
    act = (
        '<KS2Act actId="KS2-1"><Line lineNo="1" section="1" code="GESN-01" unit="м3" qty="10" '
        'unitPrice="100.00" total="1000.00"/></KS2Act>'
    )
    storno = (
        '<KS2Act actId="ST-1" actType="STORNO" refActId="KS2-1"><Line lineNo="1" section="1" code="GESN-01" '
        'unit="м3" qty="-4" unitPrice="100.00" total="-400.00"/></KS2Act>'
    )
    res = audit_construction_package(gge, [act, storno], prior_ks6a_cumulative={"GESN-01": Decimal(50)})
    assert [(f.act_id, f.finding_type) for f in res.findings] == [("KS6A", "KS6A_UNPLACED_VOLUME")]
    assert res.acts_clean == 2


def test_the_report_names_each_rule_by_its_catalogue_number() -> None:
    from provero.report_generator import RULE_IDS

    assert RULE_IDS == {ftype: number for number, ftype, _, _ in RULES}


def test_the_report_groups_findings_by_rule_before_listing_lines() -> None:
    # A hundred lines of one kind are one decision about one sum: the summary comes first.
    from provero.kernel import ProveroKernel
    from provero.report_generator import render_shadow_audit_markdown
    from provero.wdl import VerificationLevel, WDLContract

    lines = "".join(
        f'<Line lineNo="{n}" code="GESN-01" unit="м3" grade="B15" qty="1" unitPrice="3250.00" total="3250.00"/>'
        for n in range(1, 41)
    )
    contract = WDLContract(
        contract_id="urn:provero:test:summary",
        intent="Audit KS-2",
        executor_id="intake",
        verifier_id="provero_core",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    report = ProveroKernel().run_construction_audit(
        contract, GGE, [f'<KS2Act actId="KS2-S">{lines}</KS2Act>'], prior_ks6a_cumulative={}
    )
    text = render_shadow_audit_markdown(report, generated_at_utc="2026-12-21T10:00:00Z")
    assert "| R-04 | Марка материала не совпадает со сметой | 40 | 19 500,00 ₽ |" in text
    assert text.index("Сводка по правилам") < text.index("| `KS2-S` | 1 |")
