"""What a line is owed, how volume is counted over a package, and which act is named for an excess.

docs/FORMAL_MODEL.md states these as theorems. Every package here is one an earlier version answered
wrongly: money counted twice or at the wrong price, volume in the wrong unit, an act named by the
order of files. The reference model of the lab must agree with the core on each of them.
"""

from __future__ import annotations

import decimal
import itertools
import json
import random
from decimal import Decimal
from typing import Any

import pytest

from provero.gge_parser import (
    ConstructionAuditResult,
    JournalRow,
    audit_construction_package,
    parse_estimate_full,
    parse_ks2_act_full,
)
from provero.journal import journal_of_json
from provero.kernel import ProveroKernel, journal_sha256
from provero.messages_ru import detail_ru
from provero.notary import verify_1c_protocol_independently
from provero.onec_bridge import to_1c_protocol
from provero.order import first_to_begin, in_order_of_events, under_check
from provero.wdl import WDLContract
from reliability_lab.oracle import disagreements
from reliability_lab.properties import line_money_violations, relation_violations

RATE = "ГЭСН06-01-001-01"


def _estimate(unit: str = "м3", qty: str = "100", price: str = "100.00", grade: str = "", **more: str) -> str:
    fields = {
        "code": RATE,
        "name": "Бетон",
        "unit": unit,
        "qty": qty,
        "unitPrice": price,
        "grade": grade,
        **more,
    }
    item = "".join(f' {k}="{v}"' for k, v in fields.items() if v)
    return f'<GgeEstimate objectId="OBJ-M"><Item{item}/></GgeEstimate>'


def _line(qty: str, price: str, total: str = "", code: str = RATE, unit: str = "м3", **more: str) -> str:
    total = total or str((Decimal(qty) * Decimal(price)).quantize(Decimal("0.01")))
    fields = {"code": code, "unit": unit, "qty": qty, "unitPrice": price, "total": total, **more}
    return "<Line" + "".join(f' {k}="{v}"' for k, v in fields.items()) + "/>"


def _act(number: str, *lines: str, day: str = "", corrects: str = "") -> str:
    head = f' date="{day}"' if day else ""
    head += f' actType="STORNO" refActId="{corrects}"' if corrects else ""
    return f'<KS2Act actId="{number}"{head}>{"".join(lines)}</KS2Act>'


def _audit(
    gge: str, *acts: str, journal: Any = (), accepted: set[str] | None = None
) -> ConstructionAuditResult:
    settings: dict[str, Any] = {"prior_ks6a_cumulative": journal, "known_prior_act_ids": accepted}
    result = audit_construction_package(gge, list(acts), **settings)
    assert disagreements(gge, acts, result, **settings) == []
    assert line_money_violations(acts, result) == []
    assert relation_violations(gge, acts, result, random.Random(1), **settings) == []
    return result


def _money(result: ConstructionAuditResult) -> list[tuple[str, str, Decimal]]:
    return [(f.act_id, f.finding_type, f.overpayment_rub) for f in result.findings]


# ---- What a line is owed -------------------------------------------------------------------------------


def test_volume_above_the_estimate_is_counted_at_the_price_of_the_line() -> None:
    # 110 m3 at 90 against 100 m3 at 100: 100 m3 at 90 are owed, so ten at 90 are too many, not at 100.
    result = _audit(_estimate(), _act("1", _line("110", "90.00")))
    assert _money(result) == [("1", "DOUBLE_BILLING", Decimal("900.00"))]


@pytest.mark.parametrize(
    "line, rules",
    [
        # The total is above quantity x price, the price above the estimate, the volume above it: each
        # rule takes the step from what the line asked for down to what it is still owed.
        (
            _line("110", "120.00", "20000.00"),
            {"ARITHMETIC_MISMATCH": "6800.00", "PRICE_OVERCHARGE": "2200.00", "DOUBLE_BILLING": "1000.00"},
        ),
        # A total of one rouble for work worth 13 200 cannot hold an overpayment of thousands.
        (
            _line("110", "120.00", "1.00"),
            {"ARITHMETIC_MISMATCH": "0.00", "PRICE_OVERCHARGE": "0.00", "DOUBLE_BILLING": "0.00"},
        ),
        # A code the estimate does not have: nothing of the line is owed, whatever else is wrong in it.
        (_line("10", "100.00", "60000.00", code="ГЭСН99-01"), {"UNKNOWN_CODE": "60000.00"}),
        (
            _line("10", "100.00", "60000.00", unit="компл"),
            {"ARITHMETIC_MISMATCH": "59000.00", "UNIT_MISMATCH": "1000.00"},
        ),
    ],
)
def test_the_findings_of_a_line_add_up_to_what_it_is_not_owed(line: str, rules: dict[str, str]) -> None:
    result = _audit(_estimate(), _act("1", line))
    assert {kind: str(rub) for _, kind, rub in _money(result)} == rules
    assert result.confirmed_overpayment_rub == sum(map(Decimal, rules.values()), Decimal("0"))


