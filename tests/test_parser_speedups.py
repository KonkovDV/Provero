"""The fast paths of the parser answer exactly as the plain ones they replace.

The audit reads every field of a line in one pass over its attributes, links a hand-made act's lines
through an index of position numbers and caches its pure normalizers. Each shortcut is checked here
against the code it stands in for, on random input built to hit the corners: names in any case, the
same name twice, blank values, positions shared by several sections.
"""

from __future__ import annotations

import random
import xml.etree.ElementTree as ET  # nosec B405
from decimal import Decimal
from typing import NoReturn

import pytest

from provero.act import LINE_FIELDS
from provero.estimate import ITEM_FIELDS
from provero.gge_parser import (
    EstimateIndex,
    EstimateItem,
    audit_construction_package,
    code_key,
    is_rate_code,
    one_item_per_price,
    position_key,
)
from provero.strict_xml import attribute, attribute_fields
from provero.unit_normalizer import conversion_factor, parse_unit
from reliability_lab import scale

SEED = 20261220
CASES = (str, str.lower, str.upper, lambda s: s[:1].upper() + s[1:])


def _names_by_field(fields: dict[str, str]) -> dict[str, tuple[str, ...]]:
    by_field: dict[str, list[str]] = {}
    for name, slot in fields.items():
        by_field.setdefault(slot, []).append(name)
    return {slot: tuple(names) for slot, names in by_field.items()}


@pytest.mark.parametrize("fields", [LINE_FIELDS, ITEM_FIELDS], ids=["act line", "estimate item"])
def test_one_pass_reads_every_field_as_the_case_insensitive_lookup_does(fields: dict[str, str]) -> None:
    rng = random.Random(SEED)
    names = [*fields, "comment", "id", "Note"]
    for _ in range(3000):
        attrs: dict[str, str] = {}
        for _ in range(rng.randint(0, 9)):
            key = rng.choice(CASES)(rng.choice(names))
            attrs[key] = rng.choice(["", " ", "\t", "B25", " 12,5 ", "--", "ГЭСН 06-01-001-01", "0"])
        node = ET.Element("Line", attrs)
        values, present = attribute_fields(node, fields)
        for slot, aliases in _names_by_field(fields).items():
            assert values.get(slot) == attribute(node, *aliases), (attrs, slot)
            assert (slot in present) == any(k.lower() in aliases for k in attrs), (attrs, slot)


NAMES = ("Доставка", "Доставка, рейс 2", "Уборка", "Кровля", "Окна")


def _random_estimate(rng: random.Random) -> dict[str, EstimateItem]:
    codes = ["ГЭСН 06-01-001-01", "гэсн06-01-001-01", "ФЕР 01-01", "дог. цена", "", ""]
    return one_item_per_price(
        EstimateItem(
            code=rng.choice([*codes, f"C-{n}"]),
            name=rng.choice(NAMES),
            unit="м3",
            material_grade="",
            approved_qty=Decimal(10),
            unit_price=rng.choice([Decimal("1.00"), Decimal("5.00")]),
            section=rng.choice(["", "", "1", "2"]),
            position=rng.choice(["", "1", "2", "3", "4", str(n), f"{n}."]),
        )
        for n in range(rng.randint(1, 40))
    )


def _scan(
    items: dict[str, EstimateItem], code: str, section: str, position: str, name: str
) -> EstimateItem | None:
    """The estimate position a line names, found by reading the whole estimate for the line."""
    number = position_key(position)
    numbered = [i for i in items.values() if number and number in i.numbers]
    # A section of the estimate narrows a number down; one it does not have says nothing.
    if section and any(i.section == section for i in items.values()):
        numbered_here = [i for i in numbered if i.section in (section, "")]
    else:
        numbered_here = numbered
    same_code = [i for i in items.values() if i.code and code_key(i.code) == code_key(code)]
    if not same_code:
        return _scan_without_a_code(items, code, section, number, name)
    here = [i for i in same_code if i.section == section] or same_code
    if len(here) == 1 and (is_rate_code(code) or not number):
        return here[0]
    cited = [i for i in here if any(i is n for n in numbered)]
    if len(cited) == 1:
        return cited[0]
    if is_rate_code(code) or not number:
        return None
    # «дог. цена» is no rate code: the number decides, unless it points away from the only such position.
    return here[0] if len(here) == 1 and not numbered_here else None


