"""Which act this is, whether it has been accepted before, and what its payment comes to.

The number alone tells a second payment for the same works from the act of the next month, and by the
number 1C finds the act a protocol is about. So the program reads it wherever the form writes it, says
when the form has none, and stops all the money of an act that comes again.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.act import parse_ks2_act_full
from provero.anonymizer import ConstructionAnonymizer
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.cli import main as cli_main
from provero.kernel import ProveroKernel
from provero.messages_ru import detail_ru
from provero.notary import verify_1c_protocol_independently
from provero.onec_bridge import to_1c_protocol
from provero.page import rub
from provero.report_generator import render_shadow_audit_markdown
from provero.tabular_io import tabular_ks2_to_xml
from provero.wdl import VerificationLevel, WDLContract
from reliability_lab.oracle import disagreements

RATE = "ГЭСН06-01-001-01"
HEAD = "№;Шифр;Наименование;Ед.;Кол-во;Цена;Сумма"
WORK = f"1;{RATE};Бетон;м3;10;3250;32500"
MORE = f"2;{RATE};Бетон;м3;1;3250;3250"
CONTRACT = WDLContract(
    contract_id="urn:provero:test:acts:v1",
    intent="Which act this is and what its payment comes to",
    executor_id="contractor",
    verifier_id="provero_verifier",
    min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
    autonomy_level="A3",
    hard_ruin_limit_rub=Decimal("5000000"),
)


def _estimate(vat: str = "", qty: str = "10000") -> str:
    head = f' vatRate="{vat}"' if vat else ""
    item = f'<Item code="{RATE}" name="Бетон" unit="м3" qty="{qty}" unitPrice="3250.00"/>'
    return f'<GgeEstimate objectId="OBJ-1"{head}>{item}</GgeEstimate>'


def _act(number: str, total: str, head: str = "", qty: str = "") -> str:
    qty = qty or format(Decimal(total) / 3250, "f")
    return (
        f'<KS2Act actId="{number}"{head}><Line lineNo="1" code="{RATE}" unit="м3" qty="{qty}" '
        f'unitPrice="3250.00" total="{total}"/></KS2Act>'
    )


def _table(folder: Path, *rows: str, name: str = "март.csv") -> Path:
    path = folder / name
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _check(acts: Sequence[str], gge: str = "", **settings: Any) -> ConstructionAuditResult:
    """The answer, and it is the reference model's too."""
    gge = gge or _estimate()
    result = audit_construction_package(gge, acts, prior_ks6a_cumulative={}, **settings)
    assert disagreements(gge, acts, result, {}, **settings) == []
    return result


# ---- The number ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heading", "number", "day"),
    [
        # Many print the name of the form alone, and the number stands right behind it.
        (["Форма КС-2 № 7 от 31.01.2026"], "7", "2026-01-31"),
        (["Унифицированная форма КС-2;№ 7/1"], "7/1", None),
        (["КС-2 N 7 от «31» января 2026 г. по договору № 5 от 01.02.2025"], "7", "2026-01-31"),
        # What the title says comes first, and the form adds what it leaves out.
        (["Форма КС-2 № 9 от 31.01.2026", "Акт № 7 о приемке выполненных работ"], "7", "2026-01-31"),
        (["Номер документа;Дата составления", "7;", "Форма КС-2 № 9 от 31.01.2026"], "7", "2026-01-31"),
        # The number of the order that approved the form, or of an act corrected, is not this act's.
        (["Форма № КС-2, утверждена постановлением от 11.11.1999 № 100"], "март", None),
        (["Исправление к КС-2 № 3 от 30.11.2025"], "март", None),
        (["Форма КС-2 № б/н от 31.01.2026"], "март", "2026-01-31"),
        (["Номер документа;Дата составления", "б/н;31.01.2026"], "март", "2026-01-31"),
        ([], "март", None),
    ],
)
def test_the_number_is_read_wherever_the_form_writes_it(
    tmp_path: Path, heading: Sequence[str], number: str, day: str | None
) -> None:
    act = parse_ks2_act_full(tabular_ks2_to_xml(_table(tmp_path, *heading, HEAD, WORK)))
    assert (act.act_id, act.act_date and act.act_date.isoformat()) == (number, day)
    assert act.numbered is (number != "март")


