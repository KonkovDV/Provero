"""Seeded mutation fuzzing of every parser a contractor's file reaches.

Contractor files arrive broken or hostile. Each target gets mutated copies of the example files
(flipped, deleted, duplicated and inserted bytes, truncation) and may answer only with
ValueError, the one exception the CLI turns into a message for the customer instead of a
traceback; the Notary may not raise at all. The seed is fixed, so a failure replays exactly:
1 000 mutated inputs in all, 250 per test.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
import os
import random
import re
import subprocess  # nosec B404 - runs the CLI under test with fixed arguments
import sys
import zipfile
from collections.abc import Callable, Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pytest

from provero.anonymizer import ConstructionAnonymizer
from provero.camel_guard import AutonomyLevel
from provero.cli import main as cli_main
from provero.gge_parser import (
    audit_construction_package,
    decode_xml_bytes,
    parse_estimate_full,
    parse_ks2_act_full,
)
from provero.kernel import ProveroKernel
from provero.notary import verify_1c_protocol_independently
from provero.onec_bridge import to_1c_protocol
from provero.spreadsheet import read_xlsx_rows
from provero.strict_xml import parse_xml
from provero.tabular_io import load_tabular_ks6a, read_estimate_text, tabular_ks2_to_xml
from provero.wdl import VerificationLevel, WDLContract

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SEED = 20261219
ROUNDS = 250


def mutations(data: bytes, rng: random.Random, rounds: int = ROUNDS) -> Iterator[bytes]:
    for _ in range(rounds):
        out = bytearray(data)
        for _ in range(rng.randint(1, 4)):
            if not out:
                break
            kind, i = rng.randrange(5), rng.randrange(len(out))
            if kind == 0:
                out[i] = rng.randrange(256)
            elif kind == 1:
                del out[i : i + rng.randint(1, 64)]
            elif kind == 2:
                out[i:i] = out[i : min(len(out), i + rng.randint(1, 64))]
            elif kind == 3:
                out[i:i] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 16)))
            else:
                del out[i:]
        yield bytes(out)


def answers_with_valueerror(call: Callable[..., object], *args: Any) -> None:
    try:
        call(*args)
    except ValueError:
        pass  # the documented answer to damaged input


def workbook(rows: list[list[str]]) -> bytes:
    """A minimal .xlsx as Excel writes it: text in shared strings, numbers in <v>."""
    strings: list[str] = []

    def cell(ref: str, value: str) -> str:
        try:
            Decimal(value)
            return f'<c r="{ref}"><v>{escape(value)}</v></c>'
        except InvalidOperation:
            strings.append(escape(value))
            return f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>'

    def column(index: int) -> str:
        name = ""
        index += 1
        while index:
            index, rest = divmod(index - 1, 26)
            name = chr(65 + rest) + name
        return name

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    body = "".join(
        f'<row r="{r}">' + "".join(cell(f"{column(c)}{r}", v) for c, v in enumerate(row)) + "</row>"
        for r, row in enumerate(rows, start=1)
    )
    shared = "".join(f"<si><t>{s}</t></si>" for s in strings)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{main}"><sheets><sheet name="KS2" sheetId="1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{main}">{shared}</sst>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{main}"><sheetData>{body}</sheetData></worksheet>',
        )
    return buffer.getvalue()


def _example_rows() -> list[list[str]]:
    text = (EXAMPLES / "ks2_from_1c.csv").read_text(encoding="utf-8")
    return [
        [c.replace(" ", "").replace(",", ".") if c[:1].isdigit() else c for c in row]
        for row in csv.reader(io.StringIO(text), delimiter=";")
    ]


def test_estimate_and_act_xml_answer_damage_with_valueerror() -> None:
    rng = random.Random(SEED)
    gge = (EXAMPLES / "demo_estimate.gge").read_bytes()
    ks2 = (EXAMPLES / "ks2_07_overpayment.xml").read_bytes()
    for blob in mutations(gge, rng, ROUNDS // 2):
        text = blob.decode("utf-8", errors="replace")
        answers_with_valueerror(parse_estimate_full, text)
        answers_with_valueerror(audit_construction_package, text, [ks2.decode("utf-8")])
    for blob in mutations(ks2, rng, ROUNDS // 2):
        text = blob.decode("utf-8", errors="replace")
        answers_with_valueerror(parse_ks2_act_full, text)
        answers_with_valueerror(audit_construction_package, gge.decode("utf-8"), [text])
        answers_with_valueerror(
            ConstructionAnonymizer(shift_days=7, price_scale=Decimal("1.3")).anonymize_xml_str, text
        )


def test_a_file_nested_thousands_of_levels_deep_is_an_input_error() -> None:
    # Within the byte and element limits, but nested far past any real estimate or act: the estimate
    # walk and the anonymizer's writer are recursive and used to stop with RecursionError.
    item = "<Item code='A' unit='м3' qty='1' unitPrice='1.00'/>"
    line = "<Line lineNo='1' code='A' unit='м3' qty='1' unitPrice='1.00' total='1.00'/>"
    deep = 5000
    estimate = "<GgeEstimate objectId='X'>" + "<Section number='1'>" * deep + item + "</Section>" * deep
    estimate += "</GgeEstimate>"
    act = "<KS2Act actId='A1'>" + "<Group>" * deep + line + "</Group>" * deep + "</KS2Act>"
    flat_estimate = f"<GgeEstimate objectId='X'>{item}</GgeEstimate>"
    flat_act = f"<KS2Act actId='A1'>{line}</KS2Act>"
    for call, text in ((parse_estimate_full, estimate), (parse_ks2_act_full, act)):
        with pytest.raises(ValueError, match="nesting exceeds safety limit"):
            call(text)
    for gge, acts in ((estimate, [flat_act]), (flat_estimate, [act])):
        result = audit_construction_package(gge, acts, prior_ks6a_cumulative={})
        assert result.verdict == "BLOCKED_MALFORMED"
    with pytest.raises(ValueError, match="nesting exceeds safety limit"):
        ConstructionAnonymizer(shift_days=7, price_scale=Decimal("1.3")).anonymize_xml_str(estimate)
    # A dozen levels, as real files nest, is read as before.
    nested = "<GgeEstimate objectId='X'>" + "<Section number='1'>" * 12 + item + "</Section>" * 12
    assert (
        audit_construction_package(nested + "</GgeEstimate>", [flat_act], prior_ks6a_cumulative={}).verdict
        == "VERIFIED"
    )
    # XLSX XML parts also enforce the depth cap and read only direct <si> children of <sst>.
    main_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    sheet_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{main_ns}">'
        '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c></row></sheetData></worksheet>'
    )
    deep_buf = io.BytesIO()
    with zipfile.ZipFile(deep_buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{main_ns}">' + "<si>" * 100 + "<t>x</t>" + "</si>" * 100 + "</sst>",
        )
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    with pytest.raises(ValueError, match="nesting exceeds safety limit"):
        read_xlsx_rows(deep_buf.getvalue())
    nested_si_buf = io.BytesIO()
    with zipfile.ZipFile(nested_si_buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{main_ns}"><si><t>A</t><si><t>B</t></si></si><si><t>C</t></si></sst>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{main_ns}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
            "</sheetData></worksheet>",
        )
    assert read_xlsx_rows(nested_si_buf.getvalue()) == [["AB", "C"]]


def test_an_official_estimate_answers_damage_with_valueerror() -> None:
    """The Minstroy schema nests prices and codes deeper; a damaged file must still be an input error."""
    rng = random.Random(SEED + 12)
    lsr = (EXAMPLES / "lsr_bim_1_09.gge").read_bytes()
    act = (EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")
    for blob in mutations(lsr, rng, ROUNDS // 2):
        text = blob.decode("utf-8", errors="replace")
        answers_with_valueerror(parse_estimate_full, text)
        answers_with_valueerror(audit_construction_package, text, [act])
        answers_with_valueerror(ConstructionAnonymizer(price_scale=Decimal("0.9")).anonymize_xml_str, text)


def test_a_damaged_contract_estimate_answers_with_valueerror(tmp_path: Path) -> None:
    """An estimate laid out as a table, both as text and as the workbook the customer keeps."""
    rng = random.Random(SEED + 13)
    table = (
        "Смета контракта;;;;;\n№ п/п;Наименование;Единица измерения;Количество;Цена, без НДС;Стоимость, без НДС\n"
        "1;Устройство стяжек;м3;38,5;46 200,00;1 778 700,00\n1.1;Утеплитель;м2;1 120;400,00;448 000,00\n"
        ";Итого:;;;;2 226 700,00\n;Сумма НДС (ставка 22 %);;;;489 874,00\n"
    )
    for name, source in (
        ("estimate.csv", table.encode("cp1251")),
        ("estimate.xlsx", (EXAMPLES / "contract_estimate.xlsx").read_bytes()),
    ):
        target = tmp_path / name
        target.write_bytes(source)
        assert parse_estimate_full(read_estimate_text(target)).items
        for blob in mutations(source, rng, ROUNDS // 2):
            target.write_bytes(blob)
            answers_with_valueerror(read_estimate_text, target)


def _copy_of_a_table(act: Path) -> str:
    anonymizer = ConstructionAnonymizer(salt="fuzz", shift_days=-60, price_scale=Decimal("1.3"))
    return anonymizer.anonymize_xml_str(tabular_ks2_to_xml(act))


def test_csv_and_ks6a_files_answer_damage_with_valueerror(tmp_path: Path) -> None:
    rng = random.Random(SEED + 1)
    target = tmp_path / "act.csv"
    for blob in mutations((EXAMPLES / "ks2_from_1c.csv").read_bytes(), rng):
        target.write_bytes(blob)
        answers_with_valueerror(tabular_ks2_to_xml, target)
        answers_with_valueerror(load_tabular_ks6a, target)
        answers_with_valueerror(_copy_of_a_table, target)


def test_a_damaged_unified_form_answers_with_valueerror(tmp_path: Path) -> None:
    """The unified KS-2 form adds a header block, a split header and a VAT row to break."""
    rng = random.Random(SEED + 11)
    target = tmp_path / "act.csv"
    for blob in mutations((EXAMPLES / "ks2_unified_form.csv").read_bytes(), rng, ROUNDS // 2):
        target.write_bytes(blob)
        answers_with_valueerror(tabular_ks2_to_xml, target)
        answers_with_valueerror(_copy_of_a_table, target)


def test_damaged_xlsx_workbooks_answer_with_valueerror(tmp_path: Path) -> None:
    rows = _example_rows()
    target = tmp_path / "act.xlsx"
    target.write_bytes(workbook(rows))
    assert "<" in tabular_ks2_to_xml(target)  # the intact workbook is read through to the act XML
    # OPC part names are case-insensitive in Office; mixed-case ZIP members must read the same cells.
    main_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg_rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    mixed_buf = io.BytesIO()
    with zipfile.ZipFile(mixed_buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/Workbook.xml",
            f'<workbook xmlns="{main_ns}" xmlns:r="{rel_ns}">'
            '<sheets><sheet name="KS2" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/Workbook.xml.rels",
            f'<Relationships xmlns="{pkg_rel_ns}">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        archive.writestr("xl/SharedStrings.xml", f'<sst xmlns="{main_ns}"><si><t>Бетон</t></si></sst>')
        archive.writestr(
            "xl/worksheets/Sheet1.xml",
            f'<worksheet xmlns="{main_ns}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c></row></sheetData></worksheet>',
        )
    assert read_xlsx_rows(mixed_buf.getvalue()) == [["Бетон"]]
    rng = random.Random(SEED + 2)
    for blob in mutations(workbook(rows), rng, ROUNDS // 2):  # the archive itself
        target.write_bytes(blob)
        answers_with_valueerror(read_xlsx_rows, target)
        answers_with_valueerror(tabular_ks2_to_xml, target)
    sheet = "\n".join(";".join(r) for r in rows).encode("utf-8")
    for blob in mutations(sheet, rng, ROUNDS // 2):  # the cells: odd text, numbers and row lengths
        damaged = [line.split(";") for line in blob.decode("utf-8", errors="replace").splitlines()]
        target.write_bytes(workbook(damaged or [[""]]))
        answers_with_valueerror(tabular_ks2_to_xml, target)


def _signed_protocol() -> bytes:
    contract = WDLContract(
        contract_id="urn:provero:construction:ks2-audit:v1",
        intent="Deterministic KS-2 verification against Minstroy .gge",
        executor_id="contractor_submission_intake",
        verifier_id="provero_deterministic_verifier_v1",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )
    report = ProveroKernel(autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE).run_construction_audit(
        contract,
        gge_xml=(EXAMPLES / "demo_estimate.gge").read_text(encoding="utf-8"),
        ks2_acts_xml=[(EXAMPLES / "ks2_07_overpayment.xml").read_text(encoding="utf-8")],
    )
    protocol = to_1c_protocol(report, signing_key=b"fuzz-key", require_hmac=True)
    return json.dumps(protocol, ensure_ascii=False).encode("utf-8")


def _said(protocol: bytes) -> dict[str, Any]:
    """What a protocol says. A space between two fields is not part of it, nor is a capital letter in a
    checksum: neither changes a value."""
    seals = ("КонтрольнаяСуммаПротоколаSHA256", "ПодписьHMACSHA256")
    said: dict[str, Any] = json.loads(protocol)
    return said | {name: said[name].lower() for name in seals}


def test_notary_reports_damaged_protocols_without_raising() -> None:
    rng = random.Random(SEED + 3)
    protocol = _signed_protocol()
    respelled = json.dumps(json.loads(protocol), ensure_ascii=False, indent=1).encode("utf-8")
    assert respelled != protocol and _said(respelled) == _said(protocol)
    for genuine in (protocol, respelled):
        assert verify_1c_protocol_independently(genuine, signing_key=b"fuzz-key").ok
    for blob in mutations(protocol, rng):
        result = verify_1c_protocol_independently(blob, signing_key=b"fuzz-key")
        assert not result.ok or _said(blob) == _said(protocol), "a changed protocol must not verify"


def test_cli_answers_a_damaged_workbook_with_a_message(tmp_path: Path, capsys: Any) -> None:
    broken = tmp_path / "act.xlsx"
    broken.write_bytes(b"PK\x03\x04 not really a workbook")
    code = cli_main(["audit", "--gge", str(EXAMPLES / "demo_estimate.gge"), "--ks2", str(broken)])
    answer = json.loads(capsys.readouterr().out)
    assert code == 1  # an input error, not a verdict and not a traceback
    assert answer["code"] == "CLI_INPUT_ERROR"
    assert "act.xlsx" in answer["error"]


def test_cli_writes_utf8_whatever_the_console_code_page(tmp_path: Path) -> None:
    """A redirected stdout on a Russian Windows is cp1251, which has no "₽" and garbles Cyrillic for 1C."""
    estimate = tmp_path / "estimate.xml"
    estimate.write_text(
        '<GgeEstimate objectId="OBJ-1"><Item code="C1" unit="т" qty="10" unitPrice="100.00"/></GgeEstimate>',
        encoding="utf-8",
    )
    act = tmp_path / "act.xml"
    act.write_text(
        '<KS2Act actId="A-1"><Line lineNo="1" code="C1" unit="т" qty="2" unitPrice="150.00" total="300.00"/></KS2Act>',
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONIOENCODING": "cp1251"}
    env.pop("PROVERO_SIGNING_KEY", None)
    argv = ["audit", "--gge", str(estimate), "--ks2", str(act), "--format", "1c-json"]
    run = subprocess.run(  # noqa: S603 - the interpreter running the tests and fixed arguments
        [sys.executable, "-m", "provero.cli", *argv], capture_output=True, env=env, check=False
    )
    assert run.returncode == 2, run.stderr.decode("utf-8", "replace")
    protocol = json.loads(run.stdout.decode("utf-8"))
    assert protocol["СтрокиРасхождений"][0]["ТипНарушения"] == "PRICE_OVERCHARGE"
    assert "₽" in protocol["СтрокиРасхождений"][0]["Обоснование"]


def test_xml_is_read_in_the_encoding_it_declares(tmp_path: Path, capsys: Any) -> None:
    """An estimate in windows-1251 that says so in its declaration must audit like its UTF-8 copy."""
    utf8 = (EXAMPLES / "simple_estimate_sections.xml").read_text(encoding="utf-8")
    body = utf8.split("?>", 1)[1] if utf8.lstrip().startswith("<?xml") else utf8
    cp1251 = tmp_path / "estimate_cp1251.xml"
    cp1251.write_bytes(('<?xml version="1.0" encoding="windows-1251"?>' + body).encode("cp1251"))
    act = str(EXAMPLES / "ks2_07_overpayment.xml")

    answers = []
    for estimate in (str(EXAMPLES / "simple_estimate_sections.xml"), str(cp1251)):
        code = cli_main(["audit", "--gge", estimate, "--ks2", act])
        answer = json.loads(capsys.readouterr().out)
        answers.append((code, answer["audit"]["findings"]))
    assert answers[0] == answers[1]

    assert decode_xml_bytes(codecs.BOM_UTF8 + "<a>б</a>".encode()) == "<a>б</a>"
    with pytest.raises(ValueError, match="unknown XML encoding"):
        decode_xml_bytes(b'<?xml version="1.0" encoding="no-such-codec"?><a/>', "x.xml")
    with pytest.raises(ValueError, match="not readable as utf-8"):
        decode_xml_bytes("<a>б</a>".encode("cp1251"), "x.xml")


@pytest.mark.parametrize(
    ("declaration", "place"),
    [
        ('<?xml version="1.0" encoding="UTF-8"?>', ""),
        ("<?xml version='1.1'?>", ""),
        ('<?xml version="2.0" encoding="UTF-8"?>', "line 1, column 15"),
        ("<?xml version='1.01_000'?>", "line 1, column 15"),
        ("<?xml\n  version = ''?>", "line 2, column 13"),
    ],
)
def test_one_file_has_one_answer_on_every_release_of_expat(declaration: str, place: str) -> None:
    """Expat 2.9 refuses XML that calls itself another version than 1.x, expat 2.8 reads it."""
    act = declaration + "<KS2Act actId='A1'/>"
    if not place:
        assert parse_xml(act).tag == "KS2Act"
        return
    with pytest.raises(ValueError, match=f"^XML declaration not well-formed: {place}$"):
        parse_xml(act)


def test_cli_input_errors_are_in_russian_with_the_original_kept(tmp_path: Path, capsys: Any) -> None:
    broken = tmp_path / "act.xlsx"
    broken.write_bytes(b"PK\x03\x04 not really a workbook")
    cli_main(["audit", "--gge", str(EXAMPLES / "demo_estimate.gge"), "--ks2", str(broken)])
    answer = json.loads(capsys.readouterr().out)
    assert answer["error"].startswith("act.xlsx не открывается как книга Excel")
    assert "not a readable .xlsx workbook" in answer["error_en"]

    act = str(EXAMPLES / "ks2_07_overpayment.xml")
    estimate = str(EXAMPLES / "simple_estimate.xml")
    # Python 3.13 reports a trailing comma by name, older versions as a missing field name:
    # both have to reach the user in Russian, with the place of the error.
    for broken in ('{"a": 1,}', '{"x": ', "[1, 2,]"):
        ledger = tmp_path / "ks6a.json"
        ledger.write_text(broken, encoding="utf-8")
        cli_main(["audit", "--gge", estimate, "--ks2", act, "--ks6a", str(ledger)])
        message = json.loads(capsys.readouterr().out)["error"]
        assert message.startswith("файл JSON повреждён: "), message
        assert "строка 1, позиция" in message, message
        reason = message.removeprefix("файл JSON повреждён: ")
        assert not re.search(r"[A-Za-z]{3,}", reason), message  # no English left untranslated


def test_a_damaged_model_matches_file_answers_with_valueerror() -> None:
    """The matches file comes from the customer's side, but it is still a file: any damage, any wrong
    type in any field, must end in ValueError (the CLI's message), never in another exception."""
    from provero.gge_parser import text_sha256
    from provero.model_matches import FORMAT, load_model_matches

    estimate = (
        '<GgeEstimate objectId="F"><Item code="ГЭСН 06-01-001-01" name="Бетонная подготовка" unit="м3" '
        'qty="10" unitPrice="5000.00"/></GgeEstimate>'
    )
    act = (
        '<KS2Act actId="A"><Line lineNo="1" code="--" name="Бетонная подготовка" unit="м3" qty="1" '
        'unitPrice="5000.00" total="5000.00"/></KS2Act>'
    )
    good = {
        "format": FORMAT,
        "model": {"name": "m"},
        "estimate_sha256": text_sha256(estimate),
        "acts": [
            {
                "act_id": "A",
                "sha256": text_sha256(act),
                "lines": [
                    {
                        "line_index": 1,
                        "line_no": 1,
                        "proposal": "ГЭСН 06-01-001-01",
                        "top": [{"estimate_key": "ГЭСН 06-01-001-01", "name": "n", "score": "0.9"}],
                        "confirmed": "ГЭСН 06-01-001-01",
                        "confirmed_by": "x",
                    }
                ],
            }
        ],
    }
    raw = json.dumps(good, ensure_ascii=False).encode("utf-8")
    assert load_model_matches(raw.decode("utf-8"), estimate, [act]).confirmed
    rng = random.Random(SEED + 7)
    for blob in mutations(raw, rng):
        answers_with_valueerror(load_model_matches, blob.decode("utf-8", errors="replace"), estimate, [act])
        answers_with_valueerror(
            load_model_matches, blob.decode("utf-8", errors="replace"), estimate, [act], b"k"
        )

    odd: list[Any] = [None, True, 0, -1, 2**60, 1.5, "", "x" * 5000, [], {}, [1, "a"], {"k": []}]
    paths: list[tuple[Any, ...]] = [
        ("format",),
        ("model",),
        ("estimate_sha256",),
        ("acts",),
        ("acts", 0),
        ("acts", 0, "sha256"),
        ("acts", 0, "lines"),
        ("acts", 0, "lines", 0),
        *[("acts", 0, "lines", 0, key) for key in good["acts"][0]["lines"][0]],
    ]
    for path in paths:
        for value in odd:
            doc = json.loads(raw)
            node = doc
            for step in path[:-1]:
                node = node[step]
            node[path[-1]] = value
            answers_with_valueerror(load_model_matches, json.dumps(doc), estimate, [act])
