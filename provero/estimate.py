"""The approved estimate: what a position is, and how each XML format states it.

- the Minstroy schema of a local estimate (Order 783/pr, files .gge), to which estimate programs export;
- a plain XML of sections and positions with their prices, for a system that writes the file itself. An
  estimate laid out as a table becomes one (`provero.estimate_table`).

A price is the one the document states: the total of a position over its volume, or a price per unit
that is the whole price. It is never made up from direct costs or from an index that the estimate applies
to its totals: an act would be blamed for a guess. A figure of the plain XML that neither goes into the
price and the volume nor agrees with them is named in the answer: it may be a coefficient.

Sections keep the volumes of one rate apart. A rate repeated in one section is one item with the
volumes added, or, at different prices, several items told apart by the position number an act cites.
A position may have no rate code at all: a contract estimate (Order 841/pr) names its works by a number
and in words. Such positions are never put together.
"""

from __future__ import annotations

import dataclasses
import functools
import unicodedata
import xml.etree.ElementTree as ET  # nosec B405
from collections.abc import Collection, Iterable, Iterator, Sequence, Sized
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

from provero.figures import (
    HALF_KOPECK,
    ZERO,
    exact,
    figure_or_none,
    quotient,
    read_figure,
    read_index,
    to_kopeck,
)
from provero.grades import grade_in_name, grade_key
from provero.keys import code_key, has_no_rate_code, is_rate_code, name_key, position_key
from provero.strict_xml import (
    attribute,
    child_element,
    child_text,
    field_map,
    local_tag,
    parse_xml,
    path_text,
    tag_key,
)
from provero.unit_normalizer import parse_unit

# The names the parser reads money from, as an attribute or an element (matched without case).
ESTIMATE_PRICE_FIELDS = ("unitPrice", "priceCurr", "pricePerUnit", "price")
ESTIMATE_BASE_PRICE_FIELDS = ("basePrice", "priceBase", "pz")
ESTIMATE_COST_FIELDS = ("Total", "Current", "Cost")
# An official estimate item is a rate (Cost) or a resource priced on its own.
_OFFICIAL_RESOURCES = ("material", "machine", "equipment", "transport")
# With any of these beside it a price per unit is not the whole price of a position.
_ON_TOP_OF_A_UNIT = frozenset(
    {
        *("overheads", "profits", "resources", "amendments", "coefficients"),
        *("transport", "warehousecur", "loadpercent", "idlepercent"),
    }
)
# An index to the base prices, of the document, of a section or of a position.
_INDEX_FIELDS = ("index", "priceIndex", "sectionIndex", "baseToCurrentIndex")
# The fields of a plain position by the names of its attributes and elements.
ITEM_FIELDS = field_map(
    code=("code", "justification", "cipher"),
    name=("name", "caption"),
    unit=("unit", "units", "measure"),
    grade=("grade", "materialGrade", "materialSpec"),
    qty=("qty", "quantity", "volume"),
    index=_INDEX_FIELDS,
    price=ESTIMATE_PRICE_FIELDS,
    base_price=ESTIMATE_BASE_PRICE_FIELDS,
    cost=ESTIMATE_COST_FIELDS,
    number=("number", "num"),
)
_ITEM_FIELDS_FAST: dict[str, str] = {
    **ITEM_FIELDS,
    "unitPrice": "price",
    "priceCurr": "price",
    "pricePerUnit": "price",
    "basePrice": "base_price",
    "priceBase": "base_price",
    "materialGrade": "grade",
    "materialSpec": "grade",
    "priceIndex": "index",
    "sectionIndex": "index",
    "baseToCurrentIndex": "index",
    "Total": "cost",
    "Current": "cost",
    "Cost": "cost",
}
# The fields whose figures say nothing against the price taken.
_ASIDE = frozenset({"code", "name", "unit", "grade", "number", "base_price"})
# Names of labels: a figure under them is no part of a price either.
_LABELS = frozenset(
    {
        *("id", "guid", "sysid", "lineno", "row", "date", "year", "quarter", "month", "day"),
        *("region", "currency", "inn", "kpp", "version", "schemaversion", "programversion"),
    }
)
_INDEX_KEYS = frozenset(name.lower() for name in _INDEX_FIELDS)
_COST_KEYS = frozenset(name.lower() for name in ESTIMATE_COST_FIELDS)
# What a plain estimate says of itself and of its sections.
_HEADER_FIELDS = (
    _LABELS
    | _INDEX_KEYS
    | {
        *("objectid", "objectcode", "objectname", "cipher", "code", "number", "num", "name"),
        *("caption", "title", "vatrate", "ndsrate", "vat"),
    }
)
_SECTIONS = frozenset({"section", "chapter", "razdel"})
MAX_NAME = 60
_ONE = Decimal(1)


