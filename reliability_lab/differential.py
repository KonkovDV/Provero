"""The same inputs through two versions of the code: every result and every error must match byte for byte.

A speed-up, a refactoring or a cleanup must not change what the check finds. This builds one corpus
of inputs, writes it once and runs it through this working tree and through an earlier revision (a git
worktree), each in its own `python -S` process, and compares the canonical form of every outcome:

- the calls the 600-package bench makes, as it makes them;
- every example in examples/, alone, with the KS-6a journal and with a VAT rate, and damaged copies of
  them the way tests/test_fuzz_parsers.py damages them;
- the packages of the scale benchmark, the year's archive included;
- random packages built to hit the corners: attribute names in any case, the same name twice, blank
  values, sections, storno acts, grades in work names, scaled units, cited positions, KS-6a journals;
- packages at the edges of what the check counts: units that carry a line past ten trillion, unit
  multipliers beyond a million either way, a correction to an act whose lines all stopped, a
  correction placed before its act, a journal that gives a code in two sections by code alone, a rate
  given twice in one section.

An outcome is the full audit result (every finding, sum and checked act, timing left out) or the type
and text of the error; the estimate and act parsers are compared on their own as well.

A change meant to keep every answer (a speed-up, a refactoring) must show no difference. A change of
the rules is accounted for in one of two ways:

- `--reference-model`: every changed answer of the newer version is worked out again by its reference
  model (reliability_lab/oracle.py), and one the model does not give fails;
- `--expect TYPE` (repeatable): the package must carry a finding of that type in the newer version or
  have carried it in the earlier one (a rule added, or a false finding gone). `--expect "TYPE:text"`
  takes only findings whose detail has the text, and a type of error (`ValueError:Duplicate estimate
  item`) stands for an input one of the versions refused with it. Such a package is also compared line
  by line: if lines without the expected finding changed too, the package is counted apart, as a mixed
  change, and the report shows how each such line changed.

Any other difference fails. A field of the result that was added, dropped or given other values on
purpose is named with `--new-field NAME`: it is left out of the comparison, and the report says so.

    python -m reliability_lab.differential --base 9e73f60 --head 0a1a2dc
    python -m reliability_lab.differential --base 0a1a2dc --expect STORNO_EXCEEDS_REF_ACT
    python -m reliability_lab.differential --base f352c3e --reference-model
    python -m reliability_lab.differential --base 9e73f60 --quick   # a smaller corpus, no report

The report goes to reliability_lab/reports/differential/<base>..<head>.md, with a .json beside it.
"""

from __future__ import annotations

import argparse
import json
import pickle  # nosec B403 - the corpus is written and read by this module only
import random
import subprocess  # nosec B404 - runs this repository's code and git, never input text
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reliability_lab" / "reports"
EXAMPLES = ROOT / "examples"

Package = tuple[str, str, list[str], dict[str, Any]]  # label, estimate, acts, keyword arguments


class Outcome(NamedTuple):
    """What a version answered to one input."""

    digest: str  # of the whole answer, the words of every finding included
    decision: str  # of what decides: the verdict, the sums, and each finding's act, line, type and money
    expected: bool  # whether an expected finding or error is in it
    lines: dict[str, Any]  # «act|line» -> [digest, types, whether an expected finding is among them]
    error: str


# Runs in a fresh `python -S` with one tree on the path: prints an Outcome for every input.
_CHILD = r"""
import dataclasses, hashlib, json, pickle, sys
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
import provero.gge_parser as g
asked = json.loads(sys.argv[3])
EXPECT = [tuple(e.partition(":")[::2]) for e in asked["expect"]]
NEW_FIELDS = {"elapsed_ms", *asked["new_fields"]}

def expected(kind, text):
    return any(kind == wanted and part in text for wanted, part in EXPECT)

def canon(obj):
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        out = {"__type__": type(obj).__name__}
        for f in dataclasses.fields(obj):
            if f.name not in NEW_FIELDS:
                out[f.name] = canon(getattr(obj, f.name))
        return out
    if isinstance(obj, Decimal):
        return "D:" + repr(obj)
    if isinstance(obj, dict):
        return {repr(k): canon(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [canon(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(repr(v) for v in obj)
    if hasattr(obj, "isoformat"):
        return "T:" + obj.isoformat()
    return obj

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

def outcome(fn, *args, **kwargs):
    hit, lines, error, decision = False, {}, "", None
    try:
        result = fn(*args, **kwargs)
        value = canon(result)
        found = getattr(result, "findings", [])
        if hasattr(result, "verdict"):
            sums = (result.verdict, result.acts_clean, result.confirmed_overpayment_rub,
                    result.estimated_material_risk_rub, result.total_claimed_rub)
            decision = digest([str(s) for s in sums] + sorted(
                [f.act_id, f.line_no, f.finding_type, str(f.overpayment_rub)] for f in found))
        by_line = {}
        for f in found:
            by_line.setdefault(f"{f.act_id}|{f.line_no}", []).append(canon(f))
        lines = {
            k: [
                digest(v)[:16],
                sorted({x["finding_type"] for x in v}),
                any(expected(x["finding_type"], x["detail"]) for x in v),
            ]
            for k, v in by_line.items()
        }
        hit = any(line[2] for line in lines.values())
    except Exception as exc:
        value = {"error": type(exc).__name__, "message": str(exc)}
        error = type(exc).__name__
        hit = expected(error, str(exc))
    return [digest(value), decision or digest(value), hit, lines, error]

with open(sys.argv[2], "rb") as handle:
    corpus = pickle.load(handle)
hashes = [outcome(g.audit_construction_package, e, a, **k) for _, e, a, k in corpus["packages"]]
for kind, text in corpus["parser_inputs"]:
    hashes.append(outcome(g.parse_estimate_full if kind == "estimate" else g.parse_ks2_act_full, text))
print(json.dumps(hashes))
"""