def test_an_act_that_goes_by_its_file_is_named(tmp_path: Path) -> None:
    # The name of a file is no number: an accepted act comes back under any name it is given.
    unnumbered = tabular_ks2_to_xml(_table(tmp_path, HEAD, WORK))
    answer = _check([unnumbered], known_prior_act_ids={"7"})
    assert (answer.verdict, [(gap.kind, gap.act_id) for gap in answer.not_checked][0]) == (
        "VERIFIED",
        ("NO_ACT_NUMBER", "март"),
    )
    numbered = tabular_ks2_to_xml(_table(tmp_path, "Форма КС-2 № 7", HEAD, WORK))
    assert "NO_ACT_NUMBER" not in {gap.kind for gap in _check([numbered]).not_checked}
    assert _check([numbered], known_prior_act_ids={"7"}).verdict == "BLOCKED_OVERPAYMENT"
    # A number given by the caller is the act's own.
    given = parse_ks2_act_full(tabular_ks2_to_xml(_table(tmp_path, HEAD, WORK), act_id="7"))
    assert (given.act_id, given.numbered) == ("7", True)


@pytest.mark.parametrize("head", ["", ' actId=""', ' actId="  "', ' numberFrom="file"'])
def test_an_xml_act_without_a_number_is_returned(head: str) -> None:
    text = _act("7", "32500.00").replace(' actId="7"', head)
    answer = _check([text])
    assert [(f.act_id, f.finding_type) for f in answer.findings] == [("ACT-1", "MALFORMED_XML")]
    assert "в акте нет номера (actId)" in detail_ru(answer.findings[0].detail)


# ---- Two acts on one sheet -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Акт № 8 от 28.02.2026",
        "АКТ № 8 О ПРИЁМКЕ ВЫПОЛНЕННЫХ РАБОТ",
        "Акт сдачи-приемки выполненных работ № 8",
        "Форма КС-2 № 8 от 28.02.2026",
        # Without a number nothing says that it is this act, on whatever day it was drawn up.
        "Акт о приемке выполненных работ от 28.02.2026",
        "Унифицированная форма № КС-2. Акт о приемке выполненных работ от 31.01.2026",
        "Форма КС-2 № б/н",
    ],
)
def test_a_second_act_on_the_sheet_is_asked_for_apart(tmp_path: Path, title: str) -> None:
    # Its works would be checked as those of act 7: a repeat of act 8 would go through, and what act 8
    # asks for too much would be put down to act 7.
    path = _table(tmp_path, "Акт № 7 от 31.01.2026", HEAD, WORK, f";;{title};;;;", HEAD, MORE)
    with pytest.raises(ValueError, match=r"row 4 begins another act or table: save each act as its own file"):
        tabular_ks2_to_xml(path)


@pytest.mark.parametrize(
    "row",
    [
        "Акт № 7 от 31.01.2026",  # the next page prints the title again
        "Акт № 7 от «31» января 2026 г., лист 2",
        "Акт о приемке выполненных работ № 7",
        "Форма КС-2 № 7",
        "Акт скрытых работ № 5 от 10.01.2026 приложен",
        "Акт освидетельствования № 5 от 10.01.2026",
        "Акт о приемке материалов № 5 от 10.01.2026",
        "Работы, не вошедшие в КС-2 № 6 от 31.12.2025",
    ],
)
def test_the_same_title_and_a_note_begin_no_other_act(tmp_path: Path, row: str) -> None:
    path = _table(tmp_path, "Акт № 7 от 31.01.2026", HEAD, WORK, f";;{row};;;;", MORE)
    act = parse_ks2_act_full(tabular_ks2_to_xml(path))
    assert (act.act_id, len(act.lines)) == ("7", 2)


# ---- An act that comes again -----------------------------------------------------------------------------