@dataclass(frozen=True)
class EstimateItem:
    """An approved position, or several of one price put together."""

    code: str  # "" for a position without a rate code
    name: str
    unit: str
    material_grade: str
    approved_qty: Decimal
    unit_price: Decimal
    section: str = ""
    # «Номер позиции по смете»: Cost/Num of the official schema.
    position: str = ""
    # The numbers of the other positions this item stands for: one rate given several times in a
    # section at one price (`one_item_per_price`).
    more_positions: tuple[str, ...] = ()
    # What tells the item apart from another one of the same rate and section, or from the others
    # without a code: its position number, or its place among them, «(2)», when the estimate gives them
    # no numbers of their own.
    variant: str = ""
    # The names of the figures it states and the price is taken without: perhaps a coefficient or a
    # surcharge. A total that is not the price by the volume is among them.
    unread: tuple[str, ...] = ()

    @functools.cached_property
    def key(self) -> str:
        """What names the position everywhere: «section::code», with its number when a rate repeats and
        when there is no code: «1::#5»."""
        place = f"{self.section}::{self.code}" if self.section else self.code
        return f"{place}#{self.variant}" if self.variant else place

    @functools.cached_property
    def numbers(self) -> frozenset[str]:
        """The position numbers an act line or a journal row may cite this item by."""
        return frozenset(filter(None, map(position_key, (self.position, *self.more_positions))))

    @functools.cached_property
    def words(self) -> str:
        """The name as it is compared with the name of a line."""
        return name_key(self.name)


@dataclass(frozen=True)
class ParsedEstimate:
    """An estimate: its positions by key, and what it says for all of them."""

    object_id: str
    items: dict[str, EstimateItem]
    vat_rate_pct: Decimal | None = None
    source_format: str = "gge"  # or "xml", the plain one, or "table", the plain one made of a table
    # The same as `EstimateItem.unread`, stated outside the positions: for a section or for all of them.
    unread: tuple[str, ...] = ()
    # The estimate's own total in current prices is not what its positions come to.
    total_apart: bool = False


class StatedPosition(NamedTuple):
    """A position as the document states it."""

    element: ET.Element
    item: EstimateItem
    price: Decimal  # what its amounts come to
    worth: Decimal  # its cost in the estimate: the one it states, else the volume by the price
    derived: bool  # the price is worked out of a total or a base price, and the item has it to a kopeck


class OwnTotal(NamedTuple):
    """The total an estimate states for all of it: current prices, no VAT."""

    element: ET.Element
    attribute: str  # "" when the total is the text of the element
    text: str


@dataclass
class _Index:
    """An index of a document or of a section, and whether a price was made with it."""

    name: str = ""
    value: Decimal = _ONE
    used: bool = False


