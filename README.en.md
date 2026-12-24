<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-on-dark.svg">
    <img src="docs/assets/logo.svg" alt="Provero.Stroy" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml"><img alt="CI" src="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/pages.yml"><img alt="Pages" src="https://github.com/KonkovDV/Provero/actions/workflows/pages.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml"><img alt="Secret Scan" src="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml/badge.svg?branch=main"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/KonkovDV/Provero"><img alt="OpenSSF Scorecard" src="https://api.scorecard.dev/projects/github.com/KonkovDV/Provero/badge"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Zero runtime dependencies" src="https://img.shields.io/badge/runtime_dependencies-0-059669">
</p>

<p align="center">
  <a href="https://konkovdv.github.io/Provero/demo.html"><b>Browser demo</b></a> ·
  <a href="https://konkovdv.github.io/Provero/pitch-1c.html">1C deck</a> ·
  <a href="https://konkovdv.github.io/Provero/pitch-1c-tech.html">1C tech appendix</a> ·
  <a href="https://konkovdv.github.io/Provero/pitch.html">Overview deck</a> ·
  <a href="LIMITS.md">Limits</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="README.md">Русская версия</a>
</p>

# Provero.Stroy

**Catches overbilling in construction work acts (KS-2) against the approved estimate and cumulative KS-6a ledger before 1C releases payment.**

A contractor submits a KS-2 act for 4.6 million roubles. The approved estimate allows 1,140 m³ of concrete, yet together with prior acts the contractor has now billed 1,560 m³. Provero.Stroy flags 1,365,000 ₽ in excess volume and returns a payment-block protocol to 1C. Another 485,000 ₽ is held in a risk reserve for site inspection because the act specifies A400 rebar instead of A500C. Every flagged amount comes with a line-by-line calculation an estimator can reproduce on a calculator.

