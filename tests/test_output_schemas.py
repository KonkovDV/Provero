"""The CLI's JSON outputs match the contracts in schemas/ that 1C and other consumers rely on.

A consumer parses the protocol by its schema, so an output that drifts from it breaks 1C quietly.
The validator below covers the JSON Schema 2020-12 keywords the two schemas use (type, required,
properties, additionalProperties, items, const, enum, minLength, minimum, pattern); `format` is an
annotation in 2020-12 and is not asserted. It is small on purpose: the runtime has no dependencies,
and a test of a contract should not need one either.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.cli import main as cli_main

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}
KNOWN = {"$id", "$schema", "title", "description", "format", "type", "required", "properties"}
KNOWN |= {"additionalProperties", "items", "const", "enum", "minLength", "minimum", "pattern"}


def _is(value: Any, name: str) -> bool:
    if isinstance(value, bool) and name in {"integer", "number"}:
        return False  # JSON true is not a number, though Python's bool is an int
    return isinstance(value, TYPES[name])


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    unknown = set(schema) - KNOWN
    assert not unknown, f"{path}: the validator does not implement {sorted(unknown)}"
    errors: list[str] = []
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, n) for n in names):
            return [f"{path}: {type(value).__name__} is not {schema['type']}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: {value!r} is not {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: {value!r} does not match {schema['pattern']}")
    if _is(value, "number") and "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{path}: {value} is below {schema['minimum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        errors += [f"{path}: no {key!r}" for key in schema.get("required", []) if key not in value]
        for key, item in value.items():
            if key in props:
                errors += validate(item, props[key], f"{path}.{key}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected {key!r}")
            elif isinstance(schema.get("additionalProperties"), dict):
                errors += validate(item, schema["additionalProperties"], f"{path}.{key}")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            errors += validate(item, schema["items"], f"{path}[{index}]")
    return errors


def _schema(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
    return loaded


def _run(tmp_path: Path, *argv: str) -> dict[str, Any]:
    out = tmp_path / "out.json"
    assert cli_main([*argv, "--out", str(out)]) in (0, 2)
    loaded: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return loaded


DEMO = (
    "--gge",
    str(EXAMPLES / "simple_estimate.xml"),
    "--ks2",
    str(EXAMPLES / "ks2_07_overpayment.xml"),
)
DEMO += ("--ks6a", str(EXAMPLES / "ks6a_prior.json"))
CLEAN = ("--gge", str(EXAMPLES / "simple_estimate_sections.xml"), "--ks2", str(EXAMPLES / "ks2_from_1c.xlsx"))
TABLES = ("--gge", str(EXAMPLES / "contract_estimate.xlsx"), "--ks2", str(EXAMPLES / "contract_ks2.xlsx"))
TABLES += ("--ks6a", str(EXAMPLES / "contract_ks6a.xlsx"))


@pytest.mark.parametrize("package", [DEMO, CLEAN], ids=["blocked", "clean"])
@pytest.mark.parametrize("signed", [False, True], ids=["unsigned", "signed"])
def test_1c_protocol_matches_its_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, package: tuple[str, ...], signed: bool
) -> None:
    if signed:
        monkeypatch.setenv("PROVERO_SIGNING_KEY", "schema-test-key-for-tests-only-not-a-secret")
    else:
        monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    protocol = _run(tmp_path, "audit", *package, "--format", "1c-json")
    assert validate(protocol, _schema("1c_protocol.schema.json")) == []


@pytest.mark.parametrize("package", [DEMO, CLEAN, TABLES], ids=["blocked", "clean", "tables"])
def test_every_file_of_a_check_is_named_by_its_own_checksum(tmp_path: Path, package: tuple[str, ...]) -> None:
    given = {name: Path(path) for name, path in zip(package[::2], package[1::2], strict=True)}
    kinds = {"--gge": "estimate", "--ks2": "act", "--ks6a": "journal"}
    sums = {kinds[name]: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in given.items()}
    report = _run(tmp_path, "audit", *package)
    assert {file["kind"]: (file["name"], file["sha256"]) for file in report["files"]} == {
        kinds[name]: (path.name, sums[kinds[name]]) for name, path in given.items()
    }
    protocol = _run(tmp_path, "audit", *package, "--format", "1c-json")
    assert protocol["КонтрольнаяСуммаФайлаСметыSHA256"] == sums["estimate"]
    assert protocol["КонтрольнаяСуммаФайлаЖурналаSHA256"] == sums.get("journal", "")
    [act] = protocol["ПроверенныеАкты"]
    assert act["КонтрольнаяСуммаФайлаSHA256"] == sums["act"]
    # An XML in UTF-8 is read as it is, a table is read into a text of its own.
    of_text = {protocol["КонтрольнаяСуммаСметыSHA256"], act["КонтрольнаяСуммаАктаSHA256"]}
    assert of_text.isdisjoint(sums.values()) == (package is TABLES)


@pytest.mark.parametrize("package", [DEMO, CLEAN], ids=["blocked", "clean"])
def test_evidence_bundle_matches_its_schema(tmp_path: Path, package: tuple[str, ...]) -> None:
    bundle = _run(tmp_path, "audit", *package)
    assert validate(bundle, _schema("evidence_bundle.schema.json")) == []


def test_the_validator_rejects_a_protocol_that_breaks_the_contract(tmp_path: Path) -> None:
    schema = _schema("1c_protocol.schema.json")
    protocol = _run(tmp_path, "audit", *DEMO, "--format", "1c-json")
    broken = {k: v for k, v in protocol.items() if k != schema["required"][0]}
    broken["ЗапретОплаты"] = "да"
    broken["НеизвестноеПоле"] = 1
    errors = validate(broken, schema)
    assert any("no " in e for e in errors)
    assert any("ЗапретОплаты" in e for e in errors)
    if schema.get("additionalProperties") is False:
        assert any("НеизвестноеПоле" in e for e in errors)


def test_the_protocol_names_what_its_answer_depends_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Code, journal, its day, accepted acts and a VAT rate given by hand are sealed into the protocol:
    # whoever holds the same files and these can run the check again and get the same answer.
    from provero.kernel import core_sha256, journal_sha256
    from provero.notary import verify_1c_protocol_independently

    key = "parameters-test-key-for-tests-only-not-a-secret"
    monkeypatch.setenv("PROVERO_SIGNING_KEY", key)
    protocol = _run(
        tmp_path,
        "audit",
        *DEMO,
        "--known-acts",
        "KS2-05",
        "KS2-04",
        "--vat-rate",
        "22",
        "--format",
        "1c-json",
    )
    params = protocol["ПараметрыПроверки"]
    journal = {
        k: Decimal(str(v))
        for k, v in json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8")).items()
    }
    assert params == {
        "КонтрольнаяСуммаКодаЯдраSHA256": core_sha256(),
        "КонтрольнаяСуммаЖурналаКС6аSHA256": journal_sha256(journal),
        "ЖурналКС6аДо": "",
        "РанееПринятыеАкты": ["KS2-04", "KS2-05"],
        "СтавкаНДСЗаданаВручнуюПроцент": "22",
        "ДатаПриемки": "",
        "ЛимитБезПодписиРуб": "5000000.00",
    }
    assert len(core_sha256()) == 64 and journal_sha256(journal) != journal_sha256({})
    assert journal_sha256(None) == ""
    assert validate(protocol, _schema("1c_protocol.schema.json")) == []
    # The parameters are inside the sealed body: change one and the code no longer matches.
    check = verify_1c_protocol_independently(
        json.dumps(protocol, ensure_ascii=False), signing_key=key.encode()
    )
    assert check.ok and check.verdict_code == "NOTARY_VERIFIED"
    protocol["ПараметрыПроверки"]["РанееПринятыеАкты"] = ["KS2-04", "KS2-05", "KS2-06"]
    check = verify_1c_protocol_independently(
        json.dumps(protocol, ensure_ascii=False), signing_key=key.encode()
    )
    assert not check.ok


def test_vat_is_taken_on_the_day_of_acceptance_that_1c_gives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An act drawn up on 30 December 2025 and accepted on 20 January 2026 is taxed at 22 %
    # (п. 1 ст. 167 НК РФ: the day the works are handed over). A check before acceptance learns
    # that day from 1C; without it the act's date stands, and the report says so.

    monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    gge = tmp_path / "estimate.xml"
    gge.write_text(
        '<GgeEstimate objectId="V" vatRate="20"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>',
        encoding="utf-8",
    )
    act = tmp_path / "act.xml"
    act.write_text(
        '<KS2Act actId="KS2-12" date="2025-12-30" vatTotal="220.00"><Line lineNo="1" code="GESN-01" '
        'unit="м3" qty="10" unitPrice="100.00" total="1000.00"/></KS2Act>',
        encoding="utf-8",
    )
    package = ("--gge", str(gge), "--ks2", str(act), "--no-prior-acts", "--format", "1c-json")
    by_act_date = _run(tmp_path, "audit", *package)
    assert [r["ТипНарушения"] for r in by_act_date["СтрокиРасхождений"]] == ["VAT_MISMATCH"]
    accepted = _run(tmp_path, "audit", *package, "--accepted-on", "20.01.2026")
    assert accepted["СтатусВерификации"] != by_act_date["СтатусВерификации"]
    assert accepted["СтрокиРасхождений"] == []
    assert accepted["ПараметрыПроверки"]["ДатаПриемки"] == "2026-01-20"
    assert validate(accepted, _schema("1c_protocol.schema.json")) == []

    report = tmp_path / "report.md"
    assert cli_main(["audit", *package[:-2], "--report-md", str(report)]) in (0, 2)
    assert "передайте день приёмки ключом --accepted-on" in report.read_text(encoding="utf-8")
    assert cli_main(["audit", *package[:-2], "--accepted-on", "2026-01-20", "--report-md", str(report)]) in (
        0,
        2,
    )
    assert "--accepted-on" not in report.read_text(encoding="utf-8")


def test_a_security_refusal_is_named_as_the_protocol_schema_names_it_and_never_hidden() -> None:
    # The guard refuses a payee written by the contractor. The verdict is one of the schema's codes,
    # 1C shows a security block, and a broken file in the same package does not hide it: the
    # protocol lists every reason the payment stops.
    from provero.camel_guard import TaintedValue
    from provero.kernel import ProveroKernel
    from provero.onec_bridge import to_1c_protocol as _to_1c
    from provero.wdl import VerificationLevel, WDLContract

    schema = _schema("1c_protocol.schema.json")
    gge = (EXAMPLES / "simple_estimate.xml").read_text(encoding="utf-8")
    act = (EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")
    contract = WDLContract(
        contract_id="urn:provero:test:payee",
        intent="Audit KS-2",
        executor_id="intake",
        verifier_id="provero_core",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    payee = TaintedValue.untrusted("40702810900009998877", "contractor_pdf")
    for acts, reasons in (
        ([act], {"BLOCKED_OVERPAYMENT", "BLOCKED_SECURITY_TAINT"}),
        (["<KS2Act actId='BROKEN'><Line"], {"BLOCKED_MALFORMED", "BLOCKED_SECURITY_TAINT"}),
    ):
        report = ProveroKernel().run_construction_audit(
            contract, gge, acts, prior_ks6a_cumulative={}, proposed_payment_iban=payee
        )
        assert report["final_verdict"] == "BLOCKED_SECURITY_TAINT"
        assert set(report["stop_reasons"]) == reasons
        proto = _to_1c(report, signing_key=b"payee-test-key-for-tests-only-not-a-secret")
        assert proto["СтатусВерификации"] == "БлокировкаБезопасности"
        assert set(proto["ПричиныЗапретаОплаты"]) == reasons
        assert validate(proto, schema) == []