def _official_item(item: ET.Element, section: str) -> StatedPosition | None:
    """An estimate item of the Minstroy schema: a rate (Cost) or a resource (Material and others).

    The approved quantity is QuantityTotal, with the coefficients to the volume. The price is what a
    KS-2 shows: the position's total in current prices over that quantity. The coefficients, overheads,
    profit and the resources outside the rate are in that total.
    """
    if not len(item):  # a plain item keeps everything in attributes
        return None
    cost = child_element(item, "Cost")
    resource = next((ch for ch in item if tag_key(ch.tag) in _OFFICIAL_RESOURCES), None)
    body = cost if cost is not None else resource
    if body is None or child_element(body, "Code") is None:
        # Not the official shape: the item's own code sits next to its Cost.
        return None
    raw_code = path_text(body, "Code") or ""
    prefix = path_text(body, "Prefix") or ""
    # Prefix «ГЭСН» and Code «06-01-001-01» print as one rate code; a Code may already carry it.
    code = raw_code if code_key(raw_code).startswith(code_key(prefix)) else f"{prefix}{raw_code}"
    if not code:
        raise ValueError(f"Estimate item number {path_text(body, 'Num') or ''!r} missing required <Code>")
    if has_no_rate_code(code):  # «--»
        code = ""
    if cost is not None:
        raw_qty = path_text(cost, "QuantityTotal") or path_text(cost, "Quantity")
    else:
        raw_qty = path_text(body, "ConsumptionTotal") or path_text(body, "Consumption")
    name, num = path_text(body, "Name") or "", path_text(body, "Num") or ""
    what = code or f"#{num}"
    qty = read_figure(raw_qty, f"{what}.qty")
    total = path_text(item, "Totals", "Current")
    if total is not None and qty > 0:
        where = f"{what}.Totals.Current"
        worth = read_figure(total, where)
        unit_price = quotient(worth, qty, where)
    else:
        unit_price = _whole_unit_price(item, body, what, qty)
        worth = unit_price * qty
    position = EstimateItem(
        code=code,
        name=name,
        unit=path_text(body, "Unit") or "",
        material_grade=grade_in_name(name),
        approved_qty=qty,
        unit_price=to_kopeck(unit_price),
        section=section,
        position=num,
    )
    return StatedPosition(item, position, unit_price, worth, derived=True)


def _whole_unit_price(item: ET.Element, body: ET.Element, what: str, qty: Decimal) -> Decimal:
    """The current price per unit of a position without a total in current prices, if nothing comes on top
    of it. Direct costs without overheads and profit are not what an act bills."""
    stated = path_text(body, "PerUnit", "Current", "Total") or path_text(body, "PricePerUnitCur")
    if qty == 0:  # none of it may be billed, at any price
        stated = stated or "0"
    elif any(tag_key(part.tag) in _ON_TOP_OF_A_UNIT for part in (*item, *body) if part is not body):
        stated = None
    if stated is None:
        raise ValueError(f"No whole price in current prices for estimate item {what}")
    return read_figure(stated, f"{what}.PerUnit.Current")


