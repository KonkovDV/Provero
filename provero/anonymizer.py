"""Offline customer-side anonymizer for Russian construction estimates (.gge/XML, CSV, JSON).

Inspired by KonkovDV/SynAPS-ProgramPlan (`scripts/anonymize_program.py`).
Designed so a developer, technical customer, or 214-FZ bank can run anonymization LOCALLY
on their own workstation BEFORE sharing any archive for a 48-hour Shadow Audit:

- Replaces company names, addresses, object titles, contract numbers, and signer names with
  deterministic codes (`ОБЪЕКТ-0001`, `ОРГ-0001`, `АКТ-0001`) while keeping `actId <-> refActId`
  and `objectId` referential integrity 100% intact across all files in a package.
- Scrubs Russian PII/corporate identifiers in free text (10/12-digit INN, 9-digit KPP,
  13-digit OGRN, 20-digit bank accounts, ООО/АО/ПАО/ИП names, phones, emails).
- Optionally shifts ISO (`YYYY-MM-DD`) and Russian (`DD.MM.YYYY`) dates by `--shift-days`.
- Optionally scales all unit prices and line totals by a constant `--price-scale` factor
  (Decimal > 0), hiding commercial rates while preserving exact VAT %, indices, and
  relative overpayment structure.
- NEVER writes the reverse pseudonym mapping to disk.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

_KOPECK = Decimal("0.01")

# XML tags and attributes that carry commercial / identifying metadata
_SENSITIVE_TAGS_PREFIX = {
    "objectname": "ОБЪЕКТ",
    "constructionname": "СТРОЙКА",
    "objectid": "OBJ",
    "customer": "ЗАКАЗЧИК",
    "contractor": "ПОДРЯДЧИК",
    "supplier": "ПОСТАВЩИК",
    "author": "ИСПОЛНИТЕЛЬ",
    "signedby": "ПОДПИСАНТ",
    "address": "АДРЕС",
    "regionname": "РЕГИОН",
    "contractnumber": "ДОГОВОР",
    "contractid": "ДОГОВОР",
    "inn": "ИНН",
    "kpp": "КПП",
}

_SENSITIVE_ATTRS_PREFIX = {
    "objectid": "OBJ",
    "objectname": "ОБЪЕКТ",
    "actid": "АКТ",
    "refactid": "АКТ",
    "contractor": "ПОДРЯДЧИК",
    "customer": "ЗАКАЗЧИК",
    "contract": "ДОГОВОР",
}

# XML tags carrying monetary prices/totals that scale uniformly when price_scale != 1
_MONEY_TAGS = {
    "unitprice",
    "price",
    "baseprice",
    "pricecurrent",
    "currentprice",
    "cost",
    "total",
    "linetotal",
    "amount",
    "vatamount",
    "totalwithvat",
}

_CSV_MONEY_HEADER_TOKENS = ("цена", "стоимость", "сумма", "итого", "price", "cost", "amount", "total")
_CSV_ID_HEADER_TOKENS = ("объект", "подрядчик", "заказчик", "договор", "инн", "кпп", "contractor", "customer")
_CSV_ACT_HEADER_TOKENS = ("акт", "номер акта", "act_id", "actid", "ref_act", "refactid")

# Free-text PII patterns (preserving public normative codes like ГЭСН/ФЕР/ТЕР/ФСБЦ)
_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_RE_PHONE = re.compile(r"(?:\+7|8)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}")
_RE_BANK_ACC = re.compile(r"\b(?:407|408|301)\d{17}\b")
_RE_INN_KPP_OGRN = re.compile(
    r"\b(?:ИНН|КПП|ОГРН|ОГРНИП)\s*[:№#]?\s*\d{9,15}\b", re.IGNORECASE
)
_RE_ORG_QUOTED = re.compile(
    r"\b(?:ООО|ОАО|ЗАО|ПАО|АО|ФГУП|МУП|ГБУ|ГКУ)\s*[«\"'][^«\"'\n]{2,80}[»\"']",
    re.IGNORECASE,
)
_RE_IP_PERSON = re.compile(
    r"\bИП\s+[А-ЯЁ][а-яё\-]+(?:\s+[А-ЯЁ][а-яё\-]+|\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.)",
)
_RE_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_RE_RU_DATE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")


@dataclass(frozen=True)
class AnonymizeStats:
    files_processed: int
    pseudonyms_issued: int
    dates_shifted: int
    prices_scaled: int
    pii_patterns_scrubbed: int


class ConstructionAnonymizer:
    """Deterministic, zero-mapping-on-disk anonymizer for construction audit packages."""

    def __init__(
        self,
        *,
        shift_days: int = 0,
        price_scale: Decimal = Decimal("1"),
        salt: str = "",
    ) -> None:
        if not price_scale.is_finite() or price_scale <= Decimal("0"):
            raise ValueError("price_scale must be a finite Decimal > 0")
        self._shift_days = shift_days
        self._price_scale = price_scale
        self._salt = salt
        self._codes: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}
        self.dates_shifted = 0
        self.prices_scaled = 0
        self.pii_patterns_scrubbed = 0

    def _code_for(self, prefix: str, original: str) -> str:
        clean = original.strip()
        if not clean:
            return original
        key = (prefix, clean)
        if key not in self._codes:
            if self._salt:
                digest = hashlib.sha256(f"{self._salt}:{prefix}:{clean}".encode()).hexdigest()[:6].upper()
                self._codes[key] = f"{prefix}-{digest}"
            else:
                seq = self._counters.get(prefix, 0) + 1
                self._counters[prefix] = seq
                self._codes[key] = f"{prefix}-{seq:04d}"
        return self._codes[key]

    def _shift_dates_in_text(self, text: str) -> str:
        if self._shift_days == 0 or not text:
            return text

        def _repl_iso(match: re.Match[str]) -> str:
            try:
                dt = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                shifted = dt + timedelta(days=self._shift_days)
                self.dates_shifted += 1
                return shifted.isoformat()
            except ValueError:
                return match.group(0)

        def _repl_ru(match: re.Match[str]) -> str:
            try:
                dt = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
                shifted = dt + timedelta(days=self._shift_days)
                self.dates_shifted += 1
                return shifted.strftime("%d.%m.%Y")
            except ValueError:
                return match.group(0)

        out = _RE_ISO_DATE.sub(_repl_iso, text)
        out = _RE_RU_DATE.sub(_repl_ru, out)
        return out

    def scrub_free_text(self, text: str) -> str:
        if not text:
            return text
        out = self._shift_dates_in_text(text)
        replacements = [
            (_RE_EMAIL, "EMAIL"),
            (_RE_PHONE, "ТЕЛ"),
            (_RE_BANK_ACC, "СЧЕТ"),
            (_RE_INN_KPP_OGRN, "РЕКВИЗИТ"),
            (_RE_ORG_QUOTED, "ОРГ"),
            (_RE_IP_PERSON, "ИП"),
        ]
        for pattern, prefix in replacements:
            def _make_sub(pfx: str):
                def _sub(match: re.Match[str]) -> str:
                    self.pii_patterns_scrubbed += 1
                    return self._code_for(pfx, match.group(0))
                return _sub
            out = pattern.sub(_make_sub(prefix), out)
        return out

    def _scale_money_str(self, raw: str) -> str:
        if self._price_scale == Decimal("1"):
            return raw
        cleaned = raw.strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
        if not cleaned:
            return raw
        try:
            val = Decimal(cleaned)
        except Exception:  # nosec B110 - non-numeric cells stay verbatim during anonymization
            return raw
        if not val.is_finite():
            return raw
        scaled = (val * self._price_scale).quantize(_KOPECK, rounding=ROUND_HALF_UP)
        self.prices_scaled += 1
        return format(scaled, "f")

    @staticmethod
    def _local_name(tag: str) -> str:
        if "}" in tag:
            return tag.rsplit("}", 1)[1].lower()
        return tag.lower()

    def anonymize_xml_str(self, xml_text: str) -> str:
        """Anonymize a .gge, Grand-Smeta, or KS-2 XML document while preserving math & structure."""
        if len(xml_text.encode("utf-8")) > 10 * 1024 * 1024:
            raise ValueError("XML payload exceeds 10 MiB safety limit")
        if "<!DOCTYPE" in xml_text.upper() or "<!ENTITY" in xml_text.upper():
            raise ValueError("Unsafe XML DOCTYPE/ENTITY declarations are rejected")
        root = ET.fromstring(xml_text)  # nosec B314 - size cap & full-payload DOCTYPE/ENTITY rejection enforced above

        for elem in root.iter():
            tag_low = self._local_name(elem.tag)

            # Anonymize sensitive attributes (preserving actId <-> refActId & objectId consistency)
            for attr_key, attr_val in list(elem.attrib.items()):
                attr_low = attr_key.lower()
                if attr_low in _SENSITIVE_ATTRS_PREFIX:
                    elem.attrib[attr_key] = self._code_for(_SENSITIVE_ATTRS_PREFIX[attr_low], attr_val)
                elif attr_low in _MONEY_TAGS:
                    elem.attrib[attr_key] = self._scale_money_str(attr_val)
                else:
                    elem.attrib[attr_key] = self.scrub_free_text(attr_val)

            # Anonymize element text
            if elem.text and elem.text.strip():
                if tag_low in _SENSITIVE_TAGS_PREFIX:
                    elem.text = self._code_for(_SENSITIVE_TAGS_PREFIX[tag_low], elem.text)
                elif tag_low in _MONEY_TAGS:
                    elem.text = self._scale_money_str(elem.text)
                else:
                    elem.text = self.scrub_free_text(elem.text)

        return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"

    def anonymize_csv_bytes(self, raw_bytes: bytes) -> str:
        """Anonymize a UTF-8 or cp1251 CSV/TSV 1C export into clean UTF-8 CSV."""
        text: str | None = None
        for enc in ("utf-8-sig", "utf-8", "cp1251"):
            try:
                text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("Unable to decode CSV in UTF-8 or cp1251")

        first_line = text.splitlines()[0] if text.splitlines() else ""
        delim = ";" if first_line.count(";") >= first_line.count(",") else ","
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        rows = list(reader)
        if not rows:
            return ""

        headers = [h.strip().lower() for h in rows[0]]
        out_buf = io.StringIO()
        writer = csv.writer(out_buf, delimiter=delim, lineterminator="\n")
        writer.writerow(rows[0])

        for row in rows[1:]:
            new_row: list[str] = []
            for idx, cell in enumerate(row):
                hdr = headers[idx] if idx < len(headers) else ""
                if any(tok in hdr for tok in _CSV_ACT_HEADER_TOKENS):
                    new_row.append(self._code_for("АКТ", cell))
                elif any(tok in hdr for tok in _CSV_ID_HEADER_TOKENS):
                    new_row.append(self._code_for("ОРГ", cell))
                elif any(tok in hdr for tok in _CSV_MONEY_HEADER_TOKENS):
                    new_row.append(self._scale_money_str(cell))
                else:
                    new_row.append(self.scrub_free_text(cell))
            writer.writerow(new_row)
        return out_buf.getvalue()

    def anonymize_ks6a_json_str(self, json_text: str) -> str:
        """Anonymize KS-6a cumulative JSON (preserving normative estimate codes and quantities)."""
        data: Any = json.loads(json_text)
        if not isinstance(data, dict):
            raise ValueError("KS-6a JSON must be a flat mapping of estimate code -> quantity")
        # Estimate codes (e.g. ГЭСН06-01-001-01) and cumulative quantities are public norms/numbers;
        # only scrub embedded PII if a non-standard key contains organization/person identifiers.
        cleaned = {self.scrub_free_text(str(k)): v for k, v in data.items()}
        return json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n"

    def anonymize_package(
        self,
        *,
        gge_path: Path,
        ks2_paths: list[Path],
        out_dir: Path,
        ks6a_path: Path | None = None,
    ) -> AnonymizeStats:
        """Anonymize an entire estimate + KS-2 + optional KS-6a package into `out_dir`."""
        out_dir.mkdir(parents=True, exist_ok=True)
        files_done = 0

        # 1. Estimate XML (.gge / Grand-Smeta)
        gge_out = out_dir / f"anon_{gge_path.name}"
        gge_out.write_text(
            self.anonymize_xml_str(gge_path.read_text(encoding="utf-8")),
            encoding="utf-8",
        )
        files_done += 1

        # 2. KS-2 acts (.xml / .csv / .tsv)
        for p in ks2_paths:
            suffix = p.suffix.lower()
            out_path = out_dir / f"anon_{p.name}"
            if suffix in {".csv", ".tsv"}:
                out_path.write_text(self.anonymize_csv_bytes(p.read_bytes()), encoding="utf-8")
            elif suffix == ".xml":
                out_path.write_text(
                    self.anonymize_xml_str(p.read_text(encoding="utf-8")),
                    encoding="utf-8",
                )
            else:
                raise ValueError(
                    f"Unsupported KS-2 anonymization format {p.suffix!r} (supported: .xml, .csv, .tsv)"
                )
            files_done += 1

        # 3. Optional KS-6a cumulative ledger (.json / .csv / .tsv)
        if ks6a_path is not None:
            suffix = ks6a_path.suffix.lower()
            out_path = out_dir / f"anon_{ks6a_path.name}"
            if suffix == ".json":
                out_path.write_text(
                    self.anonymize_ks6a_json_str(ks6a_path.read_text(encoding="utf-8")),
                    encoding="utf-8",
                )
            elif suffix in {".csv", ".tsv"}:
                out_path.write_text(
                    self.anonymize_csv_bytes(ks6a_path.read_bytes()),
                    encoding="utf-8",
                )
            else:
                raise ValueError(
                    f"Unsupported KS-6a anonymization format {ks6a_path.suffix!r} (supported: .json, .csv, .tsv)"
                )
            files_done += 1

        return AnonymizeStats(
            files_processed=files_done,
            pseudonyms_issued=len(self._codes),
            dates_shifted=self.dates_shifted,
            prices_scaled=self.prices_scaled,
            pii_patterns_scrubbed=self.pii_patterns_scrubbed,
        )