def test_all_the_money_of_an_accepted_act_is_stopped() -> None:
    fresh, again = _act("8", "32500.00"), _act("КС-7", "325000.00", ' vatTotal="65000.00"')
    answer = _check([fresh, again], _estimate("20"), known_prior_act_ids={"KC-7"})
    assert [(f.act_id, f.finding_type, f.overpayment_rub) for f in answer.findings] == [
        ("КС-7", "DUPLICATE_ACT_ID", Decimal("325000.00"))
    ]
    assert (answer.total_claimed_rub, answer.supported_rub) == (Decimal("357500.00"), Decimal("32500.00"))
    # Nobody is asked to pay it, so it is not a part of the sum a person signs for.
    assert answer.most_to_pay_rub == Decimal("39000.00")
    assert [act["act_id"] for act in answer.checked_acts] == ["8"]


@pytest.mark.parametrize("change", [("", ""), ("<KS2Act ", "<KS2Act  "), ('"КС-7"', '"кc–7"')])
def test_a_copy_of_an_act_asks_for_nothing_more(change: tuple[str, str]) -> None:
    # Saved anew or with its number typed in other letters, it is the same document.
    act, copy = _act("КС-7", "32500.00"), _act("КС-7", "32500.00").replace(*change)
    answer = _check([act, copy])
    assert [(f.finding_type, f.overpayment_rub) for f in answer.findings] == [("DUPLICATE_ACT_ID", 0)]
    assert answer.total_claimed_rub == answer.supported_rub == Decimal("32500.00")


@pytest.mark.parametrize(
    "change",
    [
        ('name="Бетон"', 'name="Бетон, захватка 2"'),
        (' date="2026-01-31"', ""),
        (' actTotal="32500.00"', ""),
        ('code="ГЭСН06-01-001-01"', 'code="06-01-001-01"'),
    ],
)
def test_an_act_of_the_same_number_that_says_another_thing_asks_for_its_money(
    change: tuple[str, str],
) -> None:
    act = _act("7", "32500.00", ' date="2026-01-31" actTotal="32500.00"').replace(
        "<Line ", '<Line name="Бетон" '
    )
    assert act.count(change[0]) == 1
    answer = _check([act, act.replace(*change)])
    assert [(f.finding_type, f.overpayment_rub) for f in answer.findings] == [
        ("DUPLICATE_ACT_ID", Decimal("32500.00"))
    ]


def test_every_act_of_a_number_is_told_from_the_others() -> None:
    act, same_number = _act("7", "32500.00"), _act("7", "3250.00")
    twice = _check([act, act])
    assert [(f.overpayment_rub, detail_ru(f.detail)) for f in twice.findings] == [
        (
            Decimal(0),
            "Акт «7» лежит в пакете больше одного раза, слово в слово. Лишнюю копию уберите: к сумме она "
            "ничего не добавляет",
        )
    ]
    assert (twice.total_claimed_rub, twice.supported_rub) == (Decimal("32500.00"), Decimal("32500.00"))
    # Another file with the number is another claim, and so is an accepted act that comes once more.
    both = _check([act, same_number, act])
    assert sorted(f.overpayment_rub for f in both.findings) == [Decimal(0), Decimal("32500.00")]
    late = _check([act, act], known_prior_act_ids={"7"})
    assert [f.overpayment_rub for f in late.findings] == [Decimal("32500.00"), Decimal(0)]
    # A correction that comes again asks for nothing.
    back = _act("7К", "-3250.00", ' actType="STORNO" refActId="7"')
    assert [f.overpayment_rub for f in _check([act, back], known_prior_act_ids={"7К"}).findings] == [0]


def test_the_protocol_of_a_repeated_act_adds_up() -> None:
    report = ProveroKernel().run_construction_audit(
        CONTRACT, _estimate(), [_act("7", "32500.00")], prior_ks6a_cumulative={}, known_prior_act_ids={"7"}
    )
    protocol = to_1c_protocol(report)
    assert (protocol["ИтогоВыявленоПереплатРуб"], protocol["ЗапретОплаты"]) == ("32500.00", True)
    checked = verify_1c_protocol_independently(json.dumps(protocol, ensure_ascii=False), seal_only=True)
    assert checked.ok, checked.violations


