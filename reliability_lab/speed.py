"""Where the time of a check goes, and what a faster language could still gain.

Three measurements, each in its own processes so that one does not warm the next:

1. The call from 1C: the whole `provero audit` command on an act of 1 000 lines, and the share of it
   the check itself takes. The rest is starting Python, importing, reading and writing files.
2. The check in Python against the same check in Rust (reliability_lab/rust_probe, built when Cargo is
   installed): the same packages, the same findings and sums, the best time of several runs.
3. Amdahl's law on the two: if the check takes a share p of the call and Rust makes it r times
   faster, the call can get at most 1 / ((1 - p) + p / r) times faster.

With `--base REV` the same packages also run on an earlier version of the code (a git worktree), the
versions alternating, and the report shows how much faster this one is.

    python -m reliability_lab.speed                  # reliability_lab/reports/latest_speed.json, SPEED_REPORT.md
    python -m reliability_lab.speed --base 9e73f60   # also compare with that revision
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import statistics
import subprocess  # nosec B404 - runs this repository's own code, git and cargo, never input text
import sys
import tempfile
import time
from pathlib import Path

from reliability_lab import scale

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reliability_lab" / "reports"
PROBE = ROOT / "reliability_lab" / "rust_probe"
# (key, label, estimate positions, acts, lines per act, kind)
PACKAGES = (
    ("act", "акт на 1 000 строк, смета на 2 000 позиций", 2_000, 1, 1_000, "coded"),
    ("year", "архив за год: 12 актов по 1 000 строк, смета на 5 000 позиций", 5_000, 12, 1_000, "coded"),
    ("cited", "акт без шифров: 1 000 строк по номерам позиций, смета на 5 000", 5_000, 1, 1_000, "cited"),
)
CORE_RUNS = 5
CLI_RUNS = 21
ROUNDS = 5

# Runs in a fresh `python -S`: the code of one tree only, no site-packages, no warm caches.
_CORE = r"""
import json, sys, time
sys.path.insert(0, sys.argv[1])
from provero.gge_parser import audit_construction_package
estimate = open(sys.argv[3], encoding="utf-8").read()
acts = [open(p, encoding="utf-8").read() for p in sys.argv[4:]]
best = float("inf")
for _ in range(int(sys.argv[2])):
    start = time.perf_counter()
    result = audit_construction_package(estimate, acts, prior_ks6a_cumulative={})
    best = min(best, time.perf_counter() - start)
kinds = {}
for f in result.findings:
    kinds[f.finding_type] = kinds.get(f.finding_type, 0) + 1
print(json.dumps({"ms": best * 1000, "findings": sorted(kinds.items()),
                  "overpayment": str(result.total_overpayment_rub), "claimed": str(result.total_claimed_rub)}))
"""
_CLI = r"""
import sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["provero", "audit", "--gge", sys.argv[2], "--ks2", *sys.argv[3:], "--no-prior-acts"]
from provero.cli import main
raise SystemExit(main())
"""


def amdahl(share: float, speedup: float) -> float:
    """How many times faster a whole becomes when a part taking `share` of it gets `speedup` faster."""
    return 1.0 / ((1.0 - share) + share / speedup)


def write_packages(folder: Path) -> dict[str, tuple[Path, list[Path]]]:
    files: dict[str, tuple[Path, list[Path]]] = {}
    for key, _, positions, acts, lines, kind in PACKAGES:
        estimate, texts = scale.package(positions, acts, lines, kind)
        est_path = folder / f"{key}-estimate.xml"
        est_path.write_text(estimate, encoding="utf-8")
        act_paths = []
        for n, text in enumerate(texts):
            path = folder / f"{key}-act{n}.xml"
            path.write_text(text, encoding="utf-8")
            act_paths.append(path)
        files[key] = (est_path, act_paths)
    return files


def run_core(tree: Path, estimate: Path, acts: list[Path]) -> dict:
    out = subprocess.run(  # nosec B603
        [sys.executable, "-S", "-c", _CORE, str(tree), str(CORE_RUNS), str(estimate), *map(str, acts)],
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
    return dict(json.loads(out))


def time_cli(tree: Path, estimate: Path, acts: list[Path], runs: int = CLI_RUNS) -> float:
    """Median wall time of the whole command, process start to exit, in milliseconds.

    The command must answer «pay» (0) or «stop» (2): a run that fails at once would look fast.
    """
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        done = subprocess.run(  # nosec B603
            [sys.executable, "-S", "-c", _CLI, str(tree), str(estimate), *map(str, acts)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
        times.append(time.perf_counter() - start)
        if done.returncode not in (0, 2):
            error = done.stderr.decode("utf-8", "replace").strip()
            raise SystemExit(f"the command in {tree} failed with code {done.returncode}: {error}")
    return statistics.median(times) * 1000


def answer(run: dict) -> tuple:
    """What a run of the check found: the finding types with their counts and both sums."""
    return (run["findings"], run["overpayment"], run["claimed"])


def build_probe() -> Path | None:
    """The Rust probe's binary, built in release mode; None without Cargo."""
    cargo = shutil.which("cargo")
    if cargo is None:
        return None
    subprocess.run(  # nosec B603
        [cargo, "build", "--release", "--quiet", "--manifest-path", str(PROBE / "Cargo.toml")], check=True
    )
    binary = PROBE / "target" / "release" / "provero-rust-probe"
    return binary if binary.exists() else None


