"""Material grades figure by figure: which one an act states, whether it is the approved one or a better one."""

from __future__ import annotations

from decimal import Decimal

import pytest

from provero.act import KS2Line
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.estimate import parse_estimate_full
from provero.grades import ABOVE, OTHER, SAME, grade_figures, grade_in_name, stated_grade
from provero.tabular_io import tabular_estimate_to_xml


def _line(column: str | None = None, name: str = "") -> KS2Line:
    one = Decimal(1)
    return KS2Line(
        "1",
        1,
        "ГЭСН06-01-001-01",
        "м3",
        column or "",
        one,
        one,
        one,
        name=name,
        grade_stated=column is not None,
    )


def _audit(approved: str, line: str) -> ConstructionAuditResult:
    estimate = (
        '<GgeEstimate objectId="G"><Item code="ГЭСН06-01-001-01" name="Плита" unit="м3" '
        f'grade="{approved}" qty="100" unitPrice="3250.00"/></GgeEstimate>'
    )
    act = (
        f'<KS2Act actId="1" date="2026-02-01"><Line lineNo="1" code="ГЭСН06-01-001-01" {line} '
        'unit="м3" qty="100" unitPrice="3250.00" total="325000.00"/></KS2Act>'
    )
    return audit_construction_package(estimate, [act], {})


@pytest.mark.parametrize(
    ("name", "grade"),
    [
        ("Бетон тяжелый, класс В25 (М350), W8, F200", "В25 М350 W8 F200"),
        ("Устройство плиты из бетона В7,5", "В7,5"),
        ("Бетон В25W8F200 П4", "В25 W8 F200"),
        ("Раствор М-150", "М-150"),
        ("Блоки D500 В3,5", "D500 В3,5"),
        ("Арматура А500С, бетон В25", "А500С"),  # of rebar its class
        ("Плита из бетона В25 с армированием А500С", "В25"),
        ("БЕТОН В25 С ДОБАВКОЙ, УКЛАДКА В 2 СЛОЯ, 1000 М3", "В25"),  # words and units are no grade
        ("Кладка стен из кирпича", ""),
    ],
)
def test_the_estimate_gives_every_figure_of_a_grade(name: str, grade: str) -> None:
    assert grade_in_name(name) == grade


def test_both_forms_of_the_estimate_read_the_grade_from_the_name() -> None:
    schema = (
        "<Construction><Object><Estimate><Sections><Section><Code>1</Code><Items><Item><Cost>"
        "<Num>1</Num><Code>06-01-001-01</Code><Name>Бетон В25 W8 F200</Name><Quantity>10</Quantity>"
        "<Unit>м3</Unit></Cost><Totals><Current>32500</Current></Totals></Item></Items></Section>"
        "</Sections></Estimate></Object></Construction>"
    )
    (item,) = parse_estimate_full(schema).items.values()
    assert item.material_grade == "В25 W8 F200"


def test_a_table_of_the_estimate_reads_the_grade_from_the_name(tmp_path) -> None:  # type: ignore[no-untyped-def]
    table = tmp_path / "смета.csv"
    table.write_text(
        "№;Наименование работ;Ед.;Количество;Цена;Стоимость\n"
        "1;Бетон В25 W8 F200;м3;10;3250;32500\n;Итого;;;;32500\n",
        encoding="utf-8",
    )
    (item,) = parse_estimate_full(tabular_estimate_to_xml(table)).items.values()
    assert item.material_grade == "В25 W8 F200"


