"""The customer's HMAC key: strong enough to resist guessing, named in the protocol so that it can change.

RFC 2104 asks for a key at least as long as the hash output; a short word such as a demo key falls to a
dictionary tried against one signed protocol. The protocol names its key by a fingerprint inside the
signed body: after the key is replaced, 1C and the notary tell «signed with another key» from «changed».
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from provero.cli import MIN_SIGNING_KEY_BYTES
from provero.cli import main as cli_main
from provero.kernel import ProveroKernel
from provero.notary import verify_1c_protocol_independently
from provero.onec_bridge import key_fingerprint, to_1c_protocol, verify_1c_protocol
from provero.wdl import VerificationLevel, WDLContract

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
OLD_KEY = b"old-key-for-tests-only-not-a-secret-at-all"
NEW_KEY = b"new-key-for-tests-only-not-a-secret-at-all"


def _protocol(key: bytes) -> dict[str, object]:
    contract = WDLContract(
        contract_id="urn:provero:test:keys",
        intent="test",
        executor_id="e",
        verifier_id="v",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    report = ProveroKernel().run_construction_audit(
        contract=contract,
        gge_xml=(EXAMPLES / "moscow_minstroy_rim_301.gge.xml").read_text(encoding="utf-8"),
        ks2_acts_xml=[(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={},
    )
    return to_1c_protocol(report, signing_key=key, require_hmac=True)


def _audit(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "audit",
        "--gge",
        str(EXAMPLES / "moscow_minstroy_rim_301.gge.xml"),
        "--ks2",
        str(EXAMPLES / "ks2_07_overpayment.xml"),
        "--no-prior-acts",
        "--format",
        "1c-json",
        "--out",
        str(tmp_path / "protocol.json"),
        *extra,
    ]


def test_a_short_key_is_refused_from_the_environment_and_from_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PROVERO_SIGNING_KEY", "demo-key")
    assert cli_main(_audit(tmp_path)) == 1
    answer = json.loads(capsys.readouterr().out)
    assert answer["code"] == "CLI_INPUT_ERROR"
    assert answer["error"].startswith(f"ключ подписи — 8 байт, нужно не меньше {MIN_SIGNING_KEY_BYTES}")
    assert "secrets.token_hex(32)" in answer["error"]

    monkeypatch.delenv("PROVERO_SIGNING_KEY")
    short = tmp_path / "short.key"
    short.write_text("x" * (MIN_SIGNING_KEY_BYTES - 1), encoding="utf-8")
    assert cli_main(_audit(tmp_path, "--signing-key-file", str(short))) == 1
    capsys.readouterr()

    strong = tmp_path / "strong.key"
    strong.write_text("x" * MIN_SIGNING_KEY_BYTES, encoding="utf-8")
    assert cli_main(_audit(tmp_path, "--signing-key-file", str(strong))) == 2
    protocol = json.loads((tmp_path / "protocol.json").read_text(encoding="utf-8"))
    assert protocol["ОтпечатокКлючаHMAC"] == key_fingerprint(b"x" * MIN_SIGNING_KEY_BYTES)


def test_the_protocol_names_its_key_and_another_key_is_told_apart_from_a_change() -> None:
    protocol = _protocol(OLD_KEY)
    assert protocol["ОтпечатокКлючаHMAC"] == key_fingerprint(OLD_KEY)
    assert key_fingerprint(OLD_KEY) != key_fingerprint(NEW_KEY)
    assert verify_1c_protocol(protocol, signing_key=OLD_KEY, require_hmac=True) == (True, "OK")

    ok, reason = verify_1c_protocol(protocol, signing_key=NEW_KEY, require_hmac=True)
    assert not ok and reason.startswith("Protocol signed with another key")
    notary = verify_1c_protocol_independently(
        json.dumps(protocol, ensure_ascii=False).encode("utf-8"), signing_key=NEW_KEY, require_hmac=True
    )
    assert not notary.ok
    assert any(v.startswith("Protocol signed with another key") for v in notary.violations)

    # The fingerprint sits inside the signed body: changing it breaks the seal, it cannot be swapped.
    forged = {**protocol, "ОтпечатокКлючаHMAC": key_fingerprint(NEW_KEY)}
    ok, reason = verify_1c_protocol(forged, signing_key=OLD_KEY, require_hmac=True)
    assert not ok