def _plain_item(node: ET.Element, section: str, index: _Index) -> StatedPosition:
    """A position of the plain XML. Its fields are its attributes and elements, or the elements of its
    <Cost>. Every figure goes into the volume and the price, agrees with them, or is named as unread."""
    cost = child_element(node, "Cost") if len(node) else None
    read = [child for owner in (node, cost) if owner is not None for child in owner] if len(node) else []
    stated = (
        [*node.attrib.items(), *((local_tag(child.tag), child.text or "") for child in read)]
        if read
        else node.attrib.items()
    )
    fields: dict[str, str] = {}
    extras: list[tuple[str, str, str, bool]] = []
    fields_get = _ITEM_FIELDS_FAST.get
    aside = _ASIDE
    labels = _LABELS
    for name, value in stated:
        stripped = value.strip()
        if not stripped:
            continue
        field = fields_get(name)
        if field is None:
            lower = name.lower()
            field = fields_get(lower)
            if field is None:
                if lower not in labels:
                    extras.append((name, "", stripped, False))
                continue
        if field not in fields:
            fields[field] = stripped
            if field == "cost" or field == "index":
                extras.append((name, field, stripped, True))
        elif field not in aside:
            extras.append((name, field, stripped, False))
    code, number = fields.get("code", ""), fields.get("number", "")
    if has_no_rate_code(code):  # «--» and an empty field are one: the name and the number stand for it
        if cost is not None and len(cost):  # by the Minstroy schema every position has a code
            raise ValueError(f"Estimate item number {number!r} missing required <Code>")
        if not name_key(fields.get("name", "")):
            raise ValueError(f"Estimate <{local_tag(node.tag)}> has neither a rate code nor a name")
        code = ""
    what = code or f"#{number}"
    qty = read_figure(fields.get("qty"), f"{what}.qty")
    own_index = read_index(fields.get("index"), f"{what}.index", index.value)
    if "price" in fields:
        price = read_figure(fields["price"], f"{what}.unitPrice")
    elif "base_price" in fields:
        price = read_figure(fields["base_price"], f"{what}.basePrice") * own_index
    elif "cost" not in fields:
        raise ValueError(f"Missing price or Cost for estimate item {what}")
    elif qty == 0:
        raise ValueError(f"Cannot derive unitPrice when quantity <= 0 for {what}")
    else:
        price = quotient(read_figure(fields["cost"], f"{what}.Cost"), qty, f"{what}.Cost")

    base = figure_in(fields.get("base_price", ""))
    indexed = base is not None and (base * own_index - price).copy_abs() <= HALF_KOPECK * (own_index + 1)
    if indexed and "index" not in fields:
        index.used = True
    taken = {"qty": qty, "price": price, "index": own_index if indexed else _ONE}
    cost_stated = figure_in(fields.get("cost", ""))
    own_cost = cost_stated is not None and comes_to(cost_stated, qty, price)
    unread = []
    if extras:
        for name, field, stripped, is_first in extras:
            if is_first and field == "cost":
                figure: Decimal | None = cost_stated
                product = own_cost
            elif is_first and field == "index":
                figure = own_index
                product = False
            else:
                figure = figure_in(stripped)
                product = field == "cost" and figure is not None and comes_to(figure, qty, price)
            if (
                figure is not None
                and figure != 0
                and not product
                and figure != taken.get("price" if field == "cost" else field, _ONE)
            ):
                unread.append(name)
    if read:
        deeper = _said((part for part in node.iter() if part is not node), read)
        unread += _strangers(deeper, _LABELS | {"code", "number", "num"})
    item = EstimateItem(
        code=code,
        name=fields.get("name", ""),
        unit=fields.get("unit", ""),
        material_grade=fields.get("grade", ""),
        approved_qty=qty,
        unit_price=price if "price" in fields else to_kopeck(price),
        section=section,
        position=number,
        unread=_names(unread),
    )
    worth = cost_stated if own_cost and cost_stated is not None else price * qty
    return StatedPosition(node, item, price, worth, derived="price" not in fields)


def comes_to(cost: Decimal, qty: Decimal, price: Decimal) -> bool:
    """Whether a cost is the volume by the price, as far as rounding tells: the price is stated to a
    kopeck, and the cost may be a whole rouble."""
    return (cost - price * qty).copy_abs() <= HALF_KOPECK * qty + 1


def _names(unread: Iterable[str]) -> tuple[str, ...]:
    """The names to show, each once and none longer than a line of a report."""
    return tuple(dict.fromkeys(name[:MAX_NAME] for name in unread))


def _stated_index(node: ET.Element) -> _Index | None:
    """The index a document or a section states for the base prices in it."""
    for name, value in (*node.attrib.items(), *((local_tag(child.tag), child.text or "") for child in node)):
        if name.lower() in _INDEX_KEYS and value.strip():
            return _Index(name, read_index(value, name, _ONE))
    return None


def _said(
    elements: Iterable[ET.Element], read: Collection[ET.Element | tuple[ET.Element, str]] = ()
) -> Iterator[tuple[str, str]]:
    """What elements say, each thing by the name to show: their attributes and their texts, but the texts
    of the elements and the attributes already read."""
    for element in elements:
        tag = local_tag(element.tag)
        for name, value in element.attrib.items():
            if (element, name) not in read:
                yield f"{tag}.{name}", value
        if element.text and element not in read:
            yield tag, element.text


