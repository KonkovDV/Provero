"""The approved estimate: what a position is, and how each XML format states it.

- the compact .gge of examples/ and the official Minstroy schema (Order 783/pr: local estimates by the
  resource-index and base-index methods, statements of quantities);
- Grand-Smeta XML (<Document><Chapters><Chapter><Position .../>).

Sections keep the volumes of one rate apart. A rate repeated in one section is one item with the
volumes added, or, at different prices, several items told apart by the position number an act cites.
"""

from __future__ import annotations

import dataclasses
import functools
import unicodedata
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from provero.figures import (
    HALF_KOPECK,
    ZERO,
    exact,
    quotient,
    read_figure,
    read_index,
    to_kopeck,
)
from provero.grades import GRADE_IN_NAME, grade_key
from provero.keys import code_key, is_rate_code, position_key
from provero.strict_xml import (
    attribute,
    attribute_fields,
    child_element,
    child_text,
    field_map,
    local_tag,
    parse_xml,
    path_text,
    tag_key,
)
from provero.unit_normalizer import parse_unit

# Every name the parser reads money from, as an attribute or an element (matched without case).
# The anonymizer scales exactly these, so an anonymized package gives the same findings with every
# amount scaled (tests/test_anonymizer_invariance.py); a new alias added here is scaled there too.
ESTIMATE_PRICE_FIELDS = ("unitPrice", "priceCurr", "pricePerUnit", "price")
ESTIMATE_BASE_PRICE_FIELDS = ("basePrice", "priceBase", "pz")
ESTIMATE_COST_FIELDS = ("Total", "Current", "Cost")
# Money elements of the Minstroy local estimate schema (LocalEstimateBaseIndexMethod 1.09 and later).
OFFICIAL_MONEY_FIELDS = (
    "Base",
    "PricePerUnitCur",
    "PriceTotalCur",
    "PricePerUnitBase",
    "PriceTotalBase",
    "PriceBase",
    "PriceCurrent",
)
# An official estimate item is a rate (Cost) or a resource priced on its own.
_OFFICIAL_RESOURCES = ("material", "machine", "equipment", "transport")
ITEM_FIELDS = field_map(
    code=("code", "justification", "cipher"),
    name=("name", "caption"),
    unit=("unit", "units", "measure"),
    grade=("grade", "materialGrade"),
    qty=("qty", "quantity", "volume"),
    index=("index", "priceIndex"),
    price=ESTIMATE_PRICE_FIELDS,
    base_price=ESTIMATE_BASE_PRICE_FIELDS,
    number=("number", "num"),
)


@dataclass(frozen=True)
class EstimateItem:
    """Single approved line item from a Minstroy/GGE or Grand-Smeta estimate."""

    code: str
    name: str
    unit: str
    material_grade: str
    approved_qty: Decimal
    unit_price: Decimal
    section: str = ""
    price_index: Decimal = Decimal("1")
    # «Номер позиции по смете»: Cost/Num of the official schema, Number of Grand-Smeta.
    position: str = ""
    # The numbers of the other positions this item stands for: one rate given several times in a
    # section at one price (`one_item_per_price`).
    more_positions: tuple[str, ...] = ()
    # What tells the item apart from another one of the same rate and section: its position number,
    # or its place among them, «(2)», when the estimate gives them no numbers of their own.
    variant: str = ""

    @functools.cached_property
    def key(self) -> str:
        """What names the position everywhere: «section::code», with its number when a rate repeats."""
        place = f"{self.section}::{self.code}" if self.section else self.code
        return f"{place}#{self.variant}" if self.variant else place

    @functools.cached_property
    def numbers(self) -> frozenset[str]:
        """The position numbers an act line or a journal row may cite this item by."""
        return frozenset(filter(None, map(position_key, (self.position, *self.more_positions))))


@dataclass(frozen=True)
class ParsedEstimate:
    """Parsed estimate with composite section::code items and optional VAT/index metadata."""

    object_id: str
    items: dict[str, EstimateItem]
    vat_rate_pct: Decimal | None = None
    source_format: str = "gge"


def _estimate_price_ratio(root: ET.Element) -> Decimal | None:
    """Current to base price ratio of the whole estimate (EstimatePrice), for items priced in base only."""
    for estimate in root.iter():
        if tag_key(estimate.tag) != "estimateprice":
            continue
        parts = (
            [child_element(estimate, "Total")]
            if child_element(estimate, "Total") is not None
            else [child_element(estimate, name) for name in ("Building", "Mounting", "Restoration")]
        )
        base = current = Decimal("0")
        for part in parts:
            if part is None:
                continue
            raw_base, raw_current = path_text(part, "PriceBase"), path_text(part, "PriceCurrent")
            if raw_base is None or raw_current is None:
                return None
            base += read_figure(raw_base, "EstimatePrice.PriceBase")
            current += read_figure(raw_current, "EstimatePrice.PriceCurrent")
        return quotient(current, base, "EstimatePrice") if base > 0 else None
    return None