# Runs in a fresh process with the newer tree on the path: for each of the packages asked about, what
# its reference model says against its answer; null where the version refuses the call itself.
_MODEL_CHILD = r"""
import json, pickle, sys
sys.path.insert(0, sys.argv[1])
from provero.audit import audit_construction_package
from reliability_lab.oracle import disagreements
with open(sys.argv[2], "rb") as handle:
    packages = pickle.load(handle)["packages"]
said = {}
for i in json.loads(sys.argv[3]):
    _, estimate, acts, settings = packages[i]
    try:
        answer = audit_construction_package(estimate, acts, **settings)
    except ValueError:
        said[i] = None
        continue
    said[i] = disagreements(estimate, acts, answer, **settings)
print(json.dumps(said))
"""


# --- the corpus -------------------------------------------------------------------------------------


def bench_calls() -> tuple[list[Package], list[tuple[str, str]]]:
    """The packages the bench checks, recorded as it runs (its own seed)."""
    import reliability_lab.runner as runner

    packages: list[Package] = []
    original = runner.audit_construction_package

    def audit(gge_xml: str, ks2_acts_xml: list[str], **settings: Any) -> Any:
        package = ("стенд", gge_xml, list(ks2_acts_xml), settings)
        if not packages or packages[-1] != package:  # the bench runs each one twice
            packages.append(package)
        return original(gge_xml, ks2_acts_xml, **settings)

    runner.audit_construction_package = audit  # type: ignore[assignment]
    try:
        rng = random.Random(20261218)
        runner.run_construction_suite(rng)
        runner.run_red_team_suite(rng)
    finally:
        runner.audit_construction_package = original
    parser_inputs = [("estimate", package[1]) for package in packages]
    parser_inputs += [("act", act) for package in packages for act in package[2]]
    return packages, parser_inputs


def _mutations(data: bytes, rng: random.Random, rounds: int) -> list[bytes]:
    """Damaged copies, as tests/test_fuzz_parsers.py makes them."""
    out = []
    for _ in range(rounds):
        buf = bytearray(data)
        for _ in range(rng.randint(1, 4)):
            if not buf:
                break
            kind, i = rng.randrange(5), rng.randrange(len(buf))
            if kind == 0:
                buf[i] = rng.randrange(256)
            elif kind == 1:
                del buf[i : i + rng.randint(1, 64)]
            elif kind == 2:
                buf[i:i] = buf[i : min(len(buf), i + rng.randint(1, 64))]
            elif kind == 3:
                buf[i:i] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 16)))
            else:
                del buf[i:]
        out.append(bytes(buf))
    return out


def example_inputs(rounds: int) -> tuple[list[Package], list[tuple[str, str]]]:
    from provero.gge_parser import decode_xml_bytes
    from provero.tabular_io import tabular_ks2_to_xml

    estimates = [
        decode_xml_bytes(p.read_bytes(), p.name)
        for p in sorted(EXAMPLES.iterdir())
        if p.suffix in (".xml", ".gge") and "ks2" not in p.name
    ]
    acts = [decode_xml_bytes(p.read_bytes(), p.name) for p in sorted(EXAMPLES.glob("ks2*.xml"))]
    acts += [
        tabular_ks2_to_xml(p) for p in sorted(EXAMPLES.glob("ks2*.csv")) + sorted(EXAMPLES.glob("ks2*.xlsx"))
    ]
    raw = json.loads((EXAMPLES / "ks6a_prior.json").read_text(encoding="utf-8"))
    prior = {k: Decimal(str(v)) for k, v in raw.items()} if isinstance(raw, dict) else {}
    packages: list[Package] = []
    parser_inputs = [("estimate", e) for e in estimates] + [("act", a) for a in acts]
    for e in estimates:
        for a in acts:
            packages.append(("пример", e, [a], {}))
            packages.append(("пример с КС-6а", e, [a], {"prior_ks6a_cumulative": prior}))
            packages.append(
                ("пример с НДС", e, [a], {"vat_rate_pct": Decimal("20"), "prior_ks6a_cumulative": {}})
            )
        packages.append(("все акты примера", e, acts, {"prior_ks6a_cumulative": {}}))
    rng = random.Random(20261219)
    for e in estimates[:4]:
        for m in _mutations(e.encode("utf-8"), rng, rounds):
            text = m.decode("utf-8", "replace")
            parser_inputs.append(("estimate", text))
            packages.append(("испорченная смета", text, [acts[0]], {}))
    for a in acts:
        for m in _mutations(a.encode("utf-8"), rng, rounds):
            text = m.decode("utf-8", "replace")
            parser_inputs.append(("act", text))
            packages.append(("испорченный акт", estimates[0], [text], {}))
    return packages, parser_inputs


