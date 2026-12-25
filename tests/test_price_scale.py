"""The anonymized copy of a package gets the findings of the package (docs/FORMAL_MODEL.md, theorem 10).

Amounts multiplied and rounded one by one drift across the tolerances of the check: three kopecks above
the approved price become one, two kopecks of rounding become three. The lab puts random packages in XML
through the same question (`reliability_lab.properties.copy_violations`); here their acts are tables,
and the cases that once went wrong are written out.
"""

from __future__ import annotations

import csv
import itertools
import random
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from provero.act import ParsedKS2Act, parse_ks2_act_full
from provero.anonymizer import ConstructionAnonymizer
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.keys import act_key
from provero.price_scale import PriceScale, ScaledAct
from provero.tabular_io import tabular_ks2_to_xml
from reliability_lab import properties
from reliability_lab.packages import random_package

SCALES = ("0.2", "0.8", "1", "1.07", "3")
HEAD = [
    *("№ п/п", "Номер позиции по смете", "Раздел", "Код", "Наименование работ", "Ед. изм.", "Марка"),
    *("Количество", "Цена, руб.", "Сумма, руб.", "Тип акта", "Исходный акт"),
]


def _write_table(path: Path, act_xml: str, lines_on_a_page: int) -> None:
    """An act as a table with a heading, page sums or the act's total, a VAT row and signatures."""
    act = parse_ks2_act_full(act_xml)
    day = act.act_date.strftime("%d.%m.%Y") if act.act_date else ""
    rows: list[list[object]] = [
        ["Подрядчик: ООО «Ромашка»"],
        ["", "Номер документа", "Дата составления"],
        ["", act.act_id, day],
        list(HEAD),
    ]
    page = Decimal(0)
    for n, line in enumerate(act.lines, start=1):
        where = (line.line_no, line.estimate_position, line.section, line.code, line.name, line.unit)
        money = (line.billed_qty, line.unit_price, line.claimed_total)
        kind = ("СТОРНО", act.ref_act_id) if act.is_storno else ("", "")
        rows.append([*where, line.material_grade, *(format(amount, "f") for amount in money), *kind])
        page += line.claimed_total
        if lines_on_a_page and (n % lines_on_a_page == 0 or n == len(act.lines)):
            rows.append(["", "", "", "", "Итого", "", "", "", "", page])
            page = Decimal(0)
    printed = None if lines_on_a_page else act.printed_total
    totals = (("Итого", printed), ("Сумма НДС", act.declared_vat_rub), ("Всего с НДС", act.printed_gross))
    rows += [["", "", "", "", label, "", "", "", "", rub] for label, rub in totals if rub is not None]
    rows.append(["Сдал", "прораб", "", "Иванов И. И."])
    with path.open("w", encoding="utf-8", newline="") as out:
        csv.writer(out, delimiter=";").writerows(rows)


def _findings(answer: ConstructionAuditResult, codes: dict[str, str]) -> Counter[tuple[str, str, int, str]]:
    return Counter(
        (f.finding_type, codes.get(act_key(f.act_id), f.act_id), f.line_no, f.gge_code)
        for f in answer.findings
    )


@pytest.mark.parametrize("seed", range(4))
def test_a_copy_of_acts_in_tables_gets_the_findings_of_the_original(tmp_path: Path, seed: int) -> None:
    rng = random.Random(seed)
    compared = 0
    for n in range(60):
        package = random_package(rng)
        settings = package.settings()
        if settings["vat_rate_pct"] is not None or settings["accepted_on"] is not None:
            continue  # what only 1C knows is not in the copy
        folder = tmp_path / str(n)
        folder.mkdir()
        estimate = folder / "estimate.xml"
        estimate.write_text(package.estimate, encoding="utf-8")
        acts = [folder / f"{i}.csv" for i in range(len(package.acts))]
        try:
            for path, text in zip(acts, package.acts, strict=True):
                _write_table(path, text, rng.choice((0, 0, 2)))
        except ValueError:
            continue  # the lab's own malformed act
        accepted = sorted(settings["known_prior_act_ids"] or ())
        anonymizer = ConstructionAnonymizer(
            price_scale=Decimal(rng.choice(SCALES)), price_spread=Decimal(n % 3 * 25), draw=rng, shift_days=30
        )
        stats = anonymizer.anonymize_package(
            gge_path=estimate, ks2_paths=acts, out_dir=folder / "copy", known_acts=accepted
        )
        copied, *copies = (
            (folder / "copy" / stats.names[str(path)]).read_text(encoding="utf-8")
            for path in (estimate, *acts)
        )
        original = audit_construction_package(
            package.estimate, list(map(tabular_ks2_to_xml, acts)), **settings
        )
        if settings["known_prior_act_ids"] is not None:
            settings["known_prior_act_ids"] = set(stats.known_acts)
        copy = audit_construction_package(copied, copies, **settings)
        codes = {key: code for (prefix, key), code in anonymizer._codes.items() if prefix == "АКТ"}
        assert _findings(copy, {}) == _findings(original, codes), n
        assert copy.verdict == original.verdict
        written = "".join(path.read_text(encoding="utf-8") for path in (folder / "copy").iterdir())
        assert "Ромашка" not in written and "Иванов" not in written
        compared += 1
    assert compared > 20


