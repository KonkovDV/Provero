"""How well the model places act lines, measured on public rate names (provero_ai, version 0.2).

The plan of this measurement is docs/ai_evaluation_plan.md, committed before the test half was run.
In short:

- Rates: official ГЭСН names with their sources (data/ai/gesn_names.csv). Every ГЭСН table (a code
  without its last group) goes wholly to the tuning half or to the test half, by its hash, so rates
  that differ by one parameter never sit on both sides.
- Estimates: synthetic estimates of an object from the rates of one half.
- Lines: an act-style line for an estimate position (its answer is in the estimate), or for a rate
  of the same half that the estimate lacks (no right answer: the module must hold back). In each
  half every rate is written once as a line with an answer and at most once as one without.
  Every such line comes in two wordings: one from a seeded generator of distortions (abbreviation,
  typo, a qualifier cut off), one written by a language model of another family from a fixed prompt
  (data/ai/act_lines_llm.jsonl, scripts/make_ai_act_lines.py). A flagged model line is left out.
- Methods: the model, and two baselines without a model, character trigrams and word BM25. Every
  method gets the same unit filter and number check. Two variants of the model show what the
  number check and the «passage: » prefix change.
- The decision rule of each method is chosen on the tuning half by Learn then Test (Angelopoulos,
  Bates et al., 2021): along each of four score floors the margin threshold goes from strict to
  loose, and the walk stops at the first threshold where an exact one-sided upper bound (Clopper-
  Pearson, level DELTA / 4) of either risk passes its limit: ALPHA_PRESENT for lines with an answer
  that get a wrong proposal, ALPHA_ABSENT for lines without an answer that get any proposal. Of the
  thresholds that passed, the one with the most proposals wins. The guarantee assumes the lines are
  independent; here a rate appears in two wordings, so it is approximate.
- The test half reports what really happened, with 95 % intervals.

Every line's shortlist goes to ai_matching_lines.jsonl.gz. `python -m provero_ai evaluate --replay`
recomputes the report from that file with the standard library only; CI checks that the committed
report is exactly what the file gives.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
import random
import re
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from provero_ai.matcher import (
    SHORTLIST,
    Candidate,
    Policy,
    Scorer,
    choose,
    margin_of,
    numbers_agree,
    unit_compatible,
)

SEED = 20261220
ALPHA_PRESENT = 0.05  # lines with an answer that get a wrong proposal
ALPHA_ABSENT = 0.15  # lines without an answer that get any proposal
DELTA = 0.05  # the choice of the rule may break a limit with probability at most this
PRESENT_PER_ESTIMATE = 20
ABSENT_PER_ESTIMATE = 8
OTHERS_IN_ESTIMATE = 0.6  # share of the half's other rates an estimate holds
SCORE_FLOORS = (0.0, 0.10, 0.25, 0.50)  # quantiles of the best score on the tuning half
CONFIDENCE = 1 - DELTA / len(SCORE_FLOORS)  # each path tested at DELTA / 4 (Bonferroni)
MARGIN_STEPS = 41
BOOTSTRAP = 2000
METHODS = {
    "model": "модель",
    "hybrid": "модель и триграммы вместе (слияние рангов)",
    "model_no_numbers": "модель без сверки чисел",
    "model_passage": "модель, позиции с префиксом «passage: »",
    "trigram": "триграммы символов",
    "bm25": "BM25 по словам",
}

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "ai"
REPORTS = ROOT / "reliability_lab" / "reports"
LINES_FILE = "ai_matching_lines.jsonl.gz"


# --- the rates ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Rate:
    code: str  # «ГЭСН 06-01-001-01»
    name: str
    unit: str
    source: str

    @property
    def table(self) -> str:
        return self.code.rsplit("-", 1)[0]

    @property
    def collection(self) -> str:
        return " ".join(self.code.split("-", 1)[0].split())


def load_rates(path: Path = DATA / "gesn_names.csv") -> list[Rate]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    seen: dict[str, Rate] = {}
    for row in rows:
        code = " ".join(row["code"].split())
        if code and code not in seen and row["name"].strip():
            seen[code] = Rate(
                code, " ".join(row["name"].split()), row["unit"].strip(), row["source_url"].strip()
            )
    return sorted(seen.values(), key=lambda r: r.code)


def half_of(table: str) -> str:
    """A whole ГЭСН table goes to one half, by its hash: the same split whatever else the set holds."""
    return "tune" if hashlib.sha256(table.encode("utf-8")).digest()[0] % 2 == 0 else "test"


# --- act-style lines -------------------------------------------------------------------------------

_SWAPS: list[tuple[str, list[str]]] = [
    (r"\bУстройство\b", ["Устр-во", "Устр.", "Выполнение"]),
    (r"\bустройство\b", ["устр-во", "выполнение"]),
    (r"\bжелезобетонн\w*", ["ж/б"]),
    (r"\bметаллическ\w*", ["мет."]),
    (r"\bкирпичн\w*", ["кирп."]),
    (r"\bРазработка грунта\b", ["Выемка грунта", "Копка грунта"]),
    (r"\bМонтаж\b", ["Установка", "Монт."]),
    (r"\bУстановка\b", ["Монтаж", "Уст."]),
    (r"\bУкладка\b", ["Монтаж"]),
    (r"\bОкраска\b", ["Покраска"]),
    (r"\bПрокладка\b", ["Прокл."]),
    (r"\bтрубопровод\w*", ["тр-д"]),
    (r"\bдиаметром\b", ["д."]),
    (r"\bтолщиной\b", ["толщ."]),
    (r"\bвысотой\b", ["выс."]),
    (r"\bсечением\b", ["сеч."]),
    (r"\bвместимостью\b", ["вмест."]),
    (r"\bгрупп[аы] грунтов\b", ["гр. гр.", "группа грунта"]),
]
_PLACES = ["в осях 1-5", "секция 2", "на отм. +3,000", "по проекту", "корпус 14", "этаж 3", "по факту"]
_UNIT_SPELLINGS = {
    "м3": ["м3", "куб.м", "м³"],
    "м2": ["м2", "кв.м", "м²"],
    "т": ["т", "тн"],
    "шт": ["шт", "шт."],
}
STEPS = ("swap", "cut", "place", "lower", "typo", "brackets", "unit")
STEP_NAMES = {
    "swap": "сокращение или синоним",
    "cut": "отброшено уточнение в конце",
    "place": "добавлено место на объекте",
    "lower": "строчная буква в начале",
    "typo": "опечатка",
    "brackets": "убраны скобки",
    "unit": "другое написание единицы",
}


def act_unit(estimate_unit: str) -> str:
    """The unit an act writes for a rate's unit: «100 м3 грунта» -> «м3», «1 т» -> «т»."""
    text = estimate_unit.lower().replace("³", "3").replace("²", "2")
    for unit in ("м3", "м2", "км", "шт", "т", "м"):
        if re.search(rf"(?<![а-яa-z]){unit}(?![а-яa-z0-9])", text):
            return unit
    return estimate_unit


