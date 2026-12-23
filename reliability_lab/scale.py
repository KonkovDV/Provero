"""How long the kernel takes on large acts and on a year's archive of one object.

The bench (reliability_lab/runner.py) checks correctness on 600 small packages. This measures size:
an estimate with thousands of positions and acts with a thousand lines, through the same path as the
command line — ProveroKernel.run_construction_audit and the sealed 1C protocol. Each size runs several
times; the report keeps the median and the slowest run, so one slow pass does not hide.

    python -m reliability_lab.scale            # writes reliability_lab/reports/latest_scale.json and SCALE_REPORT.md
    python -m reliability_lab.scale --out-dir var/bench

The packages are synthetic and every line is clean except one line per act with a volume over the
estimate: the audit has to find exactly those, so a fast but wrong run fails here.

Two kinds of act: lines with a rate code, as 1C exports them, and a hand-made act with «--» for the
code that links each line by the estimate position number it cites. The second kind once cost a pass
over the whole estimate for every line. The growth check doubles a package three times and fits the
exponent of time against size: 1 means linear, 2 would mean every line scans the estimate.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import sys
import time
from decimal import Decimal
from pathlib import Path

from provero.camel_guard import AutonomyLevel
from provero.kernel import ProveroKernel
from provero.onec_bridge import to_1c_protocol
from provero.wdl import VerificationLevel, WDLContract

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reliability_lab" / "reports"
KEY = b"provero-scale-benchmark-key-not-a-secret"  # 32 bytes or more, as the CLI asks
UNITS = ("м3", "т", "м2", "шт")
# (label, estimate positions, acts, lines per act, kind): "coded" lines carry a rate code, "cited"
# lines carry «--» and the number of the estimate position.
SIZES = (
    ("акт на 100 строк", 500, 1, 100, "coded"),
    ("акт на 1 000 строк", 2_000, 1, 1_000, "coded"),
    ("архив объекта за год: 12 актов по 1 000 строк", 5_000, 12, 1_000, "coded"),
    ("акт без шифров расценок: 1 000 строк по номерам позиций", 5_000, 1, 1_000, "cited"),
)
REPEATS = 5
# The growth check: one act of `lines` lines against `positions` positions, the package doubled each step.
GROWTH_STEPS = ((500, 2_500), (1_000, 5_000), (2_000, 10_000), (4_000, 20_000))
GROWTH_REPEATS = 3


def make_estimate(positions: int, numbered: bool = False) -> str:
    items = []
    for i in range(positions):
        unit = UNITS[i % len(UNITS)]
        price = Decimal(1_000 + (i * 37) % 9_000)
        number = f' number="{i + 1}"' if numbered else ""
        items.append(
            f'  <Item code="GESN-{i:05d}"{number} name="Работа {i}" unit="{unit}" grade="B25" '
            f'qty="100000" unitPrice="{price:.2f}"/>'
        )
    body = "\n".join(items)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<GgeEstimate objectId="SCALE-OBJECT">\n{body}\n</GgeEstimate>\n'


def make_act(act_no: int, lines: int, positions: int, cited: bool = False) -> str:
    rows = []
    for n in range(lines):
        i = (act_no * lines + n) % positions
        unit = UNITS[i % len(UNITS)]
        price = Decimal(1_000 + (i * 37) % 9_000)
        # The first line of every act bills more than the whole estimate holds: one finding per act.
        qty = Decimal(200_000) if n == 0 else Decimal(1 + n % 7)
        total = (qty * price).quantize(Decimal("0.01"))
        link = f'code="--" estimatePosition="{i + 1}"' if cited else f'code="GESN-{i:05d}"'
        rows.append(
            f'  <Line lineNo="{n + 1}" {link} unit="{unit}" grade="B25" '
            f'qty="{qty}" unitPrice="{price:.2f}" total="{total:.2f}"/>'
        )
    body = "\n".join(rows)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<KS2Act actId="KS2-SCALE-{act_no:02d}">\n{body}\n</KS2Act>\n'


def contract() -> WDLContract:
    return WDLContract(
        contract_id="urn:provero:construction:ks2-audit:v1",
        intent="Deterministic KS-2 verification against Minstroy .gge",
        executor_id="contractor_submission_intake",
        verifier_id="provero_deterministic_verifier_v1",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )


def run_once(estimate: str, acts: list[str]) -> tuple[float, dict]:
    kernel = ProveroKernel(autonomy_level=AutonomyLevel.A3_BOUNDED_FINANCE)
    start = time.perf_counter()
    report = kernel.run_construction_audit(
        contract(), gge_xml=estimate, ks2_acts_xml=acts, prior_ks6a_cumulative={}
    )
    protocol = to_1c_protocol(report, signing_key=KEY, require_hmac=True)
    return time.perf_counter() - start, protocol


def package(positions: int, act_count: int, lines: int, kind: str) -> tuple[str, list[str]]:
    cited = kind == "cited"
    estimate = make_estimate(positions, numbered=cited)
    return estimate, [make_act(n, lines, positions, cited=cited) for n in range(act_count)]


def growth_exponent(sizes: list[int], seconds: list[float]) -> float:
    """The least-squares slope of log(time) against log(size): 1 for linear growth, 2 for quadratic."""
    xs, ys = [math.log(s) for s in sizes], [math.log(t) for t in seconds]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sum((x - mx) ** 2 for x in xs)


def measure_growth() -> dict:
    """Double a package three times, for each kind of act, and fit how time grows with its size."""
    out: dict[str, dict] = {}
    for kind in ("coded", "cited"):
        sizes, best = [], []
        for lines, positions in GROWTH_STEPS:
            estimate, acts = package(positions, 1, lines, kind)
            times = [run_once(estimate, acts)[0] for _ in range(GROWTH_REPEATS)]
            sizes.append(lines + positions)
            best.append(min(times))
        out[kind] = {
            "steps": [
                {"lines": lines, "positions": positions, "seconds_min": round(t, 4)}
                for (lines, positions), t in zip(GROWTH_STEPS, best, strict=True)
            ],
            "exponent": round(growth_exponent(sizes, best), 2),
        }
    return out


def measure() -> dict:
    results = []
    for label, positions, act_count, lines, kind in SIZES:
        estimate, acts = package(positions, act_count, lines, kind)
        times = []
        protocol: dict = {}
        for _ in range(REPEATS):
            seconds, protocol = run_once(estimate, acts)
            times.append(seconds)
        found = protocol.get("СтрокиРасхождений", [])
        if len(found) != act_count or protocol.get("ЗапретОплаты") is not True:
            raise SystemExit(
                f"{label}: expected {act_count} findings and a stopped payment, got {len(found)}"
            )
        results.append(
            {
                "label": label,
                "kind": kind,
                "estimate_positions": positions,
                "acts": act_count,
                "lines_per_act": lines,
                "lines_total": act_count * lines,
                "findings": len(found),
                "seconds_median": round(statistics.median(times), 3),
                "seconds_max": round(max(times), 3),
            }
        )
    return {
        "schema": "provero.scale.v1",
        "repeats": REPEATS,
        "growth": measure_growth(),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "results": results,
    }


def ru_seconds(value: float) -> str:
    """0.385 -> «0,39»: seconds as the texts write them."""
    return f"{value:.2f}".replace(".", ",")


def ru_int(value: int) -> str:
    """12000 -> «12 000» with a no-break space between thousands."""
    return f"{value:,}".replace(",", "\u00a0")


def ru_ms(seconds: float) -> str:
    """0.0213 -> «21 мс»."""
    return f"{round(seconds * 1000)}\u00a0мс"


def render_growth(growth: dict) -> str:
    names = {"coded": "с шифрами расценок", "cited": "без шифров, по номерам позиций"}
    steps = growth["coded"]["steps"]
    head = " | ".join(f"{ru_int(st['lines'])} строк, {ru_int(st['positions'])} позиций" for st in steps)
    rows = "\n".join(
        f"| {names[kind]} | "
        + " | ".join(ru_ms(st["seconds_min"]) for st in growth[kind]["steps"])
        + f" | {growth[kind]['exponent']:.2f}".replace(".", ",")
        + " |"
        for kind in ("coded", "cited")
    )
    twice = f"{2 ** max(growth[kind]['exponent'] for kind in names):.1f}".replace(".", ",")
    return (
        "\n## Как время растёт с размером пакета\n\n"
        f"Когда акт и смета вдвое больше, проверка длится в {twice} раза дольше.\n\n"
        "Пакет из одного акта удваивается три раза: строки акта и позиции сметы вместе. Показатель — "
        "наклон прямой через точки «размер — время» в логарифмах. При 1 время растёт пропорционально "
        "размеру; при 2 каждая строка перебирала бы всю смету. В таблице лучший из "
        f"{GROWTH_REPEATS} прогонов.\n\n"
        f"| Акт | {head} | Показатель |\n"
        "| --- |" + " ---: |" * (len(steps) + 1) + "\n"
        f"{rows}\n"
    )


def render_markdown(report: dict) -> str:
    rows = "\n".join(
        f"| {r['label']} | {ru_int(r['estimate_positions'])} | {ru_int(r['lines_total'])} | {r['findings']} | "
        f"{ru_seconds(r['seconds_median'])} с | {ru_seconds(r['seconds_max'])} с |"
        for r in report["results"]
    )
    largest = max(report["results"], key=lambda r: r["lines_total"], default=None)
    answer = (
        ""
        if largest is None
        else f"Самый большой пакет замера — {largest['label']}. Программа проверяет его и собирает протокол "
        f"для 1С за {ru_seconds(largest['seconds_median'])} с.\n\n"
    )
    return (
        "# Проверка крупных актов: время на одном ядре\n\n"
        f"{answer}"
        "Отчёт собирает `python -m reliability_lab.scale`. Путь тот же, что у командной строки: ядро проверки "
        "и протокол для 1С с контрольным кодом. Каждый размер прогоняется "
        f"{report['repeats']} раз; в таблице медиана и самый медленный прогон. Пакеты синтетические: в каждом "
        "акте одна строка с объёмом сверх сметы, и проверка обязана найти ровно эти строки.\n\n"
        f"Python {report['python']}, {report['machine']}, процессоров: {report['cpu_count']}.\n\n"
        "| Пакет | Позиций в смете | Строк в актах | Найдено расхождений | Медиана | Самый медленный |\n"
        "| --- | ---: | ---: | ---: | ---: | ---: |\n"
        f"{rows}\n" + (render_growth(report["growth"]) if "growth" in report else "")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time the kernel on large acts.")
    parser.add_argument("--out-dir", type=Path, default=REPORTS)
    args = parser.parse_args(argv)
    report = measure()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "latest_scale.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (args.out_dir / "SCALE_REPORT.md").write_text(render_markdown(report), encoding="utf-8")
    for r in report["results"]:
        print(
            f"{r['label']}: {r['lines_total']} lines, median {r['seconds_median']} s, max {r['seconds_max']} s"
        )
    for kind, g in report["growth"].items():
        print(f"growth exponent, {kind} acts: {g['exponent']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