def run_probe(binary: Path, estimate: Path, acts: list[Path]) -> dict:
    out = subprocess.run(  # nosec B603
        [str(binary), str(CORE_RUNS), str(estimate), *map(str, acts)],
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
    raw = json.loads(out.replace("(", "[").replace(")", "]"))
    return {
        "ms": raw["best_ms"],
        "findings": [list(x) for x in raw["findings"]],
        "overpayment": raw["overpayment"],
        "claimed": raw["claimed"],
    }


def base_tree(revision: str, folder: Path) -> Path:
    tree = folder / "base"
    subprocess.run(  # nosec B603 B607
        ["git", "-C", str(ROOT), "worktree", "add", "--detach", "--quiet", str(tree), revision], check=True
    )
    return tree


def measure(base: str | None = None) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        files = write_packages(folder)
        old = base_tree(base, folder) if base else None
        try:
            report: dict = {
                "schema": "provero.speed.v1",
                "python": platform.python_version(),
                "machine": platform.machine(),
                "core_runs": CORE_RUNS,
                "cli_runs": CLI_RUNS,
            }
            # 1 and 2: the check in Python (and, with --base, in the earlier version) and in Rust.
            binary = build_probe()
            packages = []
            for key, label, *_ in PACKAGES:
                estimate, act_paths = files[key]
                rounds = [run_core(ROOT, estimate, act_paths) for _ in range(ROUNDS)]
                entry: dict = {
                    "key": key,
                    "label": label,
                    "python_ms": round(min(r["ms"] for r in rounds), 1),
                }
                if old is not None:
                    before: list[dict] = []
                    after: list[dict] = []
                    for n in range(ROUNDS):  # the versions alternate: neither gets a quieter machine
                        pair = (old, ROOT) if n % 2 == 0 else (ROOT, old)
                        for tree in pair:
                            (before if tree == old else after).append(run_core(tree, estimate, act_paths))
                    if any(answer(r) != answer(rounds[0]) for r in rounds + before + after):
                        raise SystemExit(f"{label}: the earlier version finds something else")
                    entry["base_ms"] = round(min(r["ms"] for r in before), 1)
                    entry["python_ms"] = round(min(r["ms"] for r in after), 1)
                if binary is not None:
                    probe = run_probe(binary, estimate, act_paths)
                    py = rounds[0]
                    entry["rust_ms"] = round(probe["ms"], 2)
                    entry["rust_same"] = (
                        [list(x) for x in py["findings"]] == probe["findings"]
                        and py["overpayment"] == probe["overpayment"]
                        and py["claimed"] == probe["claimed"]
                    )
                    if not entry["rust_same"]:
                        raise SystemExit(f"{label}: the Rust probe finds something else: {probe} vs {py}")
                packages.append(entry)
            report["packages"] = packages
            # 3: the whole call from 1C on the 1 000-line act, and Amdahl's bound.
            estimate, act_paths = files["act"]
            cli: dict = {"ms": round(time_cli(ROOT, estimate, act_paths), 1)}
            if old is not None:
                cli["base_ms"] = round(time_cli(old, estimate, act_paths), 1)
            act = packages[0]
            cli["check_share"] = round(act["python_ms"] / cli["ms"], 3)
            if "rust_ms" in act:
                cli["rust_check_speedup"] = round(act["python_ms"] / act["rust_ms"], 1)
                cli["call_speedup_bound"] = round(amdahl(cli["check_share"], cli["rust_check_speedup"]), 2)
            report["cli"] = cli
            report["base"] = base
            report["rust"] = binary is not None
            return report
        finally:
            if old is not None:
                subprocess.run(  # nosec B603 B607
                    ["git", "-C", str(ROOT), "worktree", "remove", "--force", str(old)], check=False
                )


def _ms(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + "\u00a0мс" if value < 10 else f"{round(value)}\u00a0мс"


def _times(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _versus(before: float, after: float) -> str:
    """«в 2,1 раза быстрее» or «в 1,1 раза медленнее»: how the second time compares with the first."""
    if after <= before:
        return f"в {_times(before / after)} раза быстрее"
    return f"в {_times(after / before)} раза медленнее"


def _of(n: int, word_one: str, word_many: str) -> str:
    """«из 21 запуска», «из 5 запусков»: the genitive after «из»."""
    return f"{n} {word_one if n % 10 == 1 and n % 100 != 11 else word_many}"


def render_markdown(report: dict) -> str:
    act, call = report["packages"][0], report["cli"]
    out = [
        "# Скорость проверки: где уходит время",
        "",
        f"Проверка занимает {_ms(act['python_ms'])} ({act['label']}), весь вызов из 1С — {_ms(call['ms'])}."
        + (
            f" Ядро на Rust ускорило бы вызов не больше чем в {_times(call['call_speedup_bound'])} раза, "
            "поэтому оно остаётся на Python."
            if "call_speedup_bound" in call
            else ""
        ),
        "",
        "Отчёт собирает `python -m reliability_lab.speed`. Каждое число — отдельные процессы Python без "
        "установленных пакетов. Для проверки — лучшее время из "
        f"{_of(report['core_runs'], 'прогона', 'прогонов')} в каждом раунде, версии по очереди, и лучший раунд: "
        "код детерминирован, шум машины только прибавляет время. Для команды — медиана из "
        f"{_of(report['cli_runs'], 'запуска', 'запусков')}. Python {report['python']}, {report['machine']}.",
        "",
    ]
    rows = report["packages"]
    with_base = report.get("base") is not None
    with_rust = report.get("rust", False)
    head = "| Пакет |" + (" Прежняя версия |" if with_base else "") + " Python |"
    head += " Rust |" if with_rust else ""
    out += ["## Проверка", "", head, "| --- |" + " ---: |" * (head.count("|") - 2)]
    for r in rows:
        cells = [r["label"]]
        if with_base:
            cells.append(f"{_ms(r['base_ms'])}")
        cells.append(
            _ms(r["python_ms"]) + (f", {_versus(r['base_ms'], r['python_ms'])}" if with_base else "")
        )
        if with_rust:
            cells.append(f"{_ms(r['rust_ms'])}, {_versus(r['python_ms'], r['rust_ms'])} Python")
        out.append("| " + " | ".join(cells) + " |")
    if with_base:
        out += ["", f"Прежняя версия — ревизия `{report['base']}`; версии запускались по очереди."]
    if with_rust:
        out += [
            "",
            "Rust — прототип из `reliability_lab/rust_probe`: разбор XML (quick-xml) и точные десятичные числа "
            "(rust_decimal), только часть правил: шифры и номера позиций, единицы, арифметика, цена, объём. На "
            "каждом пакете он нашёл те же расхождения и те же суммы, что ядро на Python.",
        ]
    cli = report["cli"]
    out += [
        "",
        "## Вызов из 1С",
        "",
        f"Команда `provero audit` целиком на акте из 1 000 строк — {_ms(cli['ms'])}"
        + (
            f" (прежняя версия — {_ms(cli['base_ms'])}; эта {_versus(cli['base_ms'], cli['ms'])})"
            if "base_ms" in cli
            else ""
        )
        + f". Сама проверка из них — {_times(cli['check_share'] * 100)} %; остальное — запуск Python, "
        "импорт модулей, чтение файлов и запись протокола.",
    ]
    if "call_speedup_bound" in cli:
        out += [
            "",
            f"Закон Амдала: если проверка занимает долю p вызова и Rust ускоряет её в r раз, вызов ускоряется "
            f"не больше чем в 1 / ((1 − p) + p / r) раз. Здесь p = {_times(cli['check_share'], 2)}, "
            f"r = {_times(cli['rust_check_speedup'])}: вызов стал бы быстрее не больше чем в "
            f"{_times(cli['call_speedup_bound'])} раза.",
            "",
            "Python здесь полезнее: ядро может прочитать аудитор, оно запускается на системном Python Astra "
            "Linux, и код, который отвечает «можно платить», остаётся один.",
        ]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Where the time of a check goes.")
    parser.add_argument("--base", default=None, help="an earlier git revision to compare with")
    parser.add_argument("--out-dir", type=Path, default=REPORTS)
    args = parser.parse_args(argv)
    report = measure(args.base)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "latest_speed.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (args.out_dir / "SPEED_REPORT.md").write_text(render_markdown(report), encoding="utf-8")
    print(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