class StatedPosition(NamedTuple):
    """A position as the document states it."""

    element: ET.Element
    item: EstimateItem
    price: Decimal  # what its amounts come to, before a derived price is rounded to the kopeck


def _official_item(item: ET.Element, section: str, ratio: Decimal | None) -> StatedPosition | None:
    """An estimate item of the Minstroy schema: a rate (Cost) or a resource (Material and others).

    The approved quantity is QuantityTotal, with coefficients. The unit price is what a KS-2 shows:
    the item's current total divided by that quantity. An estimate priced in base only is brought to
    current prices with its own current-to-base ratio.
    """
    if not len(item):  # a compact item keeps everything in attributes
        return None
    cost = child_element(item, "Cost")
    resource = next((ch for ch in item if tag_key(ch.tag) in _OFFICIAL_RESOURCES), None)
    body = cost if cost is not None else resource
    if body is None or child_element(body, "Code") is None:
        # Not the official shape: the item's own code sits next to its Cost (older exports).
        return None
    raw_code = path_text(body, "Code") or ""
    prefix = path_text(body, "Prefix") or ""
    # Prefix «ГЭСН» and Code «06-01-001-01» print as one rate code; a Code may already carry it.
    code = raw_code if code_key(raw_code).startswith(code_key(prefix)) else f"{prefix}{raw_code}"
    if not code:
        raise ValueError("Estimate <Item> missing required code / <Code>")
    if cost is not None:
        raw_qty = path_text(cost, "QuantityTotal") or path_text(cost, "Quantity")
    else:
        raw_qty = path_text(body, "ConsumptionTotal") or path_text(body, "Consumption")
    qty = read_figure(raw_qty, f"{code}.qty")
    name = path_text(body, "Name") or ""

    current_total = path_text(item, "Totals", "Current")
    per_unit_current = (
        path_text(cost, "PerUnit", "Current", "Total")
        if cost is not None
        else path_text(body, "PricePerUnitCur")
    )
    base_total = path_text(item, "Totals", "Base")
    if current_total is not None and qty > 0:
        where = f"{code}.Totals.Current"
        unit_price = quotient(read_figure(current_total, where), qty, where)
    elif per_unit_current is not None:
        unit_price = read_figure(per_unit_current, f"{code}.PerUnit.Current")
    elif base_total is not None and ratio is not None and qty > 0:
        where = f"{code}.Totals.Base"
        unit_price = quotient(read_figure(base_total, where) * ratio, qty, where)
    else:
        raise ValueError(f"Missing price or Cost for estimate item {code}")
    named = GRADE_IN_NAME.search(name)
    position = EstimateItem(
        code=code,
        name=name,
        unit=path_text(body, "Unit") or "",
        material_grade=named.group(0) if named else "",
        approved_qty=qty,
        unit_price=to_kopeck(unit_price),
        section=section,
        price_index=ratio or Decimal("1"),
        position=path_text(body, "Num") or "",
    )
    return StatedPosition(item, position, unit_price)


def price_doubt(item: EstimateItem) -> Decimal:
    """How far the item's price may stand from the true one: half a kopeck a unit, and half a kopeck
    on the item's whole volume when the price was divided out of a rounded total."""
    return HALF_KOPECK + HALF_KOPECK / max(item.approved_qty, _SMALLEST_VOLUME)


# A smaller volume is worth less than a kopeck at any price an estimate holds.
_SMALLEST_VOLUME = Decimal("1e-9")


def _same_work(item: EstimateItem, place: int) -> tuple[object, ...]:
    """What positions of one code and section must share to be one work: the unit with its scale and
    the grade. A «code» with no digit in it («дог. цена», «--») names no rate, so the name counts too."""
    try:
        unit = parse_unit(item.unit)
        measure: tuple[object, ...] = (unit.dimension, unit.scale_to_base)
    except ValueError:  # «0 м3»: the line's own check reports the unit
        measure = (item.unit,)
    name: object = ""
    if not is_rate_code(item.code):
        name = " ".join(unicodedata.normalize("NFKC", item.name).lower().split()) or place
    return (*measure, grade_key(item.material_grade), name)