def scale_inputs(quick: bool) -> list[Package]:
    from reliability_lab import scale

    sizes = scale.SIZES[:2] if quick else scale.SIZES
    out: list[Package] = []
    for label, positions, acts, lines, kind in sizes:
        estimate, texts = scale.package(positions, acts, lines, kind)
        out.append((label, estimate, texts, {"prior_ks6a_cumulative": {}}))
    return out


_CASES: tuple[Callable[[str], str], ...] = (str, str.lower, str.upper, lambda s: s[:1].upper() + s[1:])
_UNITS = (
    "м3",
    "м³",
    "куб.м",
    "100 м3",
    "1000 м3 грунта",
    "т",
    "тн",
    "кг",
    "м2",
    "кв. м",
    "шт",
    "шт.",
    "компл",
)
_UNITS_ANY = (
    *_UNITS,
    "1 т конструкций",
    "м",
    "п.м.",
    "100 м",
    "10 шт",
    "пог. м",
    "0 м3",
    "-5 м3",
    "abc",
    "",
    " ",
)
_GRADES = ("B25", "В25", "B 25", "B30", "B15", "A500C", "А500С", "A240", "D500", "M300", "B7,5", "", " ")
_NAMES = (
    "Бетон B25 для фундамента",
    "Бетон В30",
    "Арматура A500C",
    "Кладка D500 и D600",
    "Работа",
    "",
    "Бетон B15, B25",
)


def _attr(rng: random.Random, name: str, value: str) -> str:
    """An attribute in a random case, now and then after another case of the same name."""
    key = rng.choice(_CASES)(name)
    parts = []
    if rng.random() < 0.08:
        other = rng.choice(_CASES)(name)
        if other != key:
            parts.append(f'{other}="{rng.choice(["", " ", value + "9"])}"')
    parts.append(f'{key}="{value}"')
    return " ".join(parts)


@dataclass(frozen=True)
class _Ref:
    """An estimate position as the generator wrote it: what a clean line has to repeat."""

    section: str
    code: str
    unit: str
    price: str | None  # the unit price, when the position states one directly
    approved: int
    grade: str | None


def _estimate(rng: random.Random, n: int) -> tuple[str, list[_Ref]]:
    sections = [""] if rng.random() < 0.5 else ["1", "2", "3"]
    codes = [f"ГЭСН 06-01-{rng.randint(1, max(2, n // 2)):03d}-0{rng.randint(1, 3)}" for _ in range(n)]
    seen: set[tuple[str, str]] = set()
    by_section: dict[str, list[str]] = {s: [] for s in sections}
    refs = []
    for i in range(n):
        section, code = rng.choice(sections), codes[i]
        if (section, code) in seen:
            continue
        seen.add((section, code))
        unit = rng.choice(_UNITS)
        approved = rng.randint(0, 5000)
        attrs = [
            _attr(rng, "code", code),
            _attr(rng, "name", rng.choice(_NAMES)),
            _attr(rng, "unit", unit),
            _attr(rng, "qty", str(approved)),
        ]
        price: str | None = None
        grade: str | None = None
        r = rng.random()
        if r < 0.7:
            price = f"{rng.randint(1, 99999)}.{rng.randint(0, 99):02d}"
            attrs.append(_attr(rng, rng.choice(["unitPrice", "price", "priceCurr"]), price))
        elif r < 0.85:
            attrs.append(
                _attr(
                    rng, rng.choice(["basePrice", "pz"]), f"{rng.randint(1, 9999)}.{rng.randint(0, 99):02d}"
                )
            )
            if rng.random() < 0.5:
                attrs.append(_attr(rng, "index", f"{rng.randint(1, 15)}.{rng.randint(0, 99):02d}"))
        if rng.random() < 0.6:
            grade = rng.choice(_GRADES)
            attrs.append(_attr(rng, rng.choice(["grade", "materialGrade"]), grade))
        if rng.random() < 0.7:
            attrs.append(_attr(rng, rng.choice(["number", "num"]), str(rng.randint(1, max(2, n)))))
        rng.shuffle(attrs)
        tag = rng.choice(["Item", "Item", "Position", "item"])
        body = ""
        if r >= 0.85:
            body = (
                f"<Cost>{rng.randint(1, 999999)}.{rng.randint(0, 99):02d}</Cost>"
                if rng.random() < 0.8
                else "<Total>7</Total>"
            )
        by_section[section].append(
            f"<{tag} {' '.join(attrs)}>{body}</{tag}>" if body else f"<{tag} {' '.join(attrs)}/>"
        )
        refs.append(_Ref(section, code, unit, price, approved, grade))
    root = [_attr(rng, "objectId", f"OBJ-{rng.randint(1, 99)}")]
    if rng.random() < 0.5:
        root.append(
            _attr(rng, "vatRate", rng.choice(["20", "22", "0", "5"]) if rng.random() < 0.95 else "120")
        )
    if rng.random() < 0.3:
        root.append(_attr(rng, "index", rng.choice(["1.5", "8,12", "2"]) if rng.random() < 0.9 else "0"))
    if sections == [""]:
        body = "\n".join(by_section[""])
    else:
        body = "\n".join(
            f"<Section {_attr(rng, rng.choice(['number', 'code', 'caption']), s)}>{''.join(by_section[s])}</Section>"
            for s in sections
        )
    return f"<GgeEstimate {' '.join(root)}>{body}</GgeEstimate>", refs


