"""Random packages for the reference model: small, and rich in what the rules turn on.

A package is an estimate of a few positions, by the Minstroy schema or in the plain XML, a journal, and
acts that bill the positions in units of their own, at prices rounded to the kopeck, up to the approved
volume. Rates repeat in a section at two prices, codes come in several spellings or not at all, as in a
contract estimate, where a number and a name stand for them, corrections name acts of the package and
accepted ones. In half of the packages nothing is wrong, and the check must let every one of them
through. In the others slips come now and then or on every other line: a price, a sum, a unit, a grade,
a code, a number of an act, a volume past the estimate, a total or VAT that does not add up. Many of
them stand right at a tolerance or a kopeck past it. What a slip deserves is not decided here: the
reference model (reliability_lab/oracle.py) works it out.

reliability_lab/mutation.py looks for what these packages do not reach: a mistake in the core that
changes none of their answers.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from provero.journal import Journal, JournalRow
from provero.rules import vat_rate_on

# Two rates of one number in different bases: without the letters in front they are told apart by the
# position number only.
RATES = ("ГЭСН06-01-001-01", "ГЭСН08-02-001-01", "ФЕР11-01-002-04", "ГЭСНр08-02-001-01")
# How the acts and the journal write a rate: a space, a long dash, a Latin letter, no letters at all.
SPELLINGS: dict[str, tuple[str, ...]] = {
    rate: (rate, rate.lower(), f"{base} {number}", f"{base}-{number}".replace("-", "–"), number)
    for rate in RATES
    for base, number in ((rate[:-12], rate[-12:]),)
}
SPELLINGS |= {rate: (*ways, rate.replace("С", "C").replace("Н", "H")) for rate, ways in SPELLINGS.items()}
# What stands in the code column of a work without a rate: the act and the estimate need not agree.
SPELLINGS |= {"дог. цена": ("дог. цена", "Дог. цена", "КП"), "--": ("--", "—", "")}
STRANGER = "ГЭСН77-01-001-01"  # a rate of another estimate
# The works of positions without a rate: some have one name, and some names begin another one.
NAMES = ("Кровля", "Кровля, этап 2", "Окна ПВХ 1,5х2", "Окна", "Ограждение")
# Units of one measure and how many of the base unit each holds.
MEASURES: tuple[tuple[tuple[str, Decimal], ...], ...] = tuple(
    tuple((unit, Decimal(size)) for unit, size in units)
    for units in (
        (("м3", "1"), ("100 м3", "100"), ("м³", "1"), ("1000 м3 грунта", "1000"), ("л", "0.001")),
        (("т", "1"), ("кг", "0.001"), ("100 т", "100")),
        (("шт", "1"), ("10 шт", "10"), ("ед.", "1")),
        (("м2", "1"), ("100 м2", "100"), ("3 м2", "3")),
    )
)
# An approved grade, another way to write it, and grades that are something else or say less of it.
GRADES = {
    "B25": ("БСТ В25 П4 F200 W8", "B15", "B30", "", "B25 B15"),
    "В25 W8 F200": ("f200 В25-W8", "В25 W2 F50", "B30 W2 F200", "В25 W10 F200", "В25", "В15, ранее В25 W8"),
    "В25 (М350)": ("М350", "В25", "М300", "В25 М300", "В30"),
    "А500С": ("A500C", "A400", "A600C", "А500"),
    "D500": ("Д500", "D400"),
    "С245": ("C245", "С255"),
}
SHARES = tuple(Decimal(share) for share in ("0.1", "0.25", "0.5", "1"))
CENT = Decimal("0.01")
ZERO = Decimal("0")


@dataclass
class Position:
    """A position of the estimate. In base units, `left` is the volume nobody has billed yet, and
    `paid` what the journal holds and no correction has taken back."""

    code: str
    unit: str
    size: Decimal
    measure: int
    qty: Decimal
    price: Decimal
    section: str
    number: str
    grade: str
    name: str = "Работа"
    left: Decimal = ZERO
    paid: Decimal = ZERO


@dataclass
class BilledLine:
    """What a line of an act says; `left` is the part of its quantity no correction has taken back."""

    position: Position
    unit: str
    size: Decimal
    qty: Decimal
    price: Decimal
    left: Decimal


@dataclass
class Package:
    estimate: str
    acts: list[str]
    journal: Journal | None
    accepted: set[str] | None = field(default_factory=set)
    accepted_on: date | None = None
    vat_rate_pct: Decimal | None = None
    right: bool = False  # nothing in it is wrong

    def settings(self) -> dict[str, Any]:
        """The arguments of `audit_construction_package` besides the documents."""
        return {
            "prior_ks6a_cumulative": self.journal,
            "known_prior_act_ids": self.accepted,
            "accepted_on": self.accepted_on,
            "vat_rate_pct": self.vat_rate_pct,
        }


def _tag(name: str, fields: Mapping[str, object], body: str = "") -> str:
    attrs = "".join(f" {k}={quoteattr(str(v))}" for k, v in fields.items() if v not in ("", None))
    return f"<{name}{attrs}>{body}</{name}>" if body else f"<{name}{attrs}/>"


def _element(name: str, value: object) -> str:
    return f"<{name}>{escape(str(value))}</{name}>" if value != "" else ""


class _Maker:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.noise = rng.choice((0.0, 0.0, 0.2, 1.0))
        self.vat_rate = rng.choice((None, Decimal("20"), Decimal("22"), Decimal("5")))
        self.by_schema = rng.random() < 0.3  # the estimate is stated by the Minstroy schema
        # That schema has no VAT rate: then 1C knows the contractor's one.
        self.vat_in_estimate = not self.by_schema and rng.random() < 0.7
        self.dated = rng.choice((1.0, 1.0, 1.0, 0.0, 0.5))  # how many of the acts bear a date
        self.accepted_on = date(2026, 1, rng.randint(1, 28)) if rng.random() < 0.2 else None
        self.positions = self._positions()
        self.billed: dict[str, list[BilledLine]] = {}
        self.vat_days: dict[str, date | None] = {}

    def slip(self, chance: float) -> bool:
        return self.rng.random() < chance * self.noise

    # --- the estimate ---

    def _positions(self) -> list[Position]:
        rng = self.rng
        sections = rng.choice((("",), ("1", "2"), ("1", "2", "")))
        by_section = "" not in sections and rng.random() < 0.5  # each section counts from 1 again
        codes = ("--",) if rng.random() < 0.15 else (*RATES, *RATES, "дог. цена", "--")
        found: list[Position] = []
        for place in range(1, rng.randint(2, 6)):
            section = rng.choice(sections)
            number = 1 + sum(p.section == section for p in found) if by_section else place
            measure = rng.randrange(len(MEASURES))
            unit, size = rng.choice(MEASURES[measure])
            code = rng.choice(codes)
            position = Position(
                code,
                unit,
                size,
                measure,
                Decimal(rng.choice((1, 5, 12, 40, 100, 250))) / rng.choice((1, 1, 4)),
                Decimal(rng.randint(100, 900_000)) / 100,
                section,
                "" if self.slip(0.1) else str(number),
                rng.choice(("", "", *GRADES)),
                rng.choice(NAMES) if code == "--" else "Работа",
            )
            found.append(position)
            if rng.random() < 0.25:  # the rate again: at the same price, a few kopecks off, or at another
                more = rng.choice((0, Decimal(rng.randint(1, 4)) / 100, rng.randint(1, 500)))
                found.append(replace(position, price=position.price + more, number=str(number + 20)))
        for position in found:
            position.left = position.qty * position.size
        return found

    def _estimate(self) -> str:
        return self._estimate_by_schema() if self.by_schema else self._plain_estimate()

    def _estimate_by_schema(self) -> str:
        """Positions of the Minstroy schema: a volume with its coefficient, a total in current prices, a
        grade in the name of the work only. The estimate's own total agrees with them, or it does not."""
        sections: dict[str, str] = {}
        whole = ZERO
        for p in self.positions:
            worth = p.price * p.qty
            whole += worth
            figures = p.code[-12:] if p.code in RATES else p.code
            work = "".join(
                _element(name, value)
                for name, value in (
                    ("Num", p.number),
                    ("Prefix", p.code.removesuffix(figures)),
                    ("Code", figures),
                    ("Name", f"{p.name} {p.grade}"),
                    ("Quantity", p.qty / 2),
                    ("QuantityTotal", p.qty),
                    ("Unit", p.unit),
                )
            )
            totals = _element("Base", worth / 4) + _element("Current", worth)
            item = f"<Item><Cost>{work}</Cost><Totals>{totals}</Totals></Item>"
            sections[p.section] = sections.get(p.section, "") + item
        body = "".join(
            f"<Section>{_element('Code', s)}<Items>{items}</Items></Section>" for s, items in sections.items()
        )
        stated = self.rng.choice((ZERO, whole, whole.quantize(Decimal(1)), 2 * whole + 100))
        total = f"<EstimatePrice><Total>{_element('PriceCurrent', stated)}</Total></EstimatePrice>"
        return (
            f"<Construction><Object><Estimate><Num>LAB</Num>{total if stated else ''}"
            f"<Sections>{body}</Sections></Estimate></Object></Construction>"
        )

    def _plain_estimate(self) -> str:
        index = self.rng.choice((None, None, None, Decimal("9.5")))  # to the base prices of the document
        sections: dict[str, str] = {}
        for p in self.positions:
            code = self._spelled(p.code) if p.code == "--" else p.code
            fields = {"code": code, "name": p.name, "unit": p.unit, "qty": p.qty}
            stated, beside = self._stated_price(p, index)
            item = _tag("Item", {**fields, **stated, "number": p.number, "grade": p.grade}, beside)
            sections[p.section] = sections.get(p.section, "") + item
        body = "".join(_tag("Section", {"number": s}, items) if s else items for s, items in sections.items())
        rate = self.vat_rate if self.vat_in_estimate else None
        head: dict[str, object] = {"objectId": "LAB", "vatRate": rate, "priceIndex": index}
        if self.rng.random() < 0.05:
            head["reduction"] = "0.97"
        return _tag("GgeEstimate", head, body)

    def _stated_price(self, p: Position, index: Decimal | None) -> tuple[dict[str, object], str]:
        """The price of a position in one of the ways an estimate states it, and at times a figure beside
        it that no price is made with."""
        rng, worth = self.rng, p.price * p.qty
        ways: tuple[dict[str, object], ...] = (
            {"unitPrice": p.price},
            {"unitPrice": p.price, "total": worth},
            {"unitPrice": p.price, "basePrice": p.price / 4},
            {"basePrice": p.price / 4, "index": 4},
            {"total": worth},
        )
        stated = rng.choice(ways)
        if index is not None and (base := (p.price / index).quantize(Decimal("1e-9"))) * index == p.price:
            stated = {"basePrice": base}
        beside = ""
        if rng.random() < 0.1:
            stated, beside = {"unitPrice": p.price}, ""
            name, value = rng.choice((("K", "1.15"), ("winter", "15%"), ("total", worth + p.qty + 9)))
            if rng.random() < 0.5:
                stated[name] = value
            else:
                beside = _tag("Coefficients", {}, _tag("Coefficient", {"value": "1.15"}))
        return stated, beside

    # --- the journal ---

    def _journal(self) -> Journal | None:
        """The journal as rows with their own units, or as the mapping of volumes 1C sends."""
        rng = self.rng
        if rng.random() < 0.05:
            return None
        rows: list[JournalRow] = []
        rates: list[str] = []  # of the rows, however they write it
        as_rows = rng.random() < 0.5
        for p in rng.sample(self.positions, rng.randint(0, len(self.positions))):
            unit, size = rng.choice(MEASURES[p.measure]) if as_rows and rng.random() < 0.6 else ("", p.size)
            share = rng.choice((*SHARES[:3], 2 if self.slip(0.5) else SHARES[0]))
            qty = _in_units(p.qty * p.size * share, size)
            p.left, p.paid = max(p.left - qty * size, ZERO), p.paid + qty * size
            rates.append(p.code)
            rows.append(
                JournalRow(
                    self._spelled(p.code),
                    qty,
                    rng.choice(("", "8")) if self.slip(0.3) else p.section,
                    "" if self.slip(0.4) else p.number,
                    self._called(p) if as_rows else "",
                    unit="компл" if as_rows and self.slip(0.1) else unit,
                )
            )
        if rng.random() < 0.2:  # a work of another estimate, and one written down with no volume
            # Only its rate tells it from the works of this estimate, and that takes rates in both.
            told_apart = any(p.code != "--" for p in self.positions) or self.noise
            volume = Decimal(3) if told_apart else ZERO
            rows.append(JournalRow(STRANGER, volume, rng.choice(("", "1")), rng.choice(("", "5"))))
            rows.append(JournalRow(rng.choice(self.positions).code, ZERO, unit="компл" if as_rows else ""))
            rates += [row.code for row in rows[-2:]]
        if self.slip(0.1):
            rows.append(
                JournalRow(
                    "",
                    Decimal(rng.choice((0, 2))),
                    rng.choice(("", "2")),
                    rng.choice(("", "", "99")),
                    "Вывоз мусора",
                )
            )
        if as_rows:
            return rows
        volumes: dict[str, Decimal] = {}
        for row in rows:
            volumes[row.key] = volumes.get(row.key, ZERO) + row.qty
        for row, rate in zip(rows, rates, strict=False):  # the last row may be of no rate at all
            # Beside the positions of a rate may stand its sum: of its section, or of the whole rate.
            # Where the estimate has the rate outside its sections, the bare code means that place.
            if not (rate in (*RATES, STRANGER) and row.position and rng.random() < 0.3):
                continue
            same = [r for r, of in zip(rows, rates, strict=False) if of == rate]
            whole = not any(p.code == rate and not p.section for p in self.positions)
            if not whole or rng.random() < 0.5:
                same = [r for r in same if r.section == row.section]
                place = f"{row.section}::{rate}" if row.section else rate
            else:
                place = rate
            if place not in volumes and place.lower() not in volumes:
                stated = sum((r.qty for r in same), ZERO) + (1 if self.slip(0.3) else 0)
                other = stated / 2 if rng.random() < 0.3 else ZERO  # half of it in another spelling
                volumes[place] = stated - other
                if other:
                    volumes[place.lower()] = other
        return volumes

    def _spelled(self, code: str) -> str:
        return self.rng.choice(SPELLINGS.get(code, (code,)))

    def _called(self, p: Position, grade: str = "") -> str:
        """The name of a work in an act or in a journal: the estimate's, word for word or with more after
        it, none at all beside a number, and by a slip that of another work."""
        rng = self.rng
        name = f"{p.name} {p.grade}" if self.by_schema and p.grade else p.name
        if self.slip(0.1):
            name = rng.choice(NAMES)
        if grade and not self.by_schema:
            name = f"{name} {grade}"
        elif rng.random() < 0.4:
            more = (name.lower(), name.replace(",", " -")) if not p.number else ("", f"{name}, захватка 3")
            name = rng.choice(more)
        return name

    # --- the lines ---

    def _bill(self, act: str) -> str:
        """The lines of an ordinary act."""
        rng = self.rng
        lines: list[str] = []
        for p in rng.choices(self.positions, k=rng.randint(1, 5)):
            unit, size = rng.choice(MEASURES[p.measure])
            volume = p.qty * p.size * rng.choice(SHARES)
            qty = _in_units(volume if self.slip(0.4) else min(volume, p.left), size)
            if qty <= ZERO:
                continue
            p.left = max(p.left - qty * size, ZERO)
            price = (p.price * size / p.size).quantize(CENT)
            line = BilledLine(p, unit, size, qty, self._priced(price, qty), qty)
            self.billed.setdefault(act, []).append(line)
            lines += self._lines(len(lines) + 1, line, qty)
        return "".join(lines)

    def _lines(self, first: int, line: BilledLine, qty: Decimal) -> list[str]:
        """A line of an act, or the many small ones it is split into, each two kopecks dearer than it
        should be: each is within its tolerance, and fifty of them make a rouble."""
        many = self.rng.choice((50, 51, 60))
        part = (qty / many).quantize(Decimal("0.0001"), ROUND_DOWN)
        if part and self.slip(0.05):
            return [self._line(first + n, line, part, 2 * CENT) for n in range(many)]
        return [self._line(first, line, qty)]

    def _priced(self, price: Decimal, qty: Decimal, chance: float = 0.1) -> Decimal:
        if self.slip(chance):
            edge = int(2 / qty)  # two kopecks on the whole line, when it is less than one unit
            return price + Decimal(self.rng.choice((1, 2, 3, edge, edge + 1, 150, 40_000))) / 100
        if self.slip(chance):
            return (price * Decimal("0.9")).quantize(CENT)
        return price

    def _take_back(self, act: str) -> str:
        """The lines of a correction: parts of what the act it names has billed, or for an accepted
        act of what the journal holds."""
        rng = self.rng
        lines: list[str] = []
        known = self.billed.get(act)
        for _ in range(rng.randint(1, 3)):
            if known is None or self.slip(0.1):
                p = rng.choice(self.positions)
                unit, size = rng.choice(MEASURES[p.measure])
                price = (p.price * size / p.size).quantize(CENT)
                line = BilledLine(
                    p, unit, size, _in_units(p.qty * p.size, size), price, _in_units(p.paid, size)
                )
            else:
                line = rng.choice(known)
            qty = line.qty * rng.choice(SHARES)
            qty = (qty if self.slip(0.4) else min(qty, line.left)).quantize(Decimal("0.000001"), ROUND_DOWN)
            if qty <= ZERO:
                continue
            line.left -= qty
            if known is None:
                line.position.paid -= qty * line.size
            back = replace(line, price=self._priced(line.price, qty, 0.25))
            lines += self._lines(len(lines) + 1, back, -qty)
        return "".join(lines)

    def _line(self, n: int, line: BilledLine, qty: Decimal, extra: Decimal = ZERO) -> str:
        rng, p = self.rng, line.position
        sign = -1 if qty < ZERO else 1
        total = (qty * line.price).quantize(CENT) + extra
        if self.slip(0.15 if sign > 0 else 0.4):
            total += Decimal(rng.choice((1, -1, 2, -2, 3, -3, 250_000, -250_000))) / 100
        if sign * total <= ZERO:
            total = sign * CENT
        fields: dict[str, object] = {
            "lineNo": n,
            "code": "ГЭСН99-99-999-99" if self.slip(0.05) else self._spelled(p.code),
            "unit": rng.choice(("компл", "0 м3", "")) if self.slip(0.05) else line.unit,
            "qty": f"{qty.normalize():f}",
            "unitPrice": line.price,
            "total": total,
            "section": rng.choice(("", "7")) if self.slip(0.2) else p.section,
            "estimatePosition": rng.choice(("", "99")) if self.slip(0.2) else p.number,
        }
        if p.grade:
            stated = (
                rng.choice(GRADES[p.grade]) if self.slip(0.3) else rng.choice((p.grade, GRADES[p.grade][0]))
            )
            fields.update({"grade": stated} if rng.random() < 0.8 else {"name": self._called(p, stated)})
        if p.code == "--" and "name" not in fields:
            fields["name"] = self._called(p)
        return _tag("Line", fields)

    # --- the acts ---

    def _act(self, number: str, lines: str, corrects: str = "") -> str:
        rng = self.rng
        day = date(2025, 11, 1) + timedelta(rng.randint(0, 120)) if rng.random() < self.dated else None
        fields: dict[str, object] = {"actId": number, "date": "" if day is None else day.isoformat()}
        if rng.random() < 0.05:
            fields["numberFrom"] = "file"
        if corrects:
            fields.update({"actType": "STORNO", "refActId": corrects})
            day = self.vat_days.get(corrects)
        else:
            day = max((d for d in (day, self.accepted_on) if d is not None), default=None)
            self.vat_days[number] = day
        totals = [Decimal(part.split('"')[0]) for part in lines.split(' total="')[1:]]
        claimed = sum(totals, ZERO)
        sign = -1 if claimed < ZERO else 1
        rate = vat_rate_on(self.vat_rate, day)
        net, vat = claimed, None
        if rng.random() < 0.3:
            edge = max(2, len(totals) // 2)  # half a kopeck a line, and two kopecks at least
            wrong = rng.choice((1, edge, edge + 1, 90_000)) if self.slip(0.3) else 0
            net = fields["actTotal"] = claimed + sign * Decimal(wrong) / 100
        if rng.random() < 0.4:  # an act states its VAT whether the customer has named a rate or not
            wrong = rng.choice((1, 2)) if self.slip(0.3) else 0
            vat = fields["vatTotal"] = (claimed * (rate or 20) / 100).quantize(CENT) + sign * wrong
        if rng.random() < 0.3:  # with the VAT row, or with none: then the total holds VAT or does not
            if vat is None:
                vat = (net * (rate or ZERO) * rng.choice((0, 1)) / 100).quantize(CENT)
            wrong = rng.choice((2, 3, -2, -3, 50_000)) if self.slip(0.3) else 0
            fields["actTotalWithVat"] = net + vat + sign * Decimal(wrong) / 100
        return _tag("KS2Act", fields, lines)

    def package(self) -> Package:
        rng = self.rng
        journal = self._journal()
        acts: list[str] = []
        for a in range(1, rng.randint(2, 5)):
            number = rng.choice(("КС-1", "KC-0")) if self.slip(0.05) else f"КС-{a}"
            if lines := self._bill(number):
                acts.append(self._act(number, lines))
        accepted: set[str] | None = {"КС-0", "КС-00"}
        if rng.random() < 0.3:  # an earlier act is named only in packages with a slip
            accepted = rng.choice((set(), None))
        earlier = ("КС-0",) if accepted or self.noise else ()
        for a in range(rng.choice((0, 0, 1, 2, 3)) if self.billed or earlier else 0):
            named = rng.choice((*self.billed, *self.billed, *earlier))
            if self.slip(0.2):  # an act nobody has seen, or a correction: it cannot be corrected itself
                named = rng.choice(("КС-77", "КС-1С"))
            if lines := self._take_back(named):
                acts.append(self._act(f"КС-{a + 1}С", lines, named))
        if self.slip(0.1):
            acts.append("<KS2Act actId='broken'><Line")
        if self.slip(0.1) and acts:  # a file put into the package twice, or its act sent again
            again = rng.choice(acts)
            acts.append(again if rng.random() < 0.5 else again.replace("<KS2Act ", "<KS2Act  "))
        rng.shuffle(acts)
        rate = None if self.vat_in_estimate else self.vat_rate
        return Package(
            self._estimate(), acts, journal, accepted, self.accepted_on, rate, right=not self.noise
        )


def _in_units(volume: Decimal, size: Decimal) -> Decimal:
    """A volume in base units as a quantity of a unit, never more than the volume."""
    return (volume / size).quantize(Decimal("0.000001"), ROUND_DOWN)


def random_package(rng: random.Random) -> Package:
    while not (package := _Maker(rng).package()).acts:
        pass  # the journal has taken all there is to bill
    return package