def by_rate(positions: Iterable[EstimateItem]) -> list[list[int]]:
    """The places of the positions that have one code and one section, for every such pair."""
    groups: dict[tuple[str, str], list[int]] = {}
    for place, item in enumerate(positions):
        groups.setdefault((item.section, code_key(item.code)), []).append(place)
    return list(groups.values())


def one_item_per_price(positions: Iterable[EstimateItem]) -> dict[str, EstimateItem]:
    """The estimate's positions by key, with a rate given several times in one section put together.

    A real estimate repeats a rate within a section: the same concrete under ten footings, the same
    material under every work that uses it. Positions of one code, unit, grade and price are one item
    here: their volumes add up, and the act is checked against the sum. Prices are one when they differ
    by rounding only (`works_by_price`). Positions of one code that differ in price, unit or grade stay
    apart, with keys «section::code#position number»: the act line cites the number of the one it bills.
    """
    items: dict[str, EstimateItem] = {}
    listed = list(positions)
    for places in by_rate(listed):
        members = [listed[place] for place in places]
        for item in members if len(members) == 1 else _priced_apart(members):
            if item.key in items:
                raise ValueError(
                    f"Duplicate estimate item code {item.code!r} in section {item.section or '<root>'!r}"
                )
            items[item.key] = item
    return items


def _priced_apart(members: list[EstimateItem]) -> list[EstimateItem]:
    """The positions of one code and section, those of one price put together, in estimate order."""
    works = works_by_price(members)
    if not works:
        return [dataclasses.replace(item, variant=f"({n})") for n, item in enumerate(members, start=1)]
    out: list[EstimateItem] = []
    for places in sorted(sorted(together) for prices in works for together in prices):
        first, *more = (members[place] for place in places)
        out.append(
            dataclasses.replace(
                first,
                approved_qty=sum((item.approved_qty for item in more), first.approved_qty),
                unit_price=of_the_largest_volume(first, *more).unit_price,
                more_positions=tuple(item.position for item in more),
            )
        )
    return out if len(out) == 1 else [dataclasses.replace(item, variant=item.position) for item in out]


def of_the_largest_volume(*items: EstimateItem) -> EstimateItem:
    """The position whose price rounding has moved the least, the first of two alike."""
    return max(items, key=lambda item: item.approved_qty)


def works_by_price(members: Sequence[EstimateItem]) -> list[list[list[int]]]:
    """The positions of one code and section by their work and its price: for each work (one unit, one
    grade) the places of its positions, those of one price together.

    The position numbers are what shows two positions and not one exported twice. Without a number of
    its own for each, nothing is put together, and the answer is empty: a limit doubled by a faulty
    export would let the same work be paid for twice.
    """
    numbers = {position_key(item.position) for item in members}
    if "" in numbers or len(numbers) < len(members):
        return []
    works: dict[tuple[object, ...], dict[Decimal, list[int]]] = {}
    for place, item in enumerate(members):
        works.setdefault(_same_work(item, place), {}).setdefault(item.unit_price, []).append(place)
    found: list[list[list[int]]] = []
    for prices in works.values():
        # Each price is an interval, the price give or take its doubt. Taken from the lowest up, an
        # interval joins the others while all of them still have a common point.
        together: list[list[int]] = []
        highest = ZERO
        doubts = {price: min(price_doubt(members[p]) for p in places) for price, places in prices.items()}
        for price in sorted(prices, key=lambda price: price - doubts[price]):
            top = price + doubts[price]
            if together and price - doubts[price] <= highest:
                together[-1] += prices[price]
                highest = min(highest, top)
            else:
                together.append(list(prices[price]))
                highest = top
        found.append(together)
    return found


@exact
def parse_estimate_full(gge_xml: str) -> ParsedEstimate:
    """Parse Minstroy .gge (compact or hierarchical RIM/BIM/VOR) or Grand-Smeta XML."""
    root = parse_xml(gge_xml)
    root_tag = local_tag(root.tag).lower()

    source_format = "grand-smeta" if root_tag in {"document", "grandsmeta"} else "gge"
    official_object = child_element(root, "Object") if root_tag == "construction" else None
    object_id = (
        attribute(root, "objectId", "ObjectCode", "Code", "Number", "Caption")
        or child_text(root, "ObjectCode", "ObjectId", "Cipher", "ObjectName", "Caption")
        or (path_text(official_object, "Estimate", "Num") if official_object is not None else None)
        or "UNKNOWN-OBJECT"
    ).strip()

    raw_vat = attribute(root, "vatRate", "VatRate", "NdsRate") or child_text(
        root, "VatRate", "NdsRate", "VAT"
    )
    vat_rate: Decimal | None = None
    if raw_vat is not None:
        vat_rate = read_figure(raw_vat, "vatRate")
        if vat_rate > Decimal("100"):
            raise ValueError(f"VatRate must be in [0, 100], got {vat_rate}")

    positions = read_positions(root)
    if not positions:
        raise ValueError("Estimate XML contains zero <Item>/<Position> records")
    return ParsedEstimate(
        object_id=object_id,
        items=one_item_per_price([position.item for position in positions]),
        vat_rate_pct=vat_rate,
        source_format=source_format,
    )