def _act(rng: random.Random, act_id: str, refs: list[_Ref], lines: int, storno: str | None) -> str:
    rows = []
    for k in range(lines):
        ref = rng.choice(refs) if refs else _Ref("", "X", "м3", None, 0, None)
        section, code, unit = ref.section, ref.code, ref.unit
        r = rng.random()
        if r < 0.08:
            code = rng.choice(["--", "—", "", " - "])
        elif r < 0.12:
            code = code.lower().replace(" ", "")
        elif r < 0.15:
            code = "ГЭСН 99-99-999-99"
        qty, price = rng.randint(1, 300), rng.randint(1, 99999)
        if storno:
            qty = -qty
        total = qty * price + (rng.choice([1, -1, 1000]) if rng.random() < 0.05 else 0)
        attrs = [
            _attr(rng, "code", code),
            _attr(rng, "qty", str(qty)),
            _attr(rng, "unitPrice", f"{price}.00"),
            _attr(rng, "total", f"{total}.00"),
            _attr(rng, "unit", rng.choice([unit, unit, rng.choice(_UNITS_ANY)])),
        ]
        if rng.random() < 0.9:
            attrs.append(_attr(rng, "lineNo", str(k + 1 if rng.random() < 0.998 else 1)))
        if section and rng.random() < 0.7:
            attrs.append(_attr(rng, "section", section))
        if rng.random() < 0.5:
            attrs.append(_attr(rng, rng.choice(["grade", "materialGrade"]), rng.choice(_GRADES)))
        if rng.random() < 0.5:
            attrs.append(_attr(rng, "name", rng.choice(_NAMES)))
        if rng.random() < 0.3:
            attrs.append(_attr(rng, rng.choice(["estimatePosition", "position"]), str(rng.randint(1, 60))))
        rng.shuffle(attrs)
        rows.append(f"<Line {' '.join(attrs)}/>")
    head = [_attr(rng, "actId", act_id)]
    if storno:
        head += [_attr(rng, "actType", "STORNO"), _attr(rng, "refActId", storno)]
    if rng.random() < 0.4:
        head.append(
            _attr(
                rng,
                "date",
                rng.choice(["2025-12-31", "2026-01-15", "15.03.2026", "31.12.2025", "2026-13-01"]),
            )
        )
    if rng.random() < 0.3:
        head.append(_attr(rng, "vatTotal", str(rng.randint(0, 99999))))
    if rng.random() < 0.2:
        head.append(_attr(rng, "actTotal", str(rng.randint(0, 999999))))
    if rng.random() < 0.1:
        head.append(_attr(rng, "actTotalWithVat", str(rng.randint(0, 999999))))
    return f"<KS2Act {' '.join(head)}>{''.join(rows)}</KS2Act>"


def _clean_line(rng: random.Random, n: int, ref: _Ref, qty: int) -> str:
    """A line that repeats its position: the code, section, unit, grade and price of the estimate."""
    price = ref.price or "0.00"
    total = (Decimal(price) * qty).quantize(Decimal("0.01"))
    attrs = [
        f'lineNo="{n}"',
        f'code="{ref.code}"',
        f'unit="{ref.unit}"',
        f'qty="{qty}"',
        f'unitPrice="{price}"',
        f'total="{total}"',
    ]
    if ref.section:
        attrs.append(f'section="{ref.section}"')
    if ref.grade and ref.grade.strip():
        attrs.append(f'grade="{ref.grade}"')
    return f"<Line {' '.join(attrs)}/>"