def test_the_reserve_for_a_grade_is_taken_from_what_is_left() -> None:
    gge = _estimate(price="3000.00", grade="B25")
    # Half of the volume is above the estimate: the reserve is 15 % of the other half.
    half = _audit(gge, _act("1", _line("20", "3000.00", grade="B20")), journal={RATE: Decimal(90)})
    assert _money(half) == [
        ("1", "MATERIAL_SUBSTITUTION", Decimal("4500.00")),
        ("1", "DOUBLE_BILLING", Decimal("30000.00")),
    ]
    # All of it is above: the line is owed nothing, and there is nothing to hold in reserve.
    whole = _audit(gge, _act("1", _line("10", "3000.00", grade="B20")), journal={RATE: Decimal(100)})
    assert (whole.confirmed_overpayment_rub, whole.estimated_material_risk_rub) == (Decimal("30000.00"), 0)


def _protocol(gge: str, acts: list[str], journal: Any) -> dict[str, Any]:
    contract = WDLContract.from_dict(
        {
            "contract_id": "urn:provero:test:money",
            "intent": "Audit KS-2",
            "executor_id": "intake",
            "verifier_id": "provero_core",
            "min_val": 2,
            "autonomy_level": "A3",
            "hard_ruin_limit_rub": "5000000",
        }
    )
    report = ProveroKernel().run_construction_audit(contract, gge, acts, prior_ks6a_cumulative=journal)
    return to_1c_protocol(report)


def test_the_notary_accepts_the_protocol_of_every_mixed_line() -> None:
    # It adds the rows up again: they must give the confirmed sum and the reserve exactly.
    gge = _estimate(price="3000.00", grade="B25")
    for qty, price, grade, paid in itertools.product(
        ("5", "20"), ("3000.00", "3300.00"), ("B20", "B25"), (0, 90, 100)
    ):
        protocol = _protocol(gge, [_act("1", _line(qty, price, grade=grade))], {RATE: Decimal(paid)})
        checked = verify_1c_protocol_independently(json.dumps(protocol, ensure_ascii=False), seal_only=True)
        assert checked.ok, checked.violations


def test_any_line_at_the_highest_price_vouches_for_the_price_of_a_correction() -> None:
    # The act bills 100 м3 in two units at one price; 500.03 is that price to a kopeck a cubic metre.
    lines = [_line("1", "500.00", unit="100 м3"), _line("100", "5.00")]
    for order in (lines, lines[::-1]):
        back = _act("К", _line("-1", "500.03", unit="100 м3"), corrects="А")
        assert _audit(_estimate(qty="200", price="5.00"), _act("А", *order), back).verdict == "VERIFIED"


def test_volume_goes_back_at_the_price_it_was_billed_at() -> None:
    gge = _estimate(qty="200", price="100.00")
    act = _act("А", _line("5", "90.00"), _line("10", "100.00"))
    back = [_act(f"К{n}", _line("-5", price), corrects="А") for n, price in enumerate(("90.00", "100.00"))]
    # The lines of the act, returned one by one in any order, and the dearer one in two parts.
    for corrections in itertools.permutations([*back, _act("К9", _line("-5", "100.00"), corrects="А")]):
        assert _audit(gge, act, *corrections).verdict == "VERIFIED"
    # Six cubic metres at 90: the act has five at this price, and the sixth cost 100.
    more = _audit(gge, act, _act("К", _line("-6", "90.00"), corrects="А"))
    assert _money(more) == [("К", "STORNO_PRICE_MISMATCH", Decimal("10.00"))]
    # So do two corrections of three each: what the first has returned is gone.
    twice = [_act(f"К{n}", _line("-3", "90.00"), corrects="А") for n in (1, 2)]
    assert _money(_audit(gge, act, *twice)) == [("К2", "STORNO_PRICE_MISMATCH", Decimal("10.00"))]


