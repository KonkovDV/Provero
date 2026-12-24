"""An anonymized package must audit the way the original does.

The customer anonymizes on their own workstation before the 48-hour Shadow Audit, so every finding
we report is computed on anonymized files. Scaling prices may change the amounts, never the
findings: the same lines, codes and violation types, each amount multiplied by the factor up to
kopeck rounding and to the spread the customer chose. A decision tied to an absolute amount may move
with it: the CLI asks
a person to sign off an act above 5 000 000 ₽, so a clean act scaled past that limit is escalated
(ESCALATED_HITL), never blocked. The package's own identifiers (object code, estimate title, act
number, the contractor named in a title row) must not survive.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.anonymizer import ConstructionAnonymizer
from provero.cli import main as cli_main
from provero.gge_parser import audit_construction_package

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SCALES = (("0.8", "0"), ("1.5", "0"), ("0.8", "10"))  # the common factor and its spread, in percent

# A 2026 act under the 22 % VAT of 425-FZ: 100 m3 x 3 250 = 325 000, VAT 71 500 (clean), and the
# same act billed with the old 20 % (65 000), which is a VAT_MISMATCH that must survive scaling.
VAT_ACT = (
    '<KS2Act actId="KS2-2026-{name}" vatTotal="{vat}">'
    '<Line lineNo="1" section="1" code="ГЭСН 06-01-001-01" unit="м3" grade="B25" qty="100" '
    'unitPrice="3250.00" total="325000.00"/></KS2Act>'
)

# Estimate, acts, KS-6a, the verdict on the original files, identifiers that must not survive.
PACKAGES: dict[str, tuple[str, list[str], str | None, str, tuple[str, ...]]] = {
    "simple": (
        "simple_estimate.xml",
        ["ks2_07_overpayment.xml"],
        "ks6a_prior.json",
        "BLOCKED_OVERPAYMENT",
        ("MOSCOW-ZHK-214FZ-014", "KS2-07-MONOLIT"),
    ),
    "demo": (
        "demo_estimate.gge",
        ["ks2_07_overpayment.xml"],
        "ks6a_prior.json",
        "BLOCKED_OVERPAYMENT",
        (
            "MOSCOW-ZHK-214FZ-014",
            "Жилой корпус 14",
            "214-ФЗ",
            "Монолитные конструкции и перегородки",
            "KS2-07-MONOLIT",
        ),
    ),
    "sections+csv": (
        "simple_estimate_sections.xml",
        ["ks2_from_1c.csv"],
        None,
        "VERIFIED",
        ("MOSCOW-KORP-14",),
    ),
    "lsr-1.09+form": (
        "lsr_bim_1_09.gge",
        ["ks2_unified_form.csv"],
        None,
        "VERIFIED",
        ("Северный", "Корпус 14, монолитный каркас", "02-01-01", "Монолит-Строй"),
    ),
    "unified-form": (
        "simple_estimate_sections.xml",
        ["ks2_unified_form.csv"],
        None,
        "VERIFIED",
        ("Монолит-Строй", "Девелопер Север"),
    ),
    "sections+xlsx": (
        "simple_estimate_sections.xml",
        ["ks2_from_1c.xlsx"],
        None,
        "VERIFIED",
        ("MOSCOW-KORP-14", "СтройИнвест", "7701234567", "123-45-67"),
    ),
    "vat-22": (
        "simple_estimate_vat22.xml",
        ["vat_ok.xml", "vat_old_rate.xml"],
        None,
        "BLOCKED_OVERPAYMENT",
        ("MSK-2026-425FZ-01", "ЛСР-2026-НДС22", "KS2-2026-OK22", "KS2-2026-OLD20"),
    ),
}


def _source(tmp_path: Path, name: str) -> Path:
    if name == "vat_ok.xml":
        path = tmp_path / name
        path.write_text(VAT_ACT.format(name="OK22", vat="71500.00"), encoding="utf-8")
        return path
    if name == "vat_old_rate.xml":
        path = tmp_path / name
        path.write_text(VAT_ACT.format(name="OLD20", vat="65000.00"), encoding="utf-8")
        return path
    return EXAMPLES / name


def _audit(gge: Path, acts: list[Path], ks6a: Path | None, out: Path) -> dict[str, Any]:
    argv = ["audit", "--gge", str(gge), "--ks2", *map(str, acts), "--format", "1c-json", "--out", str(out)]
    # The controller's limit is no finding: out of reach, the verdict shows the findings alone.
    argv += ["--approval-limit", "1000000000000"]
    # A package without a journal states that there were no earlier acts.
    argv += ["--ks6a", str(ks6a)] if ks6a is not None else ["--no-prior-acts"]
    assert cli_main(argv) in (0, 2)  # a verdict either way, never an input error
    protocol: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return protocol


@pytest.mark.parametrize(("scale", "spread"), SCALES)
@pytest.mark.parametrize("package", sorted(PACKAGES))
def test_anonymized_package_gives_the_same_findings_with_scaled_amounts(
    tmp_path: Path,
    package: str,
    scale: str,
    spread: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("PROVERO_SIGNING_KEY", raising=False)
    gge_name, act_names, ks6a_name, verdict, secrets = PACKAGES[package]
    factor = Decimal(scale)
    gge = EXAMPLES / gge_name
    acts = [_source(tmp_path, name) for name in act_names]
    ks6a = EXAMPLES / ks6a_name if ks6a_name else None

    out_dir = tmp_path / "anon"
    argv = ["anonymize", "--gge", str(gge), "--ks2", *map(str, acts), "--out-dir", str(out_dir)]
    argv += ["--shift-days", "90", "--price-scale", scale, "--price-spread", spread]
    if ks6a is not None:
        argv += ["--ks6a", str(ks6a)]
    assert cli_main(argv) == 0
    # The copies are named by their role; the screen says which file became which.
    names = json.loads(capsys.readouterr().out)["files"]
    copy = {source: out_dir / names[str(source)] for source in (gge, *acts, *([ks6a] if ks6a else []))}
    assert {path.name.split(".")[0] for path in copy.values()} <= {"estimate", "act_001", "act_002", "ks6a"}

    original = _audit(gge, acts, ks6a, tmp_path / "original.json")
    anonymized = _audit(
        copy[gge], [copy[act] for act in acts], copy[ks6a] if ks6a else None, tmp_path / "anonymized.json"
    )

    assert original["ВнутреннийВердикт"] == verdict
    if verdict == "VERIFIED":
        assert anonymized["ВнутреннийВердикт"] in {"VERIFIED", "ESCALATED_HITL"}
    else:
        assert anonymized["ВнутреннийВердикт"] == verdict

    def shape(protocol: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (r["НомерСтроки"], r["КодСметыГГЭ"], r["ТипНарушения"]) for r in protocol["СтрокиРасхождений"]
        ]

    assert shape(anonymized) == shape(original)
    pairs = list(zip(original["СтрокиРасхождений"], anonymized["СтрокиРасхождений"], strict=True))
    pairs.append((original, anonymized))
    for before, after in pairs:
        key = "СуммаПереплатыРуб" if "СуммаПереплатыРуб" in before else "ИтогоВыявленоПереплатРуб"
        expected = Decimal(before[key]) * factor
        # A unit price is rounded to the kopeck before it is multiplied by a quantity.
        allowed = Decimal("0.00001") + Decimal(spread) / 100
        assert abs(Decimal(after[key]) - expected) <= max(Decimal("0.05"), expected * allowed)

    written = "".join(p.read_text(encoding="utf-8") for p in sorted(out_dir.iterdir()))
    for secret in secrets:
        assert secret not in written, secret


@pytest.mark.parametrize("scale", ["0.5", "0.8", "1.5", "3"])
@pytest.mark.parametrize(
    ("residue", "flagged"), [("0.00", False), ("0.02", False), ("0.03", True), ("1.00", True)]
)
def test_a_line_keeps_its_arithmetic_answer(scale: str, residue: str, flagged: bool) -> None:
    """A total off by more than the 0.02 ₽ tolerance stays a finding at any scale; a rounding residue
    within it never becomes one (separate rounding of price and total used to open such a gap)."""
    estimate = '<GgeEstimate objectId="OBJ-1"><Item code="C1" unit="т" qty="100" unitPrice="38039.22"/></GgeEstimate>'
    total = Decimal("85") * Decimal("38039.22") + Decimal(residue)
    act = (
        f'<KS2Act actId="A-1"><Line lineNo="1" code="C1" unit="т" qty="85" unitPrice="38039.22" total="{total}"/>'
        "</KS2Act>"
    )
    anonymizer = ConstructionAnonymizer(price_scale=Decimal(scale))
    result = audit_construction_package(
        anonymizer.anonymize_xml_str(estimate), [anonymizer.anonymize_xml_str(act)]
    )
    assert any(f.finding_type == "ARITHMETIC_MISMATCH" for f in result.findings) is flagged
