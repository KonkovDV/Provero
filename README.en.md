<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-on-dark.svg">
    <img src="docs/assets/logo.svg" alt="Provero.Stroy" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://konkovdv.github.io/Provero/"><img alt="GitHub Pages" src="https://img.shields.io/badge/Site-GitHub_Pages-059669?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/demo.html"><img alt="Offline Demo" src="https://img.shields.io/badge/Demo-Offline_Sandbox-0F172A?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/pitch.html"><img alt="Pitch Deck" src="https://img.shields.io/badge/Deck-11_Slides_%2F_PDF-2563EB?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml"><img alt="CI" src="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml"><img alt="Secret Scan" src="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml/badge.svg?branch=main"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/KonkovDV/Provero"><img alt="OpenSSF Scorecard" src="https://api.scorecard.dev/projects/github.com/KonkovDV/Provero/badge"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="0 Runtime Dependencies" src="https://img.shields.io/badge/runtime_deps-0_stdlib_only-059669">
</p>

<p align="center">
  <a href="README.md">Русская версия</a> ·
  <a href="CLAIMS_REGISTRY.md">Claims Registry</a> ·
  <a href="evidence.json"><code>evidence.json</code></a> ·
  <a href="PROVENANCE.md">Provenance</a> ·
  <a href="sbom.cdx.json">SBOM</a> ·
  <a href="LIMITS.md">Honest Limits</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

**Provero.Stroy** (`Provero`) is a deterministic, air-gapped on-premise construction estimate firewall designed to verify contractor payment certificates (`KS-2`) against approved estimates and cumulative ledgers (`KS-6a`) before payment leaves `1C:ERP` / `1C:USO`.

## What Works Today (`v0.1.1`, Verified in CI)

* **Zero third-party runtime dependencies (`dependencies = []`):** pure Python 3.11+ standard library running inside a SHA-256 digest-pinned, non-root `--read-only --network none` Docker container.
* **Real Russian construction formats on exact `Decimal` math (0 LLM calls in financial arithmetic):**
  * Minstroy hierarchical `.gge` XML (Order 783/pr: RIM/BIM/VOR).
  * Multi-section Grand-Smeta XML with section-scoped cumulative isolation (`section::code`), price indices (`PriceIndex > 0`), and VAT verification (**0% / 20% / 22%** under Federal Law 425-FZ effective Jan 1, 2026).
  * Excel `.xlsx` (streaming 25 MiB zip-bomb protection, `MAX_COLS = 256` OOM cap, uncached formula rejection, multi-sheet scan) and `cp1251`/UTF-8 `CSV` exports from 1C.
  * Russian unit scaling (`100 м3 ↔ м³`, `1000 шт ↔ шт.`, `кг ↔ тн`, distinct `компл` vs `шт`) and hardened `STORNO` verification (`refActId` check, price-arbitrage & replay blocking).
* **Audit-ready outputs:**
  * Separate accounting for confirmed arithmetic/volume overpayment (`confirmed_overpayment_rub`) vs estimated material-substitution risk (`estimated_material_risk_rub`).
  * Signed `1C` exchange JSON protocol (`Provero.1C.ПротоколВерификацииКС2.v1`, UUID4 nonce, UTC freshness, SHA-256 + HMAC-SHA256).
  * Boardroom-ready Russian CFO Shadow Audit reports in Markdown and XSS-escaped offline HTML (`--report-md`, `--report-html`, sample in [examples/sample_shadow_audit_report.md](examples/sample_shadow_audit_report.md)).
  * Structural taint guard (`CaMeLGuard` with 50/50 zero-regex-overlap evasion blocks in CI), exact `RFC 6962 / 9162` Merkle Evidence Ledger (compact inclusion + $O(\log n)$ consistency proofs), **Strict I-JSON (RFC 7493) + JCS (RFC 8785)** (`strict_json.py`), **AST-isolated Notary verifier** (`notary.py`, `provero verify-protocol`), and **offline customer-side anonymizer** (`anonymizer.py`, `provero anonymize`, zero mapping written to disk).
  * Machine-readable JSON Schemas (`schemas/`), CycloneDX 1.5 `sbom.cdx.json`, `PROVENANCE.md`, `Makefile`, and SHA-256-pinned `gitleaks` full-history secret scan.

## Honest Scope Boundary (`v0.1` vs `v0.2` Pilots)

* **Verified in CI today (`v0.1`):** 112 `pytest` tests, `ruff`, `mypy` (16 modules + PEP 561 `py.typed`), `bandit -r provero -ll`, `gitleaks`, CodeQL, OpenSSF Scorecard, and a 1,050-case internal synthetic & adversarial test bench (`reliability_lab/`, including 80 real-format Russian cases and 50/50 zero-regex structural taint blocks).
* **Planned for `v0.2` pilots (H1 2027):** local on-premise OCR/VLM extraction for unstructured PDF contract scans (isolated from payment actions), native `1C` `.cfe` extension, and external WORM anchoring (`S3 Object Lock` / SIEM). See [LIMITS.md](LIMITS.md) and [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md).

## Quickstart

```bash
pip install -e ".[dev]"
ruff check provero reliability_lab tests scripts
mypy provero
bandit -r provero -ll
pytest -v
python -m reliability_lab.runner --enforce-gates
python scripts/build_evidence.py --verify
python scripts/lint_claims.py
```

Run a signed 1C protocol and CFO report on the included Minstroy RIM 3.01 fixture:

```bash
PROVERO_SIGNING_KEY=demo-key python -m provero.cli audit \
  --gge examples/moscow_minstroy_rim_301.gge.xml \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json \
  --format 1c-json \
  --report-md /tmp/shadow_audit.md \
  --report-html /tmp/shadow_audit.html
```

## Author & License

Created by **Dmitry Konkov** ([`github.com/KonkovDV`](https://github.com/KonkovDV)). 100% Clean-Room IP ([NOTICE.md](NOTICE.md)). Licensed under the proprietary evaluation license in [LICENSE](LICENSE).
