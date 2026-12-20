"""Which estimate position an act line means, when its rate code finds nothing.

The rules here are plain Python: a scorer gives each estimate position a similarity to the line's
work name, positions whose unit cannot be converted to the line's unit drop out, and the best one
is proposed only if it is clearly ahead of the next. Otherwise the line goes to a person with the
three best guesses. Two scorers: the model's sentence vectors (`OnnxEmbedder`) and, as the
baseline it is measured against, character trigrams.
"""

from __future__ import annotations

import heapq
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from importlib import resources

from provero.gge_parser import EstimateItem
from provero.unit_normalizer import conversion_factor, parse_unit

Vector = tuple[float, ...]
Scorer = Callable[[Sequence[str], Sequence[str]], list[list[float]]]


@dataclass(frozen=True)
class Candidate:
    """An estimate position a line may mean."""

    key: str
    code: str
    name: str
    unit: str
    section: str = ""
    position: str = ""


@dataclass(frozen=True)
class LineQuery:
    """An act line to place: its work name and unit; the code is shown to the person, not matched."""

    act_id: str
    line_no: int
    code: str
    name: str
    unit: str


@dataclass(frozen=True)
class Policy:
    """When the best guess is proposed: its similarity is at least `min_score` and it is ahead of
    the second by at least `min_margin`. Both are chosen on the development half of the
    evaluation set (provero_ai/evaluate.py) and checked on the other half."""

    min_score: float
    min_margin: float


@dataclass(frozen=True)
class Proposal:
    query: LineQuery
    ranked: tuple[tuple[Candidate, float], ...]  # the three best, best first
    chosen: Candidate | None
    reason: str  # see REASONS
    agrees: tuple[bool, ...] = ()  # for each of `ranked`: the line's numbers are all in its name

    @property
    def margin(self) -> float:
        """How far the best guess is ahead of the next one with the same numbers (or of zero)."""
        return margin_of([(c.key, s, a) for (c, s), a in zip(self.ranked, self.agrees, strict=True)])


REASONS = {
    "предложена": "модель предлагает позицию, человек подтверждает",
    "низкое сходство": "ни одна позиция не похожа на строку достаточно",
    "близкий второй": "две позиции похожи почти одинаково",
    "числа не совпадают": "у похожих позиций другие числа: диаметр, толщина, группа",
    "нет совместимой единицы": "ни у одной позиции нет единицы, в которую переводится единица строки",
    "предложение выключено": "замер не подтвердил правило: модуль показывает три позиции, выбирает человек",
}


def load_policy(method: str) -> Policy | None:
    """The proposal rule the measurement chose for a method (provero_ai/policy.json, written by
    `python -m provero_ai evaluate`), or None: the module then only shows the three best positions."""
    data = json.loads(resources.files("provero_ai").joinpath("policy.json").read_text("utf-8"))
    rule = data.get("methods", {}).get(method)
    return Policy(**rule) if rule else None


def candidates_from(items: dict[str, EstimateItem]) -> list[Candidate]:
    return [
        Candidate(key=i.key, code=i.code, name=i.name, unit=i.unit, section=i.section, position=i.position)
        for i in items.values()
        if i.name.strip()
    ]


def clean_text(text: str) -> str:
    """A work name as it is compared: one space between words, no leading numbering."""
    text = re.sub(r"^\s*\d+(?:[.,]\d+)*[.)]?\s+", "", text)
    return " ".join(text.split())


@lru_cache(maxsize=4096)
def unit_compatible(act_unit: str, estimate_unit: str) -> bool:
    """A line in «м3» may mean a position in «100 м3»; one in «т» cannot mean one in «м2».

    A unit the program cannot read filters nothing: the person sees every position.
    """
    if not act_unit.strip() or not estimate_unit.strip():
        return True
    if parse_unit(act_unit).dimension.startswith("RAW:") or parse_unit(estimate_unit).dimension.startswith(
        "RAW:"
    ):
        return True
    return conversion_factor(act_unit, estimate_unit) is not None


