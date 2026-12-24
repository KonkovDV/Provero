"""The core and positions a model proposed (provero/model_matches.py): only a confirmation counts.

The file is built by hand here, so the core is tested without the optional module provero_ai.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.cli import main as cli_main
from provero.gge_parser import audit_construction_package, text_sha256
from provero.kernel import ProveroKernel
from provero.model_matches import FORMAT, load_model_matches, signature
from provero.report_generator import render_shadow_audit_html, render_shadow_audit_markdown
from provero.wdl import VerificationLevel, WDLContract

ESTIMATE = (
    '<GgeEstimate objectId="OBJ-1">'
    '<Item code="ГЭСН 06-01-001-01" name="Устройство бетонной подготовки" unit="м3" grade="B7,5" '
    'qty="100" unitPrice="5000.00"/>'
    '<Item code="ГЭСН 08-02-001-01" name="Кладка стен из кирпича" unit="м3" qty="50" unitPrice="9000.00"/>'
    "</GgeEstimate>"
)


def _act(price: str = "5000.00", code: str = "--") -> str:
    total = (Decimal("10") * Decimal(price)).quantize(Decimal("0.01"))
    return (
        '<KS2Act actId="KS2-7">'
        f'<Line lineNo="1" code="{code}" name="Бетонная подготовка под фундамент" unit="м3" qty="10" '
        f'unitPrice="{price}" total="{total}"/>'
        '<Line lineNo="2" code="ГЭСН 08-02-001-01" name="Кладка стен из кирпича" unit="м3" qty="5" '
        'unitPrice="9000.00" total="45000.00"/>'
        "</KS2Act>"
    )


def _matches(act: str, confirmed: str | None, *, line_index: int = 1, line_no: int = 1) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "model": {"name": "test"},
        "estimate_sha256": text_sha256(ESTIMATE),
        "acts": [
            {
                "act_id": "KS2-7",
                "sha256": text_sha256(act),
                "lines": [
                    {
                        "line_index": line_index,
                        "line_no": line_no,
                        "code": "--",
                        "name": "Бетонная подготовка под фундамент",
                        "proposal": "ГЭСН 06-01-001-01",
                        "reason": "предложена",
                        "top": [
                            {
                                "estimate_key": "ГЭСН 06-01-001-01",
                                "name": "Устройство бетонной подготовки",
                                "score": "0.9",
                            }
                        ],
                        "confirmed": confirmed,
                    }
                ],
            }
        ],
    }


def _kernel_run(act: str, matches: dict[str, Any] | None) -> dict[str, Any]:
    contract = WDLContract(
        contract_id="urn:provero:test:model-matches",
        intent="test",
        executor_id="e",
        verifier_id="v",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    loaded = None if matches is None else load_model_matches(json.dumps(matches), ESTIMATE, [act])
    return ProveroKernel().run_construction_audit(
        contract=contract,
        gge_xml=ESTIMATE,
        ks2_acts_xml=[act],
        prior_ks6a_cumulative={},
        model_matches=loaded,
    )


def _without_noise(report: dict[str, Any]) -> dict[str, Any]:
    audit = dict(report["audit"])
    audit.pop("elapsed_ms")
    return {"verdict": report["final_verdict"], "audit": audit}


def test_without_a_file_the_line_has_no_position() -> None:
    res = audit_construction_package(ESTIMATE, [_act()], prior_ks6a_cumulative={})
    assert {f.finding_type for f in res.findings} == {"UNKNOWN_CODE"}
    assert res.model_matches == []


def test_a_proposal_nobody_confirmed_changes_nothing() -> None:
    act = _act()
    bare = _kernel_run(act, None)
    pending = _kernel_run(act, _matches(act, None))
    assert _without_noise(pending) == _without_noise(bare)
    assert pending["model_matches"]["pending"][0]["proposal"] == "ГЭСН 06-01-001-01"
    assert pending["audit"]["model_matches"] == []


@pytest.mark.parametrize("row", [(2, "ГЭСН 06-01-001-01"), (1, "ГЭСН 99-99-999-99")])
def test_the_core_refuses_a_match_for_another_line_or_estimate(row: tuple[int, str]) -> None:
    """The file is checked when it is read; a program that calls the core itself is checked too."""
    act = _act()
    with pytest.raises(ValueError, match="does not fit this act and estimate"):
        audit_construction_package(ESTIMATE, [act], confirmed_matches={text_sha256(act): {1: row}})


def test_a_confirmed_position_is_checked_like_any_other() -> None:
    clean = _act()
    report = _kernel_run(clean, _matches(clean, "ГЭСН 06-01-001-01"))
    assert report["final_verdict"] == "VERIFIED"
    assert report["audit"]["model_matches"][0]["estimate_key"] == "ГЭСН 06-01-001-01"
    dear = _act(price="6500.00")
    report = _kernel_run(dear, _matches(dear, "ГЭСН 06-01-001-01"))
    assert report["final_verdict"] == "BLOCKED_OVERPAYMENT"
    assert {f["finding_type"] for f in report["audit"]["findings"]} == {"PRICE_OVERCHARGE"}


def test_reports_name_confirmed_and_pending_lines() -> None:
    act = _act()
    for confirmed, phrase in ((None, "Ждут подтверждения"), ("ГЭСН 06-01-001-01", "подтвердил человек")):
        report = _kernel_run(act, _matches(act, confirmed))
        assert phrase in render_shadow_audit_markdown(report)
        assert phrase in render_shadow_audit_html(report)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda m: m.update(estimate_sha256="0" * 64), "another estimate"),
        (lambda m: m["acts"][0].update(sha256="0" * 64), "another set of acts"),
        (lambda m: m["acts"][0]["lines"][0].update(confirmed="ГЭСН 99-99-999-99"), "not in the estimate"),
        (lambda m: m["acts"][0]["lines"][0].update(line_no=5), "has no line"),
        (lambda m: m["acts"][0]["lines"].append(dict(m["acts"][0]["lines"][0])), "appears twice"),
        (lambda m: m.update(format="other"), "format"),
    ],
)
def test_a_file_that_does_not_fit_is_refused(change: Any, message: str) -> None:
    act = _act()
    matches = _matches(act, "ГЭСН 06-01-001-01")
    change(matches)
    with pytest.raises(ValueError, match=message):
        load_model_matches(json.dumps(matches), ESTIMATE, [act])


def test_a_confirmation_cannot_replace_the_position_the_code_found() -> None:
    act = _act(code="ГЭСН 06-01-001-01")
    with pytest.raises(ValueError, match="by its own code"):
        load_model_matches(json.dumps(_matches(act, "ГЭСН 08-02-001-01")), ESTIMATE, [act])


def test_with_the_customer_key_only_a_signed_file_is_taken() -> None:
    act = _act()
    key = b"customer-key"
    matches = _matches(act, "ГЭСН 06-01-001-01")
    with pytest.raises(ValueError, match="not signed"):
        load_model_matches(json.dumps(matches), ESTIMATE, [act], signing_key=key)
    matches["signature"] = signature(matches, key)
    assert load_model_matches(json.dumps(matches), ESTIMATE, [act], signing_key=key).confirmed
    matches["acts"][0]["lines"][0]["confirmed"] = "ГЭСН 08-02-001-01"  # changed after signing
    with pytest.raises(ValueError, match="not signed"):
        load_model_matches(json.dumps(matches), ESTIMATE, [act], signing_key=key)


def test_the_evidence_record_names_the_confirmation_file() -> None:
    act = _act()
    a = _kernel_run(act, _matches(act, "ГЭСН 06-01-001-01"))
    b = _kernel_run(act, _matches(act, None))
    assert a["model_matches"]["file_sha256"] != b["model_matches"]["file_sha256"]


def test_cli_audit_takes_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    act = _act()
    (tmp_path / "e.xml").write_text(ESTIMATE, encoding="utf-8")
    (tmp_path / "a.xml").write_text(act, encoding="utf-8")
    args = ["audit", "--gge", str(tmp_path / "e.xml"), "--ks2", str(tmp_path / "a.xml"), "--no-prior-acts"]
    assert cli_main(args) == 2  # the line has no position: stop
    (tmp_path / "m.json").write_text(json.dumps(_matches(act, "ГЭСН 06-01-001-01")), encoding="utf-8")
    assert cli_main([*args, "--model-matches", str(tmp_path / "m.json")]) == 0
    (tmp_path / "m.json").write_text(json.dumps(_matches(act, None)), encoding="utf-8")
    assert cli_main([*args, "--model-matches", str(tmp_path / "m.json")]) == 2
    other = tmp_path / "other.xml"
    other.write_text(_act(price="5000.01"), encoding="utf-8")
    capsys.readouterr()
    bad = ["audit", "--gge", str(tmp_path / "e.xml"), "--ks2", str(other), "--no-prior-acts"]
    assert cli_main([*bad, "--model-matches", str(tmp_path / "m.json")]) == 1
    assert "составлен для другого набора актов" in json.loads(capsys.readouterr().out)["error"]


def test_a_non_ascii_signature_is_a_refusal_not_a_crash() -> None:
    act = _act()
    matches = _matches(act, "ГЭСН 06-01-001-01")
    matches["signature"] = "я" * 64
    with pytest.raises(ValueError, match="not signed"):
        load_model_matches(json.dumps(matches), ESTIMATE, [act], signing_key=b"k")


def test_a_non_ascii_protocol_digest_is_a_refusal_not_a_crash() -> None:
    from provero.onec_bridge import verify_1c_protocol

    forged = {
        "ИдентификаторПротокола": "x",
        "ДатаФормированияUTC": "2026-12-20T00:00:00+00:00",
        "КонтрольнаяСуммаПротоколаSHA256": "я" * 64,
        "ПодписьHMACSHA256": "я" * 64,
    }
    assert verify_1c_protocol(forged, b"k")[0] is False


def test_an_act_given_twice_must_be_named_twice() -> None:
    act = _act()
    matches = _matches(act, "ГЭСН 06-01-001-01")
    with pytest.raises(ValueError, match="another set of acts"):
        load_model_matches(json.dumps(matches), ESTIMATE, [act, act])


def test_the_report_says_who_confirmed_and_whether_the_file_was_signed() -> None:
    act = _act()
    matches = _matches(act, "ГЭСН 06-01-001-01")
    matches["acts"][0]["lines"][0].update(confirmed_by="Иванова", confirmed_at="2026-12-20T10:00:00+00:00")
    report = _kernel_run(act, matches)
    assert report["model_matches"]["confirmations"][0]["confirmed_by"] == "Иванова"
    assert report["model_matches"]["signed"] is False
    text = render_shadow_audit_markdown(report)
    assert "Иванова, 20.12.2026 10:00 UTC" in text
    assert "не подписан ключом заказчика" in text


def test_pending_fields_are_cut_to_what_a_report_shows() -> None:
    act = _act()
    matches = _matches(act, None)
    matches["acts"][0]["lines"][0]["top"] = [{"estimate_key": "k" * 999, "name": 5, "score": "0.9"}] * 7
    loaded = load_model_matches(json.dumps(matches), ESTIMATE, [act])
    top = loaded.pending[0]["top"]
    assert len(top) == 3 and len(top[0]["estimate_key"]) == 200 and top[0]["name"] is None


def test_cli_refuses_an_oversized_file_before_reading_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "e.xml").write_text(ESTIMATE, encoding="utf-8")
    (tmp_path / "a.xml").write_text(_act(), encoding="utf-8")
    big = tmp_path / "m.json"
    with big.open("wb") as handle:
        handle.truncate(9 * 1024 * 1024)
    args = ["audit", "--gge", str(tmp_path / "e.xml"), "--ks2", str(tmp_path / "a.xml"), "--no-prior-acts"]
    capsys.readouterr()
    assert cli_main([*args, "--model-matches", str(big)]) == 1
    assert "8 MiB" in json.loads(capsys.readouterr().out)["error_en"]


def test_the_independent_check_wants_named_acts_before_payment() -> None:
    from provero.notary import verify_1c_protocol_independently
    from provero.onec_bridge import _canonical_bytes

    act = _act()
    report = _kernel_run(act, _matches(act, "ГЭСН 06-01-001-01"))
    from provero.onec_bridge import to_1c_protocol

    protocol = to_1c_protocol(report)
    assert protocol["ЗапретОплаты"] is False and protocol["ПроверенныеАкты"]
    assert verify_1c_protocol_independently(json.dumps(protocol, ensure_ascii=False), seal_only=True).ok
    # The same protocol with its acts removed and the seal recomputed: payment for no named act.
    import hashlib

    bare = {
        k: v for k, v in protocol.items() if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
    }
    bare["ПроверенныеАкты"] = []
    bare["КонтрольнаяСуммаПротоколаSHA256"] = hashlib.sha256(_canonical_bytes(bare)).hexdigest()
    result = verify_1c_protocol_independently(json.dumps(bare, ensure_ascii=False), seal_only=True)
    assert not result.ok
    assert any("names no checked act" in v for v in result.violations)


def test_the_committed_ai_demo_works_without_the_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """examples/ai_demo_matches.json: the module's proposals for examples/ks2_codes_missing.xml, three
    lines confirmed by an estimator and signed with the demo key; the core needs no model to use it."""
    root = Path(__file__).resolve().parent.parent / "examples"
    args = [
        "audit",
        "--gge",
        str(root / "lsr_bim_1_09.gge"),
        "--ks2",
        str(root / "ks2_codes_missing.xml"),
        "--no-prior-acts",
    ]
    monkeypatch.setenv("PROVERO_SIGNING_KEY", "demo-key-for-examples-only-not-a-secret")
    capsys.readouterr()
    assert cli_main(args) == 2
    bare = json.loads(capsys.readouterr().out)
    assert {f["line_no"] for f in bare["audit"]["findings"]} == {1, 2, 3, 4}
    assert cli_main([*args, "--model-matches", str(root / "ai_demo_matches.json")]) == 2
    report = json.loads(capsys.readouterr().out)
    assert [(f["line_no"], f["finding_type"]) for f in report["audit"]["findings"]] == [(4, "UNKNOWN_CODE")]
    assert [m["line_no"] for m in report["audit"]["model_matches"]] == [1, 2, 3]
    assert report["model_matches"]["signed"] is True
    monkeypatch.setenv("PROVERO_SIGNING_KEY", "another-key-for-tests-only-not-a-secret")
    assert cli_main([*args, "--model-matches", str(root / "ai_demo_matches.json")]) == 1