@exact
def read_positions(root: ET.Element) -> list[StatedPosition]:
    """The positions in document order, a repeated rate as often as it stands."""
    raw_doc_idx = attribute(root, "index", "PriceIndex") or child_text(
        root, "PriceIndex", "BaseToCurrentIndex"
    )
    doc_index = read_index(raw_doc_idx, "docIndex", Decimal("1"))

    positions: list[StatedPosition] = []
    official_ratio = _estimate_price_ratio(root)

    def _walk(node: ET.Element, current_section: str, current_index: Decimal) -> None:
        tag = local_tag(node.tag)
        tag_l = tag_key(node.tag)

        sec = current_section
        idx = current_index
        if tag_l in {"section", "chapter", "razdel"}:
            sec_id = (
                attribute(node, "number", "num", "id", "code", "caption", "title")
                or child_text(node, "Number", "Code")
                or ""
            ).strip()
            if sec_id:
                sec = sec_id
            sec_idx_raw = attribute(node, "index", "PriceIndex") or child_text(
                node, "SectionIndex", "PriceIndex"
            )
            idx = read_index(sec_idx_raw, f"section.{sec}.index", idx)

        if tag_l == "item" and (official := _official_item(node, sec, official_ratio)) is not None:
            positions.append(official)
            return

        if tag_l in {"item", "position"}:
            attrs, _ = attribute_fields(node, ITEM_FIELDS)
            code = (attrs.get("code") or child_text(node, "Code", "Justification", "Cipher") or "").strip()
            if not code:
                raise ValueError(f"Estimate <{tag}> missing required code / <Code>")

            name = (attrs.get("name") or child_text(node, "Name", "Caption") or "").strip()
            unit = (attrs.get("unit") or child_text(node, "Unit", "Units", "Measure") or "").strip()
            grade = (
                attrs.get("grade") or child_text(node, "MaterialGrade", "Grade", "MaterialSpec") or ""
            ).strip()

            raw_qty = attrs.get("qty") or child_text(node, "Quantity", "Volume", "Qty")
            approved_qty = read_figure(raw_qty, f"{code}.qty")

            raw_item_idx = attrs.get("index") or child_text(node, "Index", "PriceIndex")
            item_index = read_index(raw_item_idx, f"{code}.index", idx)

            raw_curr_price = attrs.get("price") or child_text(node, *ESTIMATE_PRICE_FIELDS)
            raw_base_price = attrs.get("base_price") or child_text(node, *ESTIMATE_BASE_PRICE_FIELDS)

            if raw_curr_price is not None:
                price = read_figure(raw_curr_price, f"{code}.unitPrice")
            elif raw_base_price is not None:
                price = read_figure(raw_base_price, f"{code}.basePrice") * item_index
            else:
                raw_total_cost = child_text(node, *ESTIMATE_COST_FIELDS)
                if raw_total_cost is None:
                    raise ValueError(f"Missing price or Cost for estimate item {code}")
                total_cost = read_figure(raw_total_cost, f"{code}.Cost")
                if approved_qty <= 0:
                    raise ValueError(f"Cannot derive unitPrice when quantity <= 0 for {code}")
                price = quotient(total_cost, approved_qty, f"{code}.Cost")

            item = EstimateItem(
                code=code,
                name=name,
                unit=unit,
                material_grade=grade,
                approved_qty=approved_qty,
                unit_price=price if raw_curr_price is not None else to_kopeck(price),
                section=sec,
                price_index=item_index,
                position=attrs.get("number", ""),
            )
            positions.append(StatedPosition(node, item, price))
            return

        for child in node:
            _walk(child, sec, idx)

    _walk(root, "", doc_index)
    return positions


def parse_gge_estimate(gge_xml: str) -> tuple[str, dict[str, EstimateItem]]:
    """Backward-compatible wrapper returning (object_id, items_by_key)."""
    parsed = parse_estimate_full(gge_xml)
    return parsed.object_id, parsed.items