@pytest.mark.parametrize(
    ("approved", "column", "relation"),
    [
        ("В25 W8 F200", "F200 W8 B25", SAME),  # in any order and in either alphabet
        ("В25 W8 F200", "в25w8f200", SAME),
        ("B25", "БСТ В25 П4 F200 W8", SAME),  # it says more than the estimate asks for
        ("В25 (М350)", "М350", SAME),  # the strength has two names
        ("В25 (М350)", "В25 М300", SAME),
        ("В25 W8 F200", "В25 W2 F50", OTHER),
        ("В25 W8 F200", "В30 W2 F50", OTHER),  # stronger, and not the concrete of the design
        ("В25 W8 F200", "В25", OTHER),  # a column answers for the whole grade
        ("В25 W8 F200", "", OTHER),
        ("B25", "В15 (по смете В25)", OTHER),
        ("В25 W6", "В25 W8", ABOVE),
        ("В25", "В30", ABOVE),
        ("А500", "А500С", ABOVE),
        ("А500С", "А500", OTHER),  # can no longer be welded
        ("А500СП", "А500С", OTHER),
        ("D500", "D600", OTHER),  # a denser block keeps the heat worse
        ("С245", "C245", SAME),  # a grade without a figure to read is compared as a whole
        ("С245", "С255", OTHER),
    ],
)
def test_a_column_of_grades_is_compared_figure_by_figure(approved: str, column: str, relation: str) -> None:
    stated = stated_grade(_line(column), approved)
    assert stated is not None and (stated.text, stated.relation, stated.whole) == (column, relation, True)


@pytest.mark.parametrize(
    ("approved", "name", "answer"),
    [
        ("В25 W8 F200", "Бетон В25 F200 W8", ("В25 W8 F200", SAME, True)),
        ("В25 W8 F200", "Бетон В25 W2 F50", ("В25 W2 F50", OTHER, True)),
        ("В25 W8 F200", "Бетон В25", ("В25", SAME, False)),  # nothing is said of water and frost
        ("В25 W8 F200", "Бетон F50", ("F50", OTHER, False)),
        ("В25", "Бетон В30", ("В30", ABOVE, True)),
        ("В25", "Бетон В15 взамен В25", ("В25", SAME, False)),  # both are named: a person looks
        ("В25", "Бетон В15, местами В20", ("В15", OTHER, True)),
        ("В25", "Бетон тяжёлый", None),
        ("С245", "Балка С255", None),
    ],
)
def test_a_name_says_what_it_says_and_the_rest_stays_unsaid(
    approved: str, name: str, answer: tuple[str, str, bool] | None
) -> None:
    assert stated_grade(_line(name=name), approved) == answer


def test_a_name_wins_only_against_a_column_that_gives_the_approved_grade() -> None:
    approved = "В25 W8"
    assert stated_grade(_line("В25 W8", "Бетон В25 W4"), approved) == ("В25 W4", OTHER, True)
    assert stated_grade(_line("В25 W8", "Бетон В25"), approved) == ("В25 W8", SAME, True)
    assert stated_grade(_line("В15 W8", "Бетон В25 W8"), approved) == ("В15 W8", OTHER, True)


def test_a_worse_figure_is_a_substitution_whatever_the_others_are() -> None:
    for line in ('grade="В25 W2 F50"', 'grade="В30 W2 F50"', 'name="Бетон В25 W2 F50"'):
        (finding,) = _audit("В25 W8 F200", line).findings
        assert (finding.finding_type, finding.overpayment_rub) == (
            "MATERIAL_SUBSTITUTION",
            Decimal("48750.00"),
        ), line
    for line in ('grade="F200 W8 В25"', 'name="Бетон В25 F200 W8 П4"'):
        assert _audit("В25 W8 F200", line).verdict == "VERIFIED", line
    (better,) = _audit("В25 W6", 'grade="В25 W8"').findings
    assert (better.finding_type, better.overpayment_rub) == ("GRADE_ABOVE_ESTIMATE", Decimal("0.00"))


def test_the_part_of_a_grade_the_act_leaves_out_is_named_as_not_checked() -> None:
    def silent(line: str) -> list[tuple[int, ...]]:
        gaps = _audit("В25 W8 F200", line).not_checked
        return [gap.lines for gap in gaps if gap.kind == "GRADE_NOT_STATED"]

    assert silent('name="Бетон В25"') == silent('name="Бетон В15 W8 F200, ранее В25"') == [(1,)]
    assert silent('name="Бетон В25 W8 F200"') == silent('grade="В25 W8 F200"') == []


def test_a_figure_keeps_its_own_spelling() -> None:
    assert [figure.text for figure in grade_figures("Бетон В 25 W 8, арматура А500 С")] == [
        "В 25",
        "W 8",
        "А500 С",
    ]
    assert [figure[:3] for figure in grade_figures("В7,5 А500СП")] == [
        ("B", Decimal("7.5"), frozenset()),
        ("A", Decimal(500), frozenset({"C", "П"})),
    ]
