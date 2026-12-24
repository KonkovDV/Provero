"""Repository hygiene: old brand names, <br> tags in Markdown, the author's name, the files a release needs.

This was an inline script in the CI workflow; it lives here so ``make claims`` runs the same check.

Usage:
    python scripts/check_repo.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git",
    ".venv",
    "_site",
    "var",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}

OLD_BRAND = re.compile(r"NeuroStaffing|NeuroStaff|НейроСтаффинг|urn:ns:")
BR_TAG = re.compile(r"<br\s*/?>", re.IGNORECASE)
FENCE = re.compile(r"^\s*(```|~~~)")
# The author's name goes into the Rospatent application as the passport has it, so no file may give another.
OTHER_PATRONYMIC = re.compile(r"Дмитри(?:й|я|ю|ем|и)\s+(?!Викторович)[А-ЯЁ][а-яё]+ич(?:а|у|ем|е)?\b")
LOCALHOST_URI = re.compile(rb"/URI\s*\([^)]*(?:127\.0\.0\.1|localhost)", re.IGNORECASE)
AUTHOR_FILES = ("*.md", "*.cff", "*.html", "*.py", "LICENSE")

REQUIRED = [
    # Kernel: 0 runtime dependencies, typed package.
    "provero/__init__.py",
    "provero/cli.py",
    "provero/kernel.py",
    "provero/gge_parser.py",
    "provero/audit.py",
    "provero/rules.py",
    "provero/estimate.py",
    "provero/estimate_table.py",
    "provero/act.py",
    "provero/journal.py",
    "provero/linking.py",
    "provero/order.py",
    "provero/figures.py",
    "provero/keys.py",
    "provero/grades.py",
    "provero/strict_xml.py",
    "provero/camel_guard.py",
    "provero/mandat_engine.py",
    "provero/wdl.py",
    "provero/evidence_ledger.py",
    "provero/onec_bridge.py",
    "provero/report_generator.py",
    "provero/page.py",
    "provero/messages_ru.py",
    "provero/unit_normalizer.py",
    "provero/tabular_io.py",
    "provero/spreadsheet.py",
    "provero/table_layout.py",
    "provero/act_table.py",
    "provero/journal_table.py",
    "provero/journal_volumes.py",
    "provero/periods.py",
    "provero/strict_json.py",
    "provero/notary.py",
    "provero/lot.py",
    "provero/lot_page.py",
    "provero/model_matches.py",
    "provero/anonymizer.py",
    "provero/masking.py",
    "provero/price_scale.py",
    "provero/py.typed",
    # Contracts, provenance and supply chain.
    "schemas/1c_protocol.schema.json",
    "schemas/evidence_bundle.schema.json",
    "sbom.cdx.json",
    "PROVENANCE.md",
    "Makefile",
    ".gitleaks.toml",
    ".github/workflows/secret-scan.yml",
    ".github/workflows/security.yml",
    ".github/workflows/long-run.yml",
    ".github/workflows/release.yml",
    "requirements/dev.lock",
    "requirements/build.lock",
    "requirements/site.lock",
    "requirements/tools.lock",
    # Fixtures and reports the texts cite.
    "examples/demo_estimate.gge",
    "examples/simple_estimate_sections.xml",
    "examples/simple_estimate_vat22.xml",
    "examples/ks2_from_1c.csv",
    "examples/sample_shadow_audit_report.md",
    "reliability_lab/README.md",
    "reliability_lab/runner.py",
    "reliability_lab/oracle.py",
    "reliability_lab/packages.py",
    "reliability_lab/properties.py",
    "reliability_lab/small.py",
    "reliability_lab/mutation.py",
    "reliability_lab/reports/MUTATION_REPORT.md",
    "reliability_lab/reports/BENCHMARK_REPORT.md",
    "reliability_lab/reports/latest_benchmark.json",
    "tests/test_provero_mvk.py",
    "Dockerfile",
    "pyproject.toml",
    # GitHub Pages.
    "site/index.html",
    "site/demo.html",
    "site/demo.py",
    "site/assets/demo.css",
    "site/assets/js/demo.js",
    "site/lot.html",
    "site/lot.py",
    "site/cbr_rates_2026.csv",
    "site/assets/lot.css",
    "site/assets/js/lot.js",
    "site/pyodide/LICENSES.txt",
    "site/pilot.html",
    "site/evidence.html",
    "site/pitch.html",
    "site/404.html",
    "site/assets/js/theme.js",
    "site/assets/js/site.js",
    "site/assets/fonts/OFL-GolosText.txt",
    "scripts/build_site.py",
    "scripts/check_site.py",
    "scripts/package.json",
    "scripts/package-lock.json",
    "scripts/export_pitch_pdf.py",
    "scripts/make_example_xlsx.py",
    "examples/ks2_from_1c.xlsx",
    "examples/lsr_bim_1_09.gge",
    "examples/contractor_letter.txt",
    "examples/contract_estimate.xlsx",
    "examples/contract_ks2.xlsx",
    "examples/contract_ks6a.xlsx",
    "examples/ks2_unified_form.csv",
    "examples/cbr_rates_2026-12-22.xml",
    "tests/test_site_demo.py",
    "tests/test_fuzz_parsers.py",
    "tests/test_anonymizer_invariance.py",
    "tests/test_output_schemas.py",
    "docs/README.md",
    "docs/RULES.md",
    "docs/FORMAL_MODEL.md",
    "docs/FORMATS.md",
    "docs/LOT.md",
    "integrations/1c/provero_client.bsl",
    "integrations/1c/provero_lot.bsl",
    "scripts/lint_bsl.py",
    "docs/pilot_security_brief.md",
    "docs/field_pilot_runbook.md",
    "docs/video_script_90s.md",
    "academy/README.md",
    "academy/1-presentation/provero-academy-pitch.pdf",
    "academy/1-presentation/speaker-notes.md",
    "academy/2-academy-application/application-texts.md",
    "academy/2-academy-application/academy-fit.md",
    "academy/3-other-programs/provero-mts-startup-hub-pitch.pdf",
    # «1С / AI StartUP Challenge»: the deck page, its PDF, the summary of the regulations and the form.
    "site/pitch-1c.html",
    "site/pitch-1c-tech.html",
    "site/assets/qr-provero.svg",
    "academy/3-other-programs/1c-ai-challenge/README.md",
    "academy/3-other-programs/1c-ai-challenge/form-answers.md",
    "academy/3-other-programs/1c-ai-challenge/provero-1c-ai-challenge.pdf",
    "academy/3-other-programs/1c-ai-challenge/provero-1c-tech-appendix.pdf",
    "site/assets/styles.css",
    "site/assets/favicon.svg",
    "docs/assets/logo.svg",
    "docs/assets/logo-on-dark.svg",
    "docs/assets/how-it-works.png",
    "docs/assets/how-it-works-dark.png",
    "docs/assets/demo-report.png",
    # Claims discipline and community files.
    "README.en.md",
    "CLAIMS_REGISTRY.md",
    "BANNED_CLAIMS.txt",
    "evidence.json",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SUPPORT.md",
    "LICENSE",
    "LIMITS.md",
    "NOTICE.md",
    "SECURITY.md",
    "CITATION.cff",
]


def files(pattern: str) -> list[Path]:
    return [
        path
        for path in sorted(ROOT.rglob(pattern))
        if not any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts)
    ]


def main() -> int:
    errors: list[str] = []
    md_files = files("*.md")
    for path in (path for pattern in AUTHOR_FILES for path in files(pattern)):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if other := OTHER_PATRONYMIC.search(line):
                errors.append(
                    f"{path.relative_to(ROOT).as_posix()}:{lineno}: the author is not «{other.group()}»"
                )
    for md in md_files:
        rel = md.relative_to(ROOT).as_posix()
        in_code = False
        for lineno, line in enumerate(md.read_text(encoding="utf-8").splitlines(), start=1):
            if FENCE.match(line):
                in_code = not in_code
                continue
            if in_code:
                continue
            if OLD_BRAND.search(line):
                errors.append(f"{rel}:{lineno}: old brand name")
            if BR_TAG.search(line):
                errors.append(f"{rel}:{lineno}: <br> tag (use a list or a new paragraph)")
    for pdf in files("*.pdf"):
        if LOCALHOST_URI.search(pdf.read_bytes()):
            errors.append(f"{pdf.relative_to(ROOT).as_posix()}: contains a localhost/127.0.0.1 link")
    errors += [f"missing required file: {req}" for req in REQUIRED if not (ROOT / req).exists()]

    # One version: provero/__init__.py; pyproject reads it, CITATION.cff and CHANGELOG.md must state it.
    version = re.search(
        r'__version__ = "([^"]+)"', (ROOT / "provero" / "__init__.py").read_text(encoding="utf-8")
    )
    if version is None:
        errors.append("provero/__init__.py: no __version__")
    else:
        v = version.group(1)
        if f'version: "{v}"' not in (ROOT / "CITATION.cff").read_text(encoding="utf-8"):
            errors.append(f"CITATION.cff does not state version {v}")
        if f"## [{v}]" not in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"):
            errors.append(f"CHANGELOG.md has no section [{v}]")
        if f'"provero-mvk@{v}"' not in (ROOT / "sbom.cdx.json").read_text(encoding="utf-8"):
            errors.append(f"sbom.cdx.json does not state version {v}")
        project = re.search(
            r"(?ms)^\[project\]$(.*?)(?=^\[)", (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )
        if project is None or re.search(r"(?m)^version\s*=", project.group(1)):
            errors.append('pyproject.toml states a version of its own: keep dynamic = ["version"]')
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1
    print(f"Repository check passed: {len(md_files)} Markdown files, {len(REQUIRED)} required files present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
