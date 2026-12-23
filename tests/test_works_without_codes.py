"""An estimate whose positions have no rate codes: a number and a name stand for them.

The contract estimate of a public contract (Order 841/pr of the Minstroy) has no code column at all, and
the acts are drawn up by its positions. The number and the name are then the only witnesses, and a line
is paid for only while they do not speak of two different works.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from provero.gge_parser import ConstructionAuditResult, audit_construction_package, parse_estimate_full
from provero.journal import Journal, JournalRow
from provero.keys import name_key, names_agree
from provero.linking import shortened
from provero.messages_ru import detail_ru
from reliability_lab.oracle import disagreements


def _item(number: str, name: str, qty: str, price: str, **more: str) -> str:
    fields = {"number": number, "name": name, "unit": "м2", "qty": qty, "unitPrice": price} | more
    return "<Item" + "".join(f' {k}="{v}"' for k, v in fields.items() if v) + "/>"


def _line(number: str, name: str, qty: str, price: str, **more: str) -> str:
    total = (Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))
    fields = {"estimatePosition": number, "name": name, "unit": "м2", "qty": qty, "unitPrice": price}
    fields |= {"total": str(total)} | more
    return "<Line" + "".join(f' {k}="{v}"' for k, v in fields.items() if v) + "/>"


def _act(*lines: str, number: str = "1") -> str:
    return f'<KS2Act actId="{number}">{"".join(lines)}</KS2Act>'


CONTRACT = (
    '<Estimate objectId="ШКОЛА">'
    + _item("1", "Земляные работы", "500", "100.00")
    + _item("2", "Кровля", "300", "2000.00")
    + _item("3", "Кровля, этап 2", "200", "2500.00")
    + _item("4", "Окна ПВХ 1,5×2", "40", "9000.00")
    + "</Estimate>"
)


def _audit(gge: str, *lines: str, journal: Journal | None = None) -> ConstructionAuditResult:
    settings: dict[str, Any] = {"prior_ks6a_cumulative": {} if journal is None else journal}
    acts = [_act(*lines)]
    result = audit_construction_package(gge, acts, **settings)
    assert disagreements(gge, acts, result, **settings) == []
    return result


def _found(result: ConstructionAuditResult) -> list[tuple[str, str]]:
    return [(f.gge_code, f.finding_type) for f in result.findings]


def test_the_words_of_a_name_are_compared_and_not_its_spelling() -> None:
    assert name_key("Окна ПВХ 1,5×2 (белые)") == name_key("окна  пвх 1.5 х 2 – белые")
    assert name_key("Бетон В25") == name_key("бетон B 25")  # a Cyrillic letter and a Latin one
    assert name_key("Бетон В25") != name_key("Бетон В30")
    agree = [("Кровля", "Кровля, этап 2"), ("Кровля", "кровля"), ("Кровля", "")]
    apart = [("Окно", "Окномойка"), ("Кровля", "Окна"), ("Бетон В2", "Бетон В25")]
    assert all(names_agree(name_key(a), name_key(b)) for a, b in agree)
    assert not any(names_agree(name_key(a), name_key(b)) for a, b in apart)


def test_positions_without_codes_are_named_by_their_numbers() -> None:
    estimate = parse_estimate_full(CONTRACT)
    assert list(estimate.items) == ["#1", "#2", "#3", "#4"]
    # A number given twice is no reason to refuse the estimate: the names tell the two apart.
    twice = CONTRACT.replace('number="4"', 'number="1"').replace('number="2"', 'number=""')
    assert list(parse_estimate_full(twice).items) == ["#1 (1)", "#(1)", "#3", "#1 (2)"]
    with pytest.raises(ValueError, match="neither a rate code nor a name"):
        parse_estimate_full('<Estimate><Item number="1" qty="1" unitPrice="1"/></Estimate>')


@pytest.mark.parametrize(
    ("number", "name"),
    [
        ("2", "Кровля"),
        ("2.", "КРОВЛЯ"),
        ("2", "Кровля, секции 1–3"),  # the act says more than the estimate
        ("2", ""),  # an act from a program may have numbers alone
        ("", "Кровля"),  # and a hand-made one the name alone
        ("17", "Кровля"),  # the number of the line in the act, and the very name
    ],
)
def test_a_line_finds_its_position_by_number_and_name(number: str, name: str) -> None:
    assert _found(_audit(CONTRACT, _line(number, name, "300", "2000.00"))) == []
    over = _audit(CONTRACT, _line(number, name, "301", "2000.00"))
    assert [(f.finding_type, f.overpayment_rub) for f in over.findings] == [("DOUBLE_BILLING", 2000)]


def test_a_line_is_not_paid_for_while_its_number_and_name_disagree() -> None:
    # The price and the volume of position 2 would do for this line, and the work is another one.
    other = _audit(CONTRACT, _line("2", "Фасад", "100", "2000.00"))
    assert _found(other) == [("№ 2", "UNKNOWN_CODE")]
    assert detail_ru(other.findings[0].detail) == (
        "Позиция сметы «#2» — это «Кровля», а в строке акта с её номером стоит «Фасад». Если работа одна, "
        "наименование в акте должно быть таким же, как в смете"
    )
    # Number 3 could be «Кровля» as well, but position 2 has this very name.
    torn = _audit(CONTRACT, _line("3", "Кровля", "100", "2000.00"))
    assert _found(torn) == [("№ 3", "AMBIGUOUS_SECTION_CODE")]
    assert "подходит несколько позиций сметы, например #3 «Кровля, этап 2», #2 «Кровля»: в ней" in detail_ru(
        torn.findings[0].detail
    )
    for line in (
        _line("9", "Фасад", "1", "1.00"),
        _line("", "Фасад", "1", "1.00"),
        _line("9", "", "1", "1.00"),
    ):
        (finding,) = _audit(CONTRACT, line).findings
        assert (finding.finding_type, finding.overpayment_rub) == ("UNKNOWN_CODE", 1)
        assert " в смете нет" in detail_ru(finding.detail)


def test_one_name_at_two_positions_needs_the_number() -> None:
    gge = CONTRACT.replace("Кровля, этап 2", "Кровля")
    assert _found(_audit(gge, _line("3", "Кровля", "200", "2500.00"))) == []
    for number in ("", "9"):
        assert _found(_audit(gge, _line(number, "Кровля", "200", "2500.00"))) == [
            (f"№ {number}" if number else "", "AMBIGUOUS_SECTION_CODE")
        ]
    # Of three the message names two: an estimate may repeat a name on every page.
    gge = gge.replace("Окна ПВХ 1,5×2", "Кровля")
    (finding,) = _audit(gge, _line("", "Кровля", "200", "2500.00")).findings
    assert "несколько позиций сметы, например #2 «Кровля», #3 «Кровля»: в ней" in detail_ru(finding.detail)


def test_an_act_drawn_up_by_rates_does_not_take_a_number_of_the_contract_estimate() -> None:
    # Number 2 of the local estimate and number 2 of the contract estimate are different works.
    rate = {"code": "ГЭСН12-01-013-01"}
    for name in ("", "Утепление покрытий"):
        (finding,) = _audit(CONTRACT, _line("2", name, "1", "1.00", **rate)).findings
        assert (finding.gge_code, finding.finding_type) == ("ГЭСН12-01-013-01", "UNKNOWN_CODE")
        assert "Если акт составлен по локальной смете" in detail_ru(finding.detail)
    # A line that also has the name of a position means it, whatever rate it was worked out by.
    assert _found(_audit(CONTRACT, _line("", "Кровля", "300", "2000.00", **rate))) == []


def test_journal_volume_of_an_unknown_work_stops_the_package() -> None:
    line = _line("2", "Кровля", "100", "2000.00")
    paid = JournalRow("", Decimal("250"), position="2", name="Кровля")
    assert _found(_audit(CONTRACT, line, journal=[paid])) == [("№ 2", "DOUBLE_BILLING")]
    assert _found(_audit(CONTRACT, line, journal={"#2": Decimal("250")})) == [("№ 2", "DOUBLE_BILLING")]
    assert _found(_audit(CONTRACT, line, journal={"#2": Decimal("200")})) == []
    # A name put another way, or a journal kept by rates: this may be the very roof.
    for lost in (
        JournalRow("", Decimal("250"), name="Устройство кровли"),
        JournalRow("ГЭСН12-01-013-01", Decimal("250"), position="7"),
    ):
        stopped = _audit(CONTRACT, line, journal=[lost])
        assert _found(stopped) == [("--", "KS6A_UNPLACED_VOLUME")]
        assert "без шифра из сметы" in detail_ru(stopped.findings[0].detail)
        assert stopped.supported_rub == 0


def test_rates_of_an_estimate_tell_the_works_of_another_one_apart() -> None:
    # An estimate with rates and one work without: the journal of the building covers other estimates too.
    gge = CONTRACT.replace(
        "</Estimate>", _item("5", "Бетон", "10", "500.00", code="ГЭСН06-01") + "</Estimate>"
    )
    stranger = JournalRow("ГЭСН12-01-013-01", Decimal("250"))
    assert _found(_audit(gge, _line("2", "Кровля", "100", "2000.00"), journal=[stranger])) == []
    # The estimate has rates, so an unknown one is a stranger, and a local estimate is not to blame.
    (finding,) = _audit(gge, _line("", "Стяжка", "1", "1.00", code="ГЭСН11-01-011-01")).findings
    assert detail_ru(finding.detail) == "Кода работ «ГЭСН11-01-011-01» нет в утверждённой смете"
    # A line without a code is linked to a position with one by the number alone, as before.
    assert _found(_audit(gge, _line("5", "Бетонные работы", "10", "500.00"))) == []


def test_positions_without_codes_are_never_put_together() -> None:
    gge = "<Estimate>" + "".join(_item(str(n), "Кровля", "10", "2000.00") for n in (1, 2)) + "</Estimate>"
    assert _found(_audit(gge, _line("1", "Кровля", "11", "2000.00"))) == [("№ 1", "DOUBLE_BILLING")]


def test_a_long_name_is_cut_in_a_message() -> None:
    assert shortened("  Устройство \n кровли ") == "Устройство кровли"
    assert shortened("а" * 120) == "а" * 120
    assert shortened("а" * 121) == "а" * 120 + "…" and shortened("а" * 119 + " бв") == "а" * 119 + "…"
    # Only the beginning of an endless name is read: an act may repeat it on every line.
    assert shortened("а" + " " * 479 + "б") == "а"
