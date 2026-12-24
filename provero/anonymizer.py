"""Offline customer-side anonymizer for Russian construction packages: estimate, KS-2 acts, KS-6a journal.

Inspired by KonkovDV/SynAPS-ProgramPlan (`scripts/anonymize_program.py`).
Designed so a developer, a technical customer or a 214-FZ bank can run it LOCALLY, on their own
workstation, BEFORE sharing any archive for a 48-hour Shadow Audit. The check gives the copy the same
findings as the original, with every amount multiplied by the factor the customer chose.

- Names, addresses, requisites, contract and act numbers become codes (`provero.masking`), the same
  code for the same name in every file, so a correction still refers to its act.
- Amounts are multiplied so that no comparison of the check changes its answer (`provero.price_scale`).
- An estimate, an act and a journal are read here the way the check reads them: the money of an XML
  file is the money the parser reads (`gge_parser.MONEY_FIELDS`), and the rows and columns of a table
  are the ones of `provero.act_table` and `provero.journal_table`. A table the check cannot read is
  refused here too: a cell that nobody recognized could keep a name or the true price.
- Of a journal only the works and their volumes leave the customer: its months would give away by how
  many days the dates are shifted.
- A document's own identifiers are replaced on its root element (an estimate's object code and title,
  an act's number); a `code` deeper down is a public normative code (ГЭСН ...) and stays.
- Hidden sheets, rows and columns of a workbook do not leave the customer.
- The files of the copy are named by their role (`act_001.csv`): a file name may name the object.
- Before a file is written, the check itself reads the copy and the original: a copy that would get
  another answer is refused (`shape_of`).
- The reverse mapping of codes to names is NEVER written to disk.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET  # nosec B405
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from provero.act import ACT_FIELDS, ParsedKS2Act, parse_ks2_act_full
from provero.act_table import ActTable, act_xml, find_act_table
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.estimate import (
    PLAIN_FIELDS,
    ParsedEstimate,
    own_total,
    parse_estimate_full,
    read_positions,
    says_something,
)
from provero.gge_parser import (
    ACT_GROSS_FIELDS,
    ACT_PRICE_FIELDS,
    ACT_SUM_FIELDS,
    ACT_TOTAL_FIELDS,
    ACT_VAT_FIELDS,
    MONEY_FIELDS,
)
from provero.journal import Journal, JournalRow, journal_of_json
from provero.journal_table import find_journal_table, journal_rows
from provero.keys import act_key
from provero.masking import ACT, Masker, is_inn, is_sum_alone, number
from provero.order import in_order_of_events, number_order, under_check
from provero.spreadsheet import (
    Rows,
    Sheet,
    SheetRow,
    parse_csv,
    read_xlsx_sheets,
    values_only,
)
from provero.strict_json import loads_strict
from provero.strict_xml import decode_xml_bytes, parse_xml, tag_key, text_sha256
from provero.table_layout import (
    SIGNER_LABEL,
    Header,
    caption_key,
    figure_cell,
    is_figure,
    signer_label_cell,
)
from provero.tabular_io import TABLE_SUFFIXES, no_months, read_estimate_text

# ---- XML ---------------------------------------------------------------------------------------------------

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
    "guid": "GUID",
}

# The Minstroy local estimate schema has a plain <Num> and <Name> for the construction, for the object and
# for the estimate, and the reason of the estimate is a project with its cipher. A position keeps its number.
_OFFICIAL_OWNERS = {"construction": "СТРОЙКА", "object": "ОБЪЕКТ", "estimate": "СМЕТА"}
_OF_AN_OWNER = frozenset({"num", "name", "reason"})

_SENSITIVE_ATTRS_PREFIX = {
    "objectid": "OBJ",
    "objectname": "ОБЪЕКТ",
    "actid": ACT,
    "refactid": ACT,
    "refact": ACT,
    "contractor": "ПОДРЯДЧИК",
    "customer": "ЗАКАЗЧИК",
    "contract": "ДОГОВОР",
}

# A document's own identifiers sit on its root element. Elsewhere `code` is a public normative code.
_ESTIMATE_ROOT_ID_ATTRS = {"code": "OBJ", "number": "OBJ", "caption": "ОБЪЕКТ", "name": "ОБЪЕКТ"}
_ACT_ROOT_ID_ATTRS = {"id": ACT, "number": ACT}
_ACT_NUMBERS = frozenset({"actid", "refactid"})

# Stands in a copy for a figure the check only names (FIGURE_NOT_READ): neither zero nor one.
_SOME_FIGURE = "2"

# Money the parser reads, plus totals other exports carry; all scale by the same factor.
_MONEY_TAGS = MONEY_FIELDS | {
    "pricecurrent",
    "currentprice",
    "linetotal",
    "amount",
    "vatamount",
    "totalwithvat",
}

# ---- Tables ------------------------------------------------------------------------------------------------

# Columns that name a party, a contract or an object.
_NAMES_A_PARTY = re.compile(
    r"\bобъект|\bподрядчик|\bзаказчик|\bдоговор|\bинн\b|\bкпп\b|contractor|customer", re.IGNORECASE
)
# A label of the heading: the value stands after a colon or in the cells to the right.
_LABEL = re.compile(
    r"^\W*(инвестор|заказчик|генподрядчик|подрядчик|субподрядчик|застройщик|исполнитель|стройка|объект)"
    r"(?: ?\([^)]*\))?\s*(?::|$)",
    re.IGNORECASE,
)
_LABEL_PREFIX = {"стройка": "СТРОЙКА", "объект": "ОБЪЕКТ"}
# Captions of the form in the same rows, which are not names.
_FORM_CAPTIONS = ("по окпо", "код", "вид деятельности по окдп")
_FORM_CODE = "форма по окуд"  # the number of the form itself follows it
_ESTIMATE_COST = "сметная (договорная) стоимость"
# Under a «Сдал» / «Принял» label the captions stay; every position and name in the row is coded.
_SIGNER_CAPTIONS = ("(", "м.п", "м. п")

_JOURNAL_COLUMNS = (
    *("Раздел", "№ позиции по смете", "Шифр", "Наименование работ", "Ед. изм."),
    "Выполнено с начала строительства",
)

_Mask = Callable[[str], str]


@dataclass(frozen=True)
class AnonymizeStats:
    files_processed: int
    pseudonyms_issued: int
    dates_shifted: int
    prices_scaled: int
    pii_patterns_scrubbed: int
    # The name of each file of the copy by the path of its original, and the codes of the acts accepted
    # before the package: for the screen of the customer.
    names: Mapping[str, str] = field(default_factory=dict)
    known_acts: Sequence[str] = ()


@dataclass(frozen=True)
class _Act:
    """A file with an act: its table, unless the file is XML, the XML that the check reads, and the act
    in it or the error the check reports instead (R-16): the copy of such a file gives the same error."""

    table: ActTable | None
    xml: str
    read: ParsedKS2Act | Exception


def _open_act(source: ActTable | str, file: str = "") -> _Act:
    table = None if isinstance(source, str) else source
    xml = source if isinstance(source, str) else act_xml(source, file)
    try:
        return _Act(table, xml, parse_ks2_act_full(xml))
    except ValueError as exc:
        return _Act(table, xml, exc)


def _read_act(name: str, raw: bytes) -> _Act:
    suffix = Path(name).suffix
    if suffix.lower() == ".xml":
        return _open_act(decode_xml_bytes(raw, name))
    if suffix.lower() in TABLE_SUFFIXES:
        sheets = read_xlsx_sheets(raw) if suffix.lower() == ".xlsx" else [parse_csv(raw)[0]]
        return _open_act(find_act_table(map(values_only, sheets), name), name)
    raise ValueError(f"Unsupported KS-2 anonymization format {suffix!r} (supported: .xml, .csv, .tsv, .xlsx)")


def _read_journal(
    name: str, raw: bytes, *, before: date | None = None, acts: Sequence[ParsedKS2Act] = ()
) -> tuple[list[JournalRow] | None, Journal]:
    """The rows of a journal, unless the file is JSON, and the journal as the check reads it."""
    suffix = Path(name).suffix
    if suffix.lower() == ".json":
        if before is not None:
            raise no_months(name)
        return None, journal_of_json(loads_strict(raw.decode("utf-8-sig"), exact_fractions=True))
    if suffix.lower() in TABLE_SUFFIXES:
        sheets = read_xlsx_sheets(raw, hidden=True) if suffix.lower() == ".xlsx" else [parse_csv(raw)[0]]
        rows = journal_rows(find_journal_table(sheets, name), name, before=before, acts=acts)
        return rows, rows
    raise ValueError(
        f"Unsupported KS-6a anonymization format {suffix!r} (supported: .json, .csv, .tsv, .xlsx)"
    )


# A finding or a thing the check could not look at: its kind, the place of its act and its lines.
Shape = Counter[tuple[str, int | None, tuple[int, ...]]]


def shape_of(answer: ConstructionAuditResult, acts: Iterable[str]) -> Shape:
    """What the check says about a package in terms that anonymizing must not change (theorem 10 of
    docs/FORMAL_MODEL.md). `acts` are the texts it was given."""
    place = places_of(acts)
    of_act = {act_key(str(act["act_id"])): place[str(act["sha256"])] for act in answer.checked_acts}
    shape: Shape = Counter(
        (f.finding_type, of_act.get(act_key(f.act_id)), (f.line_no,)) for f in answer.findings
    )
    # The copy writes a number into every act, also into one that has none of its own.
    gaps = [gap for gap in answer.not_checked if gap.kind != "NO_ACT_NUMBER"]
    shape.update((gap.kind, of_act.get(act_key(gap.act_id)), gap.lines) for gap in gaps)
    return shape


def places_of(acts: Iterable[str]) -> dict[str, int]:
    """The place of each act in its package, from 1, by its SHA-256. Files that say the same are one act
    in one place, that of the first: whichever of them the check takes, it takes that act."""
    places: dict[str, int] = {}
    met: dict[str, list[tuple[int, ParsedKS2Act]]] = {}
    for n, text in enumerate(acts, start=1):
        try:
            act = parse_ks2_act_full(text)
        except ValueError:
            continue
        same_number = met.setdefault(act_key(act.act_id), [])
        same_number.append((n, act))
        places[text_sha256(text)] = next(at for at, other in same_number if act.says_the_same(other))
    return places


def _unlike(original: Shape, copy: Shape) -> str:
    """The first places where a copy would be answered in another way."""
    parted = sorted(((original - copy) + (copy - original)).elements(), key=str)[:3]
    return "; ".join(f"{kind} in act {act}, line {', '.join(map(str, lines))}" for kind, act, lines in parted)


def _csv(rows: Rows) -> str:
    import csv
    import io

    out = io.StringIO()
    csv.writer(out, delimiter=";", lineterminator="\n").writerows(rows)
    return out.getvalue()


class ConstructionAnonymizer(Masker):
    """Deterministic anonymizer of construction packages that keeps no mapping on disk.

    The estimate goes first and an act before its corrections, as `anonymize_package` takes them: the
    prices of an act are held to those of the estimate, and a correction to those of its act.
    """

    # ---- XML ----

    def anonymize_xml_str(self, xml_text: str) -> str:
        """An estimate or a KS-2 act in XML, its structure and arithmetic kept."""
        root = parse_xml(xml_text)
        if tag_key(root.tag).startswith("ks2") or any(k.lower() in _ACT_NUMBERS for k in root.attrib):
            return self._xml_act(root, _open_act(xml_text))
        return self._xml_estimate(root, xml_text)

    def _xml_estimate(self, root: ET.Element, xml_text: str) -> str:
        prices: dict[ET.Element, tuple[Decimal, Decimal]] = {}  # before and after, where it is not the factor
        approved: ParsedEstimate | None = None
        if self.money.changes:
            try:
                approved, stated = parse_estimate_full(xml_text), read_positions(root)
            except ValueError:
                stated = []  # the check refuses this estimate, and its copy as well
            own_prices = self.money.repeated_rates(stated)
            for place, price in own_prices.items():
                if stated[place].price:
                    prices |= dict.fromkeys(stated[place].element.iter(), (stated[place].price, price))
            whole = own_total(root)
            if approved is not None and whole is not None and (total := number(whole.text)):
                prices[whole.element] = total, self.money.own_total(total, stated, own_prices)
        # The Minstroy schema has a name for every amount; in a plain estimate a name of its own may
        # hold one.
        plain = approved is not None and approved.source_format != "gge"
        out = self._xml(
            root,
            _ESTIMATE_ROOT_ID_ATTRS,
            {},
            lambda elem, rub: self.money.exactly(rub, prices.get(elem)),
            PLAIN_FIELDS if plain else None,
        )
        if approved is not None:
            self.money.hold_to(approved, parse_estimate_full(out))
        return out

    def _xml(
        self,
        root: ET.Element,
        root_ids: Mapping[str, str],
        done: Mapping[ET.Element, set[str]],
        scaled: Callable[[ET.Element, Decimal], Decimal],
        known: Collection[str] | None,
    ) -> str:
        """The document with everything hidden but the attributes in `done`, which hold their new values.
        `known` are the names whose figures are no secret: under any other one a figure may be money."""

        def masked(elem: ET.Element, value: str, prefix: str | None, key: str) -> str:
            if prefix:
                return self.code_for(prefix, value)
            if key in _MONEY_TAGS and number(value) is not None:
                return self.scale(value, lambda rub: scaled(elem, rub))
            if self.money.changes and known is not None and key not in known and says_something(value):
                return _SOME_FIGURE
            return self.scrub_free_text(value)

        owners = {child: tag_key(parent.tag) for parent in root.iter() for child in parent}
        for elem in root.iter():
            for name, value in elem.attrib.items():
                if name in done.get(elem, ()):
                    continue
                key = name.lower()
                prefix = root_ids.get(key) if elem is root else None
                prefix = prefix or _SENSITIVE_ATTRS_PREFIX.get(key)
                elem.attrib[name] = masked(elem, value, prefix, key)
            tag = tag_key(elem.tag)
            named = _OFFICIAL_OWNERS.get(owners.get(elem, "")) if tag in _OF_AN_OWNER else None
            if elem.text and elem.text.strip():
                prefix = _SENSITIVE_TAGS_PREFIX.get(tag) or named
                elem.text = masked(elem, elem.text, prefix, tag)
            if elem.tail and elem.tail.strip():
                elem.tail = self.scrub_free_text(elem.tail)
        return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"

    def _xml_act(self, root: ET.Element, act: _Act) -> str:
        """An act with the money the check reads restated as a whole, line by line and in its totals."""
        done: dict[ET.Element, set[str]] = {}

        def put(elem: ET.Element, fields: Sequence[str], amount: Decimal | None) -> None:
            names = {name.lower() for name in fields}
            holds = (k for k, value in elem.attrib.items() if k.lower() in names and value.strip())
            if amount is not None and (name := next(holds, None)) is not None:
                elem.attrib[name] = format(amount, "f")
                done.setdefault(elem, set()).add(name)
                self.prices_scaled += 1

        if isinstance(act.read, ParsedKS2Act) and self.money.changes:
            scaled = self.money.act(act.read)
            lines = [elem for elem in root.iter() if elem is not root and tag_key(elem.tag) == "line"]
            for elem, (price, cost) in zip(lines, scaled.lines, strict=True):
                put(elem, ACT_PRICE_FIELDS, price)
                put(elem, ACT_TOTAL_FIELDS, cost)
            put(root, ACT_SUM_FIELDS, scaled.total)
            put(root, ACT_VAT_FIELDS, scaled.vat)
            put(root, ACT_GROSS_FIELDS, scaled.gross)
        return self._xml(root, _ACT_ROOT_ID_ATTRS, done, lambda _, rub: self.money.rounded(rub), ACT_FIELDS)

    # ---- Tables ----

    def anonymize_csv_bytes(self, raw_bytes: bytes, *, journal: bool = False, file: str = "") -> str:
        """An act or a journal in CSV or TSV (UTF-8 or cp1251) as clean UTF-8 CSV."""
        return _csv(self.anonymize_table([parse_csv(raw_bytes)[0]], journal=journal, file=file))

    def anonymize_xlsx_bytes(self, raw_bytes: bytes, *, journal: bool = False, file: str = "") -> str:
        """The worksheet of a workbook that holds the act or the journal, as UTF-8 CSV."""
        sheets = read_xlsx_sheets(raw_bytes, hidden=journal)
        return _csv(self.anonymize_table(sheets, journal=journal, file=file))

    def anonymize_rows(self, rows: Rows) -> list[list[str]]:
        """The rows of a KS-2 act."""
        return self.anonymize_table([Sheet(map(SheetRow, rows))])

    def anonymize_table(
        self, sheets: Sequence[Sheet], *, journal: bool = False, file: str = ""
    ) -> list[list[str]]:
        """The rows of the act or the journal that the sheets hold, found the way the check finds it."""
        if journal:
            name = file or "table"
            return self._journal_table(journal_rows(find_journal_table(sheets, name), name))
        table = find_act_table(map(values_only, sheets), file or "table")
        return self._act_rows(table, _open_act(table, file or "table"))

    def _act_rows(self, table: ActTable, act: _Act) -> list[list[str]]:
        out = self._rows_over_the_table(table.rows, table.header)
        of_act = table.heading.number
        # The number alone: neither the 2 of «КС-2» nor the day of a date.
        stands = re.compile(rf"(?<![\w/-])(?<!\d\.){re.escape(of_act)}(?![\w/-]|\.\d)")
        for r, c in table.heading.cells:
            cell = table.rows[r][c]
            if cell.strip() == table.heading.day:
                out[r][c] = self.shift_date_cell(cell)
            elif of_act and (found := stands.search(cell)):
                before, after = cell[: found.start()], cell[found.end() :]
                out[r][c] = self.scrub_free_text(before) + self.code_for(ACT, of_act)
                out[r][c] += self.scrub_free_text(after)
        if of_act:  # the block and the title of the form may both give the number
            cited = re.compile(rf"(?<=№){re.escape(of_act)}(?![\w/-])|(?<=№ ){re.escape(of_act)}(?![\w/-])")
            code = self.code_for(ACT, of_act)
            out = [[cited.sub(code, cell) for cell in row] for row in out]
        masks = self._column_masks(table.header)
        for i, kind in table.kinds.items():
            out.append(self._masked_row(table.rows[i], masks, layout=kind == "layout"))
        if isinstance(act.read, ParsedKS2Act):
            if self.money.changes:
                self._restate(table, act.read, out)
            if not table.heading.number:
                # The check names such an act by its file, and the files of the copy have other names.
                out.insert(0, [f"Акт № {self.code_for(ACT, act.read.act_id)}"])
        return out

    def _restate(self, table: ActTable, act: ParsedKS2Act, out: list[list[str]]) -> None:
        """The money of an act as a whole, written into the rows of its table."""

        def put(row: int, column: int, amount: Decimal | None) -> None:
            if amount is not None:
                out[row][column] = format(amount, "f")

        scaled = self.money.act(act)
        costs = dict(zip(table.lines, scaled.lines, strict=True))
        for i, (price, cost) in costs.items():
            put(i, table.price, price)
            put(i, table.total, cost)
        for kind, amount in (("sum", scaled.total), ("vat", scaled.vat), ("gross", scaled.gross)):
            if kind in table.totals:
                put(table.totals[kind], table.total, amount)
        for i, lines in table.page_sums.items():
            printed, summed = table.amount(i), table.sum_of(lines)
            if printed is not None and summed is not None:
                own = sum((costs[n][1] for n in lines), Decimal(0))
                put(i, table.total, own + printed - summed)  # a page sum is off by its rounding alone
        for i, kind in table.kinds.items():
            under = i > table.lines[-1] and kind in ("part", "loose", "section")
            if under and (amount := table.amount(i)) is not None:
                put(i, table.total, scaled.part(amount))

    def _journal_table(self, journal: Sequence[JournalRow]) -> list[list[str]]:
        """A journal as the works and what was done of each since the start."""
        hidden = self.scrub_free_text
        works = [
            [*map(hidden, (row.section, row.position, row.code, row.name)), row.unit, format(row.qty, "f")]
            for row in journal
        ]
        return [["Журнал учёта выполненных работ (КС-6а)"], list(_JOURNAL_COLUMNS), *works]

    def _column_masks(self, header: Header) -> dict[int, _Mask]:
        """How the cells of each column under the header are hidden."""
        masks: dict[int, _Mask] = {}
        for column, (caption, kind) in enumerate(zip(header.captions, header.kinds, strict=True)):
            if kind == "qty":
                masks[column] = self._figure_as_it_is
            elif kind == "ref_act":
                masks[column] = lambda cell: self.code_for(ACT, cell)
            elif kind == "date":
                masks[column] = self.shift_date_cell
            elif kind in ("price", "total"):
                masks[column] = self._money_cell
            elif not kind:
                named = _NAMES_A_PARTY.search(caption.full) is not None
                masks[column] = self._party_cell if named else self._unknown_cell
        return masks

    def _figure_as_it_is(self, cell: str) -> str:
        return cell if is_figure(cell) else self.scrub_free_text(cell)

    def _money_cell(self, cell: str) -> str:
        figure = figure_cell([cell], 0)
        if is_figure(figure):
            return self.scale(figure) if self.money.changes else cell
        return self.scrub_free_text(cell)

    def _unknown_cell(self, cell: str) -> str:
        """A column the check does not know: a figure in it may be money («НДС», «в т. ч. материалы»)."""
        return self.code_for("РЕКВИЗИТ", cell) if is_inn(cell.strip()) else self._money_cell(cell)

    def _party_cell(self, cell: str) -> str:
        return self.code_for("ОРГ", cell)

    def _masked_row(self, row: Sequence[str], masks: Mapping[int, _Mask], *, layout: bool) -> list[str]:
        if layout:
            return list(row)
        if signer_label_cell(row) is not None:
            return self._signer_row(row)
        return [masks.get(c, self.scrub_free_text)(cell) if cell else "" for c, cell in enumerate(row)]

    def _signer_row(self, row: Sequence[str]) -> list[str]:
        """A «Сдал» / «Принял» row with every position and name coded."""
        out = list(row)
        first = signer_label_cell(row)
        head = SIGNER_LABEL.match(row[first].strip()) if first is not None else None
        if first is None or head is None:
            return out
        label = row[first].strip()
        if name := label[head.end() :].strip():  # «Сдал: прораб Сидоров С. С.» in one cell
            out[first] = f"{label[: head.end()].rstrip()} {self.code_for('ПОДПИСАНТ', name)}"
        for c in range(first + 1, len(row)):
            cell = row[c].strip()
            if cell and not cell.lower().startswith(_SIGNER_CAPTIONS):
                out[c] = self.code_for("ПОДПИСАНТ", cell)
        return out

    def _rows_over_the_table(self, rows: Rows, header: Header) -> list[list[str]]:
        """The heading of a document and the header of its table: names of parties and objects, the
        contract number and the cost of the estimate are hidden wherever the form writes them."""
        out = [self._heading_row(row) for row in rows[: header.first]]
        out += [[self.scrub_free_text(cell) for cell in row] for row in rows[header.first : header.last + 1]]
        return out

    def _heading_row(self, row: Sequence[str]) -> list[str]:
        keys = [caption_key(cell) for cell in row]
        money = any(key.startswith(_ESTIMATE_COST) for key in keys)
        contract: int | None = None
        if "номер" in keys and any(key.startswith("договор") for key in keys):
            contract = next((c for c in range(keys.index("номер") + 1, len(row)) if keys[c]), None)
        cells: list[str] = []
        prefix = ""  # of the party that the label to the left names
        for c, cell in enumerate(row):
            label = _LABEL.match(cell)
            if label is not None:
                prefix = _LABEL_PREFIX.get(label.group(1).lower(), "ОРГ")
                value = cell[label.end() :].strip()
                cells.append(cell[: label.end()] + (f" {self.code_for(prefix, value)}" if value else ""))
            elif c == contract:
                cells.append(self.code_for("ДОГОВОР", cell))
            elif prefix and keys[c] and not keys[c].startswith((*_FORM_CAPTIONS, _FORM_CODE)):
                cells.append(self.code_for(prefix, cell))
            elif is_figure(cell) and (money or is_sum_alone(cell)):
                cells.append(self.scale(cell))
            else:
                prefix = "" if keys[c].startswith(_FORM_CODE) else prefix
                cells.append(self.scrub_free_text(cell))
        return cells

    # ---- The journal in JSON ----

    def anonymize_ks6a_json_str(self, json_text: str) -> str:
        """A KS-6a journal in JSON: its rate codes and volumes are public norms and quantities, and
        only names inside the keys and the texts are hidden."""
        data = loads_strict(json_text, exact_fractions=True)
        if isinstance(data, dict):
            cleaned: object = {self.scrub_free_text(key): volume for key, volume in data.items()}
        elif isinstance(data, list):
            cleaned = [self._journal_entry(row) if isinstance(row, dict) else row for row in data]
        else:
            raise ValueError("KS-6a JSON must be an object of volumes by work code or an array of rows")
        # A Decimal goes out as text: the journal is read by the digit, and a float would round it.
        return json.dumps(cleaned, indent=2, ensure_ascii=False, default=str) + "\n"

    def _journal_entry(self, row: Mapping[str, object]) -> dict[str, object]:
        return {
            key: self.scrub_free_text(value) if isinstance(value, str) and key != "qty" else value
            for key, value in row.items()
        }

    # ---- The package ----

    def anonymize_texts(
        self, estimate: str, acts: Sequence[str], known_acts: Sequence[str] = ()
    ) -> tuple[str, list[str], list[str]]:
        """A package in memory, all of it XML: the copy of the estimate, the copies of the acts in their
        order, and the codes of the acts accepted before the package."""
        copy = self.anonymize_xml_str(estimate)
        texts = [text for _, text in self._copies_of_acts([_open_act(xml) for xml in acts], known_acts)]
        return copy, texts, [self.code_for(ACT, act_id) for act_id in known_acts]

    def anonymize_package(
        self,
        *,
        gge_path: Path,
        ks2_paths: list[Path],
        out_dir: Path,
        ks6a_path: Path | None = None,
        known_acts: Sequence[str] = (),
        ks6a_before: date | None = None,
    ) -> AnonymizeStats:
        """Anonymize an estimate, its acts and an optional KS-6a journal into `out_dir`.

        The copy of a journal has one volume a work and no months, so what belongs to the checked acts is
        left out here: `ks6a_before` is the day of `--ks6a-before`."""
        # Every file is hidden before the first is written: a refusal leaves no half of a package.
        # The copy of a table is the XML the check makes of it: the rows of the table and nothing else.
        suffix = ".gge" if gge_path.suffix.lower() == ".gge" else ".xml"
        original = read_estimate_text(gge_path)
        estimate = self.anonymize_xml_str(original)
        copies = [(gge_path, f"estimate{suffix}", estimate)]
        acts = [_read_act(path.name, path.read_bytes()) for path in ks2_paths]
        copied = self._copies_of_acts(acts, known_acts)
        for place, (path, (suffix, text)) in enumerate(zip(ks2_paths, copied, strict=True), start=1):
            copies.append((path, f"act_{place:03d}{suffix}", text))
        copies_of_acts = [_read_act(name, text.encode("utf-8")) for _, name, text in copies[1:]]
        journal = journal_copy = None
        if ks6a_path is not None:
            read = [act.read for act in acts if isinstance(act.read, ParsedKS2Act)]
            billing = under_check(read, known_acts)
            rows, journal = _read_journal(
                ks6a_path.name, raw := ks6a_path.read_bytes(), before=ks6a_before, acts=billing
            )
            if rows is None:
                name, text = "ks6a.json", self.anonymize_ks6a_json_str(raw.decode("utf-8"))
            else:
                name, text = "ks6a.csv", _csv(self._journal_table(rows))
            copies.append((ks6a_path, name, text))
            _, journal_copy = _read_journal(name, text.encode("utf-8"))
        known_copies = [self.code_for(ACT, act_id) for act_id in known_acts]

        def answer(
            estimate: str, acts: Sequence[_Act], journal: Journal | None, known: Sequence[str]
        ) -> Shape:
            texts = [act.xml for act in acts]
            result = audit_construction_package(
                estimate, texts, prior_ks6a_cumulative=journal, known_prior_act_ids=set(known) or None
            )
            return shape_of(result, texts)

        before = answer(original, acts, journal, known_acts)
        after = answer(estimate, copies_of_acts, journal_copy, known_copies)
        if before != after:
            raise ValueError(f"The copy would not get the answer of the original: {_unlike(before, after)}")
        out_dir.mkdir(parents=True, exist_ok=True)
        # The customer hands over the folder: an act left there from another run would go with it.
        others = sorted({p.name for p in out_dir.iterdir()} - {name for _, name, _ in copies})
        if others:
            raise ValueError(f"The folder {out_dir} already holds other files: {', '.join(others[:5])}")
        for _, name, text in copies:
            (out_dir / name).write_text(text, encoding="utf-8")
        return AnonymizeStats(
            files_processed=len(copies),
            pseudonyms_issued=len(self._codes),
            dates_shifted=self.dates_shifted,
            prices_scaled=self.prices_scaled,
            pii_patterns_scrubbed=self.pii_patterns_scrubbed,
            names={str(path): name for path, name, _ in copies},
            known_acts=known_copies,
        )

    def _copies_of_acts(self, acts: Sequence[_Act], known_acts: Sequence[str]) -> list[tuple[str, str]]:
        """The suffix and the text of the copy of each act."""
        # The check takes the acts of one day by their numbers, so the codes follow the numbers.
        parsed = [act.read for act in acts if isinstance(act.read, ParsedKS2Act)]
        for act_id in sorted((act.act_id for act in parsed), key=number_order):
            self.code_for(ACT, act_id)
        self.money.know_acts(parsed, known_acts)
        copies: dict[int, tuple[str, str]] = {}
        # A correction is held to the prices of the act it corrects, which the check reads before it.
        for place, _, _ in in_order_of_events([(i, act.xml, act.read) for i, act in enumerate(acts)]):
            act = acts[place]
            if act.table is None:
                copies[place] = ".xml", self._xml_act(parse_xml(act.xml), act)
            else:
                copies[place] = ".csv", _csv(self._act_rows(act.table, act))
        return [copies[place] for place in range(len(acts))]
