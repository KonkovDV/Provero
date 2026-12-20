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

from provero.gge_parser import (
    _ITEM_FIELDS,
    _LINE_FIELDS,
    EstimateItem,
    _attr_ci,
    _attr_fields,
    _resolve_estimate_item,
    audit_construction_package,
    estimate_code_index,
    estimate_position_index,
)
from provero.unit_normalizer import conversion_factor, parse_unit
from reliability_lab import scale

SEED = 20261220
CASES = (str, str.lower, str.upper, lambda s: s[:1].upper() + s[1:])


def _names_by_field(fields: dict[str, str]) -> dict[str, tuple[str, ...]]:
    by_field: dict[str, list[str]] = {}
    for name, slot in fields.items():
        by_field.setdefault(slot, []).append(name)
    return {slot: tuple(names) for slot, names in by_field.items()}


@pytest.mark.parametrize("fields", [_LINE_FIELDS, _ITEM_FIELDS], ids=["act line", "estimate item"])
def test_one_pass_reads_every_field_as_the_case_insensitive_lookup_does(fields: dict[str, str]) -> None:
    rng = random.Random(SEED)
    names = [*fields, "comment", "id", "Note"]
    for _ in range(3000):
        attrs: dict[str, str] = {}
        for _ in range(rng.randint(0, 9)):
            key = rng.choice(CASES)(rng.choice(names))
            attrs[key] = rng.choice(["", " ", "\t", "B25", " 12,5 ", "--", "ГЭСН 06-01-001-01", "0"])
        node = ET.Element("Line", attrs)
        values, present = _attr_fields(node, fields)
        for slot, aliases in _names_by_field(fields).items():
            assert values.get(slot) == _attr_ci(node, *aliases), (attrs, slot)
            assert (slot in present) == any(k.lower() in aliases for k in attrs), (attrs, slot)


def _random_estimate(rng: random.Random) -> dict[str, EstimateItem]:
    items: dict[str, EstimateItem] = {}
    for n in range(rng.randint(1, 40)):
        item = EstimateItem(
            code=rng.choice(["ГЭСН 06-01-001-01", "гэсн06-01-001-01", "ФЕР 01-01", f"C-{n}"]),
            name="",
            unit="м3",
            material_grade="",
            approved_qty=Decimal(10),
            unit_price=Decimal("1.00"),
            section=rng.choice(["", "", "1", "2"]),
            position=rng.choice(["", "1", "2", "3", "4", str(n)]),
        )
        items.setdefault(item.key, item)
    return items


def test_the_position_index_links_lines_as_the_scan_of_the_estimate_did() -> None:
    rng = random.Random(SEED)
    for _ in range(400):
        items = _random_estimate(rng)
        by_code, by_position = estimate_code_index(items), estimate_position_index(items)
        for _ in range(20):
            code = rng.choice(["--", "—", "", " - ", "ГЭСН 06-01-001-01", "C-3", "нет такого"])
            section = rng.choice(["", "1", "2", "3"])
            position = rng.choice(["", "1", "2", "3", "4", "7"])
            scanned = _resolve_estimate_item(items, by_code, code, section, position)
            indexed = _resolve_estimate_item(items, by_code, code, section, position, by_position=by_position)
            assert indexed is scanned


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
    items = _NoScan({item.key: item})
    found = _resolve_estimate_item(
        items,
        estimate_code_index(dict(items)),
        "--",
        "",
        "7",
        by_position=estimate_position_index(dict(items)),
    )
    assert found is item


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
