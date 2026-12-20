"""The CLI's JSON outputs match the contracts in schemas/ that 1C and other consumers rely on.

A consumer parses the protocol by its schema, so an output that drifts from it breaks 1C quietly.
The validator below covers the JSON Schema 2020-12 keywords the two schemas use (type, required,
properties, additionalProperties, items, const, enum, minLength, minimum, pattern); `format` is an
annotation in 2020-12 and is not asserted. It is small on purpose: the runtime has no dependencies,
and a test of a contract should not need one either.
"""

from __future__ import annotations

import json
import re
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
    str(EXAMPLES / "moscow_zhk_estimate.gge.xml"),
    "--ks2",
    str(EXAMPLES / "ks2_07_overpayment.xml"),
)
DEMO += ("--ks6a", str(EXAMPLES / "ks6a_prior.json"))
CLEAN = ("--gge", str(EXAMPLES / "grand_smeta_export.xml"), "--ks2", str(EXAMPLES / "ks2_from_1c.xlsx"))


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