def _strangers(said: Iterable[tuple[str, str]], known: Collection[str]) -> Iterator[str]:
    """The names of the figures among them that are not known."""
    for name, value in said:
        if name.rpartition(".")[2].lower() not in known and says_something(value):
            yield name


def says_something(value: str) -> bool:
    """Whether a value is a figure that can change a price: zero and one cannot."""
    return figure_in(value) not in (None, ZERO, _ONE)


def figure_in(text: str) -> Decimal | None:
    """The figure a text is, a percentage too."""
    return figure_or_none(text.rstrip("% \n\t"))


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
    """The places of the positions that have one code and one section, for every such pair. A position
    without a code is a work of its own."""
    groups: dict[tuple[str, str | int], list[int]] = {}
    for place, item in enumerate(positions):
        groups.setdefault((item.section, code_key(item.code) or place), []).append(place)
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
    listed = _named_apart(positions)
    for places in by_rate(listed):
        members = [listed[place] for place in places]
        for item in members if len(members) == 1 else _priced_apart(members):
            if item.key in items:
                raise ValueError(
                    f"Duplicate estimate item code {item.code!r} in section {item.section or '<root>'!r}"
                )
            items[item.key] = item
    return items


def _named_apart(positions: Iterable[EstimateItem]) -> list[EstimateItem]:
    """The positions, each of those without a code with what its key tells it apart by: the number, and
    where a section has the number twice, the place among them as well."""
    listed = list(positions)
    alike: dict[tuple[str, str], list[int]] = {}
    for place, item in enumerate(listed):
        if not item.code:
            alike.setdefault((item.section, position_key(item.position)), []).append(place)
    for (_, number), places in alike.items():
        for n, place in enumerate(places, start=1):
            # A number holds no space, so «5 (2)» is no number of another position.
            variant = number if number and len(places) == 1 else f"{number} ({n})".lstrip()
            listed[place] = dataclasses.replace(listed[place], variant=variant)
    return listed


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
                unit_price=_merged_price((first, *more)),
                more_positions=tuple(item.position for item in more),
                unread=_names(name for item in (first, *more) for name in item.unread),
            )
        )
    return out if len(out) == 1 else [dataclasses.replace(item, variant=item.position) for item in out]


def of_the_largest_volume(*items: EstimateItem) -> EstimateItem:
    """The position whose price rounding has moved the least, the first of two alike."""
    return max(items, key=lambda item: item.approved_qty)


def _merged_price(items: Sequence[EstimateItem]) -> Decimal:
    """A price within every merged position's rounding interval, nearest to the largest-volume one."""
    chosen = of_the_largest_volume(*items).unit_price
    low = max(item.unit_price - price_doubt(item) for item in items)
    high = min(item.unit_price + price_doubt(item) for item in items)
    if low <= chosen <= high:
        return chosen
    return to_kopeck(low if chosen < low else high)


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
    """The estimate in either format of this module."""
    root = parse_xml(gge_xml)
    if tag_key(root.tag) == "document" and attribute(root, "Generator", "DocumentType") is not None:
        # The file an estimate program keeps for itself: it works a price out of the resources, the
        # coefficients, the overheads and the profit whenever it opens the estimate.
        raise ValueError("The own format of an estimate program states no prices of positions")
    building = child_element(root, "Object")
    names = ("ObjectCode", "ObjectId", "Cipher", "ObjectName", "Caption")
    object_id = (
        attribute(root, "objectId", "ObjectCode", "Code", "Number", "Caption")
        or child_text(root, *names)
        or (child_text(building, *names) if building is not None else None)
        or path_text(root, "Object", "Estimate", "Num")
        or "UNKNOWN-OBJECT"
    )
    raw_vat = attribute(root, "vatRate", "NdsRate") or child_text(root, "VatRate", "NdsRate", "VAT")
    vat_rate: Decimal | None = None
    if raw_vat is not None:
        vat_rate = read_figure(raw_vat, "vatRate")
        if vat_rate > Decimal("100"):
            raise ValueError(f"VatRate must be in [0, 100], got {vat_rate}")

    positions, official, unread = _read(root)
    if not positions:
        raise ValueError("Estimate XML contains zero <Item>/<Position> records")
    return ParsedEstimate(
        object_id=object_id,
        items=one_item_per_price([position.item for position in positions]),
        vat_rate_pct=vat_rate,
        source_format="gge" if official else "table" if attribute(root, "layout") == "table" else "xml",
        unread=() if official else unread,
        total_apart=_total_apart(root, positions),
    )