def _clean_act(
    rng: random.Random, act_id: str, priced: list[_Ref], lines: int
) -> tuple[str, list[tuple[_Ref, int]]]:
    """An act whose lines repeat their positions, with small volumes: it should pass."""
    billed = [
        (ref, rng.randint(1, max(1, ref.approved // 20)))
        for ref in rng.sample(priced, min(lines, len(priced)))
    ]
    rows = "".join(_clean_line(rng, n, ref, qty) for n, (ref, qty) in enumerate(billed, start=1))
    return f'<KS2Act actId="{act_id}">{rows}</KS2Act>', billed


def _correction(
    rng: random.Random, act_id: str, ref_act: str, billed: list[tuple[_Ref, int]], priced: list[_Ref]
) -> str:
    """A storno of the first act: within its lines, past one of them, or of a position it did not bill."""
    rows = []
    for n, (ref, qty) in enumerate(rng.sample(billed, rng.randint(1, len(billed))), start=1):
        mode = rng.random()
        if mode < 0.6:
            back = rng.randint(1, qty)  # within what the act billed
        elif mode < 0.8:
            back = qty + rng.randint(1, 5)  # more than it billed
        else:
            ref, back = rng.choice(priced), rng.randint(1, 5)  # perhaps a position it did not bill
        rows.append(_clean_line(rng, n, ref, -back))
    head = f'actId="{act_id}" actType="STORNO" refActId="{ref_act}"'
    return f"<KS2Act {head}>{''.join(rows)}</KS2Act>"


def random_inputs(cases: int) -> tuple[list[Package], list[tuple[str, str]]]:
    rng = random.Random(4242)
    packages: list[Package] = []
    parser_inputs: list[tuple[str, str]] = []
    for c in range(cases):
        estimate, refs = _estimate(rng, rng.randint(1, 60))
        parser_inputs.append(("estimate", estimate))
        priced = [r for r in refs if r.price is not None and r.approved >= 20]
        acts = []
        first: list[tuple[_Ref, int]] = []
        for a in range(rng.randint(1, 4)):
            act_id = f"R-{c}-{a if rng.random() < 0.95 else 0}"
            if a == 0 and priced and rng.random() < 0.5:
                act, first = _clean_act(rng, act_id, priced, rng.randint(1, 15))
            elif a > 0 and first and rng.random() < 0.4:
                act = _correction(rng, act_id, f"R-{c}-0", first, priced)
            else:
                storno = f"R-{c}-0" if a > 0 and rng.random() < 0.25 else None
                act = _act(rng, act_id, refs, rng.randint(1, 40), storno)
            acts.append(act)
            parser_inputs.append(("act", act))
        kwargs: dict[str, Any] = {}
        if rng.random() < 0.5:
            kwargs["prior_ks6a_cumulative"] = {
                (f"{s}::{code}" if s and rng.random() < 0.5 else code): Decimal(rng.randint(0, 6000))
                for s, code in (
                    (r.section, r.code) for r in rng.sample(refs, min(len(refs), rng.randint(0, 5)))
                )
            }
        if rng.random() < 0.3:
            kwargs["known_prior_act_ids"] = {f"R-{c}-0"}
        if rng.random() < 0.3:
            kwargs["vat_rate_pct"] = Decimal(rng.choice(["20", "22", "5"]))
        packages.append(("случайный пакет", estimate, acts, kwargs))
    return packages, parser_inputs


# (estimate unit, act unit): a multiplier, a multiplier beyond a million either way, a smaller unit.
_EDGE_UNITS = (
    ("м3", "1000 м3"),
    ("м3", "100 м3"),
    ("кг", "т"),
    ("т", "кг"),
    ("шт", "1000 шт"),
    ("м3", "0,000001 м3"),
    ("м3", "10000000 м3"),
    ("м3", "0,0000001 м3"),
    ("м3", "1" + "0" * 2000 + " м3"),
)


def edge_inputs(count: int) -> list[Package]:
    """Packages at the edges of what the check counts, on a seed of their own (the random packages
    stay as they were): lines whose units carry the quantity or the price past ten trillion, unit
    multipliers beyond a million either way, and a correction to an act whose lines all stopped."""
    rng = random.Random(7777)
    packages: list[Package] = []
    for n in range(count):
        est_unit, act_unit = rng.choice(_EDGE_UNITS)
        estimate = (
            f'<GgeEstimate objectId="EDGE-{n}"><Item code="GESN-01" unit="{est_unit}" '
            f'qty="{rng.choice([1000, 10**12])}" unitPrice="{rng.choice(["100.00", "9999999.00"])}"/></GgeEstimate>'
        )
        rows = []
        for k in range(1, rng.randint(1, 3) + 1):
            qty = rng.choice([rng.randint(1, 50), 10 ** rng.randint(9, 12) - 1])
            price = rng.choice([1, 100, 9_999_999])
            unit = act_unit if rng.random() < 0.7 else est_unit
            rows.append(
                f'<Line lineNo="{k}" code="GESN-01" unit="{unit}" qty="{qty}" '
                f'unitPrice="{price}.00" total="{qty * price}.00"/>'
            )
        acts = [f'<KS2Act actId="E-{n}">{"".join(rows)}</KS2Act>']
        kwargs: dict[str, Any] = {"prior_ks6a_cumulative": {"GESN-01": Decimal(rng.randint(0, 100))}}
        packages.append(("край диапазона", estimate, acts, kwargs))
    for n in range(count // 2):
        # The named act is in the package and in the accepted list, and none of its lines finds a
        # position: R-20 bounds the correction by what it billed, which is nothing.
        estimate = '<GgeEstimate objectId="EDGE-R"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'
        lines = rng.randint(1, 3)
        unplaced = "".join(
            f'<Line lineNo="{k}" code="GESN-9{k}" unit="м3" qty="10" unitPrice="100.00" total="1000.00"/>'
            for k in range(1, lines + 1)
        )
        back = rng.randint(1, 5)
        acts = [
            f'<KS2Act actId="K-{n}">{unplaced}</KS2Act>',
            f'<KS2Act actId="S-{n}" actType="STORNO" refActId="K-{n}">'
            f'<Line lineNo="1" code="GESN-01" unit="м3" qty="-{back}" unitPrice="100.00" total="-{back * 100}.00"/>'
            "</KS2Act>",
        ]
        kwargs = {"known_prior_act_ids": {f"K-{n}"}, "prior_ks6a_cumulative": {"GESN-01": Decimal(100)}}
        packages.append(("сторно к акту без позиций", estimate, acts, kwargs))
    for n in range(count // 2):
        # A correction before the act it corrects: the order of files must not decide.
        estimate = '<GgeEstimate objectId="EDGE-O"><Item code="GESN-01" unit="м3" qty="1000" unitPrice="100.00"/></GgeEstimate>'
        billed, back = rng.randint(5, 20), rng.randint(1, 25)
        base = (
            f'<KS2Act actId="B-{n}"><Line lineNo="1" code="GESN-01" unit="м3" qty="{billed}" '
            f'unitPrice="100.00" total="{billed * 100}.00"/></KS2Act>'
        )
        storno = (
            f'<KS2Act actId="C-{n}" actType="STORNO" refActId="B-{n}"><Line lineNo="1" code="GESN-01" '
            f'unit="м3" qty="-{back}" unitPrice="100.00" total="-{back * 100}.00"/></KS2Act>'
        )
        packages.append(
            ("сторно раньше своего акта", estimate, [storno, base], {"prior_ks6a_cumulative": {}})
        )
    for n in range(count // 2):
        # A code in two sections and a journal by code alone, by section, or both (the official form).
        estimate = (
            '<GgeEstimate objectId="EDGE-J">'
            '<Section Number="1"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
            '<Section Number="2"><Item code="GESN-01" unit="м3" qty="100" unitPrice="100.00"/></Section>'
            "</GgeEstimate>"
        )
        first, second = rng.randint(0, 100), rng.randint(0, 100)
        journal = rng.choice(
            [
                {"GESN-01": Decimal(first + second)},
                {"1::GESN-01": Decimal(first), "2::GESN-01": Decimal(second)},
                {
                    "1::GESN-01": Decimal(first),
                    "2::GESN-01": Decimal(second),
                    "GESN-01": Decimal(first + second),
                },
                {"Раздел 1::GESN-01": Decimal(first), "GESN-01": Decimal(first)},
            ]
        )
        qty, section = rng.randint(1, 60), rng.choice(["1", "2"])
        act = (
            f'<KS2Act actId="J-{n}"><Line lineNo="1" section="{section}" code="GESN-01" unit="м3" '
            f'qty="{qty}" unitPrice="100.00" total="{qty * 100}.00"/></KS2Act>'
        )
        packages.append(("журнал без разделов", estimate, [act], {"prior_ks6a_cumulative": journal}))
    for n in range(count // 2):
        # One rate twice in a section: at one price, at two, or without position numbers.
        kind = rng.choice(["one price", "two prices", "no numbers"])
        prices = ("100.00", "130.00" if kind == "two prices" else "100.00")
        numbers = ("", "") if kind == "no numbers" else ('number="3"', 'number="9"')
        items = "".join(
            f'<Item code="GESN-01" unit="м3" qty="{rng.randint(1, 50)}" unitPrice="{price}" {number}/>'
            for price, number in zip(prices, numbers, strict=True)
        )
        estimate = f'<GgeEstimate objectId="EDGE-2"><Section Number="1">{items}</Section></GgeEstimate>'
        qty = rng.randint(1, 60)
        cited = rng.choice(["", ' estimatePosition="3"', ' estimatePosition="9"'])
        act = (
            f'<KS2Act actId="T-{n}"><Line lineNo="1" code="GESN-01" unit="м3" qty="{qty}" '
            f'unitPrice="100.00" total="{qty * 100}.00"{cited}/></KS2Act>'
        )
        packages.append(("расценка дважды в разделе", estimate, [act], {"prior_ks6a_cumulative": {}}))
    return packages


def corpus(quick: bool = False) -> dict[str, Any]:
    packages, parser_inputs = bench_calls()
    more, inputs = example_inputs(40 if quick else 250)
    packages += more + scale_inputs(quick)
    parser_inputs += inputs
    more, inputs = random_inputs(300 if quick else 2500)
    # The edge packages go last: every input before them stays where earlier reports had it.
    return {
        "packages": packages + more + edge_inputs(20 if quick else 120),
        "parser_inputs": parser_inputs + inputs,
    }


# --- the comparison ---------------------------------------------------------------------------------


def _ask(child: str, tree: Path, corpus_file: Path, asked: Any) -> Any:
    """Run one of the scripts above on a tree of the code and read what it prints."""
    done = subprocess.run(  # nosec B603
        [sys.executable, "-S", "-c", child, str(tree), str(corpus_file), json.dumps(asked)],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if done.returncode:
        raise SystemExit(f"the check in {tree} failed: {done.stderr.strip()[-2000:]}")
    return json.loads(done.stdout)


def outcomes(tree: Path, corpus_file: Path, expect: list[str], new_fields: list[str]) -> list[Outcome]:
    asked = {"expect": expect, "new_fields": new_fields}
    return [Outcome(*fields) for fields in _ask(_CHILD, tree, corpus_file, asked)]


def _changed(before: list[Outcome], after: list[Outcome]) -> list[int]:
    return [i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a.digest != b.digest]


def _revision(rev: str) -> str:
    out = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(ROOT), "rev-parse", "--short", rev],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return out.stdout.strip()


def _working_copy() -> str:
    """This tree as a revision name: the commit, or the commit with the changes made since."""
    dirty = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(ROOT), "status", "--porcelain", "--", "provero"],
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()
    return _revision("HEAD") + ("+изменения" if dirty else "")


def _line_change(before: Outcome, after: Outcome, key: str) -> str:
    """«R-1-0 строка 3: DOUBLE_BILLING → нет» — how the findings of one act line changed."""
    act, _, line = key.rpartition("|")
    was = ", ".join(before.lines[key][1]) if key in before.lines else (before.error or "нет")
    now = ", ".join(after.lines[key][1]) if key in after.lines else "нет"
    if act == "PACKAGE":
        where = "пакет целиком"
    else:
        where = f"{act} строка {line}" if int(line) > 0 else f"{act}, акт целиком"
    if was == now:
        return f"{where}: {was}, другая сумма или пояснение"
    return f"{where}: {was} → {now}"


def classify(
    before: list[Outcome],
    after: list[Outcome],
    labels: list[str],
    model: dict[int, list[str] | None] | None = None,
) -> dict[str, Any]:
    """Sorts the changed outcomes: given by the reference model (when it was asked), explained by the
    expected findings alone, mixed with changes on other lines, or unexplained (neither the model's
    answer nor an expected finding in either version). An expected finding on an act as a whole
    (line 0: a repeated act is not read) stands for every line of the act."""
    changed = _changed(before, after)
    explained: list[int] = []
    mixed: list[tuple[int, list[str]]] = []
    unexplained: list[int] = []
    confirmed = {i for i, said in (model or {}).items() if said == []}
    for i in changed:
        a, b = before[i], after[i]
        if i in confirmed:
            continue
        if not (a.expected or b.expected):
            unexplained.append(i)
            continue
        rule_lines = {k for side in (a, b) for k, (_, _, hit) in side.lines.items() if hit}
        rule_acts = {k.rpartition("|")[0] for k in rule_lines if k.endswith("|0")}
        other = sorted(
            k
            for k in set(a.lines) | set(b.lines)
            if k not in rule_lines
            and k.rpartition("|")[0] not in rule_acts
            and a.lines.get(k, [None])[0] != b.lines.get(k, [None])[0]
        )
        if other:
            mixed.append((i, other))
        else:
            explained.append(i)
    return {
        "differences": len(changed),
        # The same findings with the same money: only their words, or their order, are other.
        "words_only": sum(before[i].decision == after[i].decision for i in changed),
        "model_asked": None if model is None else sum(i in model for i in changed),
        "model_agrees": None if model is None else len(confirmed.intersection(changed)),
        "explained": len(explained),
        "mixed": len(mixed),
        "mixed_examples": [
            f"{labels[i]}: "
            + "; ".join(_line_change(before[i], after[i], k) for k in other[:3])
            + (f" и ещё {len(other) - 3}" if len(other) > 3 else "")
            for i, other in mixed[:10]
        ],
        "base_errors_fixed": sum(1 for i in changed if before[i].error and not after[i].error),
        "unexplained": len(unexplained),
        "first_unexplained": [labels[i] for i in unexplained[:20]],
    }


def compare(
    base: str,
    head: str | None = None,
    quick: bool = False,
    expect: list[str] | None = None,
    new_fields: list[str] | None = None,
    reference_model: bool = False,
) -> dict[str, Any]:
    data = corpus(quick)
    model: dict[int, list[str] | None] | None = None
    asked = (expect or [], new_fields or [])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        corpus_file = folder / "corpus.pickle"
        corpus_file.write_bytes(pickle.dumps(data))
        trees = {}
        for name, rev in (("base", base), ("head", head)):
            if rev is None:
                continue
            trees[name] = folder / name
            subprocess.run(  # nosec B603 B607
                ["git", "-C", str(ROOT), "worktree", "add", "--detach", "--quiet", str(trees[name]), rev],
                check=True,
            )
        try:
            before = outcomes(trees["base"], corpus_file, *asked)
            after = outcomes(trees.get("head", ROOT), corpus_file, *asked)
            if reference_model:
                packages = [i for i in _changed(before, after) if i < len(data["packages"])]
                said = _ask(_MODEL_CHILD, trees.get("head", ROOT), corpus_file, packages)
                model = {int(i): problems for i, problems in said.items()}
        finally:
            for tree in trees.values():
                subprocess.run(  # nosec B603 B607
                    ["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tree)], check=False
                )
    names = {"estimate": "разбор сметы", "act": "разбор акта"}
    labels = [p[0] for p in data["packages"]] + [names[kind] for kind, _ in data["parser_inputs"]]
    by_label: dict[str, int] = {}
    for label in labels:
        by_label[label] = by_label.get(label, 0) + 1
    return {
        "schema": "provero.differential.v5",
        "base": _revision(base),
        "head": _revision(head) if head is not None else _working_copy(),
        "expect": sorted(expect) if expect else None,
        "new_fields": sorted(new_fields or []),
        "packages": len(data["packages"]),
        "parser_inputs": len(data["parser_inputs"]),
        "by_kind": by_label,
        **classify(before, after, labels, model),
    }


def _int(count: int) -> str:
    """A count with its thousands apart: 5810 -> «5 810»."""
    return f"{count:,}".replace(",", "\u00a0")


def _on(count: int, one: str, many: str) -> str:
    """The case a count asks for after «на»: «2 481 входе», «104 входах»."""
    return f"{_int(count)} {one if count % 10 == 1 and count % 100 != 11 else many}"


def _command(report: dict[str, Any]) -> str:
    """The command that repeats the run, an option of its own on a line when there are many."""
    options = ["--reference-model"] if report.get("model_agrees") is not None else []
    options += [f'--expect "{t}"' if " " in t else f"--expect {t}" for t in report["expect"] or []]
    options += [f"--new-field {name}" for name in report.get("new_fields") or []]
    run = f"python -m reliability_lab.differential --base {report['base']} --head {report['head']}"
    return (" \\\n    " if len(options) > 2 else " ").join([run, *options])


def _model_verdict(report: dict[str, Any]) -> str:
    """What the reference model said of the changed answers, and what is left without a reason."""
    changed, words = report["differences"], report["words_only"]
    agrees, asked, others = (
        report["model_agrees"],
        report["model_asked"],
        report["explained"] + report["mixed"],
    )
    text = (
        f"Изменились ответы на {_on(changed, 'входе', 'входах')}, в {_int(words)} из них — только слова или порядок "
        f"находок. Новые ответы на {_on(asked, 'пакете', 'пакетах')} пересчитала независимая модель "
        f"(`reliability_lab/oracle.py`): совпали {_int(agrees)}."
    )
    if others:
        text += (
            f" Ожидаемые находки или ошибки есть ещё на {_on(others, 'входе', 'входах')}: "
            + ", ".join(f"`{t}`" for t in report["expect"] or [])
            + "."
        )
    if report["unexplained"]:
        text += f" Без объяснения — {report['unexplained']}: {', '.join(report['first_unexplained'])}."
    return text


def render_markdown(report: dict[str, Any]) -> str:
    rows = "\n".join(f"| {kind} | {_int(count)} |" for kind, count in sorted(report["by_kind"].items()))
    expect = report["expect"] or []
    types = ", ".join(f"`{t}`" for t in expect)
    # One type: «`R` есть…»; several: «одна из находок `A`, `B` есть…».
    found = types if len(expect) < 2 else f"одна из находок {types}"
    without = f"находки {types}" if len(expect) < 2 else f"находок {types}"
    these = "с этой находкой" if len(expect) < 2 else "с этими находками"
    mixed, examples = report.get("mixed", 0), report.get("mixed_examples", [])
    agrees = report.get("model_agrees")
    if report["differences"] == 0:
        verdict = "Все результаты и все ошибки совпали байт в байт."
    elif agrees is not None:
        verdict = _model_verdict(report)
    elif report["unexplained"] == 0:
        verdict = (
            f"Изменились ответы на {_on(report['differences'], 'входе', 'входах')}, и в каждом из них {found} есть в новой "
            "версии или был в прежней; остальные результаты и ошибки совпали байт в байт."
        )
    else:
        verdict = (
            f"Изменились ответы на {_on(report['differences'], 'входе', 'входах')}, из них без {without} — "
            f"{report['unexplained']}: {', '.join(report['first_unexplained'])}."
            if expect
            else f"Расхождений: {report['differences']}. Первые: {', '.join(report['first_unexplained'])}."
        )
    if expect and report["differences"] and agrees is None:
        verdict += f" Только строки {these} изменились в {report['explained']}" + (
            f", а в {mixed} изменились и другие строки: они показаны под таблицей."
            if mixed
            else "; других строк изменения не коснулись."
        )
    fixed = report.get("base_errors_fixed", 0)
    if fixed:
        verdict += f" Прежняя версия падала на {fixed} из этих входов, новая их проверяет."
    new_fields = report.get("new_fields") or []
    if new_fields:
        verdict += " Не сравнивались поля, которые менялись намеренно: " + ", ".join(
            f"`{name}`" for name in new_fields
        )
        verdict += "."
    text = (
        f"# Сверка версий кода: {report['base']} и {report['head']}\n\n"
        "Одни и те же входы прошли через обе версии, каждая в своём процессе. "
        f"Пакетов: {_int(report['packages'])}, входов разборщиков: {_int(report['parser_inputs'])}. {verdict}\n\n"
        "Сравниваются все находки, суммы и проверенные акты, без времени, а если версия вернула ошибку — "
        "её тип и текст. Отдельно сравнивается, как прочитаны каждая смета и каждый акт.\n\n"
        f"Повторить сверку:\n\n```bash\n{_command(report)}\n```\n\n"
        "Если git не знает ревизию, её принесёт команда из [описания стенда](../../README.md#сверки-версий).\n\n"
        "| Входы | Сколько |\n| --- | ---: |\n"
        f"{rows}\n"
    )
    if examples:
        shown = ", первые примеры" if mixed > len(examples) else ""
        text += f"\nКак изменились другие строки{shown}:\n\n" + "".join(f"- {e}\n" for e in examples)
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare every outcome with an earlier revision.")
    parser.add_argument("--base", required=True, help="the earlier git revision")
    parser.add_argument("--head", default=None, help="the later revision; this working tree by default")
    parser.add_argument(
        "--expect",
        action="append",
        default=None,
        help="TYPE or TYPE:text, a finding or an error every changed answer may carry",
    )
    parser.add_argument(
        "--new-field", action="append", default=None, help="a result field changed on purpose"
    )
    parser.add_argument(
        "--reference-model",
        action="store_true",
        help="hold every changed answer to the reference model of the later revision",
    )
    parser.add_argument("--quick", action="store_true", help="a smaller corpus; no report is written")
    parser.add_argument("--out-dir", type=Path, default=REPORTS / "differential")
    args = parser.parse_args(argv)
    report = compare(args.base, args.head, args.quick, args.expect, args.new_field, args.reference_model)
    text = render_markdown(report)
    if not args.quick:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        stem = f"{report['base']}..{report['head']}"
        (args.out_dir / f"{stem}.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (args.out_dir / f"{stem}.md").write_text(text, encoding="utf-8")
    print(text)
    return 1 if report["unexplained"] else 0


if __name__ == "__main__":
    sys.exit(main())
