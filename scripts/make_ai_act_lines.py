"""Write act-style lines for the ГЭСН rate names with two language models of other families.

The evaluation of provero_ai (provero_ai/evaluate.py) needs lines that the matcher's author did
not write: a contractor rarely copies the rate name; he shortens it, reorders it, uses the words
of the site. Two models of different families each write one line per rate, for the tables the
hash gives them, from a fixed prompt. The lines are frozen in data/ai/act_lines_llm.jsonl with the
model name the server reported, the prompt's SHA-256 and the time; the raw answers stay in
data/ai/act_lines_llm_raw.jsonl. The script is run once, by hand; CI never calls it.

Checks on every line, kept in the file as flags (the evaluation drops a flagged line):
- «копия»: the line repeats the rate name;
- «новое число»: the line states a number the rate name does not have (the meaning changed);
- «единица»: the line's unit cannot be converted to the rate's unit.

Usage: python scripts/make_ai_act_lines.py            ask the models (needs openrouter.ai)
       python scripts/make_ai_act_lines.py --reparse  rebuild the lines from the stored raw answers
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from provero_ai.matcher import parameters, unit_compatible  # noqa: E402

DATA = ROOT / "data" / "ai"
URL = "https://openrouter.ai/api/v1/chat/completions"
MODELS = ("qwen/qwen4-max", "deepseek/deepseek-v4.1-flash-1214")
BATCH = 24

SYSTEM = (
    "Ты инженер ПТО подрядчика. Ты заполняешь акты КС-2 и пишешь наименования работ так, "
    "как их пишут на стройке."
)
TASK = (
    "Ниже наименования расценок ГЭСН. Для каждой напиши одну строку акта КС-2 так, как её написал бы "
    "подрядчик своими словами: другой порядок слов, синонимы, привычные на стройке сокращения, можно "
    "короче. Смысл работы и все числа, которые её отличают (размер, диаметр, толщина, группа грунта, "
    "вместимость, высота), сохрани. Не пиши шифр расценки и не копируй наименование целиком. Единицу "
    "измерения напиши отдельно, как в акте: м3, м2, м, т, шт, км, компл. Ответь только JSON вида "
    '{"lines": [{"code": "...", "line": "...", "unit": "..."}]} в том же порядке.'
)
PROMPT_SHA256 = hashlib.sha256((SYSTEM + "\n" + TASK).encode("utf-8")).hexdigest()


def model_for(table: str) -> str:
    return MODELS[hashlib.sha256(table.encode("utf-8")).digest()[1] % len(MODELS)]


def ask(model: str, rows: list[dict[str, str]]) -> dict:
    listing = "\n".join(f"{r['code']} | {r['name']} | {r['unit']}" for r in rows)
    body = {
        "model": model,
        "temperature": 0.4,
        "seed": 7,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": TASK + "\n\n" + listing},
        ],
    }
    request = urllib.request.Request(  # noqa: S310 - a fixed https address
        URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            # The environment's proxy puts the real key in place of this one.
            "Authorization": "Bearer " + os.environ.get("OPENROUTER_API_KEY", "sk-or-placeholder"),
        },
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:  # nosec B310
                return json.loads(response.read().decode("utf-8"))
        except OSError:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("unreachable")


def code_tail(code: str) -> str:
    """«ГЭСН 01-01-009-07», «ГЭСНм 08-02-141-02», «01-01-009-07»: the digits part the model may keep."""
    return code.split()[-1] if code.split() else ""


def lines_from(raw: list[dict], rates: dict[str, dict[str, str]]) -> list[dict]:
    """The frozen lines from the raw answers: matched by code, by its digits, or else by order."""
    lines = []
    for record in raw:
        asked = record["codes"]
        text = record["answer"]["choices"][0]["message"]["content"]
        items = json.loads(text[text.find("{") : text.rfind("}") + 1]).get("lines", [])
        exact = {" ".join(str(x.get("code", "")).split()): x for x in items}
        tails: dict[str, list[dict]] = defaultdict(list)
        for x in items:
            tails[code_tail(str(x.get("code", "")))].append(x)
        for place, code in enumerate(asked):
            rate = rates[code]
            item = exact.get(code)
            if item is None and len(tails.get(code_tail(code), [])) == 1:
                item = tails[code_tail(code)][0]
            if item is None and len(items) == len(asked):
                item = items[place]
            item = item or {}
            line = " ".join(str(item.get("line", "")).split())
            unit = " ".join(str(item.get("unit", "")).split())
            flags = []
            if not line or line.lower() == rate["name"].lower():
                flags.append("копия")
            if not parameters(line) <= parameters(rate["name"]):
                flags.append("новое число")
            if not unit or not unit_compatible(unit, rate["unit"]):
                flags.append("единица")
            lines.append(
                {
                    "code": code,
                    "line": line,
                    "unit": unit,
                    "model": record["answer"].get("model", record["model_asked"]),
                    "prompt_sha256": PROMPT_SHA256,
                    "at": record["at"],
                    "flags": flags,
                }
            )
    return sorted(lines, key=lambda x: x["code"])


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    with (DATA / "gesn_names.csv").open(encoding="utf-8", newline="") as handle:
        rates = {r["code"]: r for r in csv.DictReader(handle, delimiter=";")}
    raw_path = DATA / "act_lines_llm_raw.jsonl"
    if "--reparse" in args:
        raw = [json.loads(x) for x in raw_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    else:
        by_model: dict[str, list[dict[str, str]]] = defaultdict(list)
        for rate in rates.values():
            by_model[model_for(rate["code"].rsplit("-", 1)[0])].append(rate)
        raw = []
        for model, own in sorted(by_model.items()):
            for start in range(0, len(own), BATCH):
                chunk = own[start : start + BATCH]
                answer = ask(model, chunk)
                stamp = datetime.now(UTC).replace(microsecond=0).isoformat()
                raw.append(
                    {"model_asked": model, "at": stamp, "codes": [r["code"] for r in chunk], "answer": answer}
                )
                print(f"{model}: {start + len(chunk)}/{len(own)}", file=sys.stderr)
        raw_path.write_text(
            "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in raw), encoding="utf-8"
        )
    lines = lines_from(raw, rates)
    (DATA / "act_lines_llm.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in lines), encoding="utf-8"
    )
    flagged = sum(bool(x["flags"]) for x in lines)
    print(f"{len(lines)} lines, {flagged} flagged, prompt {PROMPT_SHA256[:12]}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
