"""Which estimate position an act line, a journal row and a correction mean, and which act is a new one.

Real estimates give one rate several times in a section, journals write one code in two spellings, and
an act the customer has already paid for can come again. Every test here is a package that an earlier
version either let through or refused without cause.
"""

from __future__ import annotations

import json
import random
from decimal import Decimal
from typing import Any

import pytest

from provero.gge_parser import (
    ConstructionAuditResult,
    EstimateIndex,
    audit_construction_package,
    parse_estimate_full,
    parse_ks2_act_full,
    read_journal,
)
from provero.journal import JournalRow
from provero.kernel import ProveroKernel
from provero.keys import code_key
from provero.messages_ru import detail_ru
from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown
from provero.wdl import WDLContract
from reliability_lab.oracle import disagreements

RATE = "ГЭСН06-01-001-01"


def _estimate(*sections: str) -> str:
    return '<GgeEstimate objectId="OBJ-P">' + "".join(sections) + "</GgeEstimate>"


def _section(number: str, *items: str) -> str:
    return f'<Section number="{number}">{"".join(items)}</Section>'


def _item(code: str, qty: str, price: str, number: str = "", **more: str) -> str:
    fields = {"unit": "м3", **more} | ({"number": number} if number else {})
    extra = "".join(f' {k}="{v}"' for k, v in fields.items())
    return f'<Item code="{code}" qty="{qty}" unitPrice="{price}"{extra}/>'


def _line(code: str, qty: str, price: str, **more: str) -> str:
    total = (Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))
    fields = "".join(f' {k}="{v}"' for k, v in ({"unit": "м3"} | more).items())
    return f'<Line code="{code}" qty="{qty}" unitPrice="{price}" total="{total}"{fields}/>'


def _act(number: str, *lines: str, **more: str) -> str:
    fields = "".join(f' {k}="{v}"' for k, v in more.items())
    return f'<KS2Act actId="{number}"{fields}>{"".join(lines)}</KS2Act>'


def _storno(number: str, ref: str, *lines: str) -> str:
    return _act(number, *lines, actType="STORNO", refActId=ref)


def _audit(
    gge: str,
    *acts: str,
    journal: dict[str, str] | None = None,
    accepted: set[str] | None = None,
) -> ConstructionAuditResult:
    prior = {key: Decimal(qty) for key, qty in (journal or {}).items()}
    settings: dict[str, Any] = {"prior_ks6a_cumulative": prior, "known_prior_act_ids": accepted}
    result = audit_construction_package(gge, list(acts), **settings)
    # The lab's reference model agrees with the core on every package of these tests too.
    assert disagreements(gge, list(acts), result, **settings) == []
    return result


def _found(result: ConstructionAuditResult) -> list[tuple[str, str]]:
    return [(f.act_id, f.finding_type) for f in result.findings]


# ---- An act the customer has already accepted -------------------------------------------------------


@pytest.mark.parametrize(
    "accepted", ["КС2-07", "KC2-07", " кс2-07 ", "№ КС2-07", "№КС2-07", "КС2–07", "КС2 − 07", "КС2‑07"]
)
def test_an_accepted_act_cannot_be_billed_again(accepted: str) -> None:
    # The estimate still has room for the volume, so nothing but the number tells a second payment
    # for August from an act for September. «КС» typed in Latin letters is the same number.
    gge = _estimate(_item(RATE, "100", "500.00"))
    act = _act("КС2-07", _line(RATE, "30", "500.00"))
    again = _audit(gge, act, journal={RATE: "30"}, accepted={accepted})
    assert _found(again) == [("КС2-07", "DUPLICATE_ACT_ID")]
    assert again.verdict == "BLOCKED_OVERPAYMENT"
    assert again.checked_acts == []
    assert "уже есть среди принятых" in detail_ru(again.findings[0].detail)
    assert _found(_audit(gge, act, journal={RATE: "30"}, accepted={"КС2-06"})) == []


# ---- One rate in several spellings ----------------------------------------------------------------------

SPELLED = [
    "ГЭСН 06-01-001-01",
    "гэсн06–01–001–01",  # a word processor puts dashes
    "ГЭСН-06-01-001-01",
    "ГЭСН06‑01‑001‑01",  # hyphens that do not break a line
    "ГЭCH06-01-001-01",  # Latin C and H
    "06-01-001-01",  # the base is named once, above the table
]