def test_volume_goes_back_at_its_price_whatever_units_it_is_billed_in() -> None:
    # Five cubic metres at 90, and ten at 10 000 for «100 м3», which is 100 for each.
    act = _act("А", _line("5", "90.00"), _line("0.1", "10000.00", unit="100 м3"))
    for back in (_line("-6", "90.00"), _line("-0.06", "9000.00", unit="100 м3")):
        result = _audit(_estimate(qty="200"), act, _act("К", back, corrects="А"))
        assert _money(result) == [("К", "STORNO_PRICE_MISMATCH", Decimal("10.00"))]


def test_one_cheap_unit_does_not_set_the_price_of_the_rest() -> None:
    # A unit billed at a kopeck, so that ninety-nine dear ones could go back at it and be billed again.
    gge = _estimate(qty="200", price="100.00")
    act = _act("А", _line("1", "0.01"), _line("99", "100.00"))
    back = _act("К", _line("-99", "0.01"), corrects="А")
    # One of them goes back at its kopeck; the other 98 cost 9 800 and return 98 kopecks.
    assert _money(_audit(gge, act, back)) == [("К", "STORNO_PRICE_MISMATCH", Decimal("9799.02"))]


def test_a_correction_above_the_price_paid_has_a_finding_and_no_money() -> None:
    # Paid at 100, returned at 110: the customer gets back more than they paid. The documents disagree,
    # so the act is stopped, but nothing is overpaid.
    act, back = _act("1", _line("10", "100.00")), _act("2", _line("-10", "110.00"), corrects="1")
    assert _money(_audit(_estimate(), act, back)) == [("2", "STORNO_PRICE_MISMATCH", Decimal("0.00"))]
    # Returned at 80, the customer is short of 200.
    short = _act("2", _line("-10", "80.00"), corrects="1")
    assert _money(_audit(_estimate(), act, short)) == [("2", "STORNO_PRICE_MISMATCH", Decimal("200.00"))]


def test_a_wrong_sum_at_a_price_above_the_one_paid_is_counted_from_the_price_paid() -> None:
    # Paid at 90 when the estimate allows 100, returned at 95 with 800 for a total: the customer is owed
    # the 900 they paid, neither the 950 of the correction's own price nor the 1 000 of the estimate.
    act, back = _act("1", _line("10", "90.00")), _act("2", _line("-10", "95.00", "-800.00"), corrects="1")
    assert _money(_audit(_estimate(), act, back)) == [
        ("2", "ARITHMETIC_MISMATCH", Decimal("100.00")),
        ("2", "STORNO_PRICE_MISMATCH", Decimal("0.00")),
    ]


# ---- Volume over the package ---------------------------------------------------------------------------


def test_a_correction_in_the_package_frees_the_volume_wherever_it_stands() -> None:
    # The contractor billed ten cubic metres too many and sent the correction in the same package.
    over = _act("1", _line("110", "100.00"), day="2025-11-30")
    back = _act("2", _line("-10", "100.00"), day="2025-12-20", corrects="1")
    for acts in itertools.permutations((over, back)):
        assert _audit(_estimate(), *acts).verdict == "VERIFIED"
    # The correction does not vouch for an act that is wrong by itself: its price stays above.
    dear = _act("1", _line("90", "130.00"), day="2025-11-30")
    result = _audit(_estimate(), dear, _act("2", _line("-10", "130.00"), day="2025-12-20", corrects="1"))
    assert _money(result) == [("1", "PRICE_OVERCHARGE", Decimal("2700.00"))]


def test_the_later_act_goes_above_the_estimate_whatever_the_order_of_files() -> None:
    # An archive lists «10» before «2»; the works of October are above the estimate, not of February.
    february = _act("2", _line("60", "100.00"), day="2025-02-28")
    october = _act("10", _line("60", "100.00"), day="2025-10-31")
    for acts in ((october, february), (february, october)):
        assert _money(_audit(_estimate(), *acts)) == [("10", "DOUBLE_BILLING", Decimal("2000.00"))]
    # On one day the numbers decide, and a person reads «9» before «10».
    nine, ten = (_act(f"КС2-{n}", _line("60", "100.00"), day="2025-10-31") for n in (9, 10))
    for acts in ((ten, nine), (nine, ten)):
        assert _money(_audit(_estimate(), *acts)) == [("КС2-10", "DOUBLE_BILLING", Decimal("2000.00"))]


def _undated(result: ConstructionAuditResult) -> list[tuple[str, tuple[int, ...]]]:
    """The acts and lines the answer says would need a date."""
    return [(gap.act_id, gap.lines) for gap in result.not_checked if gap.kind == "NO_ACT_DATE"]


