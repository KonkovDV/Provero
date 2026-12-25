"""Offline customer-side anonymizer: an estimate, KS-2 acts and a KS-6a journal without names and prices.

Inspired by KonkovDV/SynAPS-ProgramPlan (`scripts/anonymize_program.py`).
Designed so a developer, a technical customer or a 214-FZ bank can run it LOCALLY, on their own
workstation, BEFORE sharing any archive for a 48-hour Shadow Audit. The check gives the copy the same
findings as the original, with every amount multiplied by the factor the customer chose.

- The copy is written anew out of what the check has read: the positions of the estimate, the lines and
  the totals of the acts, the volumes of the journal. The heading of a form, its signatures and notes, a
  column or a field the check has no name for, the resources inside a position, the months of a journal,
  hidden sheets and rows stay with the customer, because nothing copies them.
- What is left of free text is names of works, rate codes and sections. People, organizations, addresses,
  requisites, contracts and dates in them become codes (`provero.masking`), the same code for the same
  name in every file. Act numbers become codes too, so a correction still refers to its act.
- Amounts are multiplied so that no comparison of the check changes its answer (`provero.price_scale`).
- The files are read by the functions the check reads them with (`provero.tabular_io`), and a file it
  cannot read is refused here with the same reason.
- Before a file is written, the check itself reads the copy and the original: a copy that would get
  another answer is refused (`shape_of`).
- The files of the copy are named by their role (`act_001.xml`): a file name may name the object. They
  go into an empty folder, so none is written over another.
- The reverse mapping of codes to names is NEVER written to disk.
"""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from provero.act import ParsedKS2Act, parse_ks2_act_full
from provero.audit import ConstructionAuditResult, audit_construction_package
from provero.estimate import ITEM_FIELDS, EstimateItem, own_total, parse_estimate_full, read_positions
from provero.figures import read_figure
from provero.journal import Journal, journal_of_json
from provero.keys import act_key
from provero.masking import ACT, Masker
from provero.order import in_order_of_events, number_order, under_check
from provero.strict_json import loads_strict
from provero.strict_xml import parse_xml, tag_key, text_sha256, xml_attributes
from provero.tabular_io import read_estimate_text, read_ks2_text, read_ks6a_file

_ACT_NUMBERS = frozenset({"actid", "refactid"})
# Stands in a copy for a figure the check only names (FIGURE_NOT_READ): neither zero nor one.
_SOME_FIGURE = "2"
# What a name of a field may not hold as the tag of an element.
_NOT_IN_A_TAG = re.compile(r"[^\w.-]|^[^\w]|^(?=\d)")
_XML = '<?xml version="1.0" encoding="UTF-8"?>\n'


@dataclass(frozen=True)
class AnonymizeStats:
    files_processed: int
    pseudonyms_issued: int
    dates_shifted: int
    prices_scaled: int
    pii_patterns_scrubbed: int
    # For the screen of the customer: the name of each file of the copy and the code of each act by the
    # path of its original, and the codes of the acts accepted before the package.
    names: Mapping[str, str] = field(default_factory=dict)
    acts: Mapping[str, str] = field(default_factory=dict)
    known_acts: Sequence[str] = ()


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
    shape.update((gap.kind, of_act.get(act_key(gap.act_id)), gap.lines) for gap in answer.not_checked)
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