@pytest.mark.parametrize("spelled", SPELLED)
def test_a_paid_volume_is_seen_however_the_journal_writes_the_rate(spelled: str) -> None:
    gge = _estimate(_section("1", _item(RATE, "100", "500.00", "3")))
    act = _act("7", _line(RATE, "30", "500.00", section="1"))
    for key in (spelled, f"1::{spelled}", f"1::{spelled}#3"):
        paid = _audit(gge, act, journal={key: "100"})
        assert [(f.finding_type, f.overpayment_rub) for f in paid.findings] == [
            ("DOUBLE_BILLING", Decimal("15000.00"))
        ], key
        assert _found(_audit(gge, act, journal={key: "70"})) == []
    # An act that writes the rate this way bills the same position, and so does an estimate.
    assert _found(_audit(gge, _act("7", _line(spelled, "100", "500.00")))) == []
    assert _found(_audit(gge.replace(RATE, spelled), act, journal={RATE: "71"})) == [("7", "DOUBLE_BILLING")]


def test_a_rate_of_another_base_is_another_rate() -> None:
    gge = _estimate(_item(RATE, "100", "500.00"))
    foreign = _audit(gge, _act("1", _line("ФЕР06-01-001-01", "30", "500.00")))
    assert _found(foreign) == [("1", "UNKNOWN_CODE")]
    journal = _audit(gge, _act("1", _line(RATE, "30", "500.00")), journal={"ФЕР06-01-001-01": "100"})
    assert _found(journal) == [] and journal.ks6a_not_in_estimate == ["ФЕР06-01-001-01"]


def test_a_number_that_two_bases_have_waits_for_the_position() -> None:
    # Erection by ГЭСН and repair by ГЭСНр may have one number: without the letters it is either.
    repair, bare = "ГЭСНр06-01-001-01", "06-01-001-01"
    gge = _estimate(_section("1", _item(RATE, "10", "500.00", "3"), _item(repair, "5", "700.00", "17")))
    assert _found(_audit(gge, _act("1", _line(bare, "5", "700.00")))) == [("1", "AMBIGUOUS_SECTION_CODE")]
    for number, price in (("3", "500.00"), ("17", "700.00")):
        assert _found(_audit(gge, _act("1", _line(bare, "5", price, estimatePosition=number)))) == []
    # A journal that does not say which of the two it means puts both in doubt.
    index = EstimateIndex(parse_estimate_full(gge).items)
    journal = read_journal([JournalRow(bare, Decimal(4))], index)
    assert set(journal.unplaced) == {code_key(RATE), code_key(repair)} and not any(journal.volumes.values())
    for rate, price in ((RATE, "500.00"), (repair, "700.00")):
        doubt = _audit(gge, _act("1", _line(rate, "5", price)), journal={bare: "4"})
        assert _found(doubt) == [("KS6A", "KS6A_UNPLACED_VOLUME")]
    # With the numbers of the positions it is clear.
    parts = {f"1::{bare}#3": "4", f"1::{bare}#17": "1"}
    assert _found(_audit(gge, _act("1", _line(RATE, "6", "500.00")), journal=parts)) == []
    assert _found(_audit(gge, _act("1", _line(RATE, "6.5", "500.00")), journal=parts)) == [
        ("1", "DOUBLE_BILLING")
    ]


# ---- One rate several times in a section --------------------------------------------------------------


def test_a_rate_repeated_in_a_section_at_one_price_is_checked_against_the_sum() -> None:
    gge = _estimate(_section("1", _item(RATE, "10", "500.00", "3"), _item(RATE, "5", "500.00", "17")))
    item = parse_estimate_full(gge).items[f"1::{RATE}"]
    assert item.approved_qty == 15 and item.numbers == {"3", "17"}
    # The act may cite either number, none, or the section alone.
    for cited in ({}, {"section": "1"}, {"estimatePosition": "3"}, {"estimatePosition": "17."}):
        assert _found(_audit(gge, _act("1", _line(RATE, "15", "500.00", **cited)))) == []
        over = _audit(gge, _act("1", _line(RATE, "15.5", "500.00", **cited)))
        assert _found(over) == [("1", "DOUBLE_BILLING")]
        assert over.total_overpayment_rub == Decimal("250.00")


