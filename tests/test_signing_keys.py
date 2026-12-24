"""The customer's HMAC key: strong enough to resist guessing, named in the protocol so that it can change.

RFC 2104 asks for a key at least as long as the hash output; a short word such as a demo key falls to a
dictionary tried against one signed protocol. The rule is for keys that sign: an older, shorter key
still verifies what it signed. The protocol names its key by a fingerprint inside the signed body. Only
the HMAC code decides; when it does not match, the refusal says which key the protocol names, so after
the key is replaced the protocol is checked with the previous key.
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
        gge_xml=(EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8"),
        ks2_acts_xml=[(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
        prior_ks6a_cumulative={},
    )
    return to_1c_protocol(report, signing_key=key, require_hmac=True)


def _audit(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "audit",
        "--gge",
        str(EXAMPLES / "demo_estimate.gge"),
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


def test_the_key_of_a_file_is_its_text_however_windows_has_written_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The same key goes into the store of 1C as text: a byte order mark or UTF-16 must not make another one.
    monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    text, prints = "5" * 64, set()
    for name, raw in {
        "plain": text.encode("ascii"),
        "echo": f"{text}\n".encode("ascii"),
        "notepad": f"{text}\r\n".encode("utf-8-sig"),
        "powershell": f"{text}\r\n".encode("utf-16"),
    }.items():
        key_file = tmp_path / name
        key_file.write_bytes(raw)
        assert cli_main(_audit(tmp_path, "--signing-key-file", str(key_file))) == 2
        prints.add(json.loads(capsys.readouterr().out)["ОтпечатокКлючаHMAC"])
    assert prints == {key_fingerprint(text.encode("ascii"))}

    # Thirty-two random bytes are no text, and 1C could not store them as one.
    binary = tmp_path / "binary.key"
    binary.write_bytes(bytes(range(200, 232)))
    assert cli_main(_audit(tmp_path, "--signing-key-file", str(binary))) == 1
    answer = json.loads(capsys.readouterr().out)
    assert answer["error"].startswith(f"в файле ключа подписи {binary} не текст; создайте ключ командой")


def _answers(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, object]]:
    capsys.readouterr()
    code = cli_main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_verify_protocol_answers_by_the_key_and_says_so_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    protocol = tmp_path / "protocol.json"
    protocol.write_text(json.dumps(_protocol(OLD_KEY), ensure_ascii=False), encoding="utf-8")
    check = ["verify-protocol", "--protocol", str(protocol)]

    monkeypatch.setenv("PROVERO_SIGNING_KEY", OLD_KEY.decode("ascii"))
    code, answer = _answers(check, capsys)
    assert (code, answer["ok"], answer["verdict_code"]) == (0, True, "NOTARY_VERIFIED")
    # A genuine protocol of a stopped act: whoever reads «верен» must not take it for «платить».
    assert answer["verdict"] == (
        "Протокол подписан этим ключом, после подписи его не меняли. Оплату он останавливает"
    )
    # The flag is stronger than the environment: the answer is about the seal alone and says so.
    code, answer = _answers([*check, "--without-key"], capsys)
    assert (code, answer["verdict_code"]) == (0, "NOTARY_SEAL_VERIFIED")
    assert "Кто его составил, без ключа не видно" in str(answer["verdict"])

    monkeypatch.delenv("PROVERO_SIGNING_KEY")
    for flags in ([], ["--require-hmac"]):
        code, answer = _answers([*check, *flags], capsys)
        assert (code, answer["ok"], answer["verdict_code"]) == (2, False, "NOTARY_MISSING_KEY")
        assert "--signing-key-file или PROVERO_SIGNING_KEY" in str(answer["violations"])
        assert answer["violations_en"] == [
            "No signing key was given: the seal alone does not tell who made the protocol"
        ]
    key_file = tmp_path / "old.key"
    key_file.write_bytes(OLD_KEY)
    for flags in (["--require-hmac"], ["--signing-key-file", str(key_file)]):
        code, answer = _answers([*check, "--without-key", *flags], capsys)
        assert code == 1 and "проверяет файл без подписи" in str(answer["error"])


def test_the_protocol_names_its_key_and_another_key_is_told_apart_from_a_change() -> None:
    protocol = _protocol(OLD_KEY)
    assert protocol["ОтпечатокКлючаHMAC"] == key_fingerprint(OLD_KEY)
    assert key_fingerprint(OLD_KEY) != key_fingerprint(NEW_KEY)
    assert verify_1c_protocol(protocol, signing_key=OLD_KEY) == (True, "OK")

    # The code decides: another key is a refusal, and the fingerprint only says which key to try.
    ok, reason = verify_1c_protocol(protocol, signing_key=NEW_KEY)
    assert not ok
    assert reason == (
        "Protocol HMAC-SHA256 signature invalid or missing; the protocol names key "
        f"{key_fingerprint(OLD_KEY)!r}, this key is {key_fingerprint(NEW_KEY)!r}"
    )
    notary = verify_1c_protocol_independently(
        json.dumps(protocol, ensure_ascii=False).encode("utf-8"), signing_key=NEW_KEY
    )
    assert not notary.ok
    assert any(
        v.startswith("The signature is not of this key: the protocol names key") for v in notary.violations
    )

    # The fingerprint sits inside the signed body: changing it breaks the seal, it cannot be swapped.
    forged = {**protocol, "ОтпечатокКлючаHMAC": key_fingerprint(NEW_KEY)}
    ok, reason = verify_1c_protocol(forged, signing_key=OLD_KEY)
    assert not ok


def test_an_older_short_key_still_verifies_the_protocols_it_signed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The 32-byte rule is for keys that sign. A key replaced since stays to verify old protocols.
    old_short_key = b"customer-key-2025"
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_text(json.dumps(_protocol(old_short_key), ensure_ascii=False), encoding="utf-8")
    key_path = tmp_path / "old.key"
    key_path.write_bytes(old_short_key)
    monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    argv = ["verify-protocol", "--protocol", str(protocol_path), "--signing-key-file", str(key_path)]
    assert cli_main([*argv, "--require-hmac"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict_code"] == "NOTARY_VERIFIED"
    # Signing with it is refused: the same file cannot seal a new protocol.
    assert cli_main(_audit(tmp_path, "--signing-key-file", str(key_path))) == 1


def test_a_forged_fingerprint_cannot_choose_the_reason_of_the_refusal() -> None:
    import hashlib

    from provero.onec_bridge import _canonical_bytes

    forged = dict(_protocol(OLD_KEY))
    forged["ЗапретОплаты"] = False
    forged["ОтпечатокКлючаHMAC"] = "0123456789abcdef"
    unsigned = {
        k: v for k, v in forged.items() if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
    }
    forged["КонтрольнаяСуммаПротоколаSHA256"] = hashlib.sha256(_canonical_bytes(unsigned)).hexdigest()
    ok, reason = verify_1c_protocol(forged, signing_key=OLD_KEY)
    assert not ok and reason.startswith("Protocol HMAC-SHA256 signature invalid or missing")
