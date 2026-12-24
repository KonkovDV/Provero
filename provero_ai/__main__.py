"""python -m provero_ai: the optional AI module of Provero.Stroy, version 0.2, experimental.

    fetch     download the pinned model files and check their SHA-256 (once, needs a network)
    match     propose estimate positions for act lines whose code finds nothing in the estimate
    confirm   record a person's choice for a line: the proposal or one of the three best guesses
    review    print the table a person reads before confirming
    evaluate  measure the module on public ГЭСН names; --replay recomputes it without the model

After `fetch` the module runs without a network. The checking core reads the proposals file with
`provero audit --model-matches FILE` and uses only lines a person confirmed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from provero.strict_json import loads_strict
from provero.tabular_io import read_estimate_text, read_ks2_text
from provero_ai import __version__


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            tmp_name = tmp.name
            tmp.write(text)
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)


def _read_proposals(path: Path) -> dict[str, Any]:
    data = loads_strict(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("Файл предложений должен быть объектом JSON")
    return data


def _place(raw: str) -> tuple[tuple[str, int], int]:
    """«АКТ:СТРОКА» or «АКТ:СТРОКА=N» -> ((act, line), N), N = 0 for the model's own proposal."""
    place, _, pick = raw.partition("=")
    act, sep, line = place.rpartition(":")
    if not sep or not act or not line.strip().isdigit() or (pick and not pick.strip().isdigit()):
        raise ValueError(f"Не понял строку {raw!r}: нужно АКТ:СТРОКА или АКТ:СТРОКА=N")
    return (act, int(line)), int(pick) if pick else 0


def _model_info(scorer: str) -> dict[str, Any]:
    from provero_ai.model import MANIFEST

    info: dict[str, Any] = {"module": f"provero_ai {__version__}", "scorer": scorer}
    if scorer == "model":
        info.update({k: MANIFEST[k] for k in ("name", "revision", "licence")})
        info["files"] = [{"path": f["path"], "sha256": f["sha256"]} for f in MANIFEST["files"]]
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m provero_ai",
        description="Модуль ИИ «Проверо.Строй», версия 0.2: модель предлагает позицию сметы для строки "
        "акта без шифра, человек подтверждает, деньги проверяют правила ядра.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Скачать файлы модели по закреплённой ревизии и проверить SHA-256")
    p_fetch.add_argument(
        "--dir", type=Path, default=None, help="Куда положить модель (по умолчанию models/e5-small)"
    )

    p_match = sub.add_parser("match", help="Предложить позиции сметы для строк, чей шифр не нашёлся в смете")
    p_match.add_argument(
        "--gge",
        type=Path,
        required=True,
        help="Смета: XML по схеме Минстроя (.gge), таблица .xlsx или .csv, простой XML с ценами позиций",
    )
    p_match.add_argument("--ks2", type=Path, nargs="+", required=True, help="Акты КС-2: XML, XLSX или CSV")
    p_match.add_argument(
        "--out", type=Path, required=True, help="Файл предложений для provero audit --model-matches"
    )
    p_match.add_argument("--review", type=Path, default=None, help="Таблица для человека в Markdown")
    p_match.add_argument(
        "--scorer",
        choices=["model", "trigram"],
        default="model",
        help="model: локальная модель; trigram: сравнение по буквам, без модели",
    )

    p_confirm = sub.add_parser("confirm", help="Записать решение человека по строкам")
    p_confirm.add_argument("file", type=Path, help="Файл предложений")
    p_confirm.add_argument(
        "--line",
        action="append",
        default=[],
        help="АКТ:СТРОКА — подтвердить предложение модели; АКТ:СТРОКА=N — выбрать N-ю из трёх позиций",
    )
    p_confirm.add_argument("--clear", action="append", default=[], help="АКТ:СТРОКА — снять подтверждение")
    p_confirm.add_argument("--by", default="", help="Кто подтвердил: записывается в файл")
    p_confirm.add_argument(
        "--signing-key-file",
        type=Path,
        default=None,
        help="Ключ заказчика для подписи (или PROVERO_SIGNING_KEY)",
    )

    p_review = sub.add_parser("review", help="Таблица предложений для человека")
    p_review.add_argument("file", type=Path, help="Файл предложений")

    p_eval = sub.add_parser("evaluate", help="Замер на открытых наименованиях ГЭСН")
    p_eval.add_argument(
        "--replay", action="store_true", help="Пересчитать отчёт из записанных списков, без модели"
    )
    p_eval.add_argument("--check", action="store_true", help="С --replay: сверить с отчётом в репозитории")
    p_eval.add_argument(
        "--out-dir", type=Path, default=None, help="Папка отчёта (по умолчанию reliability_lab/reports)"
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            from provero_ai.model import fetch, model_dir

            target = args.dir or model_dir()
            fetch(target)
            print(f"Модель на месте и проверена: {target}")
            return 0

        if args.command == "match":
            from provero_ai.matcher import load_policy, trigram_scorer, vector_scorer
            from provero_ai.proposals import build, review_table

            estimate = read_estimate_text(args.gge)
            acts = [read_ks2_text(p) for p in args.ks2]
            if args.scorer == "model":
                from provero_ai.model import OnnxEmbedder

                scorer = vector_scorer(OnnxEmbedder().embed)
            else:
                scorer = trigram_scorer
            data = build(estimate, acts, scorer, load_policy(args.scorer), _model_info(args.scorer))
            _write_atomic(args.out, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            if args.review:
                _write_atomic(args.review, review_table(data))
            rows = [r for a in data["acts"] for r in a["lines"]]
            proposed = sum(r["proposal"] is not None for r in rows)
            print(
                f"Строк без позиции по шифру: {len(rows)}; модель предлагает позицию для {proposed}. Файл: {args.out}"
            )
            return 0

        if args.command == "confirm":
            from provero.cli import _resolve_signing_key
            from provero_ai.proposals import confirm

            data = _read_proposals(args.file)
            choices = dict(_place(raw) for raw in args.line)
            clear = [_place(raw)[0] for raw in args.clear]
            data = confirm(
                data,
                choices,
                clear=clear,
                by=args.by,
                signing_key=_resolve_signing_key(args.signing_key_file),
            )
            _write_atomic(args.file, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            done = sum(r.get("confirmed") is not None for a in data["acts"] for r in a["lines"])
            signed = "подписан ключом заказчика" if "signature" in data else "без подписи"
            print(f"Подтверждено строк: {done}. Файл {signed}: {args.file}")
            return 0

        if args.command == "review":
            from provero_ai.proposals import review_table

            sys.stdout.write(review_table(_read_proposals(args.file)))
            return 0

        if args.command == "evaluate":
            from provero_ai import evaluate

            out_dir = args.out_dir or evaluate.REPORTS
            if args.replay:
                report = evaluate.replay(out_dir)
                if args.check:
                    stored = (out_dir / "ai_matching.json").read_text(encoding="utf-8")
                    if evaluate.as_json(report) != stored:
                        print("Отчёт не совпадает с пересчётом из списков позиций", file=sys.stderr)
                        return 1
                    print("Отчёт совпадает с пересчётом из списков позиций")
                    return 0
                evaluate.save(report, out_dir)
            else:
                report = evaluate.run(out_dir)
            d = report["decisions"]
            print(
                f"Отчёт: {out_dir / 'AI_MATCHING_REPORT.md'}. Предложение "
                + ("включено" if d["proposal_on"] else "выключено")
            )
            return 0
    except (OSError, ValueError, KeyError) as exc:
        from provero.cli import input_error

        print(f"Ошибка: {input_error(exc)['error']}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