def test_a_rate_repeated_at_two_prices_needs_the_position_number() -> None:
    gge = _estimate(_section("1", _item(RATE, "10", "500.00", "3"), _item(RATE, "5", "700.00", "17")))
    assert set(parse_estimate_full(gge).items) == {f"1::{RATE}#3", f"1::{RATE}#17"}
    assert _found(_audit(gge, _act("1", _line(RATE, "5", "700.00", estimatePosition="17")))) == []
    # The dear price on the cheap position is an overcharge, and each has its own volume.
    dear = _audit(gge, _act("1", _line(RATE, "5", "700.00", estimatePosition="3")))
    assert [(f.finding_type, f.overpayment_rub) for f in dear.findings] == [
        ("PRICE_OVERCHARGE", Decimal("1000.00"))
    ]
    assert _found(_audit(gge, _act("1", _line(RATE, "6", "700.00", estimatePosition="17")))) == [
        ("1", "DOUBLE_BILLING")
    ]
    silent = _audit(gge, _act("1", _line(RATE, "5", "700.00")))
    assert _found(silent) == [("1", "AMBIGUOUS_SECTION_CODE")]
    assert "(позиции 3, 17)" in detail_ru(silent.findings[0].detail)


def test_a_rate_repeated_without_numbers_is_never_added_up() -> None:
    # Two works or one exported twice? A doubled limit would let the same work be paid for twice.
    for twice in (
        [_item(RATE, "10", "500.00"), _item(RATE, "10", "500.00")],
        [_item(RATE, "10", "500.00", "3"), _item(RATE, "10", "500.00", "3")],
        [_item(RATE, "10", "500.00", "3"), _item(RATE, "10", "500.00")],
    ):
        gge = _estimate(_section("1", *twice, _item("ГЭСН08-02-001-01", "4", "900.00", "5")))
        stopped = _audit(gge, _act("1", _line(RATE, "1", "500.00")))
        assert _found(stopped) == [("1", "AMBIGUOUS_SECTION_CODE")]
        assert "свой номер" in detail_ru(stopped.findings[0].detail)
        # The rest of the estimate works as before.
        assert _found(_audit(gge, _act("1", _line("ГЭСН08-02-001-01", "4", "900.00")))) == []


def test_a_kopeck_of_rounding_does_not_split_a_repeated_rate() -> None:
    # An official estimate keeps the total of a position; its price is divided out of it, and the
    # smaller the volume the further it may stand from the rate: 0,013 x 7 431,17 = 96,61 -> 7 431,54.
    def position(number: str, qty: str, total: str) -> str:
        return (
            f"<Item><Cost><Num>{number}</Num><Prefix>ГЭСН</Prefix><Code>06-01-001-01</Code>"
            f"<Name>Бетон</Name><Unit>100 м3</Unit><QuantityTotal>{qty}</QuantityTotal></Cost>"
            f"<Totals><Current>{total}</Current></Totals></Item>"
        )

    gge = (
        "<Construction><Section><Number>1</Number><Items>"
        + position("1", "2.4", "17834.81")
        + position("2", "0.013", "96.61")
        + "</Items></Section></Construction>"
    )
    (item,) = parse_estimate_full(gge).items.values()
    assert (item.approved_qty, item.unit_price) == (Decimal("2.413"), Decimal("7431.17"))
    act = _act("1", _line(RATE, "2.413", "7431.17", unit="100 м3"))
    assert _found(_audit(gge, act)) == []


def test_two_works_priced_by_agreement_are_told_apart_by_number_and_name() -> None:
    # «дог. цена» stands in the code column of works that have nothing in common.
    gge = _estimate(
        _section(
            "1",
            _item("дог. цена", "1", "90000.00", "8", name="Вывоз мусора", unit="шт"),
            _item("дог. цена", "2", "90000.00", "9", name="Охрана", unit="шт"),
        )
    )
    assert set(parse_estimate_full(gge).items) == {"1::дог. цена#8", "1::дог. цена#9"}
    fine = _act("1", _line("дог. цена", "2", "90000.00", unit="шт", estimatePosition="9"))
    assert _found(_audit(gge, fine)) == []
    # A second lorry that the estimate does not have, though another «дог. цена» has room for it.
    over = _act("1", _line("Дог.цена", "2", "90000.00", unit="шт", estimatePosition="8"))
    assert _found(_audit(gge, over)) == [("1", "DOUBLE_BILLING")]