def test_acts_without_dates_go_by_number_after_the_dated_ones() -> None:
    texts = {
        "ten": _act("КС2-10", _line("1", "1.00")),
        "nine": _act("КС2-9", _line("1", "1.00")),
        "broken": "<KS2Act",
        "back": _act("К", _line("-1", "1.00"), day="2025-01-01", corrects="КС2-10"),
        "late": _act("КС2-11", _line("1", "1.00"), day="2025-12-31"),
        "early": _act("КС2-12", _line("1", "1.00"), day="2025-10-31"),
    }

    def read(text: str) -> Any:
        return ValueError() if text == "<KS2Act" else parse_ks2_act_full(text)

    for names in itertools.permutations(texts):
        entries = [(place, texts[name], read(texts[name])) for place, name in enumerate(names, start=1)]
        # A correction waits for its act, and a file that is no act stands last.
        assert [names[place - 1] for place, _, _ in in_order_of_events(entries)] == [
            *("early", "late", "nine", "ten", "back", "broken")
        ]


def test_an_act_waits_only_for_the_act_it_corrects() -> None:
    def order(*texts: str) -> list[str]:
        entries = [(place, text, parse_ks2_act_full(text)) for place, text in enumerate(texts, start=1)]
        return [act.act_id for _, _, act in in_order_of_events(entries) if not isinstance(act, Exception)]

    line = _line("1", "1.00")
    back = _act("К1", _line("-1", "1.00"), day="2025-01-31", corrects="К2")
    # Some exports fill the reference in for an ordinary act too: it is no correction for that.
    refers = back.replace(' actType="STORNO"', "").replace('"-1', '"1').replace("К1", "1")
    assert order(_act("К2", line, day="2025-02-28"), refers) == ["1", "К2"]
    # A correction of a correction is refused whenever it comes (R-12), so it keeps its day.
    other = _act("К2", _line("-1", "1.00"), day="2025-02-28", corrects="3")
    assert order(other, back) == ["К1", "К2"]
    assert order(_act("3", line, day="2025-03-31"), other, back) == ["К1", "3", "К2"]
    # Letters go as in a dictionary, figures as numbers.
    assert order(*[_act(number, line) for number in ("Б-2", "Б-010", "АБ-10", "Б-1")]) == [
        *("АБ-10", "Б-1", "Б-2", "Б-010")
    ]
    # Acts that bill new work leave out corrections and acts accepted before, and the first to begin
    # is the earliest dated act by its start day (not by act number alone).
    billed = [
        parse_ks2_act_full(_act("1", line, day="2025-10-31")),
        parse_ks2_act_full(_act("2", line, day="2025-09-30")),
        parse_ks2_act_full(_act("3", line)),
        parse_ks2_act_full(_act("К3", _line("-1", "1.00"), day="2025-11-30", corrects="1")),
    ]
    assert [act.act_id for act in under_check(billed, accepted=("1",))] == ["2", "3"]
    assert first_to_begin(billed) == billed[1]
    assert first_to_begin([billed[2]]) is None


def test_without_dates_the_order_of_files_decides_nothing_either() -> None:
    # 70 and 50 of 100: twenty are too many, and whichever file comes first, the question is to act 10.
    two, ten = _act("2", _line("70", "100.00")), _act("10", _line("1", "1.00"), _line("49", "100.00"))
    for acts in itertools.permutations((two, ten)):
        result = _audit(_estimate(), *acts)
        assert _money(result) == [("10", "DOUBLE_BILLING", Decimal("2000.00"))]
        # The dates may turn it to act 2, and the answer says so.
        assert _undated(result) == [("2", (1,)), ("10", (1, 2))]
    # An act that says when it was drawn up stands before one that does not.
    dated = _act("10", _line("50", "100.00"), day="2025-10-31")
    for acts in itertools.permutations((two, dated)):
        result = _audit(_estimate(), *acts)
        assert _money(result) == [("2", "DOUBLE_BILLING", Decimal("2000.00"))]
        assert _undated(result) == [("2", (1,))]


