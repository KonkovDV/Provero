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
import sys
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
    "model_passage": "модель, позиции сметы размечены как документы",
    "trigram": "триграммы символов",
    "bm25": "BM25 по словам",
}

# The plan's log of deviations (docs/ai_evaluation_plan.md): the first run that followed the plan,
# and what changed after it. The report states them, so a rerun is never taken for a fresh test.
FIRST_RUN = (
    "https://github.com/KonkovDV/Provero/blob/e4328b1dc94bcc596fd0d5bada050ad0761222b5"
    "/reliability_lab/reports/AI_MATCHING_REPORT.md"
)
DEVIATIONS = (
    "сверка чисел видит «гр.2», «толщ.5», «ф110» и римские группы грунта, которые раньше теряла",
    "марки («B25», «F200», «А500») сверяются отдельно: противоречие, только если марка есть с обеих сторон",
    "контрольные векторы модели сверяются целиком, раньше сверялись первые 16 чисел",
)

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


def paired(
    lines: Sequence[Line],
    a: dict[str, list[Guess]],
    rule_a: Policy | None,
    b: dict[str, list[Guess]],
    rule_b: Policy | None,
) -> dict[str, Any]:
    """The model against another method on the same lines: who places the first position right, and
    who proposes the right position under its own rule. Exact McNemar test, bootstrap by table."""
    present = [x for x in lines if x.gold is not None]

    def first(g: dict[str, list[Guess]], x: Line, rule: Policy | None) -> bool:
        return [k for k, _, _ in ordered(g[x.line_id])][:1] == [x.gold]

    def proposed(g: dict[str, list[Guess]], x: Line, rule: Policy | None) -> bool:
        return proposal(g[x.line_id], rule)[0] == x.gold

    out: dict[str, Any] = {}
    for name, test in (("first_right", first), ("right_proposal", proposed)):
        only_a = sum(test(a, x, rule_a) and not test(b, x, rule_b) for x in present)
        only_b = sum(test(b, x, rule_b) and not test(a, x, rule_a) for x in present)

        def diff(sample: Sequence[Line], test: Any = test) -> float | None:
            own = [x for x in sample if x.gold is not None]
            if not own:
                return None
            return (sum(test(a, x, rule_a) for x in own) - sum(test(b, x, rule_b) for x in own)) / len(own)

        out[name] = {
            "only_model": only_a,
            "only_other": only_b,
            "mcnemar_p": round(mcnemar(only_a, only_b), 6),
            "difference": round(diff(present) or 0.0, 4),
            "difference_by_table_95": bootstrap(lines, diff, SEED + 2),
        }
    return out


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
                    "same_table": made.rsplit("-", 1)[0] == x.table,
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
    rules = {
        name: Policy(**methods[name]["rule"]["policy"]) if methods[name]["rule"]["policy"] else None
        for name in records["methods"]
    }
    if "model" in guesses:
        out["paired"] = {
            kind: {
                other: paired(
                    [x for x in test if x.kind == kind],
                    guesses["model"],
                    rules["model"],
                    guesses[other],
                    rules[other],
                )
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


def _peak_memory_mb() -> int | None:
    if sys.platform == "win32":
        return None
    import resource

    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


def speed(embedder: Any, rates: Sequence[Rate], count: int = 8) -> dict[str, Any]:
    """Seconds to place the lines of one act against one estimate, vectors computed afresh, on the
    embedder's threads and on one thread. Every similarity on several threads must equal the one-thread
    one bit for bit: `threads_identical` records it."""
    from provero_ai.matcher import vector_scorer
    from provero_ai.model import OnnxEmbedder

    estimates, lines = build_sets(rates, load_llm_lines())
    by_code = {r.code: r for r in rates}
    scorer = vector_scorer(embedder.embed)
    single = (
        embedder
        if embedder.threads == 1
        else OnnxEmbedder(embedder.directory, check=False, prefixes=embedder.prefixes, threads=1)
    )
    one_scorer = vector_scorer(single.embed)
    times, one_times = [], []
    repeat_same = threads_same = True
    chosen = sorted(e for e in estimates if e.startswith("test"))[:count]
    for estimate_id in chosen:
        texts = [x.text for x in lines if x.estimate == estimate_id]
        names = [by_code[c].name for c in estimates[estimate_id]]
        started = time.perf_counter()
        matrix = scorer(texts, names)
        times.append(time.perf_counter() - started)
        started = time.perf_counter()
        one_matrix = one_scorer(texts, names)
        one_times.append(time.perf_counter() - started)
        threads_same = threads_same and one_matrix == matrix
        if estimate_id == chosen[0]:
            repeat_same = scorer(texts, names) == matrix
    return {
        "acts_timed": len(times),
        "lines_per_act": round(statistics.mean(sum(x.estimate == e for x in lines) for e in chosen), 1),
        "positions_per_estimate": round(statistics.mean(len(estimates[e]) for e in chosen), 1),
        "threads": embedder.threads,
        "seconds_median": round(statistics.median(times), 3),
        "seconds_max": round(max(times), 3),
        "seconds_median_one_thread": round(statistics.median(one_times), 3),
        "threads_identical": threads_same,
        "repeat_identical": repeat_same,
        "peak_memory_mb": _peak_memory_mb(),
    }


# --- the report --------------------------------------------------------------------------------------------


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}".replace(".", ",") + "\u00a0%"


def _between(low: float, high: float) -> str:
    """«91,3–97,9 %»."""
    return f"{_num(low * 100, 1)}–{_pct(high)}"


def _limit(share: float) -> str:
    """A limit of the plan is a round number: «5 %»."""
    return f"{share:.0%}".replace("%", "\u00a0%")


def _plural(n: int, one: str, few: str, many: str) -> str:
    """«1 расценка», «2 расценки», «5 расценок»."""
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {one}"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} {few}"
    return f"{n} {many}"


def _on_threads(n: int) -> str:
    """«на 4 потоках», «на 21 потоке»."""
    return f"{n} потоке" if n % 10 == 1 and n % 100 != 11 else f"{n} потоках"


def _num(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _better(pair: dict[str, Any]) -> str:
    """Who gives more right answers on the same lines, when McNemar's test tells them apart."""
    if pair["mcnemar_p"] >= 0.05:
        return "вровень"
    return "модель лучше" if pair["only_model"] > pair["only_other"] else "другой лучше"


def _p_value(p: float) -> str:
    """A p-value is never a zero: «0,0347», «< 0,0001»."""
    return "<\u00a00,0001" if p < 0.0001 else _num(p, 4)


def _share_ru(x: dict[str, Any]) -> str:
    """«k из n», with the share and its 95 % interval when n is large enough to say it."""
    if x["n"] == 0:
        return "—"
    if x["n"] < 30:
        return f"{x['k']} из {x['n']}"
    return f"{_pct(x['share'])} ({x['k']} из {x['n']}; {_between(x['low_95'], x['high_95'])})"


WORDINGS = {"rules": "искажения генератора", "llm": "своими словами (языковые модели)"}
IN_TABLES = {"rules": "искажения генератора", "llm": "своими словами"}
PRESENT = "строки с позицией в смете"
ABSENT = "строки без позиции в смете"


def decisions(report: dict[str, Any]) -> dict[str, Any]:
    """The two decisions fixed in docs/ai_evaluation_plan.md, taken on the test half."""
    model = report["methods"]["model"]
    present = sum(model["test"][k]["wrong_of_present"]["k"] for k in model["test"])
    present_n = sum(model["test"][k]["wrong_of_present"]["n"] for k in model["test"])
    absent = sum(model["test"][k]["absent_proposed"]["k"] for k in model["test"])
    absent_n = sum(model["test"][k]["absent_proposed"]["n"] for k in model["test"])
    proposal_on = (
        bool(model["rule"]["chosen"])
        and present <= ALPHA_PRESENT * present_n
        and absent <= ALPHA_ABSENT * absent_n
    )
    own_words = report.get("paired", {}).get("llm", {}).get("trigram", {}).get("right_proposal", {})
    beats_letters = bool(own_words) and own_words["difference"] > 0 and own_words["mcnemar_p"] < 0.05
    return {
        "proposal_on": proposal_on,
        "wrong_of_present_test": share(present, present_n),
        "absent_proposed_test": share(absent, absent_n),
        "model_beats_trigram_on_own_words": beats_letters,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s, m, d = report["set"], report["methods"], report["decisions"]
    run = report.get("runtime", {})
    model = m["model"]
    rule = model["rule"]["policy"]
    lines_test = {key.split("_", 1)[1]: val for key, val in s["lines"].items() if key.startswith("test_")}
    tested = [model["test"][kind] for kind in model["test"]]
    shown = sum(x["in_three"]["n"] for x in tested)
    in_three, first = (sum(x[key]["k"] for x in tested) for key in ("in_three", "first_right"))
    wrong = d["wrong_of_present_test"]
    out = [
        "# Замер модуля подсказок `provero_ai`",
        "",
        "В строке акта нет шифра, а в типичной смете набора "
        f"{_plural(round(s['positions_per_estimate_median']), 'позиция', 'позиции', 'позиций')}. Модуль показывает "
        "три самые похожие, и на проверочных строках верная оказалась среди них "
        + (f"во всех {shown} случаях" if in_three == shown else f"в {in_three} случаях из {shown}")
        + f", а первой стояла в {first}."
        + (
            f" Когда модуль уверен, он предлагает одну позицию сразу: неверных предложений {wrong['k']} на "
            f"{wrong['n']} строк, {_pct(wrong['share'])} при пределе {_limit(ALPHA_PRESENT)}."
            if d["proposal_on"]
            else ""
        ),
        "",
        "Выбирает человек: позицию для проверки строки ядро берёт, только когда он её подтвердил. Деньги считают "
        "правила ядра.",
        "",
        "## Как сделан замер",
        "",
        "- План записан в репозитории до прогона проверочной половины: "
        "[docs/ai_evaluation_plan.md](../../docs/ai_evaluation_plan.md).",
        "- Отчёт собирает `python -m provero_ai evaluate`. Без модели его пересчитывает "
        f"`python -m provero_ai evaluate --replay` из списков позиций в `{LINES_FILE}`, и CI при каждом изменении "
        "кода сверяет пересчёт с отчётом.",
        f"- Это второй прогон. [Первый]({FIRST_RUN}) сделан строго по плану, после него исправлена сверка чисел и "
        "марок: [что изменилось](#отклонения-от-плана). Проверочная половина к этому моменту уже была открыта, "
        "поэтому второй прогон проверяет исправления, а независимую проверку даст пилот на настоящих актах.",
        "",
        "## Решения по плану",
        "",
        "- Предложение позиции "
        + (
            "включено: на проверочной половине ошибок обоих видов меньше допуска плана."
            if d["proposal_on"]
            else "выключено: на проверочной половине доля ошибок вышла за допуск плана. Модуль показывает "
            "три позиции, выбирает человек."
        ),
        f"- {PRESENT[0].upper() + PRESENT[1:]}, получившие неверное предложение: "
        f"{_share_ru(d['wrong_of_present_test'])}. Предел {_limit(ALPHA_PRESENT)}.",
        f"- {ABSENT[0].upper() + ABSENT[1:]}, получившие предложение: {_share_ru(d['absent_proposed_test'])}. "
        f"Предел {_limit(ALPHA_ABSENT)}.",
        "- На строках «своими словами» модель "
        + (
            "чаще сравнения по буквам (триграмм) предлагает верную позицию, и точный тест Макнемара это "
            "подтверждает (p < 0,05)."
            if d["model_beats_trigram_on_own_words"]
            else "не показала надёжного преимущества перед сравнением по буквам: тест Макнемара его не подтвердил."
        ),
        "",
        "## Набор",
        "",
        f"- {_plural(s['rates'], 'расценка', 'расценки', 'расценок')} ГЭСН-2020 из "
        f"{_plural(s['tables'], 'таблицы', 'таблиц', 'таблиц')} и "
        f"{_plural(s['collections'], 'сборника', 'сборников', 'сборников')}. Таблица целиком попадает в одну половину.",
        f"- Половина для настройки: {_plural(s['rates_by_half'].get('tune', 0), 'расценка', 'расценки', 'расценок')}, "
        f"{_plural(s['estimates'].get('tune', 0), 'смета', 'сметы', 'смет')}. Проверочная: "
        f"{_plural(s['rates_by_half'].get('test', 0), 'расценка', 'расценки', 'расценок')}, "
        f"{_plural(s['estimates'].get('test', 0), 'смета', 'сметы', 'смет')}. "
        f"Медиана позиций в смете: {round(s['positions_per_estimate_median'])}.",
    ]
    for kind, counts in sorted(lines_test.items(), key=lambda kv: kv[0] != "rules"):
        present = _plural(counts.get("with_answer", 0), "строка", "строки", "строк")
        out.append(
            f"- Проверочная половина, {WORDINGS[kind]}: {present} с позицией в смете "
            f"и {counts.get('without_answer', 0)} без неё."
        )
    out += [
        "- Часть строк без позиции нарочно взята у соседей: та же таблица ГЭСН, другое число.",
        f"- Начальное число {s['seed']}, SHA-256 данных `{s['data_sha256'][:16]}…`.",
        "",
        "## Модель на проверочной половине",
        "",
        (
            f"Правило модели выбрано на половине для настройки: сходство не ниже {_num(rule['min_score'])}, "
            f"зазор не меньше {_num(rule['min_margin'], 4)}."
            if rule
            else "Правило модели на половине для настройки не выбрано: ни один порог не прошёл проверку."
        ),
        "",
    ]
    kinds = sorted(model["test"], key=lambda k: k != "rules")
    out += ["| Показатель | " + " | ".join(IN_TABLES[k][0].upper() + IN_TABLES[k][1:] for k in kinds) + " |"]
    out += ["| :--- | " + " | ".join("---:" for _ in kinds) + " |"]
    rows = [
        ("Первая показанная позиция верна", "first_right"),
        ("Верная позиция среди трёх показанных", "in_three"),
        ("Строки с предложением", "proposed"),
        ("Верные среди предложенных", "proposed_right"),
        ("Позиция в смете есть, предложение неверное", "wrong_of_present"),
        ("Строка вне сметы, но предложение есть", "absent_proposed"),
        ("Промолчала, а верная позиция среди трёх", "held_answer_in_three"),
    ]
    for title, key in rows:
        out.append(f"| {title} | " + " | ".join(_share_ru(model["test"][k][key]) for k in kinds) + " |")
    out += [
        "",
        "В скобках: сколько из скольких и 95 %-й интервал Уилсона. Интервал бутстрепа по таблицам ГЭСН для "
        "первой позиции: "
        + "; ".join(f"{IN_TABLES[k]} {_between(*model['test'][k]['first_right_by_table_95'])}" for k in kinds)
        + ".",
        "",
        "## Все методы",
        "",
        "Каждый метод со своим правилом, выбранным на половине для настройки.",
        "",
        "| Метод | Строки | Первая позиция верна | Строки с предложением | Неверное предложение | Строка вне сметы, предложение есть |",
        "| :--- | :--- | ---: | ---: | ---: | ---: |",
    ]
    for name, title in METHODS.items():
        if name not in m:
            continue
        chosen = bool(m[name]["rule"]["policy"])
        for k in kinds:
            x = m[name]["test"][k]
            proposed = _pct(x["proposed"]["share"]) if chosen else "правило не выбрано"
            out.append(
                f"| {title} | {IN_TABLES[k]} | {_pct(x['first_right']['share'])} | {proposed} "
                f"| {x['wrong_of_present']['k']} из {x['wrong_of_present']['n']} "
                f"| {x['absent_proposed']['k']} из {x['absent_proposed']['n']} |"
            )
    out += [
        "",
        "## Модель против других методов на одних строках",
        "",
        "Точный тест Макнемара: сколько строк верно только у модели и сколько только у другого метода. Разница "
        "считается доказанной при p < 0,05, иначе методы идут вровень.",
        "",
        "| Строки | Сравнение | Что сравнивается | Только модель | Только другой | p | Вывод |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | :--- |",
    ]
    for k in sorted(report.get("paired", {}), key=lambda k: k != "rules"):
        for other in (name for name in METHODS if name in report["paired"][k]):
            comparisons = report["paired"][k][other]
            if not m[other]["rule"]["policy"]:
                continue
            for what, title in (
                ("first_right", "первая позиция верна"),
                ("right_proposal", "верное предложение"),
            ):
                c = comparisons[what]
                out.append(
                    f"| {IN_TABLES[k]} | {METHODS[other]} | {title} | {c['only_model']} | {c['only_other']} "
                    f"| {_p_value(c['mcnemar_p'])} | {_better(c)} |"
                )
    br = model["test_breakdown"]
    out += [
        "",
        "## Где модель ошибается",
        "",
        "Как часто первая показанная позиция верна при каждом виде искажения:",
        "",
        "| Искажение | Доля |",
        "| :--- | ---: |",
    ]
    out += [
        f"| {STEP_NAMES[step]} | {_share_ru(br['by_step'][step])} |"
        for step in STEPS
        if br["by_step"][step]["n"]
    ]
    worst = sorted(
        ((c, x) for c, x in br["by_collection"].items() if x["n"] >= 5 and x["k"] < x["n"]),
        key=lambda cx: (cx[1]["share"], cx[0]),
    )[:5]
    out += ["", "Сборники, где первая позиция верна реже всего (от пяти строк):", ""]
    out += [f"- {c}: {_share_ru(x)}" for c, x in worst]
    reasons: Counter[str] = Counter()
    for k in kinds:
        reasons.update(model["test"][k]["reasons"])
    silent = {r: n for r, n in reasons.items() if r != "предложена"}
    held = _plural(sum(silent.values()), "строке", "строках", "строках")
    out += ["", f"На {held} проверочной половины модель промолчала и оставила выбор человеку. Почему:", ""]
    out += [f"- {reason}: {n}" for reason, n in sorted(silent.items(), key=lambda rn: (-rn[1], rn[0]))]
    errors = model["test_mistakes"]
    near = sum(e["same_table"] for e in errors)
    out += [
        "",
        f"Неверных предложений модели на проверочной половине: {len(errors)}. Из них к соседней расценке той же "
        f"таблицы ГЭСН: {near}. Соседи отличаются числом: группой грунта, мощностью, толщиной. Когда строка это "
        "число потеряла, соседей различает человек.",
        "",
    ]
    if errors:
        out += [
            "| Строка акта | Ед. | Предложено | Верно | Сходство | Зазор |",
            "| :--- | :--- | :--- | :--- | ---: | ---: |",
        ]
        for e in errors:
            right = e["right"] or "вне сметы"
            out.append(
                f"| {e['text'].replace('|', '/')} | {e['unit']} | {e['proposed']} | {right} "
                f"| {_num(e['score'])} | {_num(e['margin'], 4)} |"
            )
    out += [
        "",
        "## Охват и риски при разных зазорах",
        "",
        "При пороге сходства из правила модели, обе записи строк вместе.",
        "",
        "| Зазор не меньше | Строки с предложением | Неверное предложение | Строка вне сметы, предложение есть |",
        "| ---: | ---: | ---: | ---: |",
    ]
    for point in model["test_curve"]:
        out.append(
            f"| {_num(point['min_margin'], 4)} | {_pct(point['proposed'])} | {_pct(point['wrong_of_present'])} "
            f"| {_pct(point['absent_proposed'])} |"
        )
    if run:
        sp = run.get("speed", {})
        out += [
            "",
            "## Модель и скорость",
            "",
            f"- {run['model']['name']}, ревизия `{run['model']['revision'][:12]}`, лицензия {run['model']['licence']}. "
            "Файлы проверены по SHA-256 из `provero_ai/model.json`.",
            f"- onnxruntime {run['versions']['onnxruntime']}, numpy {run['versions']['numpy']}, "
            + (
                "один поток процессора"
                if sp.get("threads", 1) == 1
                else _plural(sp["threads"], "поток", "потока", "потоков") + " процессора"
            )
            + ", без сети.",
            f"- Акт из {round(sp.get('lines_per_act', 0))} строк против сметы из {round(sp.get('positions_per_estimate', 0))} "
            f"позиций, векторы считаются заново: медиана {_num(sp.get('seconds_median', 0), 1)} с, наибольшее время "
            f"{_num(sp.get('seconds_max', 0), 1)} с, {_plural(sp.get('acts_timed', 0), 'акт', 'акта', 'актов')}."
            + (
                f" На одном потоке — {_num(sp['seconds_median_one_thread'], 1)} с, а сходства на "
                f"{_on_threads(sp['threads'])} и на одном "
                f"{'совпали бит в бит' if sp.get('threads_identical') else 'разошлись'}."
                if sp.get("threads", 1) != 1 and "seconds_median_one_thread" in sp
                else ""
            ),
            f"- Повторный расчёт дал {'те же' if sp.get('repeat_identical') else 'другие'} числа.",
            f"- Процессор: {run.get('cpu', 'не указан')}.",
        ]
    out += [
        "",
        "## Что пробовали и не взяли",
        "",
        "- Разметка позиций сметы как документов, а строки акта как запроса: в таблице «Все методы». "
        "Основным остался одинаковый вид обеих сторон.",
        "- Слияние рангов модели и триграмм: на половине для настройки ни один порог не прошёл проверку.",
        "- Правило «один метод уверен, второй согласен»: на половине для настройки оно предлагало позицию "
        "чаще, но строки без позиции в смете получали предложение чаще предела. В замер не взято.",
        "",
        "## Отклонения от плана",
        "",
        "После первого прогона исправлены три места, порядок и причины записаны в журнале отклонений плана:",
        "",
        *[f"- {d[0].upper() + d[1:]}." for d in DEVIATIONS],
        "",
        "## Границы замера",
        "",
        "- Строки синтетические: их написали генератор искажений и языковые модели. На строках подрядчиков "
        "модуль измерит пилот.",
        f"- Сметы собраны из {_plural(s['rates'], 'расценки', 'расценок', 'расценок')} ГЭСН-2020. В настоящей "
        "смете бывают ФСНБ-2022, ТЕР и индивидуальные расценки.",
        "- Гарантия выбора правила считает строки независимыми. Здесь одна расценка записана двумя "
        "способами, поэтому гарантия приблизительная.",
        "- Одна модель на одном процессоре. На другом компьютере модуль сначала сверяет контрольные "
        "векторы и работает, только когда они совпали.",
        "",
    ]
    return "\n".join(out)


def _cpu() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    import platform

    return platform.processor() or platform.machine()


def run(out_dir: Path = REPORTS) -> dict[str, Any]:
    """The live measurement: needs the model and its packages (pip install -e .[ai])."""
    from provero_ai.matcher import bm25_scorer, fused_scorer, trigram_scorer, vector_scorer
    from provero_ai.model import MANIFEST, OnnxEmbedder

    rates = load_rates()
    embedder = OnnxEmbedder()
    passage = OnnxEmbedder(
        check=False, prefixes={"query": MANIFEST["prefixes"]["query"], "passage": "passage: "}
    )
    model = vector_scorer(cached(embedder.embed))
    scorers = {
        "model": (model, True),
        "hybrid": (fused_scorer(model, trigram_scorer), True),
        "model_no_numbers": (model, False),
        "model_passage": (vector_scorer(cached(passage.embed)), True),
        "trigram": (trigram_scorer, True),
        "bm25": (bm25_scorer, True),
    }
    records = collect(rates, load_llm_lines(), scorers, data_digest())
    out_dir.mkdir(parents=True, exist_ok=True)
    write_records(records, out_dir / LINES_FILE)
    report = report_from(read_records(out_dir / LINES_FILE))
    report["decisions"] = decisions(report)
    report["runtime"] = {
        "model": {k: MANIFEST[k] for k in ("name", "revision", "licence", "repository")},
        "model_files": MANIFEST["files"],
        "versions": embedder.runtime,
        "cpu": _cpu(),
        "speed": speed(embedder, rates),
    }
    save(report, out_dir)
    return report


def replay(out_dir: Path = REPORTS) -> dict[str, Any]:
    """The report from the stored shortlists only, with the stored runtime block kept as it was."""
    report = report_from(read_records(out_dir / LINES_FILE))
    report["decisions"] = decisions(report)
    stored = out_dir / "ai_matching.json"
    if stored.exists():
        runtime = json.loads(stored.read_text(encoding="utf-8")).get("runtime")
        if runtime is not None:
            report["runtime"] = runtime
    return report


def as_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def policy_file(report: dict[str, Any]) -> str:
    """provero_ai/policy.json: the rules the module uses, as the committed measurement chose them.
    The model's rule is there only if the plan's decision left the proposal on."""
    methods = {}
    for name in ("model", "trigram"):
        rule = report["methods"][name]["rule"]["policy"]
        methods[name] = rule if rule and (name != "model" or report["decisions"]["proposal_on"]) else None
    data = {"source": "reliability_lab/reports/ai_matching.json", "methods": methods}
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def save(report: dict[str, Any], out_dir: Path = REPORTS) -> None:
    report = json.loads(as_json(report))  # the Markdown is drawn from exactly what is stored
    (out_dir / "ai_matching.json").write_text(as_json(report), encoding="utf-8")
    (out_dir / "AI_MATCHING_REPORT.md").write_text(render_markdown(report), encoding="utf-8")
    if out_dir.resolve() == REPORTS.resolve():
        (Path(__file__).parent / "policy.json").write_text(policy_file(report), encoding="utf-8")
