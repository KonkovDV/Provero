"""The 1C module that accepts the protocol, run in OneScript on real protocols of the program and on
damaged ones.

OneScript runs the 1C language without the 1C platform; the platform itself is the next step, and the
texts say so. CI installs OneScript with a pinned SHA-256 and runs these tests; locally they are skipped
when `oscript` is not found (PROVERO_ONESCRIPT may point at the binary).
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import random
import re
import shutil
import subprocess  # nosec B404 - runs the OneScript binary with a fixed argument list
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from altered import altered

from provero.cli import main as provero
from provero.kernel import ProveroKernel
from provero.notary import verify_1c_protocol_independently
from provero.onec_bridge import _canonical_bytes, key_fingerprint, to_1c_protocol
from provero.wdl import VerificationLevel, WDLContract
from reliability_lab.packages import random_package

ROOT = Path(__file__).resolve().parent.parent
ONESCRIPT = os.environ.get("PROVERO_ONESCRIPT") or shutil.which("oscript")
KEY = "ключ-заказчика-для-теста"

pytestmark = pytest.mark.skipif(not ONESCRIPT, reason="OneScript (oscript) is not installed here")

ESTIMATE = (
    '<GgeEstimate objectId="OBJ-1C">'
    '<Item code="ГЭСН 06-01-001-01" name="Бетонная подготовка" unit="м3" grade="B7,5" qty="100" unitPrice="5000.00"/>'
    "</GgeEstimate>"
)


def _act(
    act_id: str, price: str, detail_name: str = "Бетонная подготовка", date: str = "", qty: str = "10"
) -> str:
    total = (Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))
    dated = f' date="{date}"' if date else ""
    return (
        f'<KS2Act actId="{act_id}"{dated}><Line lineNo="1" code="ГЭСН 06-01-001-01" name="{detail_name}" unit="м3" '
        f'grade="B7,5" qty="{qty}" unitPrice="{price}" total="{total}"/></KS2Act>'
    )


def _protocol(
    act: str, *, estimate: str = ESTIMATE, acts: Sequence[str] = (), **settings: Any
) -> dict[str, Any]:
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
        contract=contract,
        gge_xml=estimate,
        ks2_acts_xml=[*acts] or [act],
        **{"prior_ks6a_cumulative": {}, **settings},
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


def _to_pay(protocol: dict[str, Any], at: int = 0, **changed: Any) -> dict[str, Any]:
    """What 1C says of the act it is about to pay: here an act of the protocol, of the same contract, with
    nothing accepted since the check. `...` takes a field out."""
    act = protocol["ПроверенныеАкты"][at]
    said = {
        "Номер": act["НомерАкта"],
        "Сумма": float(act["СуммаСНДСРуб"] or act["СуммаБезНДСРуб"]),
        "СметаSHA256": protocol["КонтрольнаяСуммаСметыSHA256"],
        "ПринятыеАкты": protocol["ПараметрыПроверки"]["РанееПринятыеАкты"],
        **changed,
    }
    return {field: value for field, value in said.items() if value is not ...}


def _run(tmp_path: Path, cases: list[dict[str, Any]]) -> dict[str, tuple[str, str, str]]:
    """The answers of the module to the files of the cases: a `protocol`, a `text` as it is, or a `file`
    that is there already; with a `key` and an `act` to pay, or without."""
    module = tmp_path / "provero_client.os"
    shutil.copyfile(ROOT / "integrations" / "1c" / "provero_client.bsl", module)
    listing = []
    for case in cases:
        if "file" not in case:
            path = tmp_path / f"{case['name']}.json"
            text = case.pop("text", None) or json.dumps(case.pop("protocol"), ensure_ascii=False)
            path.write_text(text, encoding="utf-8")
            case["file"] = str(path)
        listing.append(case)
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
        name, valid, pay, stop, status, reason = (line.split("|", 5) + [""] * 5)[:6]
        assert (pay == "1") == (stop == "0"), line
        # A refusal reads as a refusal in every field: the document of 1C shows the status.
        assert valid == "1" or status == "БлокировкаОплатыПрочее", line
        results[name] = (valid, pay, reason)
    return results


def test_the_1c_module_accepts_genuine_protocols_and_refuses_the_rest(tmp_path: Path) -> None:
    clean = _protocol(_act("KS2-11", "5000.00"))
    blocked = _protocol(_act("KS2-12", "6500.00", detail_name="Бетон «особый» \\ ё 🧱\tтаб"))
    due = _to_pay(clean)
    net = float(clean["ПроверенныеАкты"][0]["СуммаБезНДСРуб"])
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
        {"name": "verified_gross", "protocol": clean, "key": KEY, "act": due},
        {"name": "verified_net", "protocol": clean, "key": KEY, "act": due | {"Сумма": net}},
        {"name": "verified_no_act", "protocol": clean, "key": KEY},
        {"name": "verified_other_act", "protocol": clean, "key": KEY, "act": due | {"Номер": "KS2-99"}},
        {"name": "verified_other_sum", "protocol": clean, "key": KEY, "act": due | {"Сумма": net + 1}},
        {"name": "blocked", "protocol": blocked, "key": KEY, "act": _to_pay(blocked)},
        {"name": "wrong_key", "protocol": clean, "key": "чужой-ключ", "act": due},
        {"name": "edited", "protocol": forged, "key": KEY, "act": due},
        {"name": "resealed_without_key", "protocol": blocked_forged, "key": KEY, "act": _to_pay(blocked)},
        {"name": "resealed_and_no_key_given", "protocol": blocked_forged, "act": _to_pay(blocked)},
        {"name": "genuine_and_no_key_given", "protocol": clean, "act": due},
        {"name": "zone_with_colon", "protocol": colon, "key": KEY, "act": due},
        {"name": "zone_without_colon", "protocol": no_colon, "key": KEY, "act": due},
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
        # The checksum is counted anew by whoever changes the text: without the key nothing opens a payment.
        ("resealed_and_no_key_given", "Ключ HMAC-SHA256 не передан"),
        ("genuine_and_no_key_given", "Ключ HMAC-SHA256 не передан"),
    ):
        valid, pay, reason = got[name]
        assert (valid, pay) == ("0", "0"), (name, got[name])
        assert phrase in reason, (name, reason)
    # After a change of the key 1C reads which of the two keys to try.
    for key in (KEY, "чужой-ключ"):
        assert key_fingerprint(key.encode("utf-8")) in got["wrong_key"][2]


def test_a_protocol_pays_for_its_own_contract_and_only_until_the_next_act_is_accepted(tmp_path: Path) -> None:
    """Every contract numbers its acts from one, so number and sum do not tell whose act № 3 it is. And two
    acts checked against one journal, each by itself, both fit the volume that is left for one of them."""
    of_another = ESTIMATE.replace('qty="100"', 'qty="500"').replace("OBJ-1C", "OBJ-2")
    act = _act("3", "5000.00")
    ours, theirs = _protocol(act), _protocol(act, estimate=of_another)
    # Acts 7 and 8 bill 60 m3 each, and the estimate has 100: alone each is in order, together they are not.
    act_7, act_8 = _act("7", "5000.00", qty="60"), _act("8", "5000.00", qty="60")
    alone = [_protocol(act_7), _protocol(act_8)]
    after_7 = _protocol(
        act_8, prior_ks6a_cumulative={"ГЭСН 06-01-001-01": Decimal(60)}, known_prior_act_ids={"7"}
    )
    both_fit = _protocol("", acts=[_act("7", "5000.00"), _act("8", "5000.00")])
    knows_7 = _protocol(
        _act("8", "5000.00"),
        prior_ks6a_cumulative={"ГЭСН 06-01-001-01": Decimal(60)},
        known_prior_act_ids={"7"},
    )
    assert [p["ВнутреннийВердикт"] for p in (ours, theirs, *alone, both_fit, knows_7)] == ["VERIFIED"] * 6
    assert after_7["ВнутреннийВердикт"] == "BLOCKED_OVERPAYMENT"

    due, sha256 = _to_pay(ours), ours["КонтрольнаяСуммаСметыSHA256"]
    pays: list[tuple[dict[str, Any], dict[str, Any]]] = [
        (ours, due),
        (ours, due | {"СметаSHA256": sha256.upper()}),  # as ПолучитьHexСтрокуИзДвоичныхДанных writes it
        (theirs, _to_pay(theirs)),
        (alone[0], _to_pay(alone[0])),
        (alone[0], _to_pay(alone[0], ПринятыеАкты=["7"])),  # entered in 1C as accepted, about to be paid
        (both_fit, _to_pay(both_fit, 1, ПринятыеАкты=["7", " 8 "])),
        (knows_7, _to_pay(knows_7, ПринятыеАкты=["7"])),
        (ours, due | {"АктSHA256": ours["ПроверенныеАкты"][0]["КонтрольнаяСуммаАктаSHA256"]}),
    ]
    other_file = "0" * 64
    stops: list[tuple[dict[str, Any], Any, str]] = [
        (theirs, due, "проверен по другой смете"),
        (ours, _to_pay(theirs), "проверен по другой смете"),
        (alone[1], _to_pay(alone[1], ПринятыеАкты=["7"]), "принят акт 7, а в проверке его не было"),
        (knows_7, _to_pay(knows_7, ПринятыеАкты=["7", "7-И"]), "принят акт 7-И"),
        (ours, due | {"АктSHA256": other_file}, "Проверен другой файл акта 3"),
        (ours, due | {"АктSHA256": ""}, "Поле АктSHA256 должно быть контрольной суммой"),
        (ours, due | {"СметаSHA256": ""}, "Поле СметаSHA256 должно быть контрольной суммой"),
        (ours, due | {"СметаSHA256": None}, "Поле СметаSHA256 должно быть контрольной суммой"),
        (ours, due | {"СметаSHA256": sha256[:-1]}, "Поле СметаSHA256 должно быть контрольной суммой"),
        (ours, due | {"ПринятыеАкты": "3"}, "Поле ПринятыеАкты должно быть массивом"),
        (ours, due | {"Сумма": "50000"}, "должна быть числом"),
        *((ours, _to_pay(ours, **{field: ...}), f"нет поля {field}") for field in due),
        (ours, True, "должен быть структурой"),  # the third argument of version 0.1 was a flag
    ]
    cases = [
        {"name": f"c{number}", "protocol": protocol, "key": KEY, "act": act_to_pay}
        for number, (protocol, act_to_pay, *_) in enumerate([*pays, *stops])
    ]
    got = _run(tmp_path, cases)
    for number, (_, act_to_pay) in enumerate(pays):
        assert got[f"c{number}"] == ("1", "1", ""), (act_to_pay, got[f"c{number}"])
    for number, (_, act_to_pay, phrase) in enumerate(stops, start=len(pays)):
        valid, pay, reason = got[f"c{number}"]
        assert (valid, pay) == ("0", "0") and phrase in reason, (act_to_pay, got[f"c{number}"])


def test_1c_compares_the_files_it_keeps_with_the_contract_and_the_act(tmp_path: Path) -> None:
    """A table is read into text before the check, so the checksum of the text is not that of the file. The
    protocol names both: 1C has the file alone."""
    tables = {
        "Смета.csv": (
            "Объект:;Склад на улице Лесной;;;;;",
            "№ п/п;Обоснование;Наименование работ;Ед. изм.;Количество;Цена за единицу, руб.;Стоимость, руб.",
            "1;ГЭСН06-01-001-01;Бетонная подготовка;м3;100;5000,00;500000,00",
            "Итого;;;;;;500000,00",
        ),
        "КС-2.csv": (
            "Акт о приемке выполненных работ № 3 от 31.03.2026;;;;;;",
            "№ п/п;Обоснование;Наименование работ;Ед. изм.;Количество;Цена за единицу, руб.;Стоимость, руб.",
            "1;ГЭСН06-01-001-01;Бетонная подготовка;м3;10;5000,00;50000,00",
            "Итого;;;;;;50000,00",
        ),
        "КС-6а.csv": ("Обоснование;Ед. изм.;Объём", "ГЭСН06-01-001-01;м3;40"),
    }
    for name, rows in tables.items():
        (tmp_path / name).write_text("\n".join(rows), encoding="utf-8")
    estimate, act, journal = (hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() for name in tables)
    (tmp_path / "key").write_text(KEY, encoding="utf-8")
    package = ["--gge", "Смета.csv", "--ks2", "КС-2.csv", "--ks6a", "КС-6а.csv", "--signing-key-file", "key"]
    paths = [str(tmp_path / word) if at % 2 else word for at, word in enumerate(package)]
    written = tmp_path / "written.json"
    provero(["audit", *paths, "--known-acts", "1", "2", "--format", "1c-json", "--out", str(written)])
    protocol = json.loads(written.read_text(encoding="utf-8"))
    [checked] = protocol["ПроверенныеАкты"]
    named = [
        protocol["КонтрольнаяСуммаФайлаСметыSHA256"],
        checked["КонтрольнаяСуммаФайлаSHA256"],
        protocol["КонтрольнаяСуммаФайлаЖурналаSHA256"],
    ]
    assert named == [estimate, act, journal]
    assert estimate != protocol["КонтрольнаяСуммаСметыSHA256"]
    assert act != checked["КонтрольнаяСуммаАктаSHA256"]

    kept = _to_pay(protocol, СметаSHA256=estimate, АктSHA256=act)
    without_file_sha = dict(protocol)
    without_file_sha.pop("КонтрольнаяСуммаФайлаСметыSHA256", None)
    without_file_sha = _reseal(without_file_sha, KEY)
    got = _run(
        tmp_path,
        [
            {"name": name, "file": str(written), "key": KEY, "act": kept | changed}
            for name, changed in (
                ("kept", {}),
                ("another_estimate", {"СметаSHA256": journal}),
                ("another_act", {"АктSHA256": journal}),
            )
        ]
        + [
            {
                "name": "legacy_mismatch",
                "protocol": without_file_sha,
                "key": KEY,
                "act": _to_pay(without_file_sha, СметаSHA256=journal),
            }
        ],
    )
    assert got["kept"] == ("1", "1", ""), got
    assert got["another_estimate"][:2] == got["another_act"][:2] == ("0", "0"), got
    assert "другой смете" in got["another_estimate"][2] and "другой файл акта 3" in got["another_act"][2]
    assert got["legacy_mismatch"][:2] == ("0", "0") and "другой смете" in got["legacy_mismatch"][2], got


def test_every_protocol_of_the_program_is_accepted_and_only_a_verified_one_pays(tmp_path: Path) -> None:
    rng = random.Random(20261223)
    cases, verdicts = [], []
    for number in range(200):
        package = random_package(rng)
        protocol = _protocol("", estimate=package.estimate, acts=package.acts, **package.settings())
        acts = protocol["ПроверенныеАкты"]
        at = rng.randrange(len(acts))
        net_or_gross = {"Сумма": float(acts[at]["СуммаБезНДСРуб"])} if rng.random() < 0.5 else {}
        # By now 1C may have accepted the other acts of the package: the protocol knows of them.
        accepted = [*protocol["ПараметрыПроверки"]["РанееПринятыеАкты"], *(act["НомерАкта"] for act in acts)]
        verdicts.append(protocol["ВнутреннийВердикт"])
        cases.append(
            {"name": f"p{number}", "protocol": protocol, "key": KEY}
            | {"act": _to_pay(protocol, at, ПринятыеАкты=accepted, **net_or_gross)}
        )
    got = _run(tmp_path, cases)
    assert {"VERIFIED", "BLOCKED_OVERPAYMENT", "ESCALATED_HITL"} <= set(verdicts)
    for number, verdict in enumerate(verdicts):
        pays = "1" if verdict == "VERIFIED" else "0"
        assert got[f"p{number}"] == ("1", pays, ""), (verdict, got[f"p{number}"])


def test_the_1c_module_reads_the_text_and_the_time_to_the_last_sign(tmp_path: Path) -> None:
    """The reader of 1C takes the last of two fields with one name and stops where the first object ends;
    a time with a tail would pass for UTC. The notary refuses all of it, and so does the module."""
    clean = _protocol(_act("KS2-11", "5000.00"))
    text = json.dumps(clean, ensure_ascii=False)
    moment = datetime.now(UTC).replace(microsecond=0)
    now, moscow = moment.isoformat()[:-6], (moment + timedelta(hours=3)).isoformat()[:-6]

    def issued(stated: str) -> str:
        return json.dumps(_reseal(dict(clean, ДатаФормированияUTC=stated), KEY), ensure_ascii=False)

    beyond = dict(clean["ПараметрыПроверки"], ДатаПриемки=2**53)
    taken = [
        text,
        f"  {text}\n",
        *map(issued, (now, f"{now}Z", f"{now}.5Z", f"{now}.123456", f"{moscow}+0300")),
    ]
    refused = [
        (text.replace("{", '{"ЗапретОплаты": true, ', 1), "записано дважды"),
        (text.replace('"НомерАкта":', '"НомерАкта": "KS2-99", "НомерАкта":'), "записано дважды"),
        (text + text, "что-то кроме протокола"),
        (text + " 5", "что-то кроме протокола"),
        (text + " оплатить", "не читается как JSON"),
        (text[:-1], "не читается как JSON"),
        (f"[{text}]", "не как объект JSON"),
        (" ", "Текст протокола пуст"),
        (text + " " * 8 * 1024 * 1024, "длиннее 8 МиБ"),
        (
            json.dumps(_reseal(dict(clean, ПараметрыПроверки=beyond), KEY), ensure_ascii=False),
            "больше 2^53 - 1",
        ),
        *(
            (issued(stated), "ДатаФормированияUTC записана неверно")
            for stated in (
                *(
                    now + tail
                    for tail in ("x", ".", ".5x", "Z+00:00", "+00:00Z", "+3:00", "+-0:00", "+25:00")
                ),
                now.replace("-", "/"),
                "2026-02-30T00:00:00Z",
                "сейчас",
                "",
            )
        ),
    ]
    cases = [
        {"name": f"t{number}", "text": raw, "key": KEY, "act": _to_pay(clean)}
        for number, raw in enumerate([*taken, *(raw for raw, _ in refused)])
    ]
    for number, case in enumerate(cases):
        answer = verify_1c_protocol_independently(
            case["text"], signing_key=KEY.encode("utf-8"), max_age_seconds=3600
        )
        assert answer.ok == (number < len(taken)), (number, answer.violations)
    absent = {"name": "absent", "file": str(tmp_path / "нет.json"), "key": KEY}
    got = _run(tmp_path, [*cases, absent])
    for number in range(len(taken)):
        assert got[f"t{number}"] == ("1", "1", ""), (number, got[f"t{number}"])
    for number, (_, phrase) in enumerate(refused, start=len(taken)):
        valid, pay, reason = got[f"t{number}"]
        assert (valid, pay) == ("0", "0") and phrase in reason, (phrase, got[f"t{number}"])
    assert got["absent"][:2] == ("0", "0") and "Файл протокола не прочитан" in got["absent"][2]


# What a field of a protocol may be replaced with; `...` takes the field out.
OTHER_VALUES: tuple[Any, ...] = (..., None, "", "x", 0, 1, 2, True, False, [], "0.00", "1.00")


def test_the_1c_module_refuses_whatever_the_notary_refuses(tmp_path: Path) -> None:
    """A protocol damaged in one field and signed with the right key, as a faulty program would write it.
    The module and the notary are two programs in two languages: neither may let through what the other
    stops, and above all neither may open a payment."""
    cases, answers = [], []
    for protocol in (
        _protocol(_act("KS2-21", "5000.00", date="2026-02-28")),
        _protocol(_act("KS2-22", "6500.00")),
    ):
        due = _to_pay(protocol)
        for changed in (protocol, *altered(protocol, OTHER_VALUES)):
            sealed = _reseal(changed, KEY)
            answers.append(
                verify_1c_protocol_independently(
                    json.dumps(sealed, ensure_ascii=False),
                    signing_key=KEY.encode("utf-8"),
                    max_age_seconds=3600,
                )
            )
            name = f"case_{len(cases)}"
            cases.append({"name": name, "protocol": sealed, "key": KEY, "act": due})
    got = _run(tmp_path, cases)
    assert sum(answer.ok for answer in answers) > 100 and sum(not answer.ok for answer in answers) > 500
    for number, answer in enumerate(answers):
        valid, pay, reason = got[f"case_{number}"]
        assert valid in ("0", "1"), (reason, answer.violations)  # an answer, never an exception
        assert answer.ok or (valid, pay) == ("0", "0"), (reason, answer.violations)


def test_the_examples_shown_to_1c_developers_run_as_written(tmp_path: Path) -> None:
    """The code in integrations/1c/README.md and on the slide about 1C, on the demo act and on the list of
    docs/LOT.md: a reader who copies it gets what the text promises."""
    page = (ROOT / "integrations" / "1c" / "README.md").read_text(encoding="utf-8")
    slide = (ROOT / "site" / "pitch-1c.html").read_text(encoding="utf-8")
    pay, seal, lot = re.findall(r"```bsl\n(.*?)```", page, re.DOTALL)
    (shown,) = re.findall(r'<pre class="code">(.*?)</pre>', slide, re.DOTALL)
    of_the_slide = html.unescape(re.sub(r"<[^>]+>", "", shown))

    examples, key, protocol, listed = (
        ROOT / "examples",
        tmp_path / "key",
        tmp_path / "p.json",
        tmp_path / "l.json",
    )
    key.write_text(KEY, encoding="utf-8")
    demo = ["--gge", "demo_estimate.gge", "--ks2", "ks2_07_overpayment.xml", "--ks6a", "ks6a_prior.json"]
    act_7 = ["--gge", "simple_estimate_sections.xml", "--ks2", "ks2_unified_form.csv", "--no-prior-acts"]
    for command, files, rest in (
        ("audit", demo, ["--format", "1c-json", "--signing-key-file", str(key), "--out", str(protocol)]),
        ("lot", act_7, ["--registered", "2026-12-18", "--loss-limit", "1000000", "--out", str(listed)]),
    ):
        provero([command, *(str(examples / name) if "." in name else name for name in files), *rest])

    for name in ("provero_client", "provero_lot"):
        shutil.copyfile(ROOT / "integrations" / "1c" / f"{name}.bsl", tmp_path / f"{name}.os")
    script = f"""