def trigram_scorer(queries: Sequence[str], names: Sequence[str]) -> list[list[float]]:
    """Baseline: shared character trigrams of the two texts over all of their trigrams (Jaccard)."""

    def grams(text: str) -> frozenset[str]:
        t = f"  {clean_text(text).lower().replace('ё', 'е')} "
        return frozenset(t[i : i + 3] for i in range(len(t) - 2))

    query_grams = [grams(q) for q in queries]
    name_grams = [grams(n) for n in names]
    return [[len(q & n) / len(q | n) if q | n else 0.0 for n in name_grams] for q in query_grams]


# Numbers that say where on site the work was done, not what work it is: «в осях 1-5», «отм. +3,000».
_PLACE = re.compile(
    r"(?:\bв\s+)?\b(?:ос(?:ь|и|ей|ям|ях)|отм(?:\.|етк\w*)|корп(?:\.|ус\w*)|этаж\w*|секци\w*|блок\w*|"
    r"захватк\w*|подъезд\w*|участ\w*|пикет\w*|пк|помещени\w*|кв\.|квартир\w*|№)\s*[+\-]?\d+(?:[.,]\d+)?"
    r"(?:\s*[-–/]\s*[a-zа-я]?\d+(?:[.,]\d+)?)?",
)


# Small numbers written as words: «в один слой», «на два отделения», «второй слой».
_NUMBER_WORDS = {
    r"одн(?:а|о|ого|ой|у)|один|перв\w+": "1",
    r"дв(?:а|е|ух|ум)|втор\w+": "2",
    r"тр(?:и|ех|ем)|трет\w+": "3",
    r"четыр(?:е|ех)|четверт\w+": "4",
    r"пят(?:ь|и)|пят(?:ый|ого|ом)": "5",
}
_NUMBER_WORD = re.compile(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b")


def _digits(match: re.Match[str]) -> str:
    word = match.group(1)
    return next(d for pattern, d in _NUMBER_WORDS.items() if re.fullmatch(pattern, word))


@lru_cache(maxsize=65536)
def parameters(text: str) -> frozenset[str]:
    """The numbers of a work name that set what the work is: diameter, thickness, group, size."""
    text = _PLACE.sub(" ", text.lower().replace("ё", "е"))
    text = _NUMBER_WORD.sub(_digits, text)
    text = re.sub(r"(\d)\s*[xх×*]\s*(\d)", r"\1 \2", text)  # «40х40 см»
    found = re.findall(r"(?<![а-яa-z\d.,])\d+(?:[.,]\d+)?", text)
    return frozenset(format(Decimal(n.replace(",", ".")).normalize(), "f") for n in found)


def numbers_agree(line_name: str, position_name: str) -> bool:
    """Every number the line states is among the position's numbers (a line with none agrees)."""
    return parameters(line_name) <= parameters(position_name)


def margin_of(guesses: Sequence[tuple[str, float, bool]]) -> float:
    """Best score minus the next one that agrees on numbers as the best does (or minus zero)."""
    if not guesses:
        return 0.0
    _, best, agrees = guesses[0]
    rival = next((s for _, s, a in guesses[1:] if a == agrees), 0.0)
    return best - rival


def _words(text: str) -> list[str]:
    """Words for BM25: lower case, «ё» as «е», long words cut to five letters as a crude stem."""
    text = clean_text(text).lower().replace("ё", "е")
    return [
        w[:5] if w.isalpha() and len(w) > 5 else w for w in re.findall(r"[а-яa-z]+|\d+(?:[.,]\d+)?", text)
    ]


def bm25_scorer(queries: Sequence[str], names: Sequence[str]) -> list[list[float]]:
    """Second baseline: word BM25 over the estimate's positions (k1 = 1,2, b = 0,75)."""
    docs = [_words(n) for n in names]
    if not docs:
        return [[] for _ in queries]
    average = sum(len(d) for d in docs) / len(docs) or 1.0
    df = Counter(w for d in docs for w in set(d))
    idf = {w: math.log(1 + (len(docs) - n + 0.5) / (n + 0.5)) for w, n in df.items()}
    tfs = [Counter(d) for d in docs]
    rows = []
    for q in queries:
        words = set(_words(q))
        row = []
        for d, tf in zip(docs, tfs, strict=True):
            norm = 1.2 * (1 - 0.75 + 0.75 * len(d) / average)
            row.append(sum(idf[w] * tf[w] * 2.2 / (tf[w] + norm) for w in words if tf.get(w)))
        rows.append(row)
    return rows


def fused_scorer(first: Scorer, second: Scorer, k: int = 60) -> Scorer:
    """Two methods together by reciprocal rank fusion: 1/(k + rank) summed over both rankings."""

    def score(queries: Sequence[str], names: Sequence[str]) -> list[list[float]]:
        rows = []
        for a, b in zip(first(queries, names), second(queries, names), strict=True):
            fused = [0.0] * len(names)
            for row in (a, b):
                for place, j in enumerate(sorted(range(len(names)), key=lambda j: (-row[j], j)), start=1):
                    fused[j] += 1.0 / (k + place)
            rows.append(fused)
        return rows

    return score


Embed = Callable[[Sequence[str], str], list[Vector]]  # texts, «query» or «passage» -> unit vectors


def vector_scorer(embed: Embed) -> Scorer:
    """The model's scorer: cosine similarity of the sentence vectors (they come scaled to length one).

    Act lines go in as queries and estimate positions as passages, as the model was trained.
    """

    def score(queries: Sequence[str], names: Sequence[str]) -> list[list[float]]:
        q_vectors = embed([clean_text(q) for q in queries], "query")
        n_vectors = embed([clean_text(n) for n in names], "passage")
        try:
            import numpy as np
        except ImportError:  # small vectors in the tests; the model itself needs numpy anyway
            return [[sum(a * b for a, b in zip(q, n, strict=True)) for n in n_vectors] for q in q_vectors]
        product = np.asarray(q_vectors, dtype=np.float64) @ np.asarray(n_vectors, dtype=np.float64).T
        return [[float(x) for x in row] for row in product]

    return score


SHORTLIST = 5  # positions looked at closer: the most similar ones whose unit fits


def rank(
    query: LineQuery, scored: Sequence[tuple[Candidate, float]], depth: int = 3, *, check_numbers: bool = True
) -> tuple[tuple[Candidate, float, bool], ...]:
    """The positions to show, best first: of the SHORTLIST most similar ones whose unit fits, those
    whose numbers agree with the line's come first. Ties go the same way every run."""
    usable = ((c, s) for c, s in scored if unit_compatible(query.unit, c.unit))
    shortlist = heapq.nsmallest(SHORTLIST, usable, key=lambda pair: (-pair[1], pair[0].key))
    flagged = [(c, s, numbers_agree(query.name, c.name) if check_numbers else True) for c, s in shortlist]
    return tuple(sorted(flagged, key=lambda t: (not t[2], -t[1], t[0].key))[:depth])


def choose(
    ranked: Sequence[tuple[Candidate, float, bool]], policy: Policy | None
) -> tuple[Candidate | None, str]:
    """The position to propose and why, or none and why not."""
    if not ranked:
        return None, "нет совместимой единицы"
    if policy is None:
        return None, "предложение выключено"
    best, best_score, agrees = ranked[0]
    if not agrees:
        return None, "числа не совпадают"
    if best_score < policy.min_score:
        return None, "низкое сходство"
    if margin_of([(c.key, s, a) for c, s, a in ranked]) < policy.min_margin:
        return None, "близкий второй"
    return best, "предложена"


def decide(query: LineQuery, scored: Sequence[tuple[Candidate, float]], policy: Policy | None) -> Proposal:
    """Propose the best position, or hand the line to a person with the three best guesses."""
    ranked = rank(query, scored)
    chosen, reason = choose(ranked, policy)
    return Proposal(
        query, tuple((c, s) for c, s, _ in ranked), chosen, reason, tuple(a for _, _, a in ranked)
    )


def propose(
    queries: Sequence[LineQuery], candidates: Sequence[Candidate], scorer: Scorer, policy: Policy | None
) -> list[Proposal]:
    if not queries or not candidates:
        return [Proposal(q, (), None, "нет совместимой единицы") for q in queries]
    matrix = scorer([q.name for q in queries], [c.name for c in candidates])
    return [
        decide(q, list(zip(candidates, row, strict=True)), policy)
        for q, row in zip(queries, matrix, strict=True)
    ]