def _estimate(*items: tuple[str, str, str], vat: str = "22") -> str:
    """An estimate of positions (number, unit, price) of one rate, 1 000 units each."""
    body = "".join(
        f'<Item code="ГЭСН06-01-001-01" name="Работа" number="{n}" unit="{unit}" qty="1000" unitPrice="{price}"/>'
        for n, unit, price in items
    )
    return f'<GgeEstimate objectId="O" vatRate="{vat}">{body}</GgeEstimate>'


def _act(
    number: str,
    *lines: tuple[str, str, str, str, str],
    ref: str = "",
    totals: str = "",
    day: str = "2026-01-31",
) -> str:
    """An act of lines (position, unit, quantity, price, cost); a correction when it names an act."""
    body = "".join(
        f'<Line lineNo="{i}" code="ГЭСН06-01-001-01" estimatePosition="{at}" unit="{unit}" qty="{qty}" '
        f'unitPrice="{price}" total="{cost}"/>'
        for i, (at, unit, qty, price, cost) in enumerate(lines, start=1)
    )
    kind = f' actType="STORNO" refActId="{ref}"' if ref else ""
    return f'<KS2Act actId="{number}" date="{day}"{kind}{totals}>{body}</KS2Act>'


# What stood on the edge of a tolerance, and what the check says about the original.
EDGES: dict[str, tuple[str, list[str], list[str]]] = {
    "three kopecks above the price": (
        _estimate(("1", "м3", "100.00")),
        [_act("1", ("1", "м3", "10", "100.03", "1000.30"))],
        ["PRICE_OVERCHARGE"],
    ),
    "two kopecks above the price": (
        _estimate(("1", "м3", "100.00")),
        [_act("1", ("1", "м3", "10", "100.02", "1000.20"))],
        [],
    ),
    "a price of a larger unit": (
        _estimate(("1", "100 м3", "1433.33")),
        [_act("1", ("1", "м3", "250", "14.33", "3582.50"))],
        [],
    ),
    "prices a kopeck of rounding apart": (
        _estimate(("1", "м3", "100.00"), ("2", "м3", "100.01")),
        [_act("1", ("", "м3", "10", "100.00", "1000.00"))],
        [],
    ),
    "prices two kopecks apart": (
        _estimate(("1", "м3", "100.00"), ("2", "м3", "100.02"), ("3", "м3", "100.03")),
        [_act("1", ("2", "м3", "10", "100.02", "1000.20"), ("", "м3", "10", "100.00", "1000.00"))],
        ["AMBIGUOUS_SECTION_CODE"],
    ),
    "prices of a kopeck or two": (
        _estimate(("1", "шт", "0.01"), ("2", "шт", "0.03"), ("3", "шт", "0.05")),
        [_act("1", ("1", "шт", "100", "0.01", "1.00"), ("3", "шт", "100", "0.05", "5.00"))],
        [],
    ),
    "a cost three kopecks off": (
        _estimate(("1", "м3", "100.00")),
        [_act("1", ("1", "м3", "10", "100.00", "1000.03"))],
        ["ARITHMETIC_MISMATCH"],
    ),
    "a VAT row a rouble and a kopeck off": (
        _estimate(("1", "м3", "100.00")),
        [_act("1", ("1", "м3", "10", "100.00", "1000.00"), totals=' vatTotal="221.01"')],
        ["VAT_MISMATCH"],
    ),
    "a VAT row at the old rate": (
        _estimate(("1", "м3", "100.00")),
        [_act("1", ("1", "м3", "10", "100.00", "1000.00"), totals=' vatTotal="200.00"')],
        ["VAT_MISMATCH"],
    ),
    "one act number in two alphabets": (
        _estimate(("1", "м3", "100.00")),
        [
            _act("КС-1", ("1", "м3", "10", "100.00", "1000.00")),
            _act("KC-1", ("1", "м3", "10", "100.00", "1000.00")),
        ],
        ["DUPLICATE_ACT_ID"],
    ),
    "a correction at the price of its act": (
        # The act is cheaper than the estimate, and the correction returns what the act was paid.
        _estimate(("1", "м3", "100.00")),
        [
            _act("9", ("1", "м3", "-5", "90.05", "-450.25"), ref="8"),
            _act("8", ("1", "м3", "10", "90.03", "900.30")),
        ],
        [],
    ),
    "a correction of a small sum": (
        _estimate(("1", "кг", "0.02")),
        [
            _act("8", ("1", "кг", "3", "0.02", "0.06")),
            _act("9", ("1", "кг", "-1", "0.02", "-0.02"), ref="8"),
        ],
        [],
    ),
    "the volume runs out with the last act of the day": (
        _estimate(("1", "м3", "100.00")),
        [
            _act("10", ("1", "м3", "600", "100.00", "60000.00")),
            _act("9", ("1", "м3", "600", "100.00", "60000.00")),
        ],
        ["DOUBLE_BILLING"],
    ),
}


