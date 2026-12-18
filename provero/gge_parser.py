"""Deterministic construction audit engine (.gge XML LSR/VOR vs KS-2 acts & KS-6a).

Uses exact Decimal arithmetic and pure XML parsing (zero LLM calls, zero float drift).
Security & correctness invariants:
- Rejects DOCTYPE / ENTITY anywhere in XML payload (no prefix bypass) + enforces size/node caps.
- Rejects negative quantities, prices, totals, or KS-6a prior values (prevents accumulator rollbacks).
- Rejects duplicate estimate item codes and empty act lists (fail-closed).
- Deduplicates multi-finding financial impact per KS-2 line (no double counting) and enforces
  both per-line (0.02 RUB) and per-act (1.00 RUB) arithmetic drift bounds against salami slicing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import time
import xml.etree.ElementTree as ET

MAX_XML_BYTES = 10 * 1024 * 1024  # 10 MiB hard DoS limit
MAX_XML_ELEMENTS = 50_000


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

    finding_type: str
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
    total_claimed_rub: Decimal = Decimal("0.00")
    llm_calls: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "object_id": self.object_id,
            "verdict": self.verdict,
            "acts_checked": self.acts_checked,
            "acts_clean": self.acts_clean,
            "total_claimed_rub": str(self.total_claimed_rub),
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
    """Enforce size/element caps and reject DOCTYPE/ENTITY anywhere in the XML payload."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("Empty XML payload")
    raw_bytes = xml_text.encode("utf-8")
    if len(raw_bytes) > MAX_XML_BYTES:
        raise ValueError(f"XML payload exceeds safety limit ({MAX_XML_BYTES} bytes)")
    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Disallowed XML DOCTYPE/ENTITY declaration detected")
    root = ET.fromstring(xml_text)
    count = 0
    for _ in root.iter():
        count += 1
        if count > MAX_XML_ELEMENTS:
            raise ValueError(f"XML element count exceeds safety limit ({MAX_XML_ELEMENTS})")
    return root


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


def _norm_unit(unit: str) -> str:
    """Normalize common Unicode unit notation (e.g., м³ -> м3, м² -> м2)."""
    return (
        " ".join(unit.strip().lower().split())
        .replace("³", "3")
        .replace("²", "2")
    )


def _dec(raw: str | Decimal | int | float | None, field_name: str, *, allow_negative: bool = False) -> Decimal:
    if raw is None:
        raise ValueError(f"Missing decimal value for {field_name}")
    if isinstance(raw, Decimal):
        val = raw
    else:
        text = str(raw).strip()
        if not text:
            raise ValueError(f"Missing decimal value for {field_name}")
        cleaned = text.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        try:
            val = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value for {field_name}: {raw!r}") from exc
    if not val.is_finite():
        raise ValueError(f"Non-finite decimal value for {field_name}: {raw!r}")
    if not allow_negative and val < Decimal("0"):
        raise ValueError(f"Negative value disallowed for {field_name}: {val}")
    return val


