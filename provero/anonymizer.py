"""Offline customer-side anonymizer for Russian construction estimates (.gge/XML, CSV, XLSX, JSON).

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
  relative overpayment structure. The money fields are the ones the parser reads
  (`gge_parser.MONEY_FIELDS`), and a KS-2 table's header is found the way the parser finds it, so
  an anonymized package gives the same findings with every amount scaled.
- Replaces a document's own identifiers on its root element (an estimate's object code and title,
  an act's number); a `code` deeper down is a public normative code (ГЭСН ...) and stays.
- Reads an .xlsx act or KS-6a and writes it as UTF-8 CSV with the same rows.
- NEVER writes the reverse pseudonym mapping to disk.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET  # nosec B405
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from provero.gge_parser import (
    ACT_GROSS_FIELDS,
    ACT_PRICE_FIELDS,
    ACT_QTY_FIELDS,
    ACT_SUM_FIELDS,
    ACT_TOTAL_FIELDS,
    ACT_VAT_FIELDS,
    LINE_ARITHMETIC_TOLERANCE_RUB,
    MAX_FIGURE,
    MONEY_FIELDS,
    VAT_22_FROM,
    check_xml_shape,
    decode_xml_bytes,
)
from provero.tabular_io import (
    SIGNER_LABEL,
    act_total_rows,
    is_column_number_row,
    locate_ks2_header,
    read_xlsx_sheets,
    signer_label_cell,
)

_KOPECK = Decimal("0.01")
_HALF_KOPECK = Decimal("0.005")

# XML tags and attributes that carry commercial / identifying metadata
_SENSITIVE_TAGS_PREFIX = {
    "objectname": "ОБЪЕКТ",
    "constructionname": "СТРОЙКА",
    "objectid": "OBJ",
    "objectcode": "OBJ",
    "customer": "ЗАКАЗЧИК",
    "contractor": "ПОДРЯДЧИК",
    "supplier": "ПОСТАВЩИК",
    "author": "ИСПОЛНИТЕЛЬ",
    "signedby": "ПОДПИСАНТ",
    "composefio": "ПОДПИСАНТ",
    "verifyfio": "ПОДПИСАНТ",
    "address": "АДРЕС",
    "regionname": "РЕГИОН",
    "contractnumber": "ДОГОВОР",
    "contractid": "ДОГОВОР",
    "inn": "ИНН",
    "kpp": "КПП",
}

# The Minstroy local estimate schema names the construction and the object in a plain <Name>.
_OFFICIAL_NAME_OWNERS = {"construction": "СТРОЙКА", "object": "ОБЪЕКТ"}

_SENSITIVE_ATTRS_PREFIX = {
    "objectid": "OBJ",
    "objectname": "ОБЪЕКТ",
    "actid": "АКТ",
    "refactid": "АКТ",
    "contractor": "ПОДРЯДЧИК",
    "customer": "ЗАКАЗЧИК",
    "contract": "ДОГОВОР",
}

# A document's own identifiers sit on its root element. Elsewhere `code` is a public normative code.
_ESTIMATE_ROOT_ID_ATTRS = {"code": "OBJ", "number": "OBJ", "caption": "ОБЪЕКТ", "name": "ОБЪЕКТ"}
_ACT_ROOT_ID_ATTRS = {"id": "АКТ", "number": "АКТ"}

# Money the parser reads, plus totals other exports carry; all scale by the same factor.
_MONEY_TAGS = MONEY_FIELDS | {
    "pricecurrent",
    "currentprice",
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
_RE_INN_KPP_OGRN = re.compile(r"\b(?:ИНН|КПП|ОГРН|ОГРНИП)\s*[:№#]?\s*\d{9,15}\b", re.IGNORECASE)
_RE_ORG_QUOTED = re.compile(
    r"\b(?:ООО|ОАО|ЗАО|ПАО|АО|ФГУП|МУП|ГБУ|ГКУ)\s*[«\"'][^«\"'\n]{2,80}[»\"']",
    re.IGNORECASE,
)
_RE_IP_PERSON = re.compile(
    r"\bИП\s+[А-ЯЁ][а-яё\-]+(?:\s+[А-ЯЁ][а-яё\-]+|\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.)",
)
# A person: «Сидоров С. С.», «С.С. Сидоров», «Иванов Иван Иванович». Work names and rate codes
# hold no initials or patronymics, so the findings stay the same.
_RE_PERSON = re.compile(
    r"\b[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+[А-ЯЁ]\.\s?[А-ЯЁ]\.(?![А-Яа-яЁё])"
    r"|\b[А-ЯЁ]\.\s?[А-ЯЁ]\.\s?[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
    r"|\b[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+(?:ович|евич|ич|овна|евна|ична|инична)\b"
)
# A name after a position, «Прораб Кузнецов Олег»: the position stays, the name is coded.
_RE_POSITION_NAME = re.compile(
    r"((?i:\b(?:прораб|мастер|инженер|начальник|директор|представитель|руководитель|технадзор)\w*)"
    r"(?:\s+(?i:участка|объекта|проекта|технадзора|строительного\s+контроля|заказчика|подрядчика))?\s+)"
    r"([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?(?:\s+[А-ЯЁ][а-яё]+)?)"
)
# An INN without its label: ten or twelve digits that pass the FNS control digits.
_RE_DIGITS_10_12 = re.compile(r"(?<!\d)(?:\d{12}|\d{10})(?!\d)")
# An address: two parts or more in a row, «г. Москва, ул. Ленина, д. 5».
_ADDRESS_PART = r"\b(?:г|ул|д|корп|стр|пр-т|просп|пер|наб|ш|мкр|обл|р-н|пос|кв|оф)\.\s*[А-ЯЁA-Z0-9][\w\-/]*(?:\s+[А-ЯЁ][\w\-]*)*"
_RE_ADDRESS = re.compile(rf"{_ADDRESS_PART}(?:\s*,\s*{_ADDRESS_PART})+")
# A contract number after «договор … №»; the word and the date stay (dates are shifted apart).
_RE_CONTRACT_NO = re.compile(r"((?i:договор)\w*[^№\n]{0,40}№\s*)([0-9A-Za-zА-Яа-яЁё][\w/.\-]*)")


def _is_inn(digits: str) -> bool:
    """The FNS control digits of an INN: 10 digits for an organization, 12 for a person."""
    d = [int(ch) for ch in digits]

    def check(weights: tuple[int, ...]) -> int:
        return sum(x * w for x, w in zip(d, weights, strict=False)) % 11 % 10

    if len(d) == 10:
        return check((2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[9]
    return (
        len(d) == 12
        and check((7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[10]
        and check((3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[11]
    )


# Under a «Сдал» / «Принял» label the captions stay; every position and name in the row is coded.
_SIGNER_CAPTIONS = ("(", "м.п", "м. п")
_RE_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_RE_RU_DATE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")


@dataclass(frozen=True)
class AnonymizeStats:
    files_processed: int
    pseudonyms_issued: int
    dates_shifted: int
    prices_scaled: int
    pii_patterns_scrubbed: int


def _same_vat_side(original: date, shifted: date) -> date:
    """A shifted date stays on its side of 1 January 2026, so the VAT rate of the act cannot change."""
    if original >= VAT_22_FROM > shifted:
        return VAT_22_FROM
    if original < VAT_22_FROM <= shifted:
        return VAT_22_FROM - timedelta(days=1)
    return shifted


# The heading of the unified KS-2 form: a label, then the value in the cells to its right.
_FORM_PARTIES = {
    "инвестор": "ОРГ",
    "заказчик": "ОРГ",
    "заказчик (генподрядчик)": "ОРГ",
    "подрядчик": "ОРГ",
    "подрядчик (субподрядчик)": "ОРГ",
    "стройка": "СТРОЙКА",
    "объект": "ОБЪЕКТ",
}
# Labels that sit in the same rows and are not values: the form's own captions.
_FORM_CAPTIONS = ("по окпо", "форма по окуд", "код", "вид деятельности по окдп")


def _form_party_cells(rows: list[list[str]]) -> dict[tuple[int, int], str]:
    """Cells of the heading that name a party, a construction or an object, with the code prefix."""
    cells: dict[tuple[int, int], str] = {}
    for r, row in enumerate(rows):
        normed = [" ".join(cell.lower().split()) for cell in row]
        first = next((c for c, cell in enumerate(normed) if cell), None)
        if first is None or normed[first] not in _FORM_PARTIES:
            continue
        for c in range(first + 1, len(row)):
            if normed[c] and not normed[c].startswith(_FORM_CAPTIONS):
                cells[(r, c)] = _FORM_PARTIES[normed[first]]
    return cells


def _contract_number_cells(rows: list[list[str]]) -> set[tuple[int, int]]:
    """The contract number in the heading: right of «номер» in the row of «Договор подряда (контракт)»."""
    cells: set[tuple[int, int]] = set()
    for r, row in enumerate(rows):
        normed = [" ".join(cell.lower().split()) for cell in row]
        if not any(cell.startswith("договор") for cell in normed) or "номер" not in normed:
            continue
        right = next((c for c in range(normed.index("номер") + 1, len(row)) if normed[c]), None)
        if right is not None:
            cells.add((r, right))
    return cells


def _heading_money_rows(rows: list[list[str]]) -> set[int]:
    """Rows of the heading that state money: «Сметная (договорная) стоимость …». An amount left as it
    was would give away the coefficient the prices were multiplied by."""
    return {
        r
        for r, row in enumerate(rows)
        if any(" ".join(cell.lower().split()).startswith("сметная (договорная) стоимость") for cell in row)
    }


def _form_cells(rows: list[list[str]], label: str) -> set[tuple[int, int]]:
    """Where the unified KS-2 form writes a value under its label («Номер документа», «Дата составления»)."""
    for r, row in enumerate(rows):
        labels = [" ".join(cell.lower().split()) for cell in row]
        if label not in labels:
            continue
        c = labels.index(label)
        for below in range(r + 1, min(r + 4, len(rows))):
            if c < len(rows[below]) and rows[below][c].strip():
                return {(below, c)}
    return set()


_EXCEL_DAY = re.compile(r"^(\d{5})(?:\.0+)?$")
_EXCEL_EPOCH = date(1899, 12, 30)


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
                shifted = _same_vat_side(dt, dt + timedelta(days=self._shift_days))
                self.dates_shifted += 1
                return shifted.isoformat()
            except ValueError:
                return match.group(0)

        def _repl_ru(match: re.Match[str]) -> str:
            try:
                dt = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
                shifted = _same_vat_side(dt, dt + timedelta(days=self._shift_days))
                self.dates_shifted += 1
                return shifted.strftime("%d.%m.%Y")
            except ValueError:
                return match.group(0)

        out = _RE_ISO_DATE.sub(_repl_iso, text)
        out = _RE_RU_DATE.sub(_repl_ru, out)
        return out

    def _shift_excel_day(self, cell: str) -> str:
        """A date Excel keeps as a day number (46053 is 31.01.2026) is shifted like a written one."""
        match = _EXCEL_DAY.match(cell.strip())
        if match is None or self._shift_days == 0:
            return self.scrub_free_text(cell)
        day = _EXCEL_EPOCH + timedelta(days=int(match.group(1)))
        shifted = _same_vat_side(day, day + timedelta(days=self._shift_days))
        self.dates_shifted += 1
        return str((shifted - _EXCEL_EPOCH).days)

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
            (_RE_PERSON, "ФИО"),
            (_RE_ADDRESS, "АДРЕС"),
        ]
        for pattern, prefix in replacements:

            def _make_sub(pfx: str):
                def _sub(match: re.Match[str]) -> str:
                    self.pii_patterns_scrubbed += 1
                    return self._code_for(pfx, match.group(0))

                return _sub

            out = pattern.sub(_make_sub(prefix), out)

        def _keep_label(prefix: str):
            def _sub(match: re.Match[str]) -> str:
                self.pii_patterns_scrubbed += 1
                return match.group(1) + self._code_for(prefix, match.group(2))

            return _sub

        out = _RE_POSITION_NAME.sub(_keep_label("ФИО"), out)
        out = _RE_CONTRACT_NO.sub(_keep_label("ДОГОВОР"), out)

        def _inn(match: re.Match[str]) -> str:
            if not _is_inn(match.group(0)):
                return match.group(0)
            self.pii_patterns_scrubbed += 1
            return self._code_for("РЕКВИЗИТ", match.group(0))

        return _RE_DIGITS_10_12.sub(_inn, out)

    @staticmethod
    def _number(raw: str | None) -> Decimal | None:
        """'3 250,00' -> Decimal('3250.00'); None for text that is not a finite number."""
        if raw is None:
            return None
        cleaned = raw.strip().replace("\xa0", "").replace(" ", "").replace(",", ".")
        try:
            val = Decimal(cleaned) if cleaned else None
        except InvalidOperation:
            return None
        # A figure the parser refuses (MAX_FIGURE) is no amount to scale, and scaling it could overflow.
        return val if val is not None and val.is_finite() and val.copy_abs() < MAX_FIGURE else None

    def _scale_money_str(self, raw: str) -> str:
        if self._price_scale == Decimal("1"):
            return raw
        val = self._number(raw)
        if val is None:
            # Non-numeric cells stay verbatim during anonymization.
            return raw
        scaled = (val * self._price_scale).quantize(_KOPECK, rounding=ROUND_HALF_UP)
        self.prices_scaled += 1
        return format(scaled, "f")

    def _scale_line(self, qty_raw: str, price_raw: str, total_raw: str) -> tuple[str, str] | None:
        """Scale a line's price and total so that its arithmetic check gives the same answer.

        Rounding the price and the total separately can open a gap of several kopecks between the
        total and quantity x price, a false ARITHMETIC_MISMATCH. The total is built instead from the
        scaled price, the way the parser computes the expected total, plus the line's own residue:
        kept as is while within the tolerance, scaled (and kept above it) when it is a finding.
        """
        qty, price, total = self._number(qty_raw), self._number(price_raw), self._number(total_raw)
        if self._price_scale == Decimal("1") or qty is None or price is None or total is None:
            return None
        residue = total - (qty * price).quantize(_KOPECK)
        if residue.copy_abs() > LINE_ARITHMETIC_TOLERANCE_RUB:
            scaled_residue = (residue * self._price_scale).quantize(_KOPECK, rounding=ROUND_HALF_UP)
            floor = LINE_ARITHMETIC_TOLERANCE_RUB + _KOPECK
            residue = scaled_residue if scaled_residue.copy_abs() >= floor else floor.copy_sign(residue)
        new_price = (price * self._price_scale).quantize(_KOPECK, rounding=ROUND_HALF_UP)
        new_total = (qty * new_price).quantize(_KOPECK) + residue
        self.prices_scaled += 2
        return format(new_price, "f"), format(new_total, "f")

    def _scale_act_totals(
        self,
        lines: tuple[Decimal, Decimal, int],
        printed_sum: Decimal | None,
        vat: tuple[Decimal, Decimal] | None,
        printed_gross: Decimal | None,
    ) -> tuple[Decimal | None, Decimal | None]:
        """«Итого» and «Всего по акту» for the scaled lines, so the act-total check gives the same answer.

        `lines` is the sum of the act's line totals before and after scaling and the line count.
        Each total keeps its gap to what it sums: within rounding as it was, a larger gap (a finding)
        scaled with the lines and kept above the allowance, the way _scale_line keeps a line's gap.
        """
        line_sum, line_sum_s, n = lines
        ratio = line_sum_s / line_sum if line_sum else self._price_scale

        def gap(value: Decimal, allowance: Decimal) -> Decimal:
            if value.copy_abs() <= allowance:
                return value
            scaled = (value * ratio).quantize(_KOPECK, rounding=ROUND_HALF_UP)
            floor = allowance + _KOPECK
            return scaled if scaled.copy_abs() >= floor else floor.copy_sign(value)

        sum_s = None
        if printed_sum is not None:
            sum_s = line_sum_s + gap(
                printed_sum - line_sum, max(LINE_ARITHMETIC_TOLERANCE_RUB, _HALF_KOPECK * n)
            )
        gross_s = None
        if printed_gross is not None:
            base, base_s = (
                (printed_sum, sum_s)
                if printed_sum is not None and sum_s is not None
                else (line_sum, line_sum_s)
            )
            if vat is not None:
                gross_s = base_s + vat[1] + gap(printed_gross - base - vat[0], LINE_ARITHMETIC_TOLERANCE_RUB)
            else:  # no VAT row: the gap is nothing or the VAT at the act's rate, which scales with the lines
                gross_s = base_s + gap(printed_gross - base, LINE_ARITHMETIC_TOLERANCE_RUB)
        return sum_s, gross_s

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
        # Size cap and full-payload DOCTYPE/ENTITY rejection are enforced above.
        try:
            root = ET.fromstring(xml_text)  # nosec B314
        except ET.ParseError as exc:
            raise ValueError(f"Malformed XML: {exc}") from exc
        # The same element and nesting limits as the checker: the copy is written back recursively.
        check_xml_shape(root)

        root_low = self._local_name(root.tag)
        is_act = root_low.startswith("ks2") or any(k.lower() in {"actid", "refactid"} for k in root.attrib)
        root_ids = _ACT_ROOT_ID_ATTRS if is_act else _ESTIMATE_ROOT_ID_ATTRS

        parents = {child: parent for parent in root.iter() for child in parent}
        # An act's «Итого» and «Всего по акту» are rebuilt from its scaled lines after the loop.
        act_keys = {k.lower(): k for k in root.attrib} if is_act else {}
        sum_key, gross_key, vat_key = (
            next((act_keys[n.lower()] for n in names if n.lower() in act_keys), None)
            for names in (ACT_SUM_FIELDS, ACT_GROSS_FIELDS, ACT_VAT_FIELDS)
        )
        totals_before = {k: self._number(root.attrib[k]) for k in (sum_key, gross_key, vat_key) if k}
        line_sum, line_sum_s, n_lines = Decimal("0"), Decimal("0"), 0
        for elem in root.iter():
            tag_low = self._local_name(elem.tag)
            owner = self._local_name(parents[elem].tag) if elem in parents else ""

            # An act line carrying quantity, price and total keeps its arithmetic (see _scale_line).
            line_keys = {k.lower(): k for k in elem.attrib}
            qty_key, price_key, total_key = (
                next((line_keys[n.lower()] for n in names if n.lower() in line_keys), None)
                for names in (ACT_QTY_FIELDS, ACT_PRICE_FIELDS, ACT_TOTAL_FIELDS)
            )
            done: set[str] = set()
            if is_act and qty_key and price_key and total_key:
                scaled = self._scale_line(
                    elem.attrib[qty_key], elem.attrib[price_key], elem.attrib[total_key]
                )
                if scaled is not None:
                    line_sum += self._number(elem.attrib[total_key]) or Decimal("0")
                    line_sum_s += Decimal(scaled[1])
                    n_lines += 1
                    elem.attrib[price_key], elem.attrib[total_key] = scaled
                    done = {price_key, total_key}
            if elem is root:
                done |= {k for k in (sum_key, gross_key) if k}

            # Anonymize sensitive attributes (preserving actId <-> refActId & objectId consistency)
            for attr_key, attr_val in list(elem.attrib.items()):
                attr_low = attr_key.lower()
                if attr_key in done:
                    continue
                if elem is root and attr_low in root_ids:
                    elem.attrib[attr_key] = self._code_for(root_ids[attr_low], attr_val)
                elif attr_low in _SENSITIVE_ATTRS_PREFIX:
                    elem.attrib[attr_key] = self._code_for(_SENSITIVE_ATTRS_PREFIX[attr_low], attr_val)
                elif attr_low in _MONEY_TAGS:
                    elem.attrib[attr_key] = self._scale_money_str(attr_val)
                else:
                    elem.attrib[attr_key] = self.scrub_free_text(attr_val)

            # Anonymize element text
            if elem.text and elem.text.strip():
                if tag_low in _SENSITIVE_TAGS_PREFIX:
                    elem.text = self._code_for(_SENSITIVE_TAGS_PREFIX[tag_low], elem.text)
                elif tag_low == "name" and owner in _OFFICIAL_NAME_OWNERS:
                    elem.text = self._code_for(_OFFICIAL_NAME_OWNERS[owner], elem.text)
                elif tag_low in _MONEY_TAGS:
                    elem.text = self._scale_money_str(elem.text)
                else:
                    elem.text = self.scrub_free_text(elem.text)

        if self._price_scale != Decimal("1") and (sum_key or gross_key):
            vat_before = totals_before.get(vat_key) if vat_key else None
            vat_after = self._number(root.attrib[vat_key]) if vat_key else None
            sum_s, gross_s = self._scale_act_totals(
                (line_sum, line_sum_s, n_lines),
                totals_before.get(sum_key) if sum_key else None,
                (vat_before, vat_after) if vat_before is not None and vat_after is not None else None,
                totals_before.get(gross_key) if gross_key else None,
            )
            for key, value in ((sum_key, sum_s), (gross_key, gross_s)):
                if key and value is not None:
                    root.attrib[key] = format(value, "f")
                    self.prices_scaled += 1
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
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        return self._rows_to_csv(self.anonymize_rows(rows), delim)

    def anonymize_xlsx_bytes(self, raw_bytes: bytes) -> str:
        """Anonymize the visible worksheet the parser reads (the one with a KS-2 table, else the first:
        a KS-6a) into UTF-8 CSV (`;`). Hidden sheets, rows and columns do not leave the customer."""
        sheets = read_xlsx_sheets(raw_bytes)
        act = next((rows for rows in sheets if len(rows) >= 2 and locate_ks2_header(rows) is not None), None)
        return self._rows_to_csv(self.anonymize_rows(act or (sheets[0] if sheets else [])), ";")

    @staticmethod
    def _rows_to_csv(rows: list[list[str]], delim: str) -> str:
        out_buf = io.StringIO()
        csv.writer(out_buf, delimiter=delim, lineterminator="\n").writerows(rows)
        return out_buf.getvalue()

    def anonymize_rows(self, rows: list[list[str]]) -> list[list[str]]:
        """Anonymize table rows. A KS-2 header is found as the parser finds it, below any title rows;
        a table without one (a KS-6a ledger) takes its header from the first row."""
        if not rows:
            return []
        located = locate_ks2_header(rows)
        line_cols: tuple[int, int, int] | None = None
        totals: dict[str, int] = {}
        code_col: int | None = None
        if located is None:
            head_idx, money_cols, act_cols = 0, set(), set()
        else:
            head_idx, col_map = located
            totals, code_col = act_total_rows(rows, head_idx, col_map), col_map["code"]
            money_cols = {col_map[k] for k in ("price", "total") if col_map[k] is not None}
            act_cols = {col_map["ref_act"]} if col_map["ref_act"] is not None else set()
            qty_col, price_col, total_col = col_map["qty"], col_map["price"], col_map["total"]
            if qty_col is not None and price_col is not None and total_col is not None:
                line_cols = (qty_col, price_col, total_col)
        headers = [h.strip().lower() for h in rows[head_idx]]
        act_number_cells = _form_cells(rows[:head_idx], "номер документа")
        date_cells = _form_cells(rows[:head_idx], "дата составления")
        party_cells = _form_party_cells(rows[:head_idx])
        contract_cells = _contract_number_cells(rows[:head_idx])
        money_rows = _heading_money_rows(rows[:head_idx])
        out = [
            [
                self._code_for(party_cells[(r, c)], cell)
                if (r, c) in party_cells
                else self._code_for("АКТ", cell)
                if (r, c) in act_number_cells
                else self._code_for("ДОГОВОР", cell)
                if (r, c) in contract_cells
                else self._shift_excel_day(cell)
                if (r, c) in date_cells
                else self._scale_money_str(cell)
                if r in money_rows and self._number(cell) is not None
                else self.scrub_free_text(cell)
                for c, cell in enumerate(row)
            ]
            for r, row in enumerate(rows[:head_idx])
        ]
        out.append(list(rows[head_idx]))
        line_sum, line_sum_s, n_lines = Decimal("0"), Decimal("0"), 0
        for row in rows[head_idx + 1 :]:
            signer = self._signer_row(row)
            if signer is not None:
                out.append(signer)
                continue
            if is_column_number_row(row):
                # «1 2 3 … 8» under the unified form's header is layout, not a work line to scale.
                out.append(list(row))
                continue
            new_row: list[str] = []
            scaled_line: dict[int, str] = {}
            if line_cols is not None and max(line_cols) < len(row):
                q, pr, tot = line_cols
                scaled = self._scale_line(row[q], row[pr], row[tot])
                if scaled is not None:
                    scaled_line = {pr: scaled[0], tot: scaled[1]}
                    code = (
                        row[code_col].strip().lower() if code_col is not None and code_col < len(row) else ""
                    )
                    if code and not code.startswith(("итого", "всего", "ндс")):  # a work line to the parser
                        line_sum += self._number(row[tot]) or Decimal("0")
                        line_sum_s += Decimal(scaled[1])
                        n_lines += 1
            for idx, cell in enumerate(row):
                if idx in scaled_line:
                    new_row.append(scaled_line[idx])
                    continue
                hdr = headers[idx] if idx < len(headers) else ""
                if line_cols is not None and idx == line_cols[0]:
                    new_row.append(cell)  # a quantity: no name or number to hide, nothing to scale
                elif idx in act_cols or (
                    located is None and any(tok in hdr for tok in _CSV_ACT_HEADER_TOKENS)
                ):
                    new_row.append(self._code_for("АКТ", cell))
                elif idx in money_cols or (
                    located is None and any(tok in hdr for tok in _CSV_MONEY_HEADER_TOKENS)
                ):
                    new_row.append(self._scale_money_str(cell))
                elif any(tok in hdr for tok in _CSV_ID_HEADER_TOKENS):
                    new_row.append(self._code_for("ОРГ", cell))
                else:
                    new_row.append(self.scrub_free_text(cell))
            out.append(new_row)
        if (
            line_cols is not None
            and self._price_scale != Decimal("1")
            and ("sum" in totals or "gross" in totals)
        ):
            tot = line_cols[2]
            amount = {kind: self._number(rows[i][tot]) for kind, i in totals.items()}
            vat_s = self._number(out[totals["vat"]][tot]) if "vat" in totals else None
            vat = amount.get("vat")
            sum_s, gross_s = self._scale_act_totals(
                (line_sum, line_sum_s, n_lines),
                amount.get("sum"),
                (vat, vat_s) if vat is not None and vat_s is not None else None,
                amount.get("gross"),
            )
            for kind, value in (("sum", sum_s), ("gross", gross_s)):
                if kind in totals and value is not None:
                    out[totals[kind]][tot] = format(value, "f")
        return out

    def _signer_row(self, row: list[str]) -> list[str] | None:
        """A «Сдал» / «Принял» row with every position and name coded, or None for another row."""
        first = signer_label_cell(row)
        head = SIGNER_LABEL.match(row[first].strip()) if first is not None else None
        if first is None or head is None:
            return None
        out = list(row)
        label = row[first].strip()
        if label[head.end() :].strip():  # «Сдал: прораб Сидоров С. С.» in one cell
            out[first] = (
                label[: head.end()].rstrip() + " " + self._code_for("ПОДПИСАНТ", label[head.end() :].strip())
            )
        for c in range(first + 1, len(row)):
            cell = row[c].strip()
            if cell and not cell.lower().startswith(_SIGNER_CAPTIONS):
                out[c] = self._code_for("ПОДПИСАНТ", cell)
        return out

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
            self.anonymize_xml_str(decode_xml_bytes(gge_path.read_bytes(), gge_path.name)),
            encoding="utf-8",
        )
        files_done += 1

        # 2. KS-2 acts (.xml / .csv / .tsv)
        for p in ks2_paths:
            suffix = p.suffix.lower()
            out_path = out_dir / f"anon_{p.name}"
            if suffix in {".csv", ".tsv"}:
                out_path.write_text(self.anonymize_csv_bytes(p.read_bytes()), encoding="utf-8")
            elif suffix == ".xlsx":
                out_path = out_dir / f"anon_{p.stem}.csv"
                out_path.write_text(self.anonymize_xlsx_bytes(p.read_bytes()), encoding="utf-8")
            elif suffix == ".xml":
                out_path.write_text(
                    self.anonymize_xml_str(decode_xml_bytes(p.read_bytes(), p.name)),
                    encoding="utf-8",
                )
            else:
                raise ValueError(
                    f"Unsupported KS-2 anonymization format {p.suffix!r} (supported: .xml, .csv, .tsv, .xlsx)"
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
            elif suffix == ".xlsx":
                out_path = out_dir / f"anon_{ks6a_path.stem}.csv"
                out_path.write_text(self.anonymize_xlsx_bytes(ks6a_path.read_bytes()), encoding="utf-8")
            else:
                raise ValueError(
                    f"Unsupported KS-6a anonymization format {ks6a_path.suffix!r} (supported: .json, .csv, .tsv, .xlsx)"
                )
            files_done += 1

        return AnonymizeStats(
            files_processed=files_done,
            pseudonyms_issued=len(self._codes),
            dates_shifted=self.dates_shifted,
            prices_scaled=self.prices_scaled,
            pii_patterns_scrubbed=self.pii_patterns_scrubbed,
        )