@pytest.mark.parametrize(
    "acts, journal",
    [
        ([_act("1", _line("60", "100.00")), _act("2", _line("40", "100.00"))], 0),  # enough for both
        ([_act("1", _line("60", "100.00")), _act("2", _line("40", "100.00"))], 100),  # nothing is left
        ([_act("1", _line("60", "100.00"), _line("60", "100.00"))], 0),  # one act alone goes above
        ([_act("1", _line("120", "100.00")), _act("2", _line("0", "100.00"))], 0),  # the other bills nothing
        ([_act(str(n), _line("60", "100.00"), day=f"2025-0{n}-01") for n in (1, 2)], 0),  # dated
    ],
)
def test_a_date_is_asked_for_only_where_it_changes_the_answer(acts: list[str], journal: int) -> None:
    for order in itertools.permutations(acts):
        assert _undated(_audit(_estimate(), *order, journal={RATE: Decimal(journal)})) == []


def test_corrections_without_dates_share_what_there_is_to_return() -> None:
    gge = _estimate(qty="200", price="100.00")
    act = _act("А", _line("5", "90.00"), _line("10", "100.00"), day="2025-10-31")

    def back(qty: str, price: str, corrects: str, *days: str) -> list[str]:
        days = days or ("", "")
        return [
            _act(f"К{n}", _line(f"-{qty}", price), day=day, corrects=corrects)
            for n, day in enumerate(days, start=1)
        ]

    accepted, journal = {"СТАРЫЙ"}, {RATE: Decimal(10)}
    for qty, price, corrects, rule in (
        ("8", "100.00", "А", "STORNO_EXCEEDS_REF_ACT"),  # 16 of the 15 the act bills
        ("3", "90.00", "А", "STORNO_PRICE_MISMATCH"),  # 6 of the 5 it bills at this price
        ("6", "100.00", "СТАРЫЙ", "EXCESSIVE_STORNO"),  # 12 of the 10 in the journal
    ):
        for files in itertools.permutations([act, *back(qty, price, corrects)]):
            result = _audit(gge, *files, journal=journal, accepted=accepted)
            assert [(who, kind) for who, kind, _ in _money(result)] == [("К2", rule)]
            assert _undated(result) == [("К1", (1,)), ("К2", (1,))]
        # With dates the later correction answers, and nothing is left to ask.
        dated = back(qty, price, corrects, "2025-12-31", "2025-11-30")
        result = _audit(gge, act, *dated, journal=journal, accepted=accepted)
        assert [(who, kind) for who, kind, _ in _money(result)] == [("К1", rule)]
        assert _undated(result) == []


def test_a_correction_of_an_earlier_act_asks_for_the_journal() -> None:
    back = _act("9", _line("-5", "100.00"), corrects="8")
    for journal, said in (
        (None, "Сторно -5 м³ к акту 8: передайте журнал КС-6а, по нему видно, сколько было принято"),
        ({RATE: Decimal(4)}, "Сторно -5 м³ к акту 8 больше ранее предъявленного объёма 4 м³"),
    ):
        result = _audit(_estimate(), back, journal=journal, accepted={"8"})
        assert [(f.finding_type, detail_ru(f.detail)) for f in result.findings] == [
            ("EXCESSIVE_STORNO", said)
        ]


def test_a_correction_is_held_to_the_highest_price_only_for_what_its_own_does_not_cover() -> None:
    # Five are billed at 90. One correction returns them, the other a ten-thousandth of a cubic metre
    # more: at the highest price it is a tenth of a kopeck, whichever of the two comes first.
    gge = _estimate(qty="200", price="100.00")
    act = _act("А", _line("5", "90.00"), _line("10", "100.00"))
    for whole, rest in (("К1", "К2"), ("К2", "К1")):
        backs = [_act(whole, _line("-5", "90.00"), corrects="А")]
        backs.append(_act(rest, _line("-0.0001", "90.00", "-0.01"), corrects="А"))
        result = _audit(gge, act, *backs)
        assert result.verdict == "VERIFIED" and _undated(result) == []


def test_kopecks_held_back_in_every_line_of_a_correction_add_up() -> None:
    # Each of sixty lines returns two kopecks less, as much as rounding may explain; the act returns
    # a ruble and twenty kopecks less than it was paid.
    act, back = _act("А", _line("60", "100.00")), [_line("-1", "100.00", "-99.98")] * 60
    result = _audit(_estimate(), act, _act("К", *back, corrects="А"))
    assert _money(result) == [("К", "ACT_ARITHMETIC_DRIFT", Decimal("1.20"))]