@pytest.mark.parametrize("scale", SCALES)
@pytest.mark.parametrize("edge", sorted(EDGES))
def test_what_stood_on_the_edge_of_a_tolerance_stays_there(edge: str, scale: str) -> None:
    gge, acts, expected = EDGES[edge]
    original = audit_construction_package(gge, acts)
    assert [f.finding_type for f in original.findings] == expected
    anonymizer = ConstructionAnonymizer(price_scale=Decimal(scale), shift_days=90)
    estimate, copies, _ = anonymizer.anonymize_texts(gge, acts)
    copy = audit_construction_package(estimate, copies)
    codes = {key: code for (prefix, key), code in anonymizer._codes.items() if prefix == "АКТ"}
    assert _findings(copy, {}) == _findings(original, codes)


@pytest.mark.parametrize("scale", ["0.2", "3"])
@pytest.mark.parametrize("vat", ["", "10", "20", "22"])
def test_the_total_of_an_act_of_a_few_roubles_gets_the_same_answer(vat: str, scale: str) -> None:
    """«Всего по акту» without a VAT row, a kopeck at a time past every sum the check compares it with.
    A scheduled run found one the copy lost: -0,52 beside -0,50, two kopecks of rounding taken for a tax."""
    answers: Counter[tuple[str, ...]] = Counter()
    for kopecks, sign in itertools.product((15, 50, 201), (1, -1)):
        cost = Decimal(kopecks) / 100
        gge = _estimate(("1", "м3", str(cost)), vat=vat).replace(' vatRate=""', "")
        for more in range(-4, kopecks // 4 + 4):
            line = ("1", "м3", str(sign), str(cost), str(sign * cost))
            gross = f' actTotalWithVat="{sign * (cost + Decimal(more) / 100)}"'
            acts = [_act("1", line, ref="0" if sign < 0 else "", totals=gross)]
            anonymizer = ConstructionAnonymizer(price_scale=Decimal(scale))
            estimate, copies, accepted = anonymizer.anonymize_texts(gge, acts, ["0"])
            was, now = (
                tuple(f.finding_type for f in answer.findings)
                for answer in (
                    audit_construction_package(gge, acts, {"ГЭСН06-01-001-01": 1}, known_prior_act_ids={"0"}),
                    audit_construction_package(
                        estimate, copies, {"ГЭСН06-01-001-01": 1}, known_prior_act_ids=set(accepted)
                    ),
                )
            )
            assert was == now, (acts, copies)
            answers[was] += 1
    assert set(answers) == {(), ("ACT_TOTAL_MISMATCH",)}


def test_a_replay_of_an_accepted_act_is_seen_in_the_copy() -> None:
    gge = _estimate(("1", "м3", "100.00"))
    acts = [_act("7", ("1", "м3", "10", "100.00", "1000.00"))]
    estimate, copies, accepted = ConstructionAnonymizer(shift_days=30).anonymize_texts(gge, acts, ["6", "7"])
    copy = audit_construction_package(estimate, copies, known_prior_act_ids=set(accepted))
    assert [f.finding_type for f in copy.findings] == ["DUPLICATE_ACT_ID"]

    # 1. Cross-unit storno floor (from nightly Long run seed 5176302643513, package 21370) and no -0.00.
    cross_est = (
        '<GgeEstimate objectId="O"><Item code="ФЕР11-01-002-04" name="Работа" unit="100 м3" qty="0.25" '
        'unitPrice="1146.84" number="1" grade="D500"/></GgeEstimate>'
    )
    cross_acts = [
        '<KS2Act actId="КС-3"><Line lineNo="1" code="ФЕР11-01-002-04" unit="1000 м3 грунта" qty="0.0125" '
        'unitPrice="11468.40" total="143.34" estimatePosition="1" grade="D500"/>'
        '<Line lineNo="2" code="ФЕР11-01-002-04" unit="л" qty="2000" unitPrice="0.00" total="0.02" '
        'estimatePosition="1" grade="D500"/></KS2Act>',
        '<KS2Act actId="КС-2С" actType="STORNO" refActId="КС-3"><Line lineNo="1" code="ФЕР11-01-002-04" '
        'unit="л" qty="-50000" unitPrice="0.00" total="-0.01" estimatePosition="1" grade="A600C"/></KS2Act>',
    ]
    orig_cross = audit_construction_package(cross_est, cross_acts)
    est_c, acts_c, _ = ConstructionAnonymizer(price_scale=Decimal("0.5")).anonymize_texts(
        cross_est, cross_acts
    )
    copy_cross = audit_construction_package(est_c, acts_c)
    assert [f.finding_type for f in orig_cross.findings] == [f.finding_type for f in copy_cross.findings]
    assert 'unitPrice="-0.00"' not in "".join(acts_c)

    # 2. Partial left (beyond) volume tracking in storno price comparison.
    part_est = (
        '<GgeEstimate objectId="O" vatRate="20"><Item code="ГЭСН06-01-001-01" name="Бетон" number="1" '
        'unit="м3" qty="100" unitPrice="100.10" grade="B25"/></GgeEstimate>'
    )
    part_acts = [
        '<KS2Act actId="1" date="2026-01-10">'
        '<Line lineNo="1" code="ГЭСН06-01-001-01" estimatePosition="1" unit="м3" qty="10" '
        'unitPrice="100.00" total="1000.00" grade="B25"/>'
        '<Line lineNo="2" code="ГЭСН06-01-001-01" estimatePosition="1" unit="м3" qty="10" '
        'unitPrice="100.06" total="1000.60" grade="B25"/></KS2Act>',
        '<KS2Act actId="2" date="2026-01-15" actType="STORNO" refActId="1">'
        '<Line lineNo="1" code="ГЭСН06-01-001-01" estimatePosition="1" unit="м3" qty="-10.5" '
        'unitPrice="100.00" total="-1050.00" grade="B15"/></KS2Act>',
    ]
    orig_part = audit_construction_package(part_est, part_acts)
    est_p, acts_p, _ = ConstructionAnonymizer(price_scale=Decimal("0.5")).anonymize_texts(part_est, part_acts)
    copy_part = audit_construction_package(est_p, acts_p)
    assert [f.finding_type for f in orig_part.findings] == ["STORNO_PRICE_MISMATCH"]
    assert [f.finding_type for f in copy_part.findings] == ["STORNO_PRICE_MISMATCH"]

    # 3. Cheap act+storno far below estimate avoids clamping both prices to 0.01 under scale < 1.
    low_est = (
        '<GgeEstimate objectId="O" vatRate="20"><Item code="ГЭСН06-01-001-01" name="Бетон" number="1" '
        'unit="м3" qty="100" unitPrice="10.00" grade="B25"/></GgeEstimate>'
    )
    low_acts = [
        '<KS2Act actId="1" date="2026-01-10"><Line lineNo="1" code="ГЭСН06-01-001-01" estimatePosition="1" '
        'unit="м3" qty="10" unitPrice="2.00" total="20.00" grade="B25"/></KS2Act>',
        '<KS2Act actId="2" date="2026-01-15" actType="STORNO" refActId="1"><Line lineNo="1" '
        'code="ГЭСН06-01-001-01" estimatePosition="1" unit="м3" qty="-5" unitPrice="2.03" '
        'total="-10.15" grade="B15"/></KS2Act>',
    ]
    orig_low = audit_construction_package(low_est, low_acts)
    est_l, acts_l, _ = ConstructionAnonymizer(price_scale=Decimal("0.5")).anonymize_texts(low_est, low_acts)
    copy_low = audit_construction_package(est_l, acts_l)
    assert [f.finding_type for f in orig_low.findings] == ["STORNO_PRICE_MISMATCH"]
    assert [f.finding_type for f in copy_low.findings] == ["STORNO_PRICE_MISMATCH"]

    # 4. Cross-unit storno (100 т estimate, т act slightly below estimate, кг storno) keeps mismatch under x0.2.
    ton_est = (
        '<GgeEstimate objectId="O" vatRate="22"><Section number="2">'
        '<Item code="ФЕР11-01-002-04" name="Работа" unit="100 т" qty="25" unitPrice="5462.27" number="3" grade="А500С"/>'
        "</Section></GgeEstimate>"
    )
    ton_acts = [
        '<KS2Act actId="КС-2" date="2025-11-22"><Line lineNo="1" code="ФЕР11-01-002-04" section="2" '
        'estimatePosition="3" unit="т" qty="1250" unitPrice="54.62" total="68275.00" grade="А500С"/></KS2Act>',
        '<KS2Act actId="КС-2С" date="2026-01-01" actType="STORNO" refActId="КС-2"><Line lineNo="1" '
        'code="ФЕР11-01-002-04" section="2" estimatePosition="3" unit="кг" qty="-25000" unitPrice="0.04" '
        'total="-1000.00" grade="А500С"/></KS2Act>',
    ]
    orig_ton = audit_construction_package(ton_est, ton_acts)
    est_t, acts_t, _ = ConstructionAnonymizer(
        price_scale=Decimal("0.2"), price_spread=Decimal("50"), draw=random.Random(1)
    ).anonymize_texts(ton_est, ton_acts)
    copy_ton = audit_construction_package(est_t, acts_t)
    assert [f.finding_type for f in orig_ton.findings] == ["STORNO_PRICE_MISMATCH"]
    assert [f.finding_type for f in copy_ton.findings] == ["STORNO_PRICE_MISMATCH"]


@pytest.mark.parametrize("factor", ["0", "-1", "1.0000001", "NaN", "Infinity"])
def test_a_factor_that_no_amount_can_take_is_refused(factor: str) -> None:
    with pytest.raises(ValueError, match="price_scale"):
        ConstructionAnonymizer(price_scale=Decimal(factor))


def test_an_act_the_check_refuses_has_no_copy() -> None:
    gge = _estimate(("1", "м3", "100.00"))
    act = _act("7", ("1", "м3", "10", "100.00", "1000.00")).replace(
        "<KS2Act ", '<KS2Act actTotalWithVat="-0.02" '
    )
    assert [f.finding_type for f in audit_construction_package(gge, [act]).findings] == ["MALFORMED_XML"]
    with pytest.raises(ValueError, match="Negative value disallowed"):
        ConstructionAnonymizer(price_scale=Decimal("0.2")).anonymize_texts(gge, [act])


def test_a_copy_that_would_get_another_answer_is_not_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    estimate, act = tmp_path / "estimate.xml", tmp_path / "act.xml"
    estimate.write_text(_estimate(("1", "м3", "100.00")), encoding="utf-8")
    act.write_text(_act("7", ("1", "м3", "10", "100.00", "1000.00")), encoding="utf-8")

    def anonymize(folder: str) -> None:
        ConstructionAnonymizer(price_scale=Decimal("0.8")).anonymize_package(
            gge_path=estimate, ks2_paths=[act], out_dir=tmp_path / folder
        )

    anonymize("copy")
    assert len(list((tmp_path / "copy").iterdir())) == 2

    def forgotten(self: PriceScale, act: object) -> ScaledAct:
        """The act keeps its prices while those of the estimate are multiplied by 0.8."""
        lines = [(line.unit_price, line.claimed_total) for line in act.lines]  # type: ignore[attr-defined]
        return ScaledAct(lines, None, None, None)

    monkeypatch.setattr(PriceScale, "act", forgotten)
    with pytest.raises(ValueError, match="answer of the original: PRICE_OVERCHARGE in act 1, line 1"):
        anonymize("refused")
    assert not (tmp_path / "refused").exists()


def test_the_lab_notices_amounts_multiplied_one_by_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check of theorem 10 must fail when the copy is made the simple way."""

    def one_by_one(self: PriceScale, act: ParsedKS2Act) -> ScaledAct:
        def scaled(rub: Decimal) -> Decimal:
            return (rub * self._factor).quantize(Decimal("0.01"))

        lines = [(scaled(line.unit_price), scaled(line.claimed_total)) for line in act.lines]
        sums = (act.printed_total, act.declared_vat_rub, act.printed_gross)
        return ScaledAct(lines, *(None if rub is None else scaled(rub) for rub in sums))

    def broken(packages: int) -> int:
        rng, found = random.Random(3), 0
        for _ in range(packages):
            package = random_package(rng)
            answer = audit_construction_package(package.estimate, package.acts, **package.settings())
            found += bool(
                properties.copy_violations(package.estimate, package.acts, answer, rng, **package.settings())
            )
        return found

    assert broken(60) == 0
    monkeypatch.setattr(PriceScale, "act", one_by_one)
    assert broken(60) > 0