def parse_gge_estimate(gge_xml: str) -> tuple[str, dict[str, EstimateItem]]:
    """Parse Minstroy/GGE estimate XML into canonical Decimal items.

    Supports both:
    1. Compact MVK attribute schema (<GgeEstimate objectId="..."><Item code="..." .../></GgeEstimate>).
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
        if code in items:
            raise ValueError(f"Duplicate estimate item code detected in .gge: {code!r}")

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

        items[code] = EstimateItem(
            code=code,
            name=name,
            unit=unit,
            material_grade=grade,
            approved_qty=approved_qty,
            unit_price=unit_price,
        )

    if not items:
        raise ValueError("Estimate XML contains zero <Item> records")
    return object_id, items


def parse_ks2_act(ks2_xml: str) -> tuple[str, list[KS2Line]]:
    """Parse contractor KS-2 act XML into canonical non-negative Decimal lines."""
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
    material_substitution_risk_ratio: Decimal = Decimal("0.15"),
) -> ConstructionAuditResult:
    """Deterministically verify KS-2 acts against approved .gge estimate and KS-6a ledger."""
    t0 = time.perf_counter()
    findings: list[AuditFinding] = []
    per_line_overpay_raw: dict[tuple[str, int], Decimal] = {}
    per_line_cap: dict[tuple[str, int], Decimal] = {}
    total_claimed = Decimal("0.00")

    def _record_finding(f: AuditFinding, cap: Decimal | None = None) -> None:
        safe_overpay = max(f.overpayment_rub, Decimal("0.00")).quantize(Decimal("0.01"))
        fixed = AuditFinding(
            finding_type=f.finding_type,
            act_id=f.act_id,
            line_no=f.line_no,
            gge_code=f.gge_code,
            overpayment_rub=safe_overpay,
            detail=f.detail,
            val_level=f.val_level,
        )
        findings.append(fixed)
        key = (fixed.act_id, fixed.line_no)
        per_line_overpay_raw[key] = per_line_overpay_raw.get(key, Decimal("0.00")) + safe_overpay
        if cap is not None:
            per_line_cap[key] = max(per_line_cap.get(key, Decimal("0.00")), cap)

    # Validate KS-6a cumulative prior values strictly (non-negative finite Decimals)
    cumulative: dict[str, Decimal] = {}
    try:
        for k, v in (prior_ks6a_cumulative or {}).items():
            cumulative[str(k)] = _dec(v, f"ks6a.{k}")
    except ValueError as exc:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConstructionAuditResult(
            object_id="MALFORMED-KS6A",
            verdict="BLOCKED_MALFORMED",
            acts_checked=len(ks2_acts_xml),
            acts_clean=0,
            findings=[
                AuditFinding(
                    finding_type="MALFORMED_KS6A",
                    act_id="KS6A",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail=f"Invalid KS-6a ledger value: {exc}",
                    val_level="VAL-0",
                )
            ],
            elapsed_ms=elapsed,
        )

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

    if not ks2_acts_xml:
        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConstructionAuditResult(
            object_id=object_id,
            verdict="BLOCKED_MALFORMED",
            acts_checked=0,
            acts_clean=0,
            findings=[
                AuditFinding(
                    finding_type="EMPTY_PACKAGE",
                    act_id="PACKAGE",
                    line_no=0,
                    gge_code="N/A",
                    overpayment_rub=Decimal("0.00"),
                    detail="No KS-2 acts supplied; empty package cannot be marked VERIFIED",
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
            _record_finding(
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

        act_claimed_sum = Decimal("0.00")
        act_expected_sum = Decimal("0.00")

        for line in lines:
            total_claimed += line.claimed_total
            act_claimed_sum += line.claimed_total
            expected_line_total = (line.billed_qty * line.unit_price).quantize(Decimal("0.01"))
            act_expected_sum += expected_line_total
            line_cap = max(line.claimed_total, expected_line_total)

            if line.code not in estimate:
                _record_finding(
                    AuditFinding(
                        finding_type="UNKNOWN_CODE",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=line.claimed_total,
                        detail=f"Work code {line.code!r} is absent from approved .gge estimate",
                        val_level="VAL-2",
                    ),
                    cap=line_cap,
                )
                continue

            ref = estimate[line.code]

            # 1. Exact arithmetic check (VAL-1, tight 0.02 RUB per-line rounding tolerance)
            if (line.claimed_total - expected_line_total).copy_abs() > Decimal("0.02"):
                diff = max(line.claimed_total - expected_line_total, Decimal("0.00"))
                _record_finding(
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
                    ),
                    cap=line_cap,
                )

            # 2. Unit of measure check (VAL-2, normalized superscripts)
            if _norm_unit(line.unit) != _norm_unit(ref.unit):
                _record_finding(
                    AuditFinding(
                        finding_type="UNIT_MISMATCH",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=line.claimed_total,
                        detail=f"Unit mismatch: billed {line.unit!r} vs approved {ref.unit!r}",
                        val_level="VAL-2",
                    ),
                    cap=line_cap,
                )

            # 3. Material grade substitution check (VAL-2; configurable estimated risk reserve)
            if ref.material_grade and line.material_grade != ref.material_grade:
                sub_impact = (
                    line.billed_qty * ref.unit_price * material_substitution_risk_ratio
                ).quantize(Decimal("0.01"))
                _record_finding(
                    AuditFinding(
                        finding_type="MATERIAL_SUBSTITUTION",
                        act_id=act_id,
                        line_no=line.line_no,
                        gge_code=line.code,
                        overpayment_rub=sub_impact,
                        detail=(
                            f"Material grade substituted: billed {line.material_grade!r} "
                            f"vs approved .gge {ref.material_grade!r} "
                            f"(estimated {int(material_substitution_risk_ratio * 100)}% risk reserve)"
                        ),
                        val_level="VAL-2",
                    ),
                    cap=line_cap,
                )

            # 4. Unit price overcharge check (VAL-2)
            allowed_price = ref.unit_price * (Decimal("1") + price_tolerance_ratio)
            if line.unit_price > allowed_price:
                price_overpay = (
                    (line.unit_price - ref.unit_price) * line.billed_qty
                ).quantize(Decimal("0.01"))
                _record_finding(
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
                    ),
                    cap=line_cap,
                )

            # 5. Cumulative volume / double billing check against KS-6a + prior acts (VAL-2)
            prev_qty = cumulative.get(line.code, Decimal("0"))
            new_qty = prev_qty + line.billed_qty
            if new_qty > ref.approved_qty:
                excess_qty = new_qty - max(prev_qty, ref.approved_qty)
                if excess_qty > 0:
                    double_pay = (excess_qty * ref.unit_price).quantize(Decimal("0.01"))
                    _record_finding(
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
                        ),
                        cap=line_cap,
                    )
            cumulative[line.code] = new_qty

        # Act-level cumulative arithmetic drift check (anti-salami-slicing across many lines)
        act_drift = (act_claimed_sum - act_expected_sum).copy_abs()
        if act_drift > Decimal("1.00") and not any(
            f.act_id == act_id and f.finding_type == "ARITHMETIC_MISMATCH" for f in findings
        ):
            _record_finding(
                AuditFinding(
                    finding_type="ACT_ARITHMETIC_DRIFT",
                    act_id=act_id,
                    line_no=0,
                    gge_code="ACT-TOTAL",
                    overpayment_rub=max(act_claimed_sum - act_expected_sum, Decimal("0.00")),
                    detail=(
                        f"Cumulative act arithmetic drift {act_drift} RUB exceeds 1.00 RUB "
                        f"(claimed {act_claimed_sum} vs expected {act_expected_sum})"
                    ),
                    val_level="VAL-1",
                ),
                cap=act_drift,
            )

        if len(findings) == act_findings_before:
            acts_clean += 1

    # Deduplicated total overpayment: each line's combined impact is capped at its line cap
    total_overpay = Decimal("0.00")
    for key, raw_sum in per_line_overpay_raw.items():
        cap = per_line_cap.get(key)
        total_overpay += min(raw_sum, cap) if cap is not None else raw_sum

    malformed_types = {"MALFORMED_XML", "MALFORMED_KS6A", "EMPTY_PACKAGE"}
    if any(f.finding_type in malformed_types for f in findings):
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
        total_claimed_rub=total_claimed.quantize(Decimal("0.01")),
        llm_calls=0,
        elapsed_ms=elapsed,
    )