def test_of_two_acts_with_one_number_the_same_is_checked_in_any_order() -> None:
    fair, dear = _act("5", _line("10", "100.00")), _act("5", _line("10", "130.00"))
    answers = [_money(_audit(_estimate(), *acts)) for acts in itertools.permutations((fair, dear))]
    # The fair one is taken, and all the money of the other is stopped.
    assert answers[0] == answers[1] == [("5", "DUPLICATE_ACT_ID", Decimal("1300.00"))]
    # The one with a date comes first here as well.
    dated = _act("5", _line("10", "130.00"), day="2025-10-31")
    for acts in itertools.permutations((fair, dated)):
        assert ("5", "PRICE_OVERCHARGE", Decimal("300.00")) in _money(_audit(_estimate(), *acts))


# ---- The journal in its own units ----------------------------------------------------------------------


def test_a_journal_row_counts_in_the_unit_it_states() -> None:
    # The form KS-6a keeps cubic metres, the estimate counts hundreds of them.
    hundreds = _estimate("100 м3", "6", "325000.00")
    act = _act("1", _line("100", "3250.00"))
    assert _audit(hundreds, act, journal=[JournalRow(RATE, Decimal(400), unit="м3")]).verdict == "VERIFIED"
    assert _money(_audit(hundreds, act, journal=[JournalRow(RATE, Decimal(550), unit="м³")])) == [
        ("1", "DOUBLE_BILLING", Decimal("162500.00"))
    ]
    # And the other way round: 5,5 hundreds are 550 of 600, so half of the act is above the estimate.
    metres = _estimate("м3", "600", "3250.00")
    paid = [JournalRow(RATE, Decimal("5.5"), unit="100 м3")]
    assert _money(_audit(metres, act, journal=paid)) == [("1", "DOUBLE_BILLING", Decimal("162500.00"))]


def test_a_journal_in_another_measure_stops_the_work_it_is_about() -> None:
    act, rows = _act("1", _line("10", "100.00")), [JournalRow(RATE, Decimal(5), unit="т")]
    result = _audit(_estimate(), act, journal=rows)
    assert _money(result) == [("KS6A", "KS6A_UNPLACED_VOLUME", Decimal("0.00"))]
    detail = detail_ru(result.findings[0].detail)
    # A unit in quotes is what the document says, letter for letter.
    assert "5 т" in detail and "«м3»" in detail and "KS-6a" not in detail
    assert _audit(_estimate(), act, journal=[JournalRow(RATE, Decimal(0), unit="т")]).verdict == "VERIFIED"


def test_a_json_journal_is_an_object_of_volumes_or_an_array_of_rows() -> None:
    assert journal_of_json({f"1::{RATE}#2": "5,5"}) == {f"1::{RATE}#2": Decimal("5.5")}
    full = {"code": RATE, "qty": 1, "section": "1", "position": "2", "name": "Бетон", "unit": "т"}
    rows = journal_of_json([{"code": RATE, "qty": "5.5", "unit": "100 м3"}, {"position": 7, "qty": 3}, full])
    assert rows == [
        JournalRow(RATE, Decimal("5.5"), unit="100 м3"),
        JournalRow("", Decimal(3), position="7"),
        JournalRow(RATE, Decimal(1), "1", "2", "Бетон", "т"),
    ]
    assert journal_of_json([]) == []
    for payload in ("5", 5, None):
        with pytest.raises(ValueError, match="must be an object of volumes by work code or an array of rows"):
            journal_of_json(payload)


def test_rows_of_a_json_journal_are_refused_by_their_place() -> None:
    for payload, reason in (
        ([5], "row 1 must be an object"),
        ([{"code": RATE, "qty": 1}, {"code": RATE, "quantity": 1}], "row 2 must be an object"),
        ([{"qty": 1}], "row 1 names no work"),
        ([{"code": RATE}], "row 1 has no volume"),
        ([{"code": RATE, "qty": True}], "row 1 has no volume"),
        ([{"code": RATE, "qty": "-1"}], "Negative value"),
    ):
        with pytest.raises(ValueError, match=reason) as refused:
            journal_of_json(payload)
        assert "KS-6a" not in detail_ru(str(refused.value))


def test_a_journal_row_is_named_by_what_it_says_of_the_work() -> None:
    names = {
        JournalRow(RATE, Decimal(1)).key: RATE,
        JournalRow(RATE, Decimal(1), "1", "7", "Бетон").key: f"1::{RATE}#7",
        JournalRow("", Decimal(1), "1", "7", "Бетон").key: "1::#7",
        JournalRow("", Decimal(1), "1", name="Бетон").key: "1::Бетон",
        JournalRow("", Decimal(1), "1").key: "1::--",
    }
    assert list(names) == list(names.values())