def variant(name: str, unit: str, rng: random.Random) -> tuple[str, str, tuple[str, ...]]:
    """One act-style way of writing an official rate name and its unit, with the steps it took."""
    text, unit = name, act_unit(unit)
    done: list[str] = []
    for step in rng.sample(STEPS, k=rng.choice([2, 3])):
        before = (text, unit)
        if step == "swap":
            options = [(p, alts) for p, alts in _SWAPS if re.search(p, text)]
            if options:
                pattern, alts = rng.choice(options)
                text = re.sub(pattern, rng.choice(alts), text, count=1)
        elif step == "cut" and ", " in text:
            parts = text.split(", ")
            text = ", ".join(parts[: rng.randint(1, len(parts) - 1)])
        elif step == "place":
            text = f"{text} {rng.choice(_PLACES)}"
        elif step == "lower":
            text = text[:1].lower() + text[1:]
        elif step == "typo":
            spots = [i for i, w in enumerate(text.split(" ")) if len(w) >= 6 and w.isalpha()]
            if spots:
                words = text.split(" ")
                i = rng.choice(spots)
                j = rng.randrange(1, len(words[i]) - 2)
                w = words[i]
                words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2 :]
                text = " ".join(words)
        elif step == "brackets":
            text = re.sub(r"\s*\([^)]*\)", "", text)
        elif step == "unit" and unit in _UNIT_SPELLINGS:
            unit = rng.choice(_UNIT_SPELLINGS[unit])
        if (text, unit) != before:
            done.append(step)
    return " ".join(text.split()), unit, tuple(sorted(done))