# ---- What the payment comes to ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("vat", "acts", "to_pay"),
    [
        ("", [_act("7", "4875000.00")], "4875000.00"),
        ("20", [_act("7", "4875000.00")], "5850000.00"),
        # Neither the estimate nor the customer names a rate: the act says what it wants to be paid.
        ("", [_act("7", "4875000.00", ' vatTotal="975000.00"')], "5850000.00"),
        ("", [_act("7", "4875000.00", ' vatTotal="975000.00" actTotalWithVat="5850000.02"')], "5850000.02"),
        # Acts on both sides of 1 January 2026 have no rate in common, and each is paid with its own.
        (
            "20",
            [_act("7", "1625000.00", ' date="2025-12-31"'), _act("8", "3250000.00", ' date="2026-01-31"')],
            "5915000.00",
        ),
        # A correction takes its money back with the VAT of its act, or with what it states.
        (
            "20",
            [_act("7", "4875000.00"), _act("7К", "-975000.00", ' type="STORNO" refAct="7"')],
            "4680000.00",
        ),
        (
            "",
            [
                _act("7", "4875000.00", ' vatTotal="975000.00"'),
                _act("7К", "-975000.00", ' type="STORNO" refAct="7" vatTotal="-195000.00"'),
            ],
            "4680000.00",
        ),
    ],
)
def test_a_person_signs_by_the_most_the_acts_can_be_paid_by(vat: str, acts: list[str], to_pay: str) -> None:
    answer = _check(acts, _estimate(vat))
    assert (answer.verdict, str(answer.most_to_pay_rub)) == ("VERIFIED", to_pay)
    report = ProveroKernel().run_construction_audit(CONTRACT, _estimate(vat), acts, prior_ks6a_cumulative={})
    above = Decimal(to_pay) > CONTRACT.hard_ruin_limit_rub
    assert report["final_verdict"] == ("ESCALATED_HITL" if above else "VERIFIED")
    asked = f"Нужна подпись контролёра: к оплате {rub(to_pay)}, а без подписи проходит до 5 000 000,00 ₽"
    assert (asked in render_shadow_audit_markdown(report)) is above


def test_the_limit_of_a_check_is_in_its_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Whoever raises the limit for one check leaves it there, under the seal and the signature.
    monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    (tmp_path / "смета.xml").write_text(_estimate("20"), encoding="utf-8")
    (tmp_path / "акт.xml").write_text(_act("7", "4875000.00"), encoding="utf-8")
    package = ["audit", "--gge", str(tmp_path / "смета.xml"), "--ks2", str(tmp_path / "акт.xml")]
    package += ["--no-prior-acts", "--format", "1c-json"]
    protocols = {}
    for limit, exit_code in (("", 2), ("5849999.99", 2), ("5850000", 0)):
        assert cli_main([*package, *(["--approval-limit", limit] if limit else [])]) == exit_code
        protocols[limit] = json.loads(capsys.readouterr().out)
    limits = {limit: p["ПараметрыПроверки"]["ЛимитБезПодписиРуб"] for limit, p in protocols.items()}
    assert limits == {"": "5000000.00", "5849999.99": "5849999.99", "5850000": "5850000.00"}
    raised = protocols["5850000"]
    raised["ПараметрыПроверки"]["ЛимитБезПодписиРуб"] = "5000000.00"
    assert not verify_1c_protocol_independently(json.dumps(raised, ensure_ascii=False), seal_only=True).ok


# ---- The copy --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "copied"),
    [
        # The 2 of «КС-2» and the day of a date are not the number.
        ("Форма КС-2 № 2 от 02.03.2026", "Форма КС-2 № АКТ-0001 от 02.03.2026"),
        ("Акт от 02.03.2026 № 2", "Акт от 02.03.2026 № АКТ-0001"),
        ("Акт № 02 от 02.03.2026", "Акт № АКТ-0001 от 02.03.2026"),
    ],
)
def test_a_copy_hides_the_number_and_nothing_else_of_the_title(
    tmp_path: Path, title: str, copied: str
) -> None:
    (tmp_path / "смета.xml").write_text(_estimate(), encoding="utf-8")
    ConstructionAnonymizer().anonymize_package(
        gge_path=tmp_path / "смета.xml",
        ks2_paths=[_table(tmp_path, title, HEAD, WORK)],
        out_dir=tmp_path / "копия",
    )
    copy = (tmp_path / "копия" / "act_001.csv").read_text(encoding="utf-8").splitlines()
    assert copy[0] == copied