def test_the_protocol_names_the_journal_it_was_checked_with() -> None:
    row = JournalRow(RATE, Decimal("5.50"), unit="100 м3")
    assert journal_sha256([row]) == journal_sha256([JournalRow(RATE, Decimal("5.5"), unit="100 м3")])
    others = [
        JournalRow(RATE, Decimal("5.5"), unit="м3"),
        JournalRow(RATE, Decimal("5.5"), "1", unit="100 м3"),
    ]
    hashes = {
        journal_sha256(j) for j in ([row], *([o] for o in others), [], {}, None, {RATE: Decimal("5.5")})
    }
    assert len(hashes) == 7
    with decimal.localcontext(decimal.Context(prec=2)):
        assert journal_sha256({RATE: Decimal("123.45")}) != journal_sha256({RATE: Decimal("123.46")})


# ---- Exact figures -------------------------------------------------------------------------------------


@pytest.mark.parametrize("unit, size", [("7 шт", 7), ("3 шт", 3), ("0,7 шт", Decimal("0.7"))])
def test_units_that_do_not_divide_evenly_are_counted_exactly(unit: str, size: Decimal) -> None:
    # Single pieces against a unit of seven: 1/7 has no last digit, and adding it up seventy times
    # gave a hair more than ten units, and a stop with an overpayment of 0,00.
    gge = _estimate(unit, "10", str(100 * size))
    pieces = int(10 * size)
    lines = [_line("1", "100.00", unit="шт", lineNo=str(n)) for n in range(1, pieces + 1)]
    assert _audit(gge, _act("1", *lines)).verdict == "VERIFIED"
    one_more = _line("1", "100.00", unit="шт", lineNo=str(pieces + 1))
    assert _money(_audit(gge, _act("1", *lines, one_more))) == [("1", "DOUBLE_BILLING", Decimal("100.00"))]


def test_the_answer_does_not_depend_on_the_decimal_settings_of_the_host() -> None:
    # A program that calls the check may round to six digits, or forbid rounding altogether.
    gge = _estimate(qty="1234567.89", price="3250.55")
    act = _act("1", _line("1234567.89", "3250.55"))
    for host in (decimal.Context(prec=6), decimal.Context(prec=9, traps=[decimal.Inexact])):
        with decimal.localcontext(host):
            result = audit_construction_package(gge, [act], {})
            assert parse_estimate_full(gge).items[RATE].unit_price == Decimal("3250.55")
        assert result.verdict == "VERIFIED"
        assert result.total_claimed_rub == Decimal("4013024654.84")
    # Small decimals with many leading or trailing zeros obey the 10^-40 floor too (theorem 8).
    smallest = _audit(_estimate(), _act("1", _line("0." + "0" * 39 + "1", "1.00", "0.00")))
    assert smallest.verdict != "BLOCKED_MALFORMED"
    for tiny in ("0." + "0" * 40 + "1", "0." + "0" * 100 + "1", "0." + "0" * 50):
        refused = _audit(_estimate(), _act("1", _line(tiny, "1.00", "0.00")))
        assert refused.verdict == "BLOCKED_MALFORMED"
        assert "длиннее 40 цифр" in detail_ru(refused.findings[0].detail)


@pytest.mark.parametrize(
    "figure, known", [("1." + "1" * 39, True), ("1." + "1" * 40, False), ("1E-41", False)]
)
def test_a_figure_has_at_most_forty_digits(figure: str, known: bool) -> None:
    result = _audit(_estimate(), _act("1", _line(figure, "1.00", "1.11")))
    assert (result.verdict != "BLOCKED_MALFORMED") is known
    if not known:
        assert "длиннее 40 цифр" in detail_ru(result.findings[0].detail)


# ---- The numbers an act gives itself and its lines -----------------------------------------------------


@pytest.mark.parametrize("number", ["0", "-5", "1_000", "１２", "1.0", "1234567890", "9" * 50, "первая"])
def test_a_line_number_is_a_whole_number_from_one(number: str) -> None:
    # Zero stands for the act as a whole in a finding, and 1C takes no protocol with a number below it.
    act = _act("7", _line("10", "100.00", lineNo=number))
    with pytest.raises(ValueError, match="a whole number from 1 is needed") as refused:
        parse_ks2_act_full(act)
    assert detail_ru(str(refused.value)) == (
        f"неверный номер строки «{number[:40]}» в акте 7: нужно целое число от 1"
    )
    assert _money(_audit(_estimate(), act)) == [("ACT-1", "MALFORMED_XML", Decimal("0.00"))]


