"""Deterministic construction audit engine (.gge XML LSR/VOR vs KS-2 acts & KS-6a).

Uses exact Decimal arithmetic and pure XML parsing (zero LLM calls, zero float drift).
Defends against XML entity expansion attacks by rejecting DOCTYPE / ENTITY payloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import time
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class EstimateItem:
    """Single approved line item from a Minstroy/GGE (.gge) estimate."""

    code: str
    name: str
    unit: str
    material_grade: str
    approved_qty: Decimal
    unit_price: Decimal


@dataclass(frozen=True)
class KS2Line:
    """Single billed work line from a contractor KS-2 act."""

    act_id: str
    line_no: int
    code: str
    unit: str
    material_grade: str
    billed_qty: Decimal
    unit_price: Decimal
    claimed_total: Decimal


@dataclass(frozen=True)
class AuditFinding:
    """Concrete, citable discrepancy found during deterministic audit."""

    finding_type: str  # DOUBLE_BILLING | MATERIAL_SUBSTITUTION | UNIT_MISMATCH | PRICE_OVERCHARGE | ARITHMETIC_MISMATCH | UNKNOWN_CODE | MALFORMED_XML
    act_id: str
    line_no: int
    gge_code: str
    overpayment_rub: Decimal
    detail: str
    val_level: str = "VAL-2"


@dataclass
class ConstructionAuditResult:
    """Structured deterministic audit output for a construction package."""

    object_id: str
    verdict: str  # VERIFIED | BLOCKED_OVERPAYMENT | BLOCKED_MALFORMED
    acts_checked: int
    acts_clean: int
    findings: list[AuditFinding] = field(default_factory=list)
    total_overpayment_rub: Decimal = Decimal("0.00")
    llm_calls: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "object_id": self.object_id,
            "verdict": self.verdict,
            "acts_checked": self.acts_checked,
            "acts_clean": self.acts_clean,
            "total_overpayment_rub": str(self.total_overpayment_rub),
            "llm_calls": self.llm_calls,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "findings": [
                {
                    "finding_type": f.finding_type,
                    "act_id": f.act_id,
                    "line_no": f.line_no,
                    "gge_code": f.gge_code,
                    "overpayment_rub": str(f.overpayment_rub),
                    "detail": f.detail,
                    "val_level": f.val_level,
                }
                for f in self.findings
            ],
        }


def _safe_parse_xml(xml_text: str) -> ET.Element:
    """Reject DOCTYPE/ENTITY declarations (XXE / Billion Laughs protection) before parsing."""
    upper = xml_text[:2048].upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Disallowed XML DOCTYPE/ENTITY declaration detected")
    return ET.fromstring(xml_text)


def _local_tag(tag: str) -> str:
    """Strip XML namespace URI ({ns}Tag -> Tag) for schema-agnostic element lookup."""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _child_text(node: ET.Element, *names: str) -> str | None:
    """Find first direct or nested child element matching any local tag name."""
    wanted = {n.lower() for n in names}
    for child in node:
        if _local_tag(child.tag).lower() in wanted and child.text and child.text.strip():
            return child.text.strip()
    for desc in node.iter():
        if desc is node:
            continue
        if _local_tag(desc.tag).lower() in wanted and desc.text and desc.text.strip():
            return desc.text.strip()
    return None


def _dec(raw: str | None, field_name: str) -> Decimal:
    if raw is None or not raw.strip():
        raise ValueError(f"Missing decimal value for {field_name}")
    cleaned = raw.strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    try:
        val = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value for {field_name}: {raw!r}") from exc
    if not val.is_finite():
        raise ValueError(f"Non-finite decimal value for {field_name}: {raw!r}")
    return val


def parse_gge_estimate(gge_xml: str) -> tuple[str, dict[str, EstimateItem]]:
    """Parse Minstroy/GGE estimate XML into canonical Decimal items.

    Supports both:
    1. Compact MVK attribute schema (<Estimate objectId="..."><Item code="..." .../></Estimate>).
    2. Official hierarchical Minstroy .gge schemas (Order 783/pr:
       LocalEstimateResourceIndexMethod / LocalEstimateBaseIndexMethod / QuantityTakeoff)
       with optional XML namespaces, nested <Item> child elements, and derived unit prices.
    """
    root = _safe_parse_xml(gge_xml)
    object_id = (
        root.attrib.get("objectId")
        or _child_text(root, "ObjectCode", "ObjectId", "Cipher", "ObjectName")
        or "UNKNOWN-OBJECT"
    ).strip()

    items: dict[str, EstimateItem] = {}
    for node in root.iter():
        if _local_tag(node.tag) != "Item":
            continue

        code = (
            node.attrib.get("code")
            or _child_text(node, "Code", "Justification", "Cipher")
            or ""
        ).strip()
        if not code:
            raise ValueError("Estimate Item missing required 'code' attribute or <Code> element")

        name = (node.attrib.get("name") or _child_text(node, "Name", "Caption") or "").strip()
        unit = (node.attrib.get("unit") or _child_text(node, "Unit", "Measure") or "").strip()
        grade = (
            node.attrib.get("grade")
            or _child_text(node, "MaterialGrade", "Grade", "MaterialSpec")
            or ""
        ).strip()

        raw_qty = node.attrib.get("qty") or _child_text(node, "Quantity", "Volume", "Qty")
        approved_qty = _dec(raw_qty, f"{code}.qty")

        raw_unit_price = node.attrib.get("unitPrice") or _child_text(
            node, "UnitPrice", "PricePerUnit", "Price"
        )
        if raw_unit_price is not None:
            unit_price = _dec(raw_unit_price, f"{code}.unitPrice")
        else:
            raw_total_cost = _child_text(node, "Total", "Current", "Cost")
            if raw_total_cost is None:
                raise ValueError(f"Missing decimal value for {code}.unitPrice")
            total_cost = _dec(raw_total_cost, f"{code}.Cost")
            if approved_qty <= 0:
                raise ValueError(
                    f"Cannot derive unitPrice from Cost when quantity <= 0 for {code}"
                )
            unit_price = (total_cost / approved_qty).quantize(Decimal("0.01"))

        item = EstimateItem(
            code=code,
            name=name,
            unit=unit,
            material_grade=grade,
            approved_qty=approved_qty,
            unit_price=unit_price,
        )
        if item.approved_qty < 0 or item.unit_price < 0:
            raise ValueError(f"Negative quantity or price in estimate item {code}")
        items[code] = item

    if not items:
        raise ValueError("Estimate XML contains zero <Item> records")
    return object_id, items


def parse_ks2_act(ks2_xml: str) -> tuple[str, list[KS2Line]]:
    """Parse contractor KS-2 act XML into canonical Decimal lines."""
    root = _safe_parse_xml(ks2_xml)
    act_id = (root.attrib.get("actId") or "KS2-UNKNOWN").strip()
    lines: list[KS2Line] = []
    for idx, node in enumerate(root.findall(".//Line"), start=1):
        code = (node.attrib.get("code") or "").strip()
        line_no = int(node.attrib.get("lineNo", idx))
        qty = _dec(node.attrib.get("qty"), f"{act_id}:{line_no}.qty")
        unit_price = _dec(node.attrib.get("unitPrice"), f"{act_id}:{line_no}.unitPrice")
        claimed_total = _dec(node.attrib.get("total"), f"{act_id}:{line_no}.total")
        lines.append(
            KS2Line(
                act_id=act_id,
                line_no=line_no,
                code=code,
                unit=(node.attrib.get("unit") or "").strip(),
                material_grade=(node.attrib.get("grade") or "").strip(),
                billed_qty=qty,
                unit_price=unit_price,
                claimed_total=claimed_total,
            )
        )
    if not lines:
        raise ValueError(f"KS-2 act {act_id} contains zero <Line> entries")
    return act_id, lines


def audit_construction_package(
    gge_xml: str,
    ks2_acts_xml: list[str],
    prior_ks6a_cumulative: dict[str, Decimal] | None = None,
    price_tolerance_ratio: Decimal = Decimal("0.001"),
) -> ConstructionAuditResult:
    """Deterministically verify KS-2 acts against approved .gge estimate and KS-6a ledger."""
    t0 = time.perf_counter()
    findings: list[AuditFinding] = []
    cumulative: dict[str, Decimal] = {
        k: Decimal(str(v)) for k, v in (prior_ks6a_cumulative or {}).items()
    }

    try:
        object_id, estimate = parse_gge_estimate(gge_xml)
    except (ET.ParseError, ValueError) as exc:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConstructionAuditResult(
            object_id="MALFORMED-ESTIMATE",
            verdict="BLOCKED_MALFORMED",
            acts_checked=len(ks2_acts_xml),
            acts_clean=0,
            findings=[
                AuditFinding(
                    finding_type="MALFORMED_XML",
                    act_id="ESTIMATE",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Invalid .gge estimate XML: {exc}",
                    val_level="VAL-0",
                )
            ],
            elapsed_ms=elapsed,
        )

    acts_clean = 0
    for idx, act_xml in enumerate(ks2_acts_xml, start=1):
        act_findings_before = len(findings)
        try:
            act_id, lines = parse_ks2_act(act_xml)
        except (ET.ParseError, ValueError) as exc:
            findings.append(
                AuditFinding(
                    finding_type="MALFORMED_XML",
                    act_id=f"ACT-{idx}",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Invalid KS-2 XML: {exc}",
                    val_level="VAL-0",
                )
            )
            continue

        for line in lines:
            if line.code not in estimate:
                findings.append(
                    AuditFinding(
                        finding_type="UNKNOWN_CODE",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=max(line.claimed_total, Decimal("0.00")),
                        detail=f"Work code {line.code!r} is absent from approved .gge estimate",
                        val_level="VAL-2",
                    )
                )
                continue

            ref = estimate[line.code]
            expected_line_total = (line.billed_qty * line.unit_price).quantize(Decimal("0.01"))

            # 1. Exact arithmetic check (VAL-1)
            if (line.claimed_total - expected_line_total).copy_abs() > Decimal("0.50"):
                diff = max(line.claimed_total - expected_line_total, Decimal("0.00"))
                findings.append(
                    AuditFinding(
                        finding_type="ARITHMETIC_MISMATCH",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=diff,
                        detail=(
                            f"Claimed total {line.claimed_total} != qty*price {expected_line_total}"
                        ),
                        val_level="VAL-1",
                    )
                )

            # 2. Unit of measure check (VAL-2)
            if line.unit != ref.unit:
                findings.append(
                    AuditFinding(
                        finding_type="UNIT_MISMATCH",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=max(line.claimed_total, Decimal("0.00")),
                        detail=f"Unit mismatch: billed {line.unit!r} vs approved {ref.unit!r}",
                        val_level="VAL-2",
                    )
                )

            # 3. Material grade substitution check (VAL-2)
            if ref.material_grade and line.material_grade != ref.material_grade:
                # Conservative 15% material substitution penalty unless price already overcharged
                sub_impact = (line.billed_qty * ref.unit_price * Decimal("0.15")).quantize(
                    Decimal("0.01")
                )
                findings.append(
                    AuditFinding(
                        finding_type="MATERIAL_SUBSTITUTION",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=sub_impact,
                        detail=(
                            f"Material grade substituted: billed {line.material_grade!r} "
                            f"vs approved .gge {ref.material_grade!r}"
                        ),
                        val_level="VAL-2",
                    )
                )

            # 4. Unit price overcharge check (VAL-2)
            allowed_price = ref.unit_price * (Decimal("1") + price_tolerance_ratio)
            if line.unit_price > allowed_price:
                price_overpay = (
                    (line.unit_price - ref.unit_price) * line.billed_qty
                ).quantize(Decimal("0.01"))
                findings.append(
                    AuditFinding(
                        finding_type="PRICE_OVERCHARGE",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=price_overpay,
                        detail=(
                            f"Unit price {line.unit_price} exceeds approved .gge {ref.unit_price}"
                        ),
                        val_level="VAL-2",
                    )
                )

            # 5. Cumulative volume / double billing check against KS-6a + prior acts (VAL-2)
            prev_qty = cumulative.get(line.code, Decimal("0"))
            new_qty = prev_qty + line.billed_qty
            if new_qty > ref.approved_qty:
                excess_qty = new_qty - max(prev_qty, ref.approved_qty)
                if excess_qty > 0:
                    double_pay = (excess_qty * ref.unit_price).quantize(Decimal("0.01"))
                    findings.append(
                        AuditFinding(
                            finding_type="DOUBLE_BILLING",
                            act_id=act_id,
                            line_no=line.line_no,
                            gge_code=line.code,
                            overpayment_rub=double_pay,
                            detail=(
                                f"Cumulative billed {new_qty} {ref.unit} exceeds approved "
                                f".gge limit {ref.approved_qty} {ref.unit} by +{excess_qty}"
                            ),
                            val_level="VAL-2",
                        )
                    )
            cumulative[line.code] = new_qty

        if len(findings) == act_findings_before:
            acts_clean += 1

    total_overpay = sum((f.overpayment_rub for f in findings), Decimal("0.00"))
    if any(f.finding_type == "MALFORMED_XML" for f in findings):
        verdict = "BLOCKED_MALFORMED"
    elif findings:
        verdict = "BLOCKED_OVERPAYMENT"
    else:
        verdict = "VERIFIED"

    elapsed = (time.perf_counter() - t0) * 1000.0
    return ConstructionAuditResult(
        object_id=object_id,
        verdict=verdict,
        acts_checked=len(ks2_acts_xml),
        acts_clean=acts_clean,
        findings=findings,
        total_overpayment_rub=total_overpay.quantize(Decimal("0.01")),
        llm_calls=0,
        elapsed_ms=elapsed,
    )