Функция ТекстФайла(Путь)
    Чтение = Новый ЧтениеТекста(Путь, КодировкаТекста.UTF8);
    Возврат Чтение.Прочитать();
КонецФункции

Функция Коротко(Ответ, Акт)
    Возврат ?(Ответ.Валиден, "подлинный", Ответ.ПричинаОтказа) + ?(Ответ.РазрешитьОплату, " платить ", " остановить ")
        + Акт.Номер + " " + Формат(Акт.Сумма, "ЧРД=.; ЧГ=0; ЧДЦ=2");
КонецФункции

Папка = АргументыКоманднойСтроки[0];
Проверо = ЗагрузитьСценарий(Папка + "/provero_client.os");
ПровероЖребий = ЗагрузитьСценарий(Папка + "/provero_lot.os");
ПутьКФайлу = Папка + "/p.json";
КлючHMAC = ПолучитьДвоичныеДанныеИзСтроки("{KEY}", КодировкаТекста.UTF8, Ложь);
ТекстСписка = ТекстФайла(Папка + "/l.json");
ПутьКСмете = "{examples / "demo_estimate.gge"}";
ПринятыеАкты = Новый Массив;
{seal}
{pay}
Сообщить(Коротко(Ответ, АктКОплате) + " строк " + Ответ.Протокол["СтрокиРасхождений"].Количество());
{lot}
Сообщить(?(Итог.Верен, "измерить ", Итог.ПричинаОтказа) + СтрСоединить(Итог.ПозицииКОбмеру, ","));
Текст = ТекстФайла(ПутьКФайлу);
Ключ = КлючHMAC;
Смета = СметаДоговора;
Акты = ПринятыеАкты;
{of_the_slide}
Сообщить(Коротко(Ответ, Акт) + ?(Отказ, " отказ", ""));
Сообщить(?(Обмер.Верен, "измерить ", Обмер.ПричинаОтказа) + СтрСоединить(Обмер.ПозицииКОбмеру, ","));
"""
    (tmp_path / "examples.os").write_text(script, encoding="utf-8")
    said = subprocess.run(  # nosec B603 - the OneScript binary and files this test wrote
        [str(ONESCRIPT), str(tmp_path / "examples.os"), str(tmp_path)],
        capture_output=True,
        timeout=120,
        check=False,
    )
    act = json.loads(protocol.read_text(encoding="utf-8"))["ПроверенныеАкты"][0]
    stopped = f"подлинный остановить {act['НомерАкта']} {act['СуммаБезНДСРуб']}"
    assert said.stdout.decode("utf-8").splitlines() == [
        f"{stopped} строк 2",
        "измерить 2,3",
        f"{stopped} отказ",
        "измерить 2,3",
    ], said.stderr.decode("utf-8", "replace")
