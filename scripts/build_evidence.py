"""Build and verify machine-readable evidence.json for Provero.Stroy (KonkovDV standard).

Collects reproducible facts directly from the repository and test/benchmark runs:
- Runtime dependency count from pyproject.toml (`dependencies = []`)
- Pytest test count collected from tests/
- Reliability Lab metrics (1,050 cases, 80 real-format Russian cases, 50/50 zero-regex evasions)
- SHA-256 digests of canonical construction example fixtures

Usage:
    python scripts/build_evidence.py           # writes evidence.json
    python scripts/build_evidence.py --verify  # verifies evidence.json matches current repo state
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def _sha256_file(path: Path) -> str:
    # Normalize CRLF -> LF so digest is platform-independent across Windows and Linux CI
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _count_pytest_functions(tests_dir: Path) -> int:
    total = 0
    for py_file in sorted(tests_dir.glob("test_*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test_"
            ):
                total += 1
    return total


def build_evidence_dict() -> dict[str, Any]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    bench = json.loads(
        (ROOT / "reliability_lab" / "reports" / "latest_benchmark.json").read_text(encoding="utf-8")
    )
    provero_modules = sorted(
        p.name for p in (ROOT / "provero").glob("*.py") if p.name != "__init__.py"
    )
    fixture_files = [
        "examples/moscow_zhk_estimate.gge.xml",
        "examples/moscow_minstroy_rim_301.gge.xml",
        "examples/grand_smeta_export.xml",
        "examples/grand_smeta_2026_vat22.xml",
        "examples/ks2_07_overpayment.xml",
        "examples/ks2_from_1c.csv",
        "examples/ks6a_prior.json",
    ]
    fixture_hashes = {rel: _sha256_file(ROOT / rel) for rel in fixture_files}

    c = bench["suites"]["construction_audit"]
    r = bench["suites"]["owasp_red_team"]
    m = bench["suites"]["mandat_authority"]
    k = bench["suites"]["merkle_tamper"]

    return {
        "schema": "provero.evidence.v1",
        "project": pyproject["project"]["name"],
        "version": pyproject["project"]["version"],
        "runtime_dependencies": pyproject["project"]["dependencies"],
        "runtime_dependency_count": len(pyproject["project"]["dependencies"]),
        "kernel_modules": provero_modules,
        "pytest_test_functions": _count_pytest_functions(ROOT / "tests"),
        "reliability_lab": {
            "seed": bench["seed"],
            "total_cases": bench["total_cases"],
            "construction_cases": c["total_cases"],
            "real_format_adversarial_cases": c["categories"]["REAL_FORMAT_ADVERSARIAL"],
            "construction_false_acceptance_rate": c["false_acceptance_rate"],
            "construction_false_rejections": c["false_rejections"],
            "red_team_total": r["total_attacks"],
            "red_team_blocked": r["blocked"],
            "zero_regex_structural_evasions_blocked": r["zero_regex_structural_evasions_blocked"],
            "zero_regex_structural_evasions_total": r["zero_regex_structural_evasions_total"],
            "mandat_cases": m["total_cases"],
            "mandat_false_acceptance_rate": m["false_acceptance_rate"],
            "merkle_tamper_detected": k["tamper_detected"],
            "merkle_tamper_trials": k["total_tamper_trials"],
        },
        "example_fixtures_sha256": fixture_hashes,
        "scope_note": (
            "All metrics in this file reflect deterministic verification on v0.1 internal "
            "unit tests and synthetic/adversarial test benches in CI; field OCR/LLM accuracy "
            "and customer retention are validated in H1 2027 Shadow Audit pilots."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or verify Provero evidence.json")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify committed evidence.json matches freshly computed values.",
    )
    args = parser.parse_args(argv)

    fresh = build_evidence_dict()
    target = ROOT / "evidence.json"

    if args.verify:
        if not target.exists():
            print("ERROR: evidence.json does not exist. Run python scripts/build_evidence.py", file=sys.stderr)
            return 1
        committed = json.loads(target.read_text(encoding="utf-8"))
        if committed != fresh:
            print("ERROR: evidence.json is stale! Re-run python scripts/build_evidence.py", file=sys.stderr)
            return 1
        print(
            f"evidence.json verified: {fresh['pytest_test_functions']} pytest, "
            f"{fresh['reliability_lab']['total_cases']} lab cases, "
            f"{fresh['runtime_dependency_count']} runtime deps."
        )
        return 0

    target.write_text(json.dumps(fresh, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {target} ({fresh['pytest_test_functions']} pytest, {fresh['reliability_lab']['total_cases']} lab cases).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