class ConstructionAnonymizer(Masker):
    """Deterministic anonymizer of construction packages that keeps no mapping on disk.

    The estimate goes first and an act before its corrections, as `anonymize_package` takes them: the
    prices of an act are held to those of the estimate, and a correction to those of its act.
    """

    def anonymize_xml_str(self, xml_text: str) -> str:
        """The copy of an estimate or of a KS-2 act in XML."""
        root = parse_xml(xml_text)
        if tag_key(root.tag).startswith("ks2") or any(k.lower() in _ACT_NUMBERS for k in root.attrib):
            return self._act(parse_ks2_act_full(xml_text))
        return self._estimate(xml_text)

    # ---- The estimate ----

    def _estimate(self, xml_text: str) -> str:
        """The positions in the plain XML of `provero.estimate`, whatever format they came in."""
        approved = parse_estimate_full(xml_text)
        root = parse_xml(xml_text)
        stated, whole = read_positions(root), own_total(root)
        total = None if whole is None else read_figure(whole.text, "EstimatePrice.Total")
        money = self.money.estimate(stated, total)
        body: list[str] = []
        items = zip((position.item for position in stated), money.positions, strict=True)
        for section, members in itertools.groupby(items, key=lambda pair: pair[0].section):
            rows = [self._position(item, *rub) for item, rub in members]
            if section:
                number = xml_attributes(Number=self.scrub_free_text(section))
                rows = [f"  <Section{number}>", *(f"  {row}" for row in rows), "  </Section>"]
            body += rows
        # An index that no price is made with stands on the root, as an estimate states it.
        index = next((name for name in approved.unread if ITEM_FIELDS.get(name.lower()) == "index"), None)
        unread = _figures(name for name in approved.unread if name != index)
        head = xml_attributes(
            objectId=self.code_for("OBJ", approved.object_id),
            vatRate=_plain(approved.vat_rate_pct),
            Total=self._rub(money.total),
            **({index: _SOME_FIGURE} if index else {}),
        )
        copy = "\n".join(
            [f"{_XML}<Estimate{head}>", *body, *([f"  {unread}"] if unread else ()), "</Estimate>\n"]
        )
        self.money.hold_to(approved, parse_estimate_full(copy))
        return copy

    def _position(self, item: EstimateItem, price: Decimal, cost: Decimal) -> str:
        fields = xml_attributes(
            Number=self.scrub_free_text(item.position) or None,
            Code=self.scrub_free_text(item.code) or None,
            Name=self.scrub_free_text(item.name) or None,
            Unit=self.hide_names(item.unit),
            Grade=self.hide_names(item.material_grade) or None,
            Quantity=_plain(item.approved_qty),
            UnitPrice=self._rub(price),
            Total=self._rub(cost),
        )
        unread = _figures(item.unread)
        return f"  <Item{fields}>{unread}</Item>" if unread else f"  <Item{fields}/>"

    # ---- The acts ----

    def _act(self, act: ParsedKS2Act) -> str:
        money = self.money.act(act)
        head = xml_attributes(
            actId=self.code_for(ACT, act.act_id),
            numberFrom=None if act.numbered else "file",
            actType="STORNO" if act.is_storno else None,
            refActId=self.code_for(ACT, act.ref_act_id) or None,
            date=self._day(act.act_date),
            periodFrom=self._day(act.period_from),
            vatTotal=self._rub(money.vat),
            actTotal=self._rub(money.total),
            actTotalWithVat=self._rub(money.gross),
        )
        lines = [
            xml_attributes(
                lineNo=str(line.line_no),
                code=self.scrub_free_text(line.code),
                section=self.scrub_free_text(line.section) or None,
                name=self.scrub_free_text(line.name) or None,
                estimatePosition=self.scrub_free_text(line.estimate_position) or None,
                unit=self.hide_names(line.unit),
                grade=self.hide_names(line.material_grade) if line.grade_stated else None,
                qty=_plain(line.billed_qty),
                unitPrice=self._rub(price),
                total=self._rub(cost),
            )
            for line, (price, cost) in zip(act.lines, money.lines, strict=True)
        ]
        body = "\n".join(f"  <Line{line}/>" for line in lines)
        return f"{_XML}<KS2Act{head}>\n{body}\n</KS2Act>\n"

    def _day(self, day: date | None) -> str | None:
        return None if day is None else self.shifted(day).isoformat()

    def _rub(self, amount: Decimal | None) -> str | None:
        self.prices_scaled += amount is not None and self.money.changes
        return _plain(amount)

    # ---- The journal ----

    def anonymize_journal(self, journal: Journal) -> str:
        """A journal in JSON: the works and what was done of each since the start. Its months would give
        away by how many days the dates are shifted."""
        hidden = self.scrub_free_text
        if isinstance(journal, Mapping):
            volumes = {hidden(key): _plain(qty) for key, qty in journal.items()}
            return json.dumps(volumes, indent=2, ensure_ascii=False) + "\n"
        rows = [
            {
                "section": hidden(row.section),
                "position": hidden(row.position),
                "code": hidden(row.code),
                "name": hidden(row.name),
                "unit": self.hide_names(row.unit),
                "qty": _plain(row.qty),
            }
            for row in journal
        ]
        return "[\n" + ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n]\n"

    # ---- The package ----

    def anonymize_texts(
        self, estimate: str, acts: Sequence[str], known_acts: Sequence[str] = ()
    ) -> tuple[str, list[str], list[str]]:
        """A package in memory, as the check reads it: the copy of the estimate, the copies of the acts in
        their order, and the codes of the acts accepted before the package."""
        parsed = list(map(parse_ks2_act_full, acts))
        self.money.reserve_floors(parse_estimate_full(estimate), parsed, known_acts)
        copy = self._estimate(estimate)
        # The check takes the acts of one day by their numbers, so the codes follow the numbers.
        for act_id in sorted((act.act_id for act in parsed), key=number_order):
            self.code_for(ACT, act_id)
        self.money.know_acts(parsed, known_acts)
        copies: dict[int, str] = {}
        # A correction is held to the prices of the act it corrects, which the check reads before it.
        for place, _, _ in in_order_of_events(list(zip(itertools.count(), acts, parsed, strict=False))):
            copies[place] = self._act(parsed[place])
        in_their_order = [copies[place] for place in range(len(acts))]
        return copy, in_their_order, [self.code_for(ACT, act_id) for act_id in known_acts]

    def anonymize_package(
        self,
        *,
        gge_path: Path,
        ks2_paths: Sequence[Path],
        out_dir: Path,
        ks6a_path: Path | None = None,
        known_acts: Sequence[str] = (),
        ks6a_before: date | None = None,
    ) -> AnonymizeStats:
        """Anonymize an estimate, its acts and an optional KS-6a journal into the empty folder `out_dir`.

        The copy of a journal has one volume a work and no months, so what belongs to the checked acts is
        left out here: `ks6a_before` is the day of `--ks6a-before`."""
        if out_dir.exists() and (others := sorted(path.name for path in out_dir.iterdir())):
            # The customer hands over the folder: a file left there would go with it, or be written over.
            raise ValueError(f"The folder {out_dir} already holds files: {', '.join(others[:5])}")
        original, texts = read_estimate_text(gge_path), list(map(read_ks2_text, ks2_paths))
        parsed = [_readable(path.name, text) for path, text in zip(ks2_paths, texts, strict=True)]
        journal = journal_copy = None
        if ks6a_path is not None:
            billing = under_check(parsed, known_acts)
            journal = read_ks6a_file(ks6a_path, before=ks6a_before, acts=billing)
        # Every file is hidden before the first is written: a refusal leaves no half of a package.
        estimate, acts, known_copies = self.anonymize_texts(original, texts, known_acts)
        copies = [(gge_path, "estimate.xml", estimate)]
        for place, (path, text) in enumerate(zip(ks2_paths, acts, strict=True), start=1):
            copies.append((path, f"act_{place:03d}.xml", text))
        if ks6a_path is not None and journal is not None:
            text = self.anonymize_journal(journal)
            copies.append((ks6a_path, "ks6a.json", text))
            journal_copy = journal_of_json(loads_strict(text))
        before = _answer(original, texts, journal, known_acts)
        after = _answer(estimate, acts, journal_copy, known_copies)
        if before != after:
            raise ValueError(f"The copy would not get the answer of the original: {_unlike(before, after)}")
        out_dir.mkdir(parents=True, exist_ok=True)
        for _, name, text in copies:
            with (out_dir / name).open("x", encoding="utf-8") as file:
                file.write(text)
        return AnonymizeStats(
            files_processed=len(copies),
            pseudonyms_issued=len(self._codes),
            dates_shifted=self.dates_shifted,
            prices_scaled=self.prices_scaled,
            pii_patterns_scrubbed=self.pii_patterns_scrubbed,
            names={str(path): name for path, name, _ in copies},
            acts={
                str(path): self.code_for(ACT, act.act_id) for path, act in zip(ks2_paths, parsed, strict=True)
            },
            known_acts=known_copies,
        )


def _answer(estimate: str, acts: Sequence[str], journal: Journal | None, known: Sequence[str]) -> Shape:
    """What the check says about a package on the way in or out."""
    known_acts = set(known) or None
    result = audit_construction_package(
        estimate, list(acts), prior_ks6a_cumulative=journal, known_prior_act_ids=known_acts
    )
    return shape_of(result, acts)


def _readable(name: str, text: str) -> ParsedKS2Act:
    try:
        return parse_ks2_act_full(text)
    except ValueError as exc:
        raise ValueError(f"The check cannot read the act {name}: {exc}") from exc


def _figures(names: Iterable[str]) -> str:
    """Figures the check only names, by the names it has for them and with nothing of what they were."""
    tags = (_NOT_IN_A_TAG.sub("_", name) for name in names)
    said = "".join(f"<{tag}>{_SOME_FIGURE}</{tag}>" for tag in tags)
    return f"<Figures>{said}</Figures>" if said else ""


def _plain(figure: Decimal | None) -> str | None:
    return None if figure is None else f"{figure:f}"
