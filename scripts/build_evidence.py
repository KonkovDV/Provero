"""Build and verify evidence.json, then check every number the texts quote from it.

evidence.json holds the facts the texts rely on, each computed from the repository:
- runtime dependencies (pyproject.toml) and the modules of the provero package;
- the pytest count as ``pytest --collect-only`` reports it, the number CI prints as "N passed";
- Reliability Lab metrics from reliability_lab/reports/latest_benchmark.json;
- the slips made in the core and who noticed them, from reliability_lab/reports/mutation.json;
- SHA-256 of the example fixtures.

``--verify`` rebuilds the file and compares it with the committed one, then scans every
Markdown and HTML text for test counts, module counts, the count of slips and the p95 latency
and compares each with the evidence (the KonkovDV/SynAPS-ProgramPlan COUNT_PATTERNS standard).
CHANGELOG.md is history, so its old numbers are not checked.

Usage:
    python scripts/build_evidence.py           # writes evidence.json
    python scripts/build_evidence.py --verify  # checks evidence.json and the texts
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess  # nosec B404 - runs pytest from this interpreter, no shell
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

FIXTURE_FILES = [
    "examples/simple_estimate.xml",
    "examples/demo_estimate.gge",
    "examples/simple_estimate_sections.xml",
    "examples/simple_estimate_vat22.xml",
    "examples/ks2_07_overpayment.xml",
    "examples/ks2_from_1c.csv",
    "examples/ks2_unified_form.csv",
    "examples/lsr_bim_1_09.gge",
    "examples/ks6a_prior.json",
]

TEXT_SUFFIXES = {".md", ".html"}
SKIP_DIRS = {".git", ".venv", "var", "_site", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
# archive/ holds drafts kept as history (archive/README.md), not current numbers.
SKIP_DIRS |= {"archive"}
# History keeps the numbers that were true when each version shipped.
SKIP_FILES = {"CHANGELOG.md"}
# Lines that describe other repositories quote their own test counts.
SKIP_LINE = re.compile(r"DeftSort")

# A number as the texts write it: "73" or, with a thousands space, "1 050".
NUM = r"(?<!\d)(?<!\d )(\d{1,3}(?: \d{3})+|\d+)"
# Each pattern captures one number the texts take from evidence.json.
TEST_PATTERNS = [
    re.compile(NUM + r"\s+(?:автотест|авто-тест)"),
    re.compile(NUM + r"(?:/" + NUM + r")?\s+`?pytest\b"),
    re.compile(NUM + r"\s+(?:тест(?:а|ов)?|tests?)\s+`?pytest\b"),
    re.compile(NUM + r"\s+(?:automated|unit)\s+tests"),
]
# Markup between a number and its word hides it from the patterns: «**62** автотеста», «<b>62</b> автотеста».
_MARKUP = re.compile(r"<[^<>]*>|\*\*|__|&nbsp;")
MODULE_PATTERNS = [
    re.compile(r"mypy`?\s*\((\d+)\s+(?:модул|modules)"),
    re.compile(r"(\d+)\s+модул[а-я]*\s+ядра"),
]
# «1 063 мелкие ошибки, внесённые в ядро по одной»: reliability_lab/mutation.py.
SLIP_PATTERN = re.compile(
    r"(?<![\d,])(\d{1,3}(?:[ ,]\d{3})+|\d+)\s+(?:мелк(?:ие|их|ая) ошиб|small mistakes?)"
)
# "p95 0,20 мс" in technical texts, "95 % пакетов проверяются быстрее 0,20 мс" in plain ones.
P95_PATTERN = re.compile(r"(?:p95|95\s?%\s+пакетов)[^0-9\n]{0,40}?(\d+[.,]\d+)\s*(?:мс|ms)\b")
# «12 актов по 1 000 строк … меньше чем за секунду»: true only while the slowest run stays under a second.
YEAR_UNDER_SECOND = re.compile(r"12 актов по 1 000 строк[^\n]{0,160}?меньше чем за секунду")
# Time that grows faster than this with the size of a package means some line scans the estimate.
MAX_GROWTH_EXPONENT = 1.4


def _sha256_file(path: Path) -> str:
    # Normalize CRLF -> LF so the digest is the same on Windows and Linux CI.
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def collected_tests() -> int:
    """Number of tests pytest collects: parametrized cases count one by one, as in CI."""
    proc = subprocess.run(  # nosec B603 - fixed argument list, no shell
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts=", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    # The summary is a line of its own, near the end. Matching at the start of each line keeps the
    # search linear: a test name may hold a long run of digits.
    match = None
    for line in reversed((proc.stdout + proc.stderr).splitlines()):
        match = re.match(r"(\d+) tests? collected", line.strip())
        if match is not None:
            break
    if proc.returncode != 0 or match is None:
        raise SystemExit(f"pytest --collect-only failed:\n{proc.stdout}\n{proc.stderr}")
    return int(match.group(1))


def ai_matching_block() -> dict[str, Any]:
    """The numbers of the provero_ai measurement (version 0.2), taken from its committed report."""
    ai = json.loads((ROOT / "reliability_lab" / "reports" / "ai_matching.json").read_text(encoding="utf-8"))
    model = ai["methods"]["model"]["test"]

    def kn(x: dict[str, Any]) -> dict[str, Any]:
        return {"k": x["k"], "n": x["n"], "share": x["share"], "low_95": x["low_95"], "high_95": x["high_95"]}

    def wording(kind: str) -> dict[str, Any]:
        t = model[kind]
        keys = (
            "first_right",
            "in_three",
            "proposed",
            "proposed_right",
            "wrong_of_present",
            "absent_proposed",
        )
        return {key: kn(t[key]) for key in keys}

    def versus(other: str) -> dict[str, Any]:
        c = ai["paired"]["llm"][other]["right_proposal"]
        return {"only_model": c["only_model"], "only_other": c["only_other"], "mcnemar_p": c["mcnemar_p"]}

    speed = ai.get("runtime", {}).get("speed", {})
    module = re.search(
        r'__version__ = "([^"]+)"', (ROOT / "provero_ai" / "__init__.py").read_text(encoding="utf-8")
    )
    return {
        "module_version": module[1] if module else "",
        "model": ai.get("runtime", {}).get("model", {}).get("name", ""),
        "rates": ai["set"]["rates"],
        "tables": ai["set"]["tables"],
        "collections": ai["set"]["collections"],
        "proposal_on": ai["decisions"]["proposal_on"],
        "wrong_of_present": kn(ai["decisions"]["wrong_of_present_test"]),
        "absent_proposed": kn(ai["decisions"]["absent_proposed_test"]),
        "limits": {
            "wrong_of_present": ai["set"]["alpha_present"],
            "absent_proposed": ai["set"]["alpha_absent"],
        },
        "own_words": wording("llm"),
        "distortions": wording("rules"),
        "own_words_right_proposals_vs_trigram": versus("trigram"),
        "own_words_right_proposals_vs_bm25": versus("bm25"),
        "seconds_per_act_median": speed.get("seconds_median"),
        "lines_per_act": speed.get("lines_per_act"),
        "positions_per_estimate": speed.get("positions_per_estimate"),
        "scope": (
            "Синтетический набор: 371 расценка ГЭСН-2020, строки генератора искажений и двух языковых моделей. "
            "Второй прогон проверяет исправления после аудита (docs/ai_evaluation_plan.md), независимую "
            "проверку даст пилот на настоящих актах."
        ),
    }


def build_evidence_dict() -> dict[str, Any]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    bench = json.loads(
        (ROOT / "reliability_lab" / "reports" / "latest_benchmark.json").read_text(encoding="utf-8")
    )
    package_files = sorted(p.name for p in (ROOT / "provero").glob("*.py"))
    kernel_modules = [name for name in package_files if name != "__init__.py"]

    scale = json.loads(
        (ROOT / "reliability_lab" / "reports" / "latest_scale.json").read_text(encoding="utf-8")
    )
    slips = json.loads((ROOT / "reliability_lab" / "reports" / "mutation.json").read_text(encoding="utf-8"))
    c = bench["suites"]["construction_audit"]
    r = bench["suites"]["owasp_red_team"]
    m = bench["suites"]["mandat_authority"]
    k = bench["suites"]["merkle_tamper"]
    reference = bench["suites"]["reference_model"]
    small = bench["suites"]["small_worlds"]

    return {
        "schema": "provero.evidence.v1",
        "project": pyproject["project"]["name"],
        # pyproject.toml reads the version from the package (dynamic = ["version"]): one source.
        "version": re.search(
            r'__version__ = "([^"]+)"', (ROOT / "provero" / "__init__.py").read_text(encoding="utf-8")
        )[1],  # type: ignore[index]
        "runtime_dependencies": pyproject["project"]["dependencies"],
        "runtime_dependency_count": len(pyproject["project"]["dependencies"]),
        "kernel_modules": kernel_modules,
        "package_module_count": len(package_files),
        "pytest_tests": collected_tests(),
        "reliability_lab": {
            "seed": bench["seed"],
            "total_cases": bench["total_cases"],
            "construction_cases": c["total_cases"],
            "real_format_adversarial_cases": c["categories"]["REAL_FORMAT_ADVERSARIAL"],
            "construction_false_acceptance_rate": c["false_acceptance_rate"],
            "construction_false_rejections": c["false_rejections"],
            "construction_defective_blocked": c["confusion"]["tn_blocked"],
            "construction_clean_verified": c["confusion"]["tp_verified"],
            "construction_miss_rate_upper_95": c["miss_rate_upper_95"],
            "construction_false_stop_rate_upper_95": c["false_stop_rate_upper_95"],
            "construction_latency_p95_ms": c["latency_ms"]["p95"],
            "red_team_total": r["total_attacks"],
            "red_team_blocked": r["blocked"],
            "zero_regex_structural_evasions_blocked": r["zero_regex_structural_evasions_blocked"],
            "zero_regex_structural_evasions_total": r["zero_regex_structural_evasions_total"],
            "mandat_cases": m["total_cases"],
            "mandat_false_acceptance_rate": m["false_acceptance_rate"],
            "merkle_tamper_detected": k["tamper_detected"],
            "merkle_tamper_trials": k["total_tamper_trials"],
            "random_packages": reference["packages"],
            "random_packages_with_disagreements": reference["packages_with_disagreements"],
            "small_packages": small["packages"],
            "small_packages_answered_wrong": small["wrong_answers"],
        },
        # Every small mistake made in the core in turn (reliability_lab/mutation.py), and who noticed it.
        "mutation": {
            "slips": slips["mutants"],
            "caught_by_packages": slips["caught_by"]["packages"],
            "caught_by_tests": slips["caught_by"]["tests"],
            "change_no_answer": len(slips["equivalent"]),
            "unexplained": len(slips["unexplained"]),
        },
        "ai_matching": ai_matching_block(),
        # Time on large packages (reliability_lab/scale.py): one entry per size, median and slowest run.
        "scale": [
            {
                key: r[key]
                for key in (
                    "label",
                    "kind",
                    "estimate_positions",
                    "acts",
                    "lines_per_act",
                    "seconds_median",
                    "seconds_max",
                )
            }
            for r in scale["results"]
        ],
        # How time grows when a package is doubled: the fitted exponent, 1 for linear growth.
        "scale_growth": {
            kind: {"exponent": g["exponent"], "largest": g["steps"][-1]}
            for kind, g in scale["growth"].items()
        },
        "example_fixtures_sha256": {rel: _sha256_file(ROOT / rel) for rel in FIXTURE_FILES},
        "scope_note": (
            "Все числа в этом файле получены версией 0.1 на автотестах и синтетическом тест-стенде "
            "в CI. Точность на реальных архивах заказчиков проверят аудиты архивов и пилоты в 2027 году."
        ),
    }


def _texts() -> Iterator[Path]:
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if path.suffix not in TEXT_SUFFIXES or not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in rel.parts) or rel.name in SKIP_FILES:
            continue
        yield path


def text_gaps(evidence: dict[str, Any]) -> list[str]:
    """Every quoted test count, module count, count of slips and p95 latency that differs from
    evidence.json, a «меньше чем за секунду» for the year's archive that the scale report no longer
    supports, and a growth of time with package size faster than MAX_GROWTH_EXPONENT."""
    tests = evidence["pytest_tests"]
    modules = evidence["package_module_count"]
    slips = evidence["mutation"]["slips"]
    p95 = f"{evidence['reliability_lab']['construction_latency_p95_ms']:.2f}"
    year = max(evidence["scale"], key=lambda r: r["acts"] * r["lines_per_act"])
    gaps: list[str] = []
    for path in _texts():
        rel = path.relative_to(ROOT).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if SKIP_LINE.search(line):
                continue
            plain = _MARKUP.sub(lambda m: " " if m.group(0) == "&nbsp;" else "", line)
            plain = plain.replace("\u00a0", " ").replace("\u202f", " ")
            for pattern in TEST_PATTERNS:
                for match in pattern.finditer(plain):
                    for value in filter(None, match.groups()):
                        if int(value.replace(" ", "")) != tests:
                            gaps.append(f"{rel}:{lineno}: {value} tests quoted, pytest collects {tests}")
            for pattern in MODULE_PATTERNS:
                for match in pattern.finditer(plain):
                    if int(match.group(1)) != modules:
                        gaps.append(
                            f"{rel}:{lineno}: {match.group(1)} modules quoted, provero/ has {modules}"
                        )
            for match in SLIP_PATTERN.finditer(plain):
                if int(re.sub(r"[ ,]", "", match.group(1))) != slips:
                    gaps.append(f"{rel}:{lineno}: {match.group(1)} slips quoted, the report has {slips}")
            for match in P95_PATTERN.finditer(plain):
                if match.group(1).replace(",", ".") != p95:
                    gaps.append(
                        f"{rel}:{lineno}: p95 {match.group(1)} ms quoted, the benchmark says {p95} ms"
                    )
            if YEAR_UNDER_SECOND.search(plain) and year["seconds_max"] >= 1.0:
                gaps.append(
                    f"{rel}:{lineno}: «меньше чем за секунду» quoted, the slowest run of the year's "
                    f"archive took {year['seconds_max']} s"
                )
    for kind, growth in evidence["scale_growth"].items():
        if growth["exponent"] > MAX_GROWTH_EXPONENT:
            gaps.append(
                f"reliability_lab/reports/latest_scale.json: time grows as size^{growth['exponent']} on "
                f"{kind} acts, above {MAX_GROWTH_EXPONENT}: a line scans the estimate again"
            )
    return gaps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or verify Provero evidence.json")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Check that evidence.json matches the repository and that the texts quote it correctly.",
    )
    args = parser.parse_args(argv)

    fresh = build_evidence_dict()
    target = ROOT / "evidence.json"

    if args.verify:
        if not target.exists():
            print(
                "ERROR: evidence.json does not exist. Run python scripts/build_evidence.py", file=sys.stderr
            )
            return 1
        committed = json.loads(target.read_text(encoding="utf-8"))
        failed = False
        if committed != fresh:
            changed = sorted(
                key for key in fresh.keys() | committed.keys() if fresh.get(key) != committed.get(key)
            )
            print(f"ERROR: evidence.json is stale ({', '.join(changed)}).", file=sys.stderr)
            print("Re-run: python scripts/build_evidence.py", file=sys.stderr)
            failed = True
        gaps = text_gaps(fresh)
        for gap in gaps:
            print(f"ERROR: {gap}", file=sys.stderr)
        if failed or gaps:
            return 1
        print(
            f"evidence.json verified: {fresh['pytest_tests']} pytest, "
            f"{fresh['package_module_count']} modules, "
            f"{fresh['reliability_lab']['total_cases']} lab cases, "
            f"{fresh['runtime_dependency_count']} runtime deps; the texts quote the same numbers."
        )
        return 0

    target.write_text(json.dumps(fresh, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Wrote {target} ({fresh['pytest_tests']} pytest, {fresh['reliability_lab']['total_cases']} lab cases)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