# ---- Why a line has no position ------------------------------------------------------------------------


def test_the_report_says_what_the_line_lacks() -> None:
    gge = _estimate(
        _section("1", _item(RATE, "10", "500.00", "1"), _item("дог. цена", "1", "5.00", "4")),
        _section("2", _item(RATE, "10", "500.00", "2")),
    )

    def why(**line: str) -> tuple[str, str]:
        code = line.pop("code", RATE)
        (finding,) = _audit(gge, _act("1", _line(code, "1", "5.00", **line))).findings
        return finding.finding_type, detail_ru(finding.detail)

    assert why() == (
        "AMBIGUOUS_SECTION_CODE",
        f"Код работ «{RATE}» есть в нескольких разделах сметы: в строке КС-2 нужно указать раздел",
    )
    assert why(section="7") == (
        "AMBIGUOUS_SECTION_CODE",
        f"Кода работ «{RATE}» нет в разделе сметы «7», он есть в других разделах: 1, 2. "
        "В строке КС-2 нужен раздел из сметы",
    )
    assert why(code="дог. цена", estimatePosition="2") == (
        "AMBIGUOUS_SECTION_CODE",
        "Код работ «дог. цена» и номер позиции «2» в строке акта указывают на разные позиции сметы",
    )
    assert why(code="ФЕР01-01")[0] == "UNKNOWN_CODE"
    assert why(code="--")[0] == "UNKNOWN_CODE"


def test_the_report_asks_for_a_number_where_the_section_is_known() -> None:
    # The rate is in two sections, and twice in the one the line names: only the number is missing.
    gge = _estimate(
        _section("1", _item(RATE, "10", "500.00", "1"), _item(RATE, "10", "700.00", "2")),
        _section("2", _item(RATE, "10", "500.00", "3")),
    )
    (finding,) = _audit(gge, _act("1", _line(RATE, "1", "500.00", section="1"))).findings
    assert finding.detail == (
        f"Work code '{RATE}' is in one estimate section at several prices, units or grades "
        "(positions 1, 2); KS-2 line must cite the estimate position number"
    )


def test_a_repeated_act_is_told_from_an_accepted_one() -> None:
    gge, act = _estimate(_item(RATE, "10", "500.00")), _act("КС-7", _line(RATE, "1", "500.00"))
    (again,) = _audit(gge, act, _act("КС-7", _line(RATE, "2", "500.00"))).findings
    (accepted,) = _audit(gge, act, accepted={"КС-7"}).findings
    assert again.detail == "Duplicate actId 'КС-7' detected in package (replay blocked)"
    assert accepted.detail == "Act 'КС-7' is already among the accepted acts (replay blocked)"


# ---- The journal ---------------------------------------------------------------------------------------


def test_one_place_of_the_journal_in_two_spellings_adds_up() -> None:
    # 95 m3 under «ГЭСН 06-01-001-01» and 5 under «гэсн06-01-001-01»: a hundred are paid for.
    gge = _estimate(_item(RATE, "100", "500.00"))
    journal = {"ГЭСН 06-01-001-01": "95", "гэсн06-01-001-01": "5"}
    result = _audit(gge, _act("8", _line(RATE, "10", "500.00")), journal=journal)
    assert _found(result) == [("8", "DOUBLE_BILLING")]
    assert result.total_overpayment_rub == Decimal("5000.00")


def test_a_number_without_its_base_adds_to_the_rate_its_place_names() -> None:
    # Two bases have the rate «06-01-001-01», and only one of them has it outside the sections. The journal
    # gives that position twice: 25 m3 by the full code with its number, 6 by the bare one. The bare entry
    # is the whole of the position and the 25 are a part of it, so they are not added up.
    gge = _estimate(
        _section("1", _item(RATE, "50", "500.00", "1")), _item("ГЭСНр06-01-001-01", "30", "500.00", "2")
    )
    act = _act("8", _line("ГЭСНр06-01-001-01", "5", "500.00", estimatePosition="2"))
    journal = {"ГЭСНр06-01-001-01#2": "25", "06-01-001-01": "6"}
    assert _found(_audit(gge, act, journal=journal)) == []
    assert _found(_audit(gge, act, journal=journal | {"06-01-001-01": "26"})) == [("8", "DOUBLE_BILLING")]
    # When the estimate holds both a full rate code and the same bare number, each stays its own position.
    both_codes = _estimate(_item(RATE, "10", "500.00", "1"), _item("06-01-001-01", "5", "500.00", "2"))
    assert _found(_audit(both_codes, _act("9", _line(RATE, "10", "500.00")))) == []


