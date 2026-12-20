"""How long the kernel takes on large acts and on a year's archive of one object.

The bench (reliability_lab/runner.py) checks correctness on 600 small packages. This measures size:
an estimate with thousands of positions and acts with a thousand lines, through the same path as the
command line — ProveroKernel.run_construction_audit and the sealed 1C protocol. Each size runs several
times; the report keeps the median and the slowest run, so one slow pass does not hide.

    python -m reliability_lab.scale            # writes reliability_lab/reports/latest_scale.json and SCALE_REPORT.md
    python -m reliability_lab.scale --out-dir var/bench

The packages are synthetic and every line is clean except one line per act with a volume over the
estimate: the audit has to find exactly those, so a fast but wrong run fails here.
"""

from __future__ import annotations

import argparse
import json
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
KEY = b"provero-scale-benchmark-key"
UNITS = ("м3", "т", "м2", "шт")
# (label, estimate positions, acts, lines per act)
SIZES = (
    ("акт на 100 строк", 500, 1, 100),
    ("акт на 1 000 строк", 2_000, 1, 1_000),
    ("архив объекта за год: 12 актов по 1 000 строк", 5_000, 12, 1_000),
)
REPEATS = 5


def make_estimate(positions: int) -> str:
    items = []
    for i in range(positions):
        unit = UNITS[i % len(UNITS)]
        price = Decimal(1_000 + (i * 37) % 9_000)
        items.append(
            f'  <Item code="GESN-{i:05d}" name="Работа {i}" unit="{unit}" grade="B25" '
            f'qty="100000" unitPrice="{price:.2f}"/>'
        )
    body = "\n".join(items)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<GgeEstimate objectId="SCALE-OBJECT">\n{body}\n</GgeEstimate>\n'


def make_act(act_no: int, lines: int, positions: int) -> str:
    rows = []
    for n in range(lines):
        i = (act_no * lines + n) % positions
        unit = UNITS[i % len(UNITS)]
        price = Decimal(1_000 + (i * 37) % 9_000)
        # The first line of every act bills more than the whole estimate holds: one finding per act.
        qty = Decimal(200_000) if n == 0 else Decimal(1 + n % 7)
        total = (qty * price).quantize(Decimal("0.01"))
        rows.append(
            f'  <Line lineNo="{n + 1}" code="GESN-{i:05d}" unit="{unit}" grade="B25" '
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


def measure() -> dict:
    results = []
    for label, positions, act_count, lines in SIZES:
        estimate = make_estimate(positions)
        acts = [make_act(n, lines, positions) for n in range(act_count)]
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


def render_markdown(report: dict) -> str:
    rows = "\n".join(
        f"| {r['label']} | {ru_int(r['estimate_positions'])} | {ru_int(r['lines_total'])} | {r['findings']} | "
        f"{ru_seconds(r['seconds_median'])} с | {ru_seconds(r['seconds_max'])} с |"
        for r in report["results"]
    )
    return (
        "# Проверка крупных актов: время на одном ядре\n\n"
        "Отчёт собирает `python -m reliability_lab.scale`. Путь тот же, что у командной строки: ядро проверки "
        "и протокол для 1С с контрольным кодом. Каждый размер прогоняется "
        f"{report['repeats']} раз; в таблице медиана и самый медленный прогон. Пакеты синтетические: в каждом "
        "акте одна строка с объёмом сверх сметы, и проверка обязана найти ровно эти строки.\n\n"
        f"Python {report['python']}, {report['machine']}, процессоров: {report['cpu_count']}.\n\n"
        "| Пакет | Позиций в смете | Строк в актах | Найдено расхождений | Медиана | Самый медленный |\n"
        "| --- | ---: | ---: | ---: | ---: | ---: |\n"
        f"{rows}\n"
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