# --- synthetic estimates and their lines ----------------------------------------------------------


@dataclass(frozen=True)
class Line:
    line_id: str
    estimate: str
    half: str
    text: str
    unit: str
    kind: str  # «rules»: the distortion generator; «llm»: written by a language model
    rate: str  # the rate the line was written for
    table: str  # its ГЭСН table: the unit of the bootstrap
    gold: str | None  # the estimate position it means, or None when the estimate lacks it
    sibling: bool  # without an answer: another rate of the same table is in the estimate
    steps: tuple[str, ...]


def load_llm_lines(path: Path = DATA / "act_lines_llm.jsonl") -> dict[str, tuple[str, str]]:
    """Rate code -> (line, unit) written by a language model; flagged lines are left out."""
    out = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip():
            item = json.loads(raw)
            if not item["flags"]:
                out[" ".join(item["code"].split())] = (item["line"], item["unit"])
    return out


def build_sets(
    rates: Sequence[Rate], llm: dict[str, tuple[str, str]] | None = None, seed: int = SEED
) -> tuple[dict[str, list[str]], list[Line]]:
    """Estimates (id -> position codes) and the act lines written against them, in both wordings."""
    rng = random.Random(seed)
    halves: dict[str, list[Rate]] = defaultdict(list)
    for rate in rates:
        halves[half_of(rate.table)].append(rate)
    estimates: dict[str, list[str]] = {}
    lines: list[Line] = []
    for half in ("tune", "test"):
        own = sorted(halves[half], key=lambda r: r.code)
        order = own[:]
        rng.shuffle(order)
        used_absent: set[str] = set()
        chunks = [order[i : i + PRESENT_PER_ESTIMATE] for i in range(0, len(order), PRESENT_PER_ESTIMATE)]
        for number, chunk in enumerate(chunks, start=1):
            estimate_id = f"{half}-{number:02d}"
            chosen = {r.code for r in chunk}
            others = [r for r in own if r.code not in chosen]
            chosen |= {r.code for r in rng.sample(others, k=round(len(others) * OTHERS_IN_ESTIMATE))}
            estimates[estimate_id] = sorted(chosen)
            tables = {r.table for r in own if r.code in chosen}
            outside = [r for r in own if r.code not in chosen and r.code not in used_absent]
            near = [r for r in outside if r.table in tables]
            far = [r for r in outside if r.table not in tables]
            absent = rng.sample(near, k=min(ABSENT_PER_ESTIMATE // 2, len(near)))
            absent += rng.sample(far, k=min(ABSENT_PER_ESTIMATE - len(absent), len(far)))
            used_absent |= {r.code for r in absent}
            written = [(r, True) for r in chunk] + [(r, False) for r in absent]
            for k, (rate, present) in enumerate(written, start=1):
                text, unit, steps = variant(rate.name, rate.unit, rng)
                wordings = [("rules", text, unit, steps)]
                if llm is not None and rate.code in llm:
                    wordings.append(("llm", llm[rate.code][0], llm[rate.code][1], ("llm",)))
                for kind, text, unit, steps in wordings:
                    lines.append(
                        Line(
                            line_id=f"{estimate_id}-{k:02d}-{kind}",
                            estimate=estimate_id,
                            half=half,
                            text=text,
                            unit=unit,
                            kind=kind,
                            rate=rate.code,
                            table=rate.table,
                            gold=rate.code if present else None,
                            sibling=(not present) and rate.table in tables,
                            steps=steps,
                        )
                    )
    return estimates, lines


# --- scoring: every line's shortlist -----------------------------------------------------------------

Guess = tuple[str, float, bool]  # position code, score, «numbers agree»


def shortlist(
    estimates: dict[str, list[str]],
    lines: Sequence[Line],
    rates: dict[str, Rate],
    scorer: Scorer,
    check_numbers: bool,
) -> dict[str, list[Guess]]:
    """Line id -> the SHORTLIST most similar positions whose unit fits, with scores and number flags."""
    out: dict[str, list[Guess]] = {}
    by_estimate: dict[str, list[Line]] = defaultdict(list)
    for line in lines:
        by_estimate[line.estimate].append(line)
    for estimate_id, own in sorted(by_estimate.items()):
        positions = [rates[code] for code in estimates[estimate_id]]
        matrix = scorer([line.text for line in own], [r.name for r in positions])
        for line, row in zip(own, matrix, strict=True):
            usable = [
                (r, s) for r, s in zip(positions, row, strict=True) if unit_compatible(line.unit, r.unit)
            ]
            usable.sort(key=lambda pair: (-pair[1], pair[0].code))
            out[line.line_id] = [
                (r.code, round(float(s), 6), numbers_agree(line.text, r.name) if check_numbers else True)
                for r, s in usable[:SHORTLIST]
            ]
    return out


def cached(
    embed: Callable[[Sequence[str], str], list[tuple[float, ...]]],
) -> Callable[[Sequence[str], str], list[tuple[float, ...]]]:
    """Each text is embedded once: the estimates of a half share their positions."""
    store: dict[tuple[str, str], tuple[float, ...]] = {}

    def run(texts: Sequence[str], kind: str) -> list[tuple[float, ...]]:
        todo = sorted({t for t in texts if (kind, t) not in store})
        if todo:
            for text, vector in zip(todo, embed(todo, kind), strict=True):
                store[(kind, text)] = vector
        return [store[(kind, t)] for t in texts]

    return run


# --- statistics (standard library) -------------------------------------------------------------------


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    if k < 0:
        return 0.0
    if k >= n or p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    log_p, log_q = math.log(p), math.log1p(-p)
    head = math.lgamma(n + 1)
    return min(
        1.0,
        sum(
            math.exp(head - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q)
            for i in range(k + 1)
        ),
    )


def upper_bound(k: int, n: int, confidence: float = CONFIDENCE) -> float:
    """One-sided Clopper-Pearson upper bound of a share: k of n seen."""
    if n == 0:
        return 1.0
    if k >= n:
        return 1.0
    low, high = k / n, 1.0
    for _ in range(60):
        mid = (low + high) / 2
        if binom_cdf(k, n, mid) > 1 - confidence:
            low = mid
        else:
            high = mid
    return high


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95 % Wilson interval for a share; (0, 1) when nothing was tried."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - spread) / denom), min(1.0, (centre + spread) / denom)


def share(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "share": round(k / n, 4) if n else None,
        "low_95": round(low, 4),
        "high_95": round(high, 4),
    }


def mcnemar(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value for b and c discordant pairs."""
    if b + c == 0:
        return 1.0
    return min(1.0, 2 * binom_cdf(min(b, c), b + c, 0.5))


def quantile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


def bootstrap(
    lines: Sequence[Line], stat: Callable[[Sequence[Line]], float | None], seed: int
) -> list[float]:
    """95 % interval by resampling whole ГЭСН tables: rates of one table fail together."""
    groups: dict[str, list[Line]] = defaultdict(list)
    for line in lines:
        groups[line.table].append(line)
    keys = sorted(groups)
    rng = random.Random(seed)
    values = []
    for _ in range(BOOTSTRAP):
        sample = [line for k in rng.choices(keys, k=len(keys)) for line in groups[k]]
        value = stat(sample)
        if value is not None:
            values.append(value)
    return [round(quantile(values, 0.025), 4), round(quantile(values, 0.975), 4)]


# --- decisions ------------------------------------------------------------------------------------------


def ordered(guesses: Sequence[Guess]) -> list[Guess]:
    """What the person sees: positions whose numbers agree first, each group by score."""
    return sorted(guesses, key=lambda g: (not g[2], -g[1], g[0]))[:3]


def proposal(guesses: Sequence[Guess], policy: Policy | None) -> tuple[str | None, str]:
    if policy is None:
        return None, "правило не выбрано"
    shown = [(Candidate(key=k, code=k, name="", unit=""), s, a) for k, s, a in ordered(guesses)]
    chosen, reason = choose(shown, policy)
    return (chosen.key if chosen is not None else None), reason


def counts(lines: Sequence[Line], guesses: dict[str, list[Guess]], policy: Policy | None) -> Counter[str]:
    c: Counter[str] = Counter()
    for line in lines:
        made, _ = proposal(guesses[line.line_id], policy)
        if line.gold is not None:
            c["present"] += 1
            c["proposed"] += made is not None
            c["wrong"] += made is not None and made != line.gold
        else:
            c["absent"] += 1
            c["absent_proposed"] += made is not None
    return c


def choose_rule(tune: Sequence[Line], guesses: dict[str, list[Guess]]) -> dict[str, Any]:
    """The rule with most proposals on the tuning half whose two upper bounds stay within limits.

    Along each score floor the margin goes from strict to loose and the walk stops at the first
    threshold that breaks a limit, so a lucky loose threshold past a failure is never taken.
    """
    present = [ordered(guesses[x.line_id]) for x in tune if x.gold is not None and guesses[x.line_id]]
    best_scores = [g[0][1] for g in present]
    margins = [margin_of(g) for g in present]
    floors = sorted({round(quantile(best_scores, q), 6) if q > 0 else 0.0 for q in SCORE_FLOORS})
    steps = sorted(
        {round(quantile(margins, 1 - i / (MARGIN_STEPS - 1)), 6) for i in range(MARGIN_STEPS)}, reverse=True
    )
    best: dict[str, Any] = {"chosen": False, "policy": None, "tune": None}
    best_cover = -1.0
    for floor in floors:
        for threshold in steps:
            c = counts(tune, guesses, Policy(min_score=floor, min_margin=threshold))
            wrong_up = upper_bound(c["wrong"], c["present"])
            absent_up = upper_bound(c["absent_proposed"], c["absent"])
            if wrong_up > ALPHA_PRESENT or absent_up > ALPHA_ABSENT:
                break
            cover = c["proposed"] / max(1, c["present"])
            if cover > best_cover:
                best_cover = cover
                best = {
                    "chosen": True,
                    "policy": {"min_score": floor, "min_margin": threshold},
                    "tune": {
                        "proposed": share(c["proposed"], c["present"]),
                        "wrong_of_present": share(c["wrong"], c["present"]),
                        "wrong_upper_95": round(wrong_up, 4),
                        "absent_proposed": share(c["absent_proposed"], c["absent"]),
                        "absent_upper_95": round(absent_up, 4),
                    },
                }
    return best


# --- the measurement -----------------------------------------------------------------------------------


def measure(lines: Sequence[Line], guesses: dict[str, list[Guess]], policy: Policy | None) -> dict[str, Any]:
    present = [x for x in lines if x.gold is not None]
    absent = [x for x in lines if x.gold is None]
    made = {x.line_id: proposal(guesses[x.line_id], policy) for x in lines}
    shown = {x.line_id: [g[0] for g in ordered(guesses[x.line_id])] for x in lines}

    def first_right(sample: Sequence[Line]) -> float | None:
        own = [x for x in sample if x.gold is not None]
        return sum(shown[x.line_id][:1] == [x.gold] for x in own) / len(own) if own else None

    def wrong_share(sample: Sequence[Line]) -> float | None:
        own = [x for x in sample if x.gold is not None]
        return sum(made[x.line_id][0] not in (None, x.gold) for x in own) / len(own) if own else None

    proposed = [x for x in present if made[x.line_id][0] is not None]
    wrong = [x for x in proposed if made[x.line_id][0] != x.gold]
    held = [x for x in present if made[x.line_id][0] is None]
    absent_made = [x for x in absent if made[x.line_id][0] is not None]
    return {
        "first_right": share(sum(shown[x.line_id][:1] == [x.gold] for x in present), len(present)),
        "first_right_by_table_95": bootstrap(lines, first_right, SEED),
        "in_three": share(sum(x.gold in shown[x.line_id] for x in present), len(present)),
        "proposed": share(len(proposed), len(present)),
        "proposed_right": share(len(proposed) - len(wrong), len(proposed)),
        "wrong_of_present": share(len(wrong), len(present)),
        "wrong_of_present_by_table_95": bootstrap(lines, wrong_share, SEED + 1),
        "absent_proposed": share(len(absent_made), len(absent)),
        "absent_sibling_proposed": share(sum(x.sibling for x in absent_made), sum(x.sibling for x in absent)),
        "held_answer_in_three": share(sum(x.gold in shown[x.line_id] for x in held), len(held)),
        "reasons": dict(sorted(Counter(made[x.line_id][1] for x in lines).items())),
        "no_unit_fits": sum(not guesses[x.line_id] for x in lines),
    }


def breakdown(lines: Sequence[Line], guesses: dict[str, list[Guess]]) -> dict[str, Any]:
    """First position right, by the kind of change the line went through and by ГЭСН collection."""
    present = [x for x in lines if x.gold is not None]

    def right(x: Line) -> bool:
        return [g[0] for g in ordered(guesses[x.line_id])][:1] == [x.gold]

    by_collection: dict[str, list[Line]] = defaultdict(list)
    for x in present:
        by_collection[" ".join(x.rate.split("-", 1)[0].split())].append(x)
    return {
        "by_step": {
            step: share(
                sum(right(x) for x in present if step in x.steps), sum(step in x.steps for x in present)
            )
            for step in STEPS
        },
        "by_collection": {
            c: share(sum(right(x) for x in own), len(own)) for c, own in sorted(by_collection.items())
        },
    }


def paired(lines: Sequence[Line], a: dict[str, list[Guess]], b: dict[str, list[Guess]]) -> dict[str, Any]:
    present = [x for x in lines if x.gold is not None]

    def right(g: dict[str, list[Guess]], x: Line) -> bool:
        return [k for k, _, _ in ordered(g[x.line_id])][:1] == [x.gold]

    only_a = sum(right(a, x) and not right(b, x) for x in present)
    only_b = sum(right(b, x) and not right(a, x) for x in present)

    def diff(sample: Sequence[Line]) -> float | None:
        own = [x for x in sample if x.gold is not None]
        return (sum(right(a, x) for x in own) - sum(right(b, x) for x in own)) / len(own) if own else None

    return {
        "only_model_right": only_a,
        "only_other_right": only_b,
        "mcnemar_p": round(mcnemar(only_a, only_b), 6),
        "first_right_difference": round(diff(present) or 0.0, 4),
        "difference_by_table_95": bootstrap(lines, diff, SEED + 2),
    }


def curve(lines: Sequence[Line], guesses: dict[str, list[Guess]], floor: float) -> list[dict[str, Any]]:
    """Proposals and both risks as the margin threshold loosens, at the chosen score floor."""
    present = [x for x in lines if x.gold is not None and guesses[x.line_id]]
    margins = [margin_of(ordered(guesses[x.line_id])) for x in present]
    points = []
    for q in (0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1, 0.0):
        threshold = round(quantile(margins, q), 4)
        c = counts(lines, guesses, Policy(min_score=floor, min_margin=threshold))
        points.append(
            {
                "min_margin": threshold,
                "proposed": round(c["proposed"] / max(1, c["present"]), 4),
                "wrong_of_present": round(c["wrong"] / max(1, c["present"]), 4),
                "absent_proposed": round(c["absent_proposed"] / max(1, c["absent"]), 4),
            }
        )
    return points


def mistakes(
    lines: Sequence[Line], guesses: dict[str, list[Guess]], policy: Policy | None
) -> list[dict[str, Any]]:
    out = []
    for x in lines:
        made, _ = proposal(guesses[x.line_id], policy)
        if made is not None and made != x.gold:
            shown = ordered(guesses[x.line_id])
            out.append(
                {
                    "line": x.line_id,
                    "text": x.text,
                    "unit": x.unit,
                    "proposed": made,
                    "right": x.gold,
                    "written_for": x.rate,
                    "wording": x.kind,
                    "score": shown[0][1],
                    "margin": round(margin_of(shown), 4),
                }
            )
    return out


def report_from(records: dict[str, Any]) -> dict[str, Any]:
    """The whole report from the stored lines and shortlists: the same with or without the model."""
    lines = [Line(**{**r["line"], "steps": tuple(r["line"]["steps"])}) for r in records["lines"]]
    guesses = {
        name: {r["line"]["line_id"]: [(k, s, a) for k, s, a in r["guesses"][name]] for r in records["lines"]}
        for name in records["methods"]
    }
    tune = [x for x in lines if x.half == "tune"]
    test = [x for x in lines if x.half == "test"]
    kinds = sorted({x.kind for x in lines})
    methods: dict[str, Any] = {}
    for name in records["methods"]:
        rule = choose_rule(tune, guesses[name])
        policy = Policy(**rule["policy"]) if rule["policy"] else None
        methods[name] = {
            "rule": rule,
            "test": {
                kind: measure([x for x in test if x.kind == kind], guesses[name], policy) for kind in kinds
            },
            "test_breakdown": breakdown([x for x in test if x.kind == "rules"], guesses[name]),
            "test_curve": curve(test, guesses[name], rule["policy"]["min_score"] if rule["policy"] else 0.0),
            "test_mistakes": mistakes(test, guesses[name], policy),
        }
    out: dict[str, Any] = {
        "set": {
            **records["set"],
            "estimates": Counter(e.split("-")[0] for e in records["estimates"]),
            "positions_per_estimate_median": statistics.median(len(v) for v in records["estimates"].values()),
            "lines": {
                f"{half}_{kind}": dict(
                    Counter(
                        "with_answer" if x.gold else "without_answer"
                        for x in lines
                        if x.half == half and x.kind == kind
                    )
                )
                for half in ("tune", "test")
                for kind in kinds
            },
            "rates_by_half": dict(Counter(half_of(r.rsplit("-", 1)[0]) for r in records["set"]["codes"])),
            "alpha_present": ALPHA_PRESENT,
            "alpha_absent": ALPHA_ABSENT,
            "confidence": CONFIDENCE,
            "seed": SEED,
        },
        "methods": methods,
    }
    out["set"].pop("codes")
    if "model" in guesses:
        out["paired"] = {
            kind: {
                other: paired([x for x in test if x.kind == kind], guesses["model"], guesses[other])
                for other in records["methods"]
                if other != "model"
            }
            for kind in kinds
        }
    return out


def collect(
    rates: Sequence[Rate],
    llm: dict[str, tuple[str, str]],
    scorers: dict[str, tuple[Scorer, bool]],
    data_sha256: str,
) -> dict[str, Any]:
    """Build the sets, shortlist every line with every method and keep what the report needs."""
    estimates, lines = build_sets(rates, llm)
    by_code = {r.code: r for r in rates}
    guesses = {
        name: shortlist(estimates, lines, by_code, scorer, check_numbers)
        for name, (scorer, check_numbers) in scorers.items()
    }
    return {
        "set": {
            "rates": len(rates),
            "collections": len({r.collection for r in rates}),
            "tables": len({r.table for r in rates}),
            "data_sha256": data_sha256,
            "codes": [r.code for r in rates],
        },
        "methods": list(scorers),
        "estimates": estimates,
        "lines": [
            {
                "line": {**asdict(x), "steps": list(x.steps)},
                "guesses": {n: guesses[n][x.line_id] for n in scorers},
            }
            for x in lines
        ],
    }


def write_records(records: dict[str, Any], path: Path) -> None:
    """One JSON object per line, gzip with a fixed time stamp: the same bytes on every run."""
    head = {k: v for k, v in records.items() if k != "lines"}
    body = [json.dumps(head, ensure_ascii=False, sort_keys=True)] + [
        json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records["lines"]
    ]
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as handle:
        handle.write(("\n".join(body) + "\n").encode("utf-8"))


def read_records(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    return {**rows[0], "lines": rows[1:]}


def data_digest(paths: Sequence[Path] = (DATA / "gesn_names.csv", DATA / "act_lines_llm.jsonl")) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8") + b"\0" + path.read_bytes())
    return digest.hexdigest()


def speed(embedder: Any, rates: Sequence[Rate], count: int = 8) -> dict[str, Any]:
    """Seconds to place the lines of one act against one estimate, vectors computed afresh."""
    import resource

    from provero_ai.matcher import vector_scorer

    estimates, lines = build_sets(rates, load_llm_lines())
    by_code = {r.code: r for r in rates}
    scorer = vector_scorer(embedder.embed)
    times = []
    repeat_same = True
    chosen = sorted(e for e in estimates if e.startswith("test"))[:count]
    for estimate_id in chosen:
        texts = [x.text for x in lines if x.estimate == estimate_id]
        names = [by_code[c].name for c in estimates[estimate_id]]
        started = time.perf_counter()
        matrix = scorer(texts, names)
        times.append(time.perf_counter() - started)
        if estimate_id == chosen[0]:
            repeat_same = scorer(texts, names) == matrix
    return {
        "acts_timed": len(times),
        "lines_per_act": round(statistics.mean(sum(x.estimate == e for x in lines) for e in chosen), 1),
        "positions_per_estimate": round(statistics.mean(len(estimates[e]) for e in chosen), 1),
        "seconds_median": round(statistics.median(times), 3),
        "seconds_max": round(max(times), 3),
        "repeat_identical": repeat_same,
        "peak_memory_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
    }