def test_the_journal_keeps_positions_of_one_rate_apart() -> None:
    gge = _estimate(_section("1", _item(RATE, "10", "500.00", "3"), _item(RATE, "5", "700.00", "17")))
    act = _act("8", _line(RATE, "4", "500.00", estimatePosition="3"))
    # Six of ten are paid for under position 3, all five under position 17.
    by_position = {f"1::{RATE}#3": "6", f"1::{RATE}#17": "5"}
    assert _found(_audit(gge, act, journal=by_position)) == []
    assert _found(_audit(gge, act, journal={**by_position, f"1::{RATE}": "11", RATE: "11"})) == []
    assert _found(_audit(gge, act, journal={f"1::{RATE}#3": "7"})) == [("8", "DOUBLE_BILLING")]
    # Volume that the journal does not divide between the two is not known for either.
    for undivided in ({f"1::{RATE}": "11"}, {RATE: "11"}, {f"1::{RATE}#99": "1"}):
        assert _found(_audit(gge, act, journal=undivided)) == [("KS6A", "KS6A_UNPLACED_VOLUME")]


def test_a_journal_row_without_a_code_is_placed_by_its_position_number() -> None:
    gge = _estimate(_section("1", _item("--", "10", "500.00", "3", name="Уборка")))
    act = _act("8", _line("--", "4", "500.00", estimatePosition="3"))
    assert _found(_audit(gge, act, journal={"1::--#3": "6"})) == []
    assert _found(_audit(gge, act, journal={"1::--#3": "7"})) == [("8", "DOUBLE_BILLING")]
    lost = _audit(gge, act, journal={"1::--#5": "7"})
    assert _found(lost) == [("KS6A", "KS6A_UNPLACED_VOLUME")]
    assert "строками без шифра" in detail_ru(lost.findings[0].detail)
    # A numbered entry without a rate code does not subtract from a rate-code sum in the same section.
    coded = _estimate(_section("1", _item(RATE, "10", "500.00", "3")))
    act_coded = _act("8", _line(RATE, "4", "500.00", section="1", estimatePosition="3"))
    assert _found(_audit(coded, act_coded, journal={"1::--#3": "6", f"1::{RATE}": "6"})) == [
        ("8", "DOUBLE_BILLING")
    ]


def test_journal_codes_the_estimate_does_not_have_are_named_in_the_report() -> None:
    # The journal of a building covers several estimates, so another code is no reason to stop. It may
    # also be a slip of the pen in a code of this estimate, and then the volume is missing here.
    gge = _estimate(_item(RATE, "100", "500.00"))
    act = _act("8", _line(RATE, "10", "500.00"))
    journal = {RATE: Decimal("90"), "ГЭСН06-01-001-1": Decimal("10")}
    contract = WDLContract.from_dict(
        {
            "contract_id": "urn:provero:test:journal",
            "intent": "Audit KS-2",
            "executor_id": "intake",
            "verifier_id": "provero_core",
            "min_val": 2,
            "autonomy_level": "A3",
            "hard_ruin_limit_rub": "5000000",
        }
    )
    report = ProveroKernel().run_construction_audit(contract, gge, [act], prior_ks6a_cumulative=journal)
    assert report["final_verdict"] == "VERIFIED"
    assert report["audit"]["ks6a_not_in_estimate"] == ["ГЭСН06-01-001-1"]
    for text in (render_shadow_audit_markdown(report), render_shadow_audit_html(report)):
        assert "ГЭСН06-01-001-1" in text and "опечатк" in text
    clean = ProveroKernel().run_construction_audit(contract, gge, [act], prior_ks6a_cumulative={RATE: 90})
    assert "опечатк" not in render_shadow_audit_markdown(clean)
    json.dumps(report["audit"])


