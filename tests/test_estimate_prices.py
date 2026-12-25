"""Where the price of an estimate position comes from, and what the program says about the other figures.

An act is blamed for a price above the estimate's. So the estimate's price is one the document states,
never one made of direct costs or of an average index; and a figure that may be a coefficient, but is
not in the price, is named. A silent guess would stop honest acts line by line.
"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Any

import pytest

from provero.anonymizer import ConstructionAnonymizer
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.estimate import MAX_NAME, ParsedEstimate, parse_estimate_full
from provero.messages_ru import detail_ru
from reliability_lab import properties
from reliability_lab.oracle import disagreements
from reliability_lab.packages import random_package

RATE = "ГЭСН06-01-001-01"


def _act(price: str, qty: str = "10", unit: str = "м3", number: str = "1") -> str:
    total = (Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))
    return (
        f'<KS2Act actId="7" date="2026-02-03" actTotal="{total}"><Line lineNo="1" code="{RATE}" unit="{unit}" '
        f'qty="{qty}" unitPrice="{price}" total="{total}" estimatePosition="{number}"/></KS2Act>'
    )


def _audit(gge: str, *acts: str) -> ConstructionAuditResult:
    settings: dict[str, Any] = {"prior_ks6a_cumulative": {}, "known_prior_act_ids": set()}
    result = audit_construction_package(gge, list(acts), **settings)
    assert disagreements(gge, list(acts), result, **settings) == []
    return result


def _kinds(result: ConstructionAuditResult) -> list[str]:
    return [f.finding_type for f in result.findings]


def _named(result: ConstructionAuditResult) -> list[str]:
    return [name for gap in result.not_checked if gap.kind == "FIGURE_NOT_READ" for name in gap.names]


# ---- The Minstroy schema -----------------------------------------------------------------------------------


def _official(*items: str, total: str = "") -> str:
    """An estimate laid out as LocalEstimateBaseIndexMethod 1.09 is, cut down to what the reader looks at."""
    price = f"<EstimatePrice><Total><PriceCurrent>{total}</PriceCurrent></Total></EstimatePrice>"
    return (
        "<Construction><Object><Num>02-01</Num><Name>Жилой дом</Name><Estimate><Num>02-01-01</Num>"
        f"{price if total else ''}<Sections><Section><Code>1</Code><Name>Каркас</Name>"
        f"<Items>{''.join(items)}</Items></Section></Sections></Estimate></Object></Construction>"
    )


def _rate(
    qty: str = "100",
    total: str = "",
    per_unit: str = "",
    inside: str = "",
    beside: str = "",
    number: str = "1",
) -> str:
    unit = f"<PerUnit><Current><Total>{per_unit}</Total></Current></PerUnit>" if per_unit else ""
    totals = f"<Totals><Base>12345</Base><Current>{total}</Current></Totals>" if total else ""
    return (
        f"<Item><Cost><Num>{number}</Num><Prefix>ГЭСН</Prefix><Code>06-01-001-01</Code><Name>Бетон</Name>"
        f"<Quantity>80</Quantity><QuantityTotal>{qty}</QuantityTotal><Unit>м3</Unit>{unit}{inside}</Cost>"
        f"{beside}{totals}</Item>"
    )


def _coefficients() -> str:
    """Winter work and a cramped site, as the schema states them for a position."""
    values = "".join(f"<Value><Final>{k}</Final></Value>" for k in ("1.15", "1.07"))
    return f"<Coefficients><Coefficient><Values>{values}</Values></Coefficient></Coefficients>"


OVERHEADS = "<Overheads><Total><Current>9000</Current></Total></Overheads>"


def test_the_price_of_an_official_position_is_its_whole_cost_by_its_volume() -> None:
    # Direct costs are 100 a unit. With the coefficients, overheads and profit the position costs
    # 15 000 for 100 units, and an act bills 150: that is the approved price, not an overcharge.
    gge = _official(
        _rate(total="15000.00", per_unit="100.00", inside=_coefficients(), beside=OVERHEADS), total="15000"
    )
    (item,) = parse_estimate_full(gge).items.values()
    assert (item.approved_qty, item.unit_price, item.unread) == (Decimal(100), Decimal("150.00"), ())
    fine = _audit(gge, _act("150.00"))
    assert _kinds(fine) == [] and {gap.kind for gap in fine.not_checked} == set()
    assert _kinds(_audit(gge, _act("150.03"))) == ["PRICE_OVERCHARGE"]


@pytest.mark.parametrize(
    "position",
    [
        _rate(per_unit="100.00", inside=_coefficients()),
        _rate(per_unit="100.00", beside=OVERHEADS),
        _rate(per_unit="100.00", inside="<Resources><Material><Code>1</Code></Material></Resources>"),
        _rate(per_unit="100.00", beside="<Amendments><Amendment>1.2</Amendment></Amendments>"),
        _rate(),  # no price in current prices at all: the index is applied to the totals of the estimate
        _rate(qty="100", beside="<Totals><Base>12345</Base></Totals>"),
    ],
)
def test_a_price_is_never_made_of_direct_costs_or_of_an_average_index(position: str) -> None:
    result = _audit(_official(position, total="99999"), _act("150.00"))
    assert (result.verdict, _kinds(result)) == ("BLOCKED_MALFORMED", ["MALFORMED_XML"])
    said = detail_ru(result.findings[0].detail)
    assert RATE in said and "нет полной цены в текущем уровне цен" in said and "Выгрузите смету" in said


def test_a_price_per_unit_is_enough_where_nothing_comes_on_top_of_it() -> None:
    alone = _rate(per_unit="150.00")
    material = (
        "<Item><Material><Num>1</Num><Code>ГЭСН06-01-001-01</Code><Name>Бетон</Name><Unit>м3</Unit>"
        "<ConsumptionTotal>100</ConsumptionTotal><PricePerUnitCur>150.00</PricePerUnitCur></Material></Item>"
    )
    for position in (alone, material):
        gge = _official(position)
        assert _kinds(_audit(gge, _act("150.00"))) == []
        assert _kinds(_audit(gge, _act("151.00"))) == ["PRICE_OVERCHARGE"]
    # A position with no volume has nothing to bill at any price: it does not close the estimate.
    empty = _official(_rate(total="15000.00"), _rate(qty="0", beside=OVERHEADS, number="2"))
    assert [item.approved_qty for item in parse_estimate_full(empty).items.values()] == [Decimal(100)]


@pytest.mark.parametrize(
    "total, apart", [("15001.5", False), ("15002.5", True), ("14000", True), ("", False)]
)
def test_the_own_total_of_an_official_estimate_is_held_to_its_positions(total: str, apart: bool) -> None:
    # Each total of the schema may be a whole rouble. More than that is a cost outside the positions, or
    # an index to the total: the act is then held to prices that are not all there is.
    result = _audit(_official(_rate(total="15000.00"), total=total), _act("150.00"))
    assert result.verdict == "VERIFIED"
    assert ("ESTIMATE_TOTAL_APART" in {gap.kind for gap in result.not_checked}) is apart


def test_what_stands_deeper_belongs_to_another_element() -> None:
    # The index and the VAT of a position are not those of the document, and the number of a section is
    # not taken from its first position.
    gge = (
        '<GgeEstimate objectId="O"><Section><Item code="A-1" qty="10" basePrice="100"><Index>2</Index>'
        '<VAT>20</VAT><Number>7</Number></Item><Item code="A-2" qty="10" basePrice="100"/></Section></GgeEstimate>'
    )
    estimate = parse_estimate_full(gge)
    assert [(item.section, item.unit_price) for item in estimate.items.values()] == [
        ("", Decimal("200.00")),
        ("", Decimal("100.00")),
    ]
    assert estimate.vat_rate_pct is None


def test_the_own_file_of_an_estimate_program_is_refused_with_advice() -> None:
    # It keeps resources and coefficients and works the price out when it opens the estimate.
    own = (
        '<?xml version="1.0" encoding="windows-1251"?><Document ProgramVersion="15.3" Generator="GrandSmeta">'
        '<Chapters><Chapter Caption="Каркас"><Position Caption="Бетон" Number="1" Code="ФЕР06-01-001-01" '
        'Units="100 м3"><Quantity Fx="6" Result="6"/></Position></Chapter></Chapters></Document>'
    )
    result = _audit(own, _act("150.00"))
    assert (result.verdict, _kinds(result)) == ("BLOCKED_MALFORMED", ["MALFORMED_XML"])
    said = detail_ru(result.findings[0].detail)
    assert "внутренний XML сметной программы" in said and "«Экспорт в ГГЭ»" in said


# ---- A plain XML with prices of positions ----------------------------------------------------------------------


def _plain(fields: str = 'unitPrice="100.00"', inside: str = "", head: str = "") -> str:
    return (
        f'<GgeEstimate objectId="O"{head}><Section number="1"><Item code="{RATE}" name="Бетон" unit="м3" '
        f'qty="100" number="1" {fields}>{inside}</Item></Section></GgeEstimate>'
    )


SILENT = [  # every figure is in the price, agrees with it, or is a label
    _plain(),
    _plain('unitPrice="100.00" total="10000"'),
    _plain('unitPrice="100.00" total="10001.4"'),  # a total to a rouble, and half a kopeck a unit
    _plain('unitPrice="100.00" basePrice="17.2"'),  # another level of prices says nothing of this one
    _plain('basePrice="25" index="4"'),
    _plain('basePrice="25"', head=' priceIndex="4"'),
    _plain('unitPrice="100.00" basePrice="25" index="4"'),
    _plain('total="10000"'),
    _plain('unitPrice="100.00" K="1" surcharge="0"'),
    _plain(inside="<Cost><Total>10000</Total></Cost>"),
    _plain(inside="<Quantity>100</Quantity><Resources><Resource code='1' number='2'/></Resources>"),
    _plain(head=' vatRate="22" date="2026" version="2.1"'),
]


@pytest.mark.parametrize("gge", SILENT)
def test_a_figure_that_agrees_with_the_price_is_no_matter(gge: str) -> None:
    result = _audit(gge, _act("100.00"))
    assert result.verdict == "VERIFIED" and _named(result) == []


@pytest.mark.parametrize(
    "gge, names",
    [
        (_plain('unitPrice="100.00" K="1.15"'), ["K"]),
        (_plain('unitPrice="100.00" K="1,15" winter="15%"'), ["K", "winter"]),
        (_plain(inside='<Coefficients><Coefficient value="1.15"/></Coefficients>'), ["Coefficient.value"]),
        (_plain(inside="<WinterSurcharge>15 %</WinterSurcharge>"), ["WinterSurcharge"]),
        (_plain(inside='<Resource qty="2" price="30"/>'), ["Resource.qty", "Resource.price"]),
        # Known names that say something else than the price and the volume taken.
        (_plain('unitPrice="100.00" total="11500"'), ["total"]),
        (_plain('unitPrice="100.00" priceCurr="115"'), ["priceCurr"]),
        (_plain('unitPrice="100.00" volume="120"'), ["volume"]),
        (_plain('unitPrice="100.00" index="9.5"'), ["index"]),
        (_plain('unitPrice="100.00" basePrice="25" index="9.5"'), ["index"]),
    ],
)
def test_a_figure_the_price_is_taken_without_is_named_with_its_lines(gge: str, names: list[str]) -> None:
    result = _audit(gge, _act("100.00"))
    assert result.verdict == "VERIFIED"
    assert [(gap.act_id, gap.lines, list(gap.names)) for gap in result.not_checked] == [("7", (1,), names)]
    # The act that holds the coefficient is stopped, and the same answer says where to look.
    dearer = _audit(gge, _act("115.00"))
    assert _kinds(dearer) == ["PRICE_OVERCHARGE"] and _named(dearer) == names


@pytest.mark.parametrize(
    "gge, names",
    [
        (_plain(head=' priceIndex="9.5"'), ["priceIndex"]),
        (_plain(head=' reduction="0.97"'), ["GgeEstimate.reduction"]),
        (_plain().replace('number="1">', 'number="1" factor="1.2">', 1), ["Section.factor"]),
        (_plain().replace("</Section>", "<Limited>3.1</Limited></Section>"), ["Limited"]),
    ],
)
def test_a_figure_of_the_whole_estimate_is_named_once(gge: str, names: list[str]) -> None:
    result = _audit(gge, _act("100.00"))
    assert [(gap.kind, gap.act_id, list(gap.names)) for gap in result.not_checked] == [
        ("FIGURE_NOT_READ", "", names)
    ]


def test_a_name_is_no_longer_than_a_line_of_the_report() -> None:
    long = f'{"z" * 5000}="7"'
    result = _audit(_plain('unitPrice="100.00" ' + long, head=" " + long), _act("100.00"))
    assert _named(result) == [("GgeEstimate." + "z" * 60)[:MAX_NAME], "z" * MAX_NAME]


def test_positions_put_together_keep_the_names_of_all_their_figures() -> None:
    items = "".join(
        f'<Item code="{RATE}" unit="м3" qty="10" unitPrice="100.00" number="{n}"{more}/>'
        for n, more in ((1, ""), (2, ' K="1.15"'), (3, ' winter="1.2" K="1.3"'))
    )
    (item,) = parse_estimate_full(f"<GgeEstimate>{items}</GgeEstimate>").items.values()
    assert (item.approved_qty, item.unread) == (Decimal(30), ("K", "winter"))
    # Merged boundary positions (qty=1, 2 kopecks apart) keep a common price within both rounding intervals
    # so billing either position in another unit does not trigger a false price overcharge.
    boundary = (
        '<GgeEstimate objectId="O">'
        f'<Item code="{RATE}" unit="3 м2" qty="1" unitPrice="4721.10" number="5"/>'
        f'<Item code="{RATE}" unit="3 м2" qty="1" unitPrice="4721.12" number="25"/>'
        "</GgeEstimate>"
    )
    (merged,) = parse_estimate_full(boundary).items.values()
    assert merged.unit_price == Decimal("4721.11")
    assert _kinds(_audit(boundary, _act("157370.67", qty="0.03", unit="100 м2", number="25"))) == []


# ---- The lab holds the reader to its word -----------------------------------------------------------------------


def test_no_figure_of_an_estimate_is_passed_over_in_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = random.Random(20261222)
    made = [random_package(rng).estimate for _ in range(1500)]
    # The estimates with a figure that no price is made with.
    aside = (" K=", " winter=", "<Coefficient ", " reduction=")
    estimates = [gge for gge in made if any(name in gge for name in aside)]
    assert len(estimates) > 200
    assert [bad for gge in estimates for bad in properties.estimate_violations(gge, rng)] == []

    def says_nothing(gge: str) -> ParsedEstimate:
        parsed = parse_estimate_full(gge)
        for item in parsed.items.values():
            object.__setattr__(item, "unread", ())
        return ParsedEstimate(parsed.object_id, parsed.items, parsed.vat_rate_pct, parsed.source_format)

    monkeypatch.setattr(properties, "parse_estimate_full", says_nothing)
    found = {bad for gge in estimates for bad in properties.estimate_violations(gge, rng)}
    assert {"K", "value", "winter", "total", "reduction"} <= {bad.split()[2] for bad in found}


# ---- The anonymized copy ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("scale", ["0.2", "0.5", "1.07", "3"])
def test_the_copy_of_an_estimate_keeps_its_positions_and_its_total(scale: str) -> None:
    # One rate at two near prices, worked out of totals: apart in the original, and so in the copy.
    # The own total of the estimate stands by them, or two roubles and a half a position off.
    items = _rate(total="15000.00"), _rate(qty="50", total="7501.50", number="2"), _rate(qty="0", number="3")
    for total, apart in (("22501", False), ("22510", True)):
        gge = _official(*items, total=total)
        acts = [_act("150.00"), _act("150.03", "5", number="2").replace('"7"', '"8"')]
        anonymizer = ConstructionAnonymizer(price_scale=Decimal(scale), shift_days=30)
        copy, copies, _ = anonymizer.anonymize_texts(gge, acts, [])
        before, after = _audit(gge, *acts), _audit(copy, *copies)
        assert (before.verdict, after.verdict) == ("VERIFIED", "VERIFIED")
        for result in (before, after):
            assert ("ESTIMATE_TOTAL_APART" in {gap.kind for gap in result.not_checked}) is apart
        assert "15000" not in copy and "22501" not in copy
        prices = [item.unit_price for item in parse_estimate_full(copy).items.values()]
        assert len(set(prices)) == len(prices) == 2


def test_the_copy_hides_a_figure_the_program_does_not_know() -> None:
    # The check only names such a figure, and it may be money: the copy has the name and no amount.
    gge = _plain(
        'unitPrice="100.00" K="1.15" ourCost="87654.32"', "<Margin>4321.09</Margin>", ' plan="98765"'
    )
    act = _act("100.00").replace(' lineNo="1"', ' lineNo="1" ourPrice="76543.21"')
    said = ["GgeEstimate.plan", "K", "ourCost", "Margin"]
    for scale in ("1.5", "1"):
        anonymizer = ConstructionAnonymizer(price_scale=Decimal(scale))
        copy, (act_copy,), _ = anonymizer.anonymize_texts(gge, [act], [])
        assert _named(_audit(copy, act_copy)) == _named(_audit(gge, act)) == said
        for secret in ("87654", "4321", "98765", "76543", "1.15"):
            assert secret not in copy + act_copy
