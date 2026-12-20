"""The 1C module that accepts the protocol, run in OneScript on real protocols of the program.

OneScript runs the 1C language without the 1C platform. It is not the platform: the module has not
yet been run on 1C:Enterprise itself, and the texts say so. CI installs OneScript with a pinned
SHA-256 and runs this test; locally it is skipped when `oscript` is not found (PROVERO_ONESCRIPT
may point at the binary).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import subprocess  # nosec B404 - runs the OneScript binary with a fixed argument list
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.kernel import ProveroKernel
from provero.onec_bridge import _canonical_bytes, to_1c_protocol
from provero.wdl import VerificationLevel, WDLContract

ROOT = Path(__file__).resolve().parent.parent
ONESCRIPT = os.environ.get("PROVERO_ONESCRIPT") or shutil.which("oscript")
KEY = "ключ-заказчика-для-теста"

pytestmark = pytest.mark.skipif(not ONESCRIPT, reason="OneScript (oscript) is not installed here")

ESTIMATE = (
    '<GgeEstimate objectId="OBJ-1C">'
    '<Item code="ГЭСН 06-01-001-01" name="Бетонная подготовка" unit="м3" grade="B7,5" qty="100" unitPrice="5000.00"/>'
    "</GgeEstimate>"
)


def _act(act_id: str, price: str, detail_name: str = "Бетонная подготовка") -> str:
    total = (Decimal("10") * Decimal(price)).quantize(Decimal("0.01"))
    return (
        f'<KS2Act actId="{act_id}"><Line lineNo="1" code="ГЭСН 06-01-001-01" name="{detail_name}" unit="м3" '
        f'grade="B7,5" qty="10" unitPrice="{price}" total="{total}"/></KS2Act>'
    )


def _protocol(act: str) -> dict[str, Any]:
    contract = WDLContract(
        contract_id="urn:provero:test:onec",
        intent="test",
        executor_id="e",
        verifier_id="v",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    report = ProveroKernel().run_construction_audit(
        contract=contract, gge_xml=ESTIMATE, ks2_acts_xml=[act], prior_ks6a_cumulative={}
    )
    return to_1c_protocol(report, signing_key=KEY.encode("utf-8"))


def _reseal(protocol: dict[str, Any], key: str | None) -> dict[str, Any]:
    """Recompute the seal after a change: with the key (a genuine protocol) or without (a forgery)."""
    body = {
        k: v for k, v in protocol.items() if k not in {"КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256"}
    }
    raw = _canonical_bytes(body)
    body["КонтрольнаяСуммаПротоколаSHA256"] = hashlib.sha256(raw).hexdigest()
    if key is not None:
        body["ПодписьHMACSHA256"] = hmac.new(key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return body


def _run(tmp_path: Path, cases: list[dict[str, Any]]) -> dict[str, tuple[str, str, str]]:
    module = tmp_path / "provero_client.os"
    shutil.copyfile(ROOT / "integrations" / "1c" / "provero_client.bsl", module)
    listing = []
    for case in cases:
        path = tmp_path / f"{case['name']}.json"
        path.write_text(json.dumps(case.pop("protocol"), ensure_ascii=False), encoding="utf-8")
        listing.append({**case, "file": str(path)})
    (tmp_path / "cases.json").write_text(json.dumps(listing, ensure_ascii=False), encoding="utf-8")
    out = subprocess.run(  # nosec B603 - the OneScript binary and files this test wrote
        [
            str(ONESCRIPT),
            str(ROOT / "tests" / "onescript" / "check_protocols.os"),
            str(module),
            str(tmp_path / "cases.json"),
        ],
        capture_output=True,
        check=True,
        timeout=300,
    ).stdout.decode("utf-8")
    results = {}
    for line in out.splitlines():
        name, valid, pay, reason = (line.split("|", 3) + ["", "", ""])[:4]
        results[name] = (valid, pay, reason)
    return results


def test_the_1c_module_accepts_genuine_protocols_and_refuses_the_rest(tmp_path: Path) -> None:
    clean = _protocol(_act("KS2-11", "5000.00"))
    blocked = _protocol(_act("KS2-12", "6500.00", detail_name="Бетон «особый» \\ ё 🧱\tтаб"))
    act = clean["ПроверенныеАкты"][0]
    gross = float(act["СуммаСНДСРуб"] or act["СуммаБезНДСРуб"])
    net = float(act["СуммаБезНДСРуб"])
    forged = dict(clean, ИдентификаторОбъекта="OBJ-OTHER")  # changed after sealing
    blocked_forged = _reseal(
        dict(blocked, ВнутреннийВердикт="VERIFIED", СтатусВерификации="ПровереноБезРасхождений"), None
    )
    msk = timezone(timedelta(hours=3))
    now_msk = datetime.now(UTC).astimezone(msk).replace(microsecond=0)
    colon = _reseal(dict(clean, ДатаФормированияUTC=now_msk.isoformat()), KEY)
    no_colon = _reseal(
        dict(clean, ДатаФормированияUTC=now_msk.isoformat()[:-3] + now_msk.isoformat()[-2:]), KEY
    )

    cases = [
        {"name": "verified_gross", "protocol": clean, "key": KEY, "act_number": "KS2-11", "act_sum": gross},
        {"name": "verified_net", "protocol": clean, "key": KEY, "act_number": "KS2-11", "act_sum": net},
        {"name": "verified_no_act", "protocol": clean, "key": KEY, "act_number": "", "act_sum": 0},
        {
            "name": "verified_other_act",
            "protocol": clean,
            "key": KEY,
            "act_number": "KS2-99",
            "act_sum": gross,
        },
        {
            "name": "verified_other_sum",
            "protocol": clean,
            "key": KEY,
            "act_number": "KS2-11",
            "act_sum": gross + 1,
        },
        {"name": "blocked", "protocol": blocked, "key": KEY, "act_number": "KS2-12", "act_sum": 0},
        {
            "name": "wrong_key",
            "protocol": clean,
            "key": "чужой-ключ",
            "act_number": "KS2-11",
            "act_sum": gross,
        },
        {"name": "edited", "protocol": forged, "key": KEY, "act_number": "KS2-11", "act_sum": gross},
        {
            "name": "resealed_without_key",
            "protocol": blocked_forged,
            "key": KEY,
            "act_number": "KS2-12",
            "act_sum": 1,
        },
        {"name": "zone_with_colon", "protocol": colon, "key": KEY, "act_number": "KS2-11", "act_sum": gross},
        {
            "name": "zone_without_colon",
            "protocol": no_colon,
            "key": KEY,
            "act_number": "KS2-11",
            "act_sum": gross,
        },
    ]
    got = _run(tmp_path, cases)
    assert got["verified_gross"][:2] == ("1", "1"), got["verified_gross"]
    assert got["verified_net"][:2] == ("1", "1"), got["verified_net"]
    assert got["zone_with_colon"][:2] == ("1", "1"), got["zone_with_colon"]
    assert got["zone_without_colon"][:2] == ("1", "1"), got["zone_without_colon"]
    assert got["blocked"][:2] == ("1", "0"), got["blocked"]  # genuine, payment stays blocked
    for name, phrase in (
        ("verified_no_act", "Не указан акт"),
        ("verified_other_act", "не относится к акту"),
        ("verified_other_sum", "другая сумма"),
        ("wrong_key", "подпись"),
        ("edited", "целостность"),
        ("resealed_without_key", "ПодписьHMACSHA256"),
    ):
        valid, pay, reason = got[name]
        assert (valid, pay) == ("0", "0"), (name, got[name])
        assert phrase in reason, (name, reason)