def test_a_line_number_may_have_leading_zeros() -> None:
    assert parse_ks2_act_full(_act("7", _line("10", "100.00", lineNo="007"))).lines[0].line_no == 7


def test_the_number_of_an_act_cannot_flood_the_report() -> None:
    # It is repeated in every finding: a million characters in a small file would make gigabytes.
    lines = [_line("1", "200.00", lineNo=str(n)) for n in range(1, 4)]
    assert len(_audit(_estimate(), _act("7" * 200, *lines)).findings) == 3
    result = _audit(_estimate(), _act("8" * 201, *lines))
    assert [(f.act_id, f.finding_type) for f in result.findings] == [("ACT-1", "MALFORMED_XML")]
    assert len(result.findings[0].detail) < 200
    assert "номер акта длиннее 200 знаков, его начало: «8888" in detail_ru(result.findings[0].detail)
    with pytest.raises(ValueError, match="longer than 200 characters"):
        parse_ks2_act_full(_act("9", _line("-1", "100.00"), corrects="8" * 201))


# ---- What the documents bear out ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "act, supported",
    [
        (_act("1", _line("10", "100.00")), "1000.00"),
        (_act("1", _line("110", "100.00")), "10000.00"),  # up to the volume of the estimate
        (_act("1", _line("10", "120.00")), "1000.00"),  # at the price of the estimate
        (_act("1", _line("10", "100.00", "5000.00")), "1000.00"),  # what quantity and price make
        (_act("1", _line("10", "100.00", "900.00")), "900.00"),  # never more than was asked for
        (_act("1", _line("10", "100.00", code="ГЭСН99-01")), "0.00"),
        (_act("1", _line("10", "100.00", unit="компл")), "0.00"),
        # The grade is checked on the site: until then the line is owed in full.
        (_act("1", _line("10", "100.00", grade="B15")), "1000.00"),
        # The printed total stands above the lines: its excess is no part of what they ask for.
        (_act("1", _line("10", "100.00")).replace("<KS2Act", '<KS2Act actTotal="9000.00"', 1), "1000.00"),
    ],
)
def test_what_the_documents_bear_out(act: str, supported: str) -> None:
    result = _audit(_estimate(grade="B25"), act)
    assert result.supported_rub == Decimal(supported)


def test_a_work_the_journal_leaves_in_doubt_is_borne_out_by_nothing() -> None:
    # The journal states a volume of this work in tonnes: whether any of the estimate is left, nobody
    # can say. The act's other work stands.
    gge = _estimate().replace(
        "</GgeEstimate>", '<Item code="ГЭСН07-01" unit="шт" qty="9" unitPrice="5"/></GgeEstimate>'
    )
    act = _act("1", _line("10", "100.00"), _line("2", "5.00", code="ГЭСН07-01", unit="шт"))
    result = _audit(gge, act, journal=[JournalRow(RATE, Decimal(5), unit="т")])
    assert [f.finding_type for f in result.findings] == ["KS6A_UNPLACED_VOLUME"]
    assert (result.total_claimed_rub, result.supported_rub) == (Decimal("1010.00"), Decimal("10.00"))
    # A position with zero billed volume in the acts does not refute that KS-6a already holds the acts,
    # even when the journal itself exceeds the estimate on that untouched position.
    both = _estimate().replace(
        "</GgeEstimate>", '<Item code="ГЭСН07-01" unit="шт" qty="10" unitPrice="5"/></GgeEstimate>'
    )
    overlap = _audit(
        both,
        _act("1", _line("50", "100.00"), _line("0", "5.00", code="ГЭСН07-01", unit="шт")),
        journal={RATE: Decimal(60), "ГЭСН07-01": Decimal(12)},
    )
    assert overlap.ks6a_may_hold_the_acts is True


def test_what_was_not_checked_is_listed_from_the_package_down_to_its_acts() -> None:
    acts = [_act("1", _line("1", "100.00")), _act("2", _line("1", "100.00"))]
    result = audit_construction_package(_estimate(grade="B25"), acts)
    assert [(gap.kind, gap.act_id) for gap in result.not_checked] == [
        ("NO_JOURNAL", ""),
        ("NO_ACCEPTED_ACTS", ""),
        ("GRADE_NOT_STATED", "1"),
        ("NO_ACT_TOTAL", "1"),
        ("GRADE_NOT_STATED", "2"),
        ("NO_ACT_TOTAL", "2"),
    ]