def test_no_unit_of_the_journal_is_lost() -> None:
    """For random estimates and journals: what the positions take, what is reported as unplaced and
    what belongs to works outside the estimate is all the journal says, no more and no less."""
    rng = random.Random(20261221)
    unplaced_seen = 0
    for _ in range(600):
        items = [
            _section(
                rng.choice(["1", "2"]),
                _item(rng.choice([RATE, "ФЕР01-01"]), "5", rng.choice(["1.00", "9.00"]), str(n)),
            )
            for n in range(1, rng.randint(2, 6))
        ]
        index = EstimateIndex(parse_estimate_full(_estimate(*items)).items)
        rows = [
            JournalRow(
                rng.choice([RATE, "гэсн 06-01-001-01", "ФЕР01-01", "ФЕР02-02"]),
                Decimal(rng.randint(0, 9)),
                rng.choice(["", "1", "2", "8"]),
                rng.choice(["", "1", "2", "3", "90"]),
            )
            for _ in range(rng.randint(0, 6))
        ]
        journal = read_journal(rows, index)
        unplaced = sum((row.qty for lost in journal.unplaced.values() for row in lost), Decimal("0"))
        strangers = sum((row.qty for row in rows if code_key(row.code) not in index.by_code), Decimal("0"))
        assert sum(journal.volumes.values(), Decimal("0")) + unplaced + strangers == sum(
            (row.qty for row in rows), Decimal("0")
        )
        for row in rows:
            item = index.find(row.code, row.section, row.position)
            assert (item is None) or item.key in journal.volumes
        unplaced_seen += unplaced > 0
    assert unplaced_seen > 100


def test_a_sum_of_the_journal_counts_only_by_what_its_positions_leave() -> None:
    # The official form prints positions, sections and their sums; the mapping 1C sends may hold all.
    gge = _estimate(
        _section("1", _item(RATE, "10", "500.00", "3"), _item(RATE, "5", "700.00", "17")),
        _section("2", _item(RATE, "20", "500.00", "30")),
    )
    index = EstimateIndex(parse_estimate_full(gge).items)

    def read(volumes: dict[str, str]) -> tuple[dict[str, Decimal], Decimal]:
        journal = read_journal({key: Decimal(qty) for key, qty in volumes.items()}, index)
        lost = sum((row.qty for rows in journal.unplaced.values() for row in rows), Decimal("0"))
        return {key: qty for key, qty in journal.volumes.items() if qty}, lost

    by_position = {f"1::{RATE}#3": "6", f"1::{RATE}#17": "5", f"2::{RATE}": "7"}
    placed = {f"1::{RATE}#3": 6, f"1::{RATE}#17": 5, f"2::{RATE}": 7}
    assert read(by_position) == (placed, 0)
    assert read({**by_position, f"1::{RATE}": "11", RATE: "18"}) == (placed, 0)
    # A sum above its parts holds volume that no position is named for.
    assert read({**by_position, f"1::{RATE}": "12"}) == (placed, 1)
    assert read({**by_position, RATE: "20"}) == (placed, 2)


# ---- A correction --------------------------------------------------------------------------------------


def test_a_correction_returns_the_volume_at_the_price_the_act_billed() -> None:
    # The act was cheaper than the estimate, as after a tender; the correction gives back that price.
    gge = _estimate(_item(RATE, "100", "500.00"))
    act = _act("7", _line(RATE, "10", "460.00"))
    assert _found(_audit(gge, act, _storno("7-С", "7", _line(RATE, "-4", "460.00")))) == []
    wrong = _audit(gge, act, _storno("7-С", "7", _line(RATE, "-4", "400.00")))
    assert [(f.finding_type, f.overpayment_rub) for f in wrong.findings] == [
        ("STORNO_PRICE_MISMATCH", Decimal("240.00"))
    ]
    assert "предъявлены в акте «7»" in detail_ru(wrong.findings[0].detail)
    # Two prices in one act: at each goes back what was billed at it, and more only at the higher one.
    two = _act("7", _line(RATE, "5", "460.00"), _line(RATE, "5", "480.00"))
    for price in ("460.00", "480.00"):
        assert _found(_audit(gge, two, _storno("7-С", "7", _line(RATE, "-4", price)))) == []
    more = _audit(gge, two, _storno("7-С", "7", _line(RATE, "-6", "460.00")))
    assert [(f.finding_type, f.overpayment_rub) for f in more.findings] == [
        ("STORNO_PRICE_MISMATCH", Decimal("20.00"))
    ]
    assert "по цене сторно в этом акте остаётся 5 м³" in detail_ru(more.findings[0].detail)
    # For an act of an earlier package only the estimate's price is known.
    earlier = _audit(
        gge, _storno("7-С", "7", _line(RATE, "-4", "460.00")), journal={RATE: "10"}, accepted={"7"}
    )
    assert _found(earlier) == [("7-С", "STORNO_PRICE_MISMATCH")]
    assert "с ценой сметы" in detail_ru(earlier.findings[0].detail)