def _scan_without_a_code(
    items: dict[str, EstimateItem], code: str, section: str, number: str, name: str
) -> EstimateItem | None:
    """The same for a line that has no code of the estimate: a number and a name stand for it."""
    scope = list(items.values())
    if section and any(i.section == section for i in scope):
        scope = [i for i in scope if i.section in (section, "")]
    if is_rate_code(code):  # a rate of another estimate means at most a position without one
        scope = [i for i in scope if not i.code and name]
    cited = [i for i in scope if number and number in i.numbers]
    named = [i for i in scope if not i.code and name and i.name == name]
    if len(named) > 1 and any(i in cited for i in named):
        named = [i for i in named if i in cited]
    if len(cited) == 1 and (
        cited[0].code or cited[0].name.startswith(name) or name.startswith(cited[0].name)
    ):
        named += [i for i in cited if i not in named]
    return named[0] if len(named) == 1 else None


def test_the_index_links_lines_as_a_scan_of_the_estimate_does() -> None:
    rng = random.Random(SEED)
    linked = 0
    for _ in range(400):
        items = _random_estimate(rng)
        index = EstimateIndex(items)
        for _ in range(20):
            code = rng.choice(["--", "—", "", " - ", "ГЭСН 06-01-001-01", "Дог.цена", "C-3", "нет такого"])
            section = rng.choice(["", "1", "2", "3"])
            position, name = rng.choice(["", "1", "2.", "3", "4", "7"]), rng.choice(["", *NAMES])
            found = index.find(code, section, position, name)
            assert found is _scan(items, code, section, position, name)
            linked += found is not None
    assert linked > 1000


class _NoScan(dict[str, EstimateItem]):
    def values(self) -> NoReturn:
        raise AssertionError("the estimate was scanned for a line")


def test_a_line_with_no_rate_code_is_linked_without_scanning_the_estimate() -> None:
    item = EstimateItem(
        code="ГЭСН 06-01-001-01",
        name="",
        unit="м3",
        material_grade="",
        approved_qty=Decimal(10),
        unit_price=Decimal("1.00"),
        position="7",
    )
    index = EstimateIndex({item.key: item})
    assert index.find("--", "", "7") is item  # the first line builds the index of position numbers
    index.items = _NoScan({item.key: item})
    assert index.find("--", "", "7.") is item
    assert index.find("гэсн06-01-001-01", "", "") is item


def test_a_hand_made_act_against_a_large_estimate_finds_exactly_its_one_overrun() -> None:
    estimate, acts = scale.package(3000, 2, 400, "cited")
    result = audit_construction_package(estimate, acts, prior_ks6a_cumulative={})
    assert [f.finding_type for f in result.findings] == ["DOUBLE_BILLING", "DOUBLE_BILLING"]
    assert [f.line_no for f in result.findings] == [1, 1]


def test_cached_unit_parsing_still_refuses_a_bad_unit_every_time() -> None:
    for _ in range(3):
        with pytest.raises(ValueError):
            parse_unit("0 м3")
    assert conversion_factor("0 м3", "м3") is None
    assert conversion_factor("100 м3", "м3") == Decimal("100")
    assert conversion_factor("кг", "т") == Decimal("0.001")


def test_the_growth_exponent_is_the_slope_in_logarithms() -> None:
    sizes = [1, 2, 4, 8]
    assert scale.growth_exponent(sizes, [3.0 * s for s in sizes]) == pytest.approx(1.0)
    assert scale.growth_exponent(sizes, [0.5 * s * s for s in sizes]) == pytest.approx(2.0)
    # Hot-path ASCII normalizers and grade exact-match shortcut agree with full Unicode paths.
    import unicodedata

    from provero.act import KS2Line
    from provero.grades import SAME, stated_grade
    from provero.keys import _DASHES, _UNSEEN, LOOKALIKES

    for sample in (
        "GESN 06-01-001-01",
        "  ab-12\t34  ",
        "".join(chr(c) for c in range(128)),
        "ГЭСН–06-01-001-01",
        "КП",
    ):
        shown = "".join(unicodedata.normalize("NFKC", _UNSEEN.sub("", sample)).split())
        full = _DASHES.sub("-", shown.upper().replace("Ё", "Е").translate(LOOKALIKES))
        assert position_key(sample) == full.rstrip(".")
    for code in ("", "GESN-01", "КП", "дог. цена", "м²", "м³", "١٢"):
        assert is_rate_code(code) == any(ch.isdigit() for ch in code)
    line_clean = KS2Line("1", 1, "ГЭСН06-01-001-01", "м3", "B25", Decimal(1), Decimal(10), Decimal(10))
    line_bad = KS2Line(
        "1", 1, "ГЭСН06-01-001-01", "м3", "B25", Decimal(1), Decimal(10), Decimal(10), name="Бетон В15"
    )
    assert stated_grade(line_clean, "B25") == stated_grade(line_clean, "В25")
    assert stated_grade(line_clean, "B25") is not None and stated_grade(line_clean, "B25").relation == SAME  # type: ignore[union-attr]
    assert stated_grade(line_bad, "B25") is not None and stated_grade(line_bad, "B25").relation != SAME  # type: ignore[union-attr]