def _total_apart(root: ET.Element, positions: Sequence[StatedPosition]) -> bool:
    """Whether the estimate's total in current prices is not the sum of its positions."""
    stated = own_total(root)
    total = ZERO if stated is None else read_figure(stated.text, "EstimatePrice.Total")
    return total > 0 and (total - worth_of(positions)).copy_abs() > total_doubt(positions)


def own_total(root: ET.Element) -> OwnTotal | None:
    """Where an estimate states its own total: the element of the Minstroy schema, or a cost the root of
    a plain estimate has for itself."""
    for name, value in root.attrib.items():
        if name.lower() in _COST_KEYS and value.strip():
            return OwnTotal(root, name, value)
    element = next((child for child in root if tag_key(child.tag) in _COST_KEYS and not len(child)), root)
    if element is root:
        for name in ("Object", "Estimate", "EstimatePrice", "Total", "PriceCurrent"):
            if (inner := child_element(element, name)) is None:
                return None
            element = inner
    return OwnTotal(element, "", element.text) if element.text and element.text.strip() else None


def worth_of(positions: Iterable[StatedPosition]) -> Decimal:
    """What the positions come to in the estimate."""
    return sum((position.worth for position in positions), ZERO)


def total_doubt(parts: Sized) -> Decimal:
    """How far a total may stand from its parts: each of these amounts may be a whole rouble."""
    return Decimal(len(parts) + 1)


@exact
def read_positions(root: ET.Element) -> list[StatedPosition]:
    """The positions in document order, a repeated rate as often as it stands."""
    return _read(root)[0]


def _read(root: ET.Element) -> tuple[list[StatedPosition], bool, tuple[str, ...]]:
    """The positions, whether any is stated by the Minstroy schema, and the names of the figures around
    them that no price is made with."""
    positions: list[StatedPosition] = []
    around: list[ET.Element] = []
    indices: list[_Index] = []
    official = False

    def walk(node: ET.Element, section: str, index: _Index) -> None:
        nonlocal official
        raw_tag = node.tag
        tag = "item" if raw_tag == "Item" else "section" if raw_tag == "Section" else tag_key(raw_tag)
        if tag in {"item", "position"}:
            by_schema = _official_item(node, section) if tag == "item" else None
            official = official or by_schema is not None
            positions.append(by_schema or _plain_item(node, section, index))
            return
        around.append(node)
        if tag in _SECTIONS:
            section = (
                attribute(node, "number", "num", "id", "code", "caption", "title")
                or child_text(node, "Number", "Code")
                or section
            )
        if (tag in _SECTIONS or node is root) and (stated := _stated_index(node)) is not None:
            index.used = True  # another one stands in its place here
            index = stated
            indices.append(index)
        for child in node:
            walk(child, section, index)

    walk(root, "", _Index())
    unread = [index.name for index in indices if not index.used and index.value != 1]
    stated = own_total(root)
    read = (
        ()
        if stated is None
        else ((stated.element, stated.attribute) if stated.attribute else stated.element,)
    )
    unread += _strangers(_said(around, read), _HEADER_FIELDS)
    return positions, official, _names(unread)


def parse_gge_estimate(gge_xml: str) -> tuple[str, dict[str, EstimateItem]]:
    """Backward-compatible wrapper returning (object_id, items_by_key)."""
    parsed = parse_estimate_full(gge_xml)
    return parsed.object_id, parsed.items