**[Run this demo act in your browser](https://konkovdv.github.io/Provero/demo.html)** (your files never leave your machine), or **[try gaming the site-inspection lottery](https://konkovdv.github.io/Provero/lot.html)**. In production, the software deploys on the customer's server with no internet access.

<p align="center">
  <a href="https://konkovdv.github.io/Provero/report.html"><img src="docs/assets/demo-report.png" alt="Provero.Stroy report on the demo act: 4,598,333.70 RUB billed, 1,365,000.00 RUB confirmed overpayment, 485,000.06 RUB material-grade reserve, verdict: block payment" width="760"></a>
</p>
<p align="center"><sub>Summary of the report generated on synthetic demo data.</sub></p>

> [!NOTE]
> The Russian documentation is authoritative. See [LIMITS.md](LIMITS.md) for current guarantees, manual responsibilities, and the 2027 roadmap.

## Why it matters

Developers review dozens of contractor KS-2 acts every month in Excel: reconciling mixed units, prior billed volumes, material grades, and reversals. At the Russian developer APRI, manual review took 40–60 minutes per act ([Napoleon IT case study, Russian](https://napoleonit.ru/blog/case-apri)). Missed discrepancies are paid out and must be recovered through disputes or courts. In 2025, Russia's Accounts Chamber uncovered 3.1 billion ₽ in inflated volumes, unperformed work, and out-of-contract billing across road contracts in three regions.

Generative AI raises the stakes further: fabricating a plausible act or site photo now takes a minute. In a Ural Federal University study, respondents mistook AI-generated or edited construction photos for genuine ones 50.6 % of the time. Reliable control therefore requires both deterministic document verification and unpredictable physical spot checks.

## Three verification layers

1. **Deterministic rule engine (21 rules, zero LLMs in financial math).** Reads estimates in Russian Ministry of Construction XML (`.gge`, exported from GRAND-Smeta and peers) or spreadsheets, plus KS-2 acts and KS-6a cumulative ledgers from 1C ([formats, Russian](docs/FORMATS.md)). Checks cumulative volumes, unit-converted prices (`100 m³` vs `m³`), material grades, line and document arithmetic, VAT by acceptance date (20 % / 22 % under Federal Law 425-FZ), duplicate acts, and reversals. A 1,000-line act runs in a fraction of a second, and every finding cites its [rule](docs/RULES.md) and exact formula.
2. **Optional local AI matching for uncoded lines (human-confirmed).** When a contractor omits rate codes and describes work in free text, an optional CPU-only local model ([model card](docs/MODEL_CARD.md)) surfaces the top three matching estimate positions. Nothing changes in the verdict until an estimator confirms the match; financial math remains strictly rule-based.
3. **1C payment gate and site-inspection lottery.** 1C receives an HMAC-SHA256 authenticated protocol. The native 1C module ([integrations/1c](integrations/1c/README.md)) unlocks payment only when the act number, amount, contract estimate hash (`СметаSHA256`), and list of previously accepted acts (`ПринятыеАкты`) all match. For clean acts, **Provero.Lot** selects 4–5 items out of 500 for physical measurement using Bank of Russia exchange rates published after the list is sealed.

## What it catches

Every row below is produced by running the CLI against the sample acts in [examples](examples/), verified continuously in tests.

| Discrepancy | Example | Program output |
| --- | --- | --- |
| Volume over estimate | 1,140 m³ concrete approved; 1,560 m³ billed cumulatively | 1 365 000,00 ₽ overpayment |
| Material grade mismatch | A500C rebar approved; A400 billed | 485 000,06 ₽ site-inspection reserve |
| Inflated unit price | 200 m³ masonry at 4,250 ₽ vs 4,100 ₽ approved | 30 000,00 ₽ overpayment |
| Line arithmetic error | 45 t × 38,039.22 ₽ = 1,711,764.90 ₽; act claims 1,811,764.90 ₽ | 100 000,00 ₽ overpayment |
| Wrong VAT rate | Work accepted 31 Dec 2025, taxed at 22 % instead of 20 % | 85 735,30 ₽ excess VAT |
| Work outside estimate | 100 m² wall tiling at 1,850 ₽ not in estimate | 185 000,00 ₽ blocked in full |
| Duplicate act | Act No. 7 already accepted | 4 286 764,90 ₽ blocked in full |

## Site-inspection lottery: making volume inflation unprofitable

Clean paperwork still does not prove concrete was poured. Measuring every line on site is impractical, while always inspecting only the largest lines invites contractors to pad smaller ones. [Provero.Lot](docs/LOT.md) assigns each position an inspection probability proportional to its value and seals the list with SHA-256 on submission day. The final draw uses official Bank of Russia exchange rates published after sealing, so nobody can predict or bias the selection.

| Inspection strategy (2 of 4 positions) | Expected contractor gain from overstating |
| --- | --- |
| Always measure the two largest | 1,600,000 ₽ |
| Pick two at random | 355,882 ₽ |
| Draw via Provero.Lot | **0 ₽** |

Calculated on a 4.3 million ₽ sample act with a 1 million ₽ contractual penalty, assuming a rational contractor who knows the rules. Zero expected gain is proved in [theorems 11–13](docs/FORMAL_MODEL.md).

## 1C integration

Two native 1C modules (`8.3.11+`, no external components or internet) live in [integrations/1c](integrations/1c/README.md):

- [`provero_client.bsl`](integrations/1c/provero_client.bsl) verifies protocol integrity, HMAC-SHA256, freshness window, act number, amount, contract estimate hash (`СметаSHA256`), accepted acts (`ПринятыеАкты`), and optional act file hash (`АктSHA256`).
- [`provero_lot.bsl`](integrations/1c/provero_lot.bsl) runs and verifies the site-inspection lottery directly from exchange rates stored in 1C.

Both modules execute against real protocols in OneScript on every commit and pass BSL Language Server with default rules and zero warnings (`make bsl`).

## Verification & test evidence

Every metric is reproducible via commands in [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md) and locked in [evidence.json](evidence.json).

| Check | Result |
| --- | --- |
| 600 synthetic KS-2 audit packages | 406/406 defective blocked, 194/194 clean approved ([report](reliability_lab/reports/BENCHMARK_REPORT.md)) |
| 200 adversarial contractor-file attacks | 200/200 blocked; untrusted document text cannot alter rules or payment details |
| 50 audit-log tampering trials | 50/50 detected via external RFC 6962 Merkle root |
| 1476 automated tests | pass in CI across Python 3.11–3.14, Windows, and [Astra Linux 1.8](scripts/astra_check.sh) |
| 1,063 single-fault core mutations | all caught except 13 proven behavior-preserving equivalents ([report](reliability_lab/reports/MUTATION_REPORT.md)) |
| Offline Docker customer workflow | anonymize, audit, and independent protocol verification run in CI on every commit |
| Native 1C modules | pass OneScript suites and BSL Language Server with 0 warnings |
| Full-year project benchmark | 12 acts × 1,000 lines against a 5,000-line estimate in under 1 s on one CPU core ([report](reliability_lab/reports/SCALE_REPORT.md)) |
| Optional AI matcher on 155 synthetic free-text lines | right position in top 3 on 155/155 cases ([model card](docs/MODEL_CARD.md)) |
| Core runtime dependencies | 0 (Python standard library only, 40 core modules) |

## Quick start

**In the browser:** [demo.html](https://konkovdv.github.io/Provero/demo.html) executes the actual Python kernel via Pyodide and locks down network access before reading local files.

**From the CLI** (Python 3.11+):

```bash
git clone https://github.com/KonkovDV/Provero.git
cd Provero
python -m pip install -e .
PROVERO_SIGNING_KEY=demo-key-for-examples-only-not-a-secret provero audit \
  --gge examples/demo_estimate.gge \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json \
  --ledger-file journal.jsonl \
  --format 1c-json --out protocol_1c.json --report-md report.md
```

Exit codes: `0` = approved for payment, `2` = block payment (discrepancy or human sign-off threshold), `1` = unreadable input file with a clear Russian diagnostic.

Generate a sealed inspection list and run the draw using published Bank of Russia rates:

```bash
provero lot --gge examples/simple_estimate_sections.xml --ks2 examples/ks2_unified_form.csv \
  --no-prior-acts --loss-limit 1000000 --registered 18.12.2026 --out lot.json
provero draw --lot lot.json --rates examples/cbr_rates_2026-12-22.xml \
  --out draw.json --report-html order.html
```

Verify a protocol or draw independently without importing the audit engine via `provero verify-protocol` (requires signing key by default) and `provero verify-lot`.

## Current scope and 2027 plan

| Area | Version 0.1 | Next (2027) |
| --- | --- | --- |
| Formats | `.gge` XML, spreadsheet estimates, Excel/CSV KS-2 and KS-6a | Local scan recognition (H2 2027) |
| 1C | Two native BSL modules (protocol gate and inspection lottery) | 1C:Enterprise 8.3 platform test in spring; 1C:ERP extension in H2 |
| Site checks | Lottery in CLI, 1C module, and web simulator | First live site measurements during pilots |
| AI assist | Top-3 estimate suggestions for uncoded lines, human-confirmed | Evaluation on real customer archives |
| Payment control | Human decision; amounts above threshold require controller sign-off | Remains human-controlled |

Paid 48-hour archive audits launch in spring 2027 (200,000 ₽ for the first two customers, 400,000–500,000 ₽ thereafter, credited toward annual subscriptions).

## Team and contacts

- **Dmitry Konkov** — project lead and architect. Designed Provero.Stroy and owns the codebase (verification kernel, inspection lottery, 1C modules) and initial customer discovery.
- **Elena Konkova** — systems engineer, Bauman Moscow State Technical University. Owns requirements, measurement methodology, verification, and pilot acceptance.

Our prior construction software includes [AeroBIM](https://github.com/KonkovDV/AeroBIM) (BIM/drawing/schedule consistency before state expertise) and [Kontur](https://github.com/KonkovDV/Kontur) (132-parameter verification for Moscow Construction Supervision at the 2026 Leaders of Digital Transformation hackathon). Full portfolio: [konkovdv.github.io/demo](https://konkovdv.github.io/demo/).

Contact: [konkov-dmitrij@yandex.ru](mailto:konkov-dmitrij@yandex.ru), +7 915 452-88-64 (Moscow).

## License and notices

Source code is published for evaluation under [LicenseRef-Provero-Evaluation](LICENSE). Operational and pilot use requires a written agreement with rights holder Dmitry Konkov ([NOTICE.md](NOTICE.md)). "1C", "GRAND-Smeta", and other product names belong to their respective owners; Provero.Stroy is an independent product. All demo companies, tax IDs, and figures are fictional.
