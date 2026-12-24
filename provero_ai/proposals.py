"""The proposals file: what the model suggests for each line, and what a person confirmed.

`build` reads the estimate and the acts as the checking core reads them and asks the matcher about
every line whose own code, section and cited position find nothing in the estimate. The result is a
`provero.model-matches.v1` document (read by provero/model_matches.py): bound to the documents by
SHA-256, with the proposal, the three best guesses and an empty «confirmed» for each line.

`confirm` records a person's choice for a line, the proposal or another of the three, with who and
when, and signs the file with the customer's key when one is set. `review_table` is what that
person reads before choosing.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from provero.gge_parser import (
    EstimateIndex,
    parse_estimate_full,
    parse_ks2_act_full,
    text_sha256,
)
from provero.model_matches import FORMAT, signature
from provero.page import Code, Column, Markdown, Table, Text
from provero_ai import __version__
from provero_ai.matcher import LineQuery, Policy, Scorer, candidates_from, propose


def _num(value: float) -> str:
    return f"{value:.4f}"


def build(
    estimate_xml: str,
    acts_xml: Sequence[str],
    scorer: Scorer,
    policy: Policy | None,
    model_info: dict[str, Any],
) -> dict[str, Any]:
    """Proposals for every act line the estimate cannot place by the line's own code."""
    estimate = EstimateIndex(parse_estimate_full(estimate_xml).items)
    acts: list[dict[str, Any]] = []
    queries: list[LineQuery] = []
    places: list[tuple[dict[str, Any], int, str]] = []
    for text in acts_xml:
        act = parse_ks2_act_full(text)
        entry: dict[str, Any] = {"act_id": act.act_id, "sha256": text_sha256(text), "lines": []}
        for index, line in enumerate(act.lines, start=1):
            if line.name.strip() and estimate.find_line(line) is None:
                queries.append(LineQuery(act.act_id, line.line_no, line.code, line.name, line.unit))
                places.append((entry, index, line.unit))
        acts.append(entry)
    for (entry, index, unit), p in zip(
        places, propose(queries, candidates_from(estimate.items), scorer, policy), strict=True
    ):
        entry["lines"].append(
            {
                "line_index": index,
                "line_no": p.query.line_no,
                "code": p.query.code,
                "name": p.query.name,
                "unit": unit,
                "proposal": p.chosen.key if p.chosen is not None else None,
                "reason": p.reason,
                "score": _num(p.ranked[0][1]) if p.ranked else None,
                "margin": _num(p.margin) if p.ranked else None,
                "top": [
                    {
                        "estimate_key": c.key,
                        "name": c.name,
                        "unit": c.unit,
                        "score": _num(s),
                        "numbers_agree": a,
                    }
                    for (c, s), a in zip(p.ranked, p.agrees, strict=True)
                ],
                "confirmed": None,
            }
        )
    return {
        "format": FORMAT,
        "made_by": f"provero_ai {__version__}",
        "model": model_info,
        "estimate_sha256": text_sha256(estimate_xml),
        "acts": acts,
    }


def _rows(data: dict[str, Any]) -> Iterable[tuple[str, dict[str, Any]]]:
    for act in data.get("acts", []):
        for row in act.get("lines", []):
            yield act["act_id"], row


def confirm(
    data: dict[str, Any],
    choices: dict[tuple[str, int], int],
    *,
    all_proposed: bool = False,
    clear: Iterable[tuple[str, int]] = (),
    by: str = "",
    signing_key: bytes | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record a person's choice: `choices` maps (act, line number) to 1-3 among the best guesses,
    or 0 for the model's own proposal. Returns the file with the choices and, with a key, signed."""
    stamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    wanted = dict(choices)
    to_clear = set(clear)
    for act_id, row in _rows(data):
        place = (act_id, row["line_no"])
        if place in to_clear:
            row.update({"confirmed": None, "confirmed_by": None, "confirmed_at": None})
            continue
        pick = wanted.pop(place, 0 if all_proposed and row.get("proposal") else None)
        if pick is None:
            continue
        if pick == 0:
            key = row.get("proposal")
            if key is None:
                raise ValueError(f"Line {place[1]} of act {act_id}: the model proposed nothing, choose 1-3")
        elif 1 <= pick <= len(row.get("top", [])):
            key = row["top"][pick - 1]["estimate_key"]
        else:
            raise ValueError(f"Line {place[1]} of act {act_id}: there is no guess number {pick}")
        row.update({"confirmed": key, "confirmed_by": by or None, "confirmed_at": stamp})
    if wanted:
        missing = ", ".join(f"{a}:{n}" for a, n in wanted)
        raise ValueError(f"No such lines in the proposals file: {missing}")
    data.pop("signature", None)
    if signing_key is not None:
        data["signature"] = signature(data, signing_key)
    return data


def _ru(value: str | None) -> str:
    return "—" if value is None else value.replace(".", ",")


def review_table(data: dict[str, Any]) -> str:
    """Markdown for the person who confirms: every line, the model's choice or why there is none."""
    columns = (
        Column("Акт"),
        Column("Строка", "right"),
        Column("Шифр в акте"),
        Column("Наименование в акте"),
        Column("Предложение модели"),
        Column("Три лучших позиции сметы (сходство)"),
        Column("Подтверждено"),
    )
    table_rows: list[tuple[Text, ...]] = []
    for act_id, row in _rows(data):
        top = {t["estimate_key"]: t for t in row.get("top", [])}
        guesses_parts: list[str] = []
        for n, t in enumerate(row.get("top", []), 1):
            if guesses_parts:
                guesses_parts.append("; ")
            guesses_parts.extend(
                (f"{n}) {t['name']} ", Code(str(t["estimate_key"])), f" ({_ru(t['score'])})")
            )
        proposal = row.get("proposal")
        verdict: Text = Code(str(proposal)) if proposal else str(row.get("reason", ""))
        confirmed = row.get("confirmed")
        if confirmed is None:
            done: Text = "нет"
        else:
            confirmed_name = str(top.get(confirmed, {}).get("name", ""))
            done = (Code(str(confirmed)), f" {confirmed_name}") if confirmed_name else Code(str(confirmed))
        table_rows.append(
            (
                Code(str(act_id)),
                str(row["line_no"]),
                Code(str(row.get("code") or "—")),
                str(row.get("name", "")),
                verdict,
                tuple(guesses_parts),
                done,
            )
        )
    return Markdown().block(Table("Предложения модели", columns, table_rows)) + "\n"