@pytest.mark.parametrize("word", ["STORNO", "corrective", "Сторно", "корректировка", "КОРРЕКТИРОВОЧНЫЙ"])
def test_a_correction_may_be_named_in_russian(word: str) -> None:
    act = _act("7-С", _line(RATE, "-4", "460.00"), actType=word, refActId="7")
    assert parse_ks2_act_full(act).is_storno


# ---- Figures ---------------------------------------------------------------------------------------------


def test_a_price_divided_out_of_a_rounded_total_is_no_overcharge() -> None:
    # The estimate keeps 0,0523 x 184 326,77 = 9 640,29 ₽; divided back it is 184 326,77 or a few
    # kopecks off. The act bills the rate itself. Two kopecks on a whole line are rounding, three are not.
    def estimate(qty: Decimal, rate: Decimal) -> str:
        total = (qty * rate).quantize(Decimal("0.01"))
        return (
            "<Construction><Section><Number>1</Number><Items><Item><Cost><Num>1</Num><Code>06-01</Code>"
            f"<Name>Бетон</Name><Unit>100 м3</Unit><QuantityTotal>{qty}</QuantityTotal></Cost>"
            f"<Totals><Current>{total}</Current></Totals></Item></Items></Section></Construction>"
        )

    rng = random.Random(7)
    apart = 0
    for _ in range(500):
        qty = Decimal(rng.randint(1, 9999)).scaleb(-4)
        rate = Decimal(rng.randint(100, 99999999)).scaleb(-2)
        gge = estimate(qty, rate)
        (item,) = parse_estimate_full(gge).items.values()
        apart += abs(item.unit_price - rate) > Decimal("0.02")
        assert _found(_audit(gge, _act("1", _line("06-01", str(qty), str(rate), unit="100 м3")))) == []
    assert apart > 10
    small = _estimate(_item(RATE, "0.01", "1000.00"))
    assert _found(_audit(small, _act("1", _line(RATE, "0.01", "1002.00")))) == []
    assert _found(_audit(small, _act("1", _line(RATE, "0.01", "1003.00")))) == [("1", "PRICE_OVERCHARGE")]


@pytest.mark.parametrize(
    "qty, reason",
    [("1E-20", "больше десяти триллионов"), ("1E-999999", "длиннее 40 цифр")],
)
def test_a_quantity_too_small_to_divide_by_is_an_input_error(qty: str, reason: str) -> None:
    gge = (
        "<Construction><Section><Items><Item><Cost><Num>1</Num><Code>06-01</Code><Unit>м3</Unit>"
        f"<QuantityTotal>{qty}</QuantityTotal></Cost><Totals><Current>5.00</Current></Totals></Item>"
        "</Items></Section></Construction>"
    )
    result = _audit(gge, _act("1", _line("06-01", "1", "5.00")))
    assert result.verdict == "BLOCKED_MALFORMED"
    assert reason in detail_ru(result.findings[0].detail)


def test_every_line_of_an_act_is_read_however_its_tag_is_written() -> None:
    gge = _estimate(_item(RATE, "100", "500.00"))
    line, over = _line(RATE, "1", "500.00"), _line(RATE, "900", "500.00")
    hidden = [over.replace("<Line", "<line"), over.replace("<Line", '<q:Line xmlns:q="urn:q"')]
    for second in hidden:
        assert _found(_audit(gge, _act("1", line, second))) == [("1", "DOUBLE_BILLING")]
    own = _act("1", line).replace("<KS2Act", '<KS2Act xmlns="urn:ks2"')
    assert _found(_audit(gge, own)) == []
