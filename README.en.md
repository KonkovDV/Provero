<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-on-dark.svg">
    <img src="docs/assets/logo.svg" alt="Provero.Stroy" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://konkovdv.github.io/Provero/"><img alt="Site" src="https://img.shields.io/badge/Site-GitHub_Pages-059669?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/demo.html"><img alt="Demo in the browser" src="https://img.shields.io/badge/Demo-in_the_browser-0F172A?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/pitch.html"><img alt="Deck, 11 slides" src="https://img.shields.io/badge/Deck-11_slides-2563EB?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml"><img alt="CI" src="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml"><img alt="Secret Scan" src="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml/badge.svg?branch=main"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/KonkovDV/Provero"><img alt="OpenSSF Scorecard" src="https://api.scorecard.dev/projects/github.com/KonkovDV/Provero/badge"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="No third-party libraries" src="https://img.shields.io/badge/third--party_libraries-0-059669">
</p>

<p align="center">
  <a href="README.md">Русская версия</a> ·
  <a href="LIMITS.md">Limits</a> ·
  <a href="CLAIMS_REGISTRY.md">Claims registry</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

# Provero.Stroy

**Checks construction work acts (KS-2) against the approved estimate before they are paid in 1C.** It compares each line of a contractor's act with the estimate and with the volumes already paid, and shows in roubles where a volume or a price is over the estimate, a material grade was swapped, or the arithmetic is wrong. It runs on the customer's machine without network access, on the Python standard library alone. The money is computed by fixed rules, with no neural network involved. An optional module with a local model proposes the estimate position for an act line without a rate code; a person confirms it, and an unconfirmed proposal changes neither the verdict nor any amount ([model card, in Russian](docs/MODEL_CARD.md)).

> [!NOTE]
> Version 0.1, an MVP, ready for its first customer archive audit. The Russian documents are the primary ones; [LIMITS.md](LIMITS.md) describes the scope of this version.

## What it does

| Step | What happens |
| --- | --- |
| Reads | the estimate as Russian Ministry of Construction local estimate XML (checked against the official XSD 1.09), which GRAND-Smeta and other estimate programs export, in UTF-8 or windows-1251; KS-2 acts as Excel (`.xlsx`) or CSV from 1C, the unified KS-2 form included (act number and date from its heading, sections, the VAT row), or as XML in the program's own format; the KS-6a running tally as a table or the official monthly form |
| Checks | cumulative volume against the estimate limit, material grade (from its column or from the work name), price after unit conversion, line arithmetic and the act's printed totals, VAT at the rate in force on the act date, repeated act numbers, reversals |
| Separates | overpayment shown by the calculation from risk that has to be checked on site, such as a different material grade |
| Explains | every finding with an amount in roubles and a reason in Russian |
| Produces | a report for the finance director and a protocol for 1C sealed with an HMAC code: change the protocol in transit and the code fails. It is not an electronic signature |
| Records | each verdict in a Merkle-tree log (RFC 6962) when a log file is given (`--ledger-file`); an edited record shows in the root if the root is kept elsewhere |

## What works now

The source of every number is in [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md); automated checks compare the numbers in the texts with the code on every change.

| Result | Value | What it means |
| --- | --- | --- |
| Automated tests | 954 automated tests | pass on every change on Python 3.11–3.14, on Windows and in a Docker container without network |
| Test bench | 600 synthetic KS-2 packages | all 406 defective packages stopped, all 194 clean ones passed for payment; the first customer archive comes with the pilot |
| Attacks through contractor data | 200 of 200 blocked | text in a contractor's file leaves the checking rules intact, including 50 attempts written without any suspicious words |
| Log tampering | 50 of 50 found | an edit by a database administrator shows in the tree root |
| Third-party libraries in the core | 0 | the Python standard library only, so security reviews the project's own code |
| AI module | the right position among the three shown for 155 of 155 lines | synthetic lines in the contractor's own words, evaluation plan written before the run, a person confirms the position |
| Astra Linux 1.8 | core and tests pass | the system Python 3.11 from the Astra repository with nothing else installed; checked in CI ([`make astra-check`](scripts/astra_check.sh)) |
| Large archives | 12 acts of 1,000 lines against a 5,000-position estimate in under a second | the core with the 1C protocol on one CPU core ([report](reliability_lab/reports/SCALE_REPORT.md)) |
| Time growth | proportional to package size | the package is doubled three times, up to 4,000 lines against 20,000 positions; a line without a rate code finds its position through an index, not a scan of the estimate ([report](reliability_lab/reports/SCALE_REPORT.md)) |
| Speed without a new language | the same findings, byte for byte | the faster core was checked against the previous version on the same inputs ([comparison](reliability_lab/reports/differential/9e73f60..0a1a2dc.md)); a Rust prototype is faster but would barely speed up a call from 1C: most of the time is Python start-up ([Amdahl's law](reliability_lab/reports/SPEED_REPORT.md)) |

## Try it

The [demo page](https://konkovdv.github.io/Provero/demo.html) runs this very program inside your browser (Python compiled to WebAssembly), on a demo act or on your own files: an estimate in `.gge`, Excel or XML, acts and a journal in Excel, CSV or XML. The page cuts itself off from the network before it reads them, so they stay on your computer. Locally, with Python 3.11 or newer:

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

Exit code 0 means "fine to pay"; 2 means "stop the payment", including when the estimate or act XML is damaged; 1 means an Excel, CSV or JSON input could not be read, with the reason given in Russian. On the demo act the report shows 1 365 000,00 ₽ of calculated overpayment and 485 000,06 ₽ of material-swap risk. `provero verify-protocol --protocol protocol_1c.json` checks the protocol on its own, without the checking core.

## Scope of version 0.1

- **Formats.** Estimates as the Ministry's XML with a current total for every position, acts and the KS-6a tally as `.xlsx` or CSV ([field by field, in Russian](docs/FORMATS.md)). Scan recognition comes in the next version.
- **Documents and site.** The program checks documents against the approved estimate. On-site volumes and hidden work are confirmed by construction control, the estimate itself by state expertise.
- **1C.** The protocol is loaded into 1C as a file, and a [module in the 1C language](integrations/1c/README.md) allows payment only of the act named in the protocol, with the same sum. A 1C extension comes in the next version.
- **Decision.** A person decides. The customer's authorized officer sees the calculation, a refusal to accept the works goes to the contractor as a reasoned refusal (Russian Civil Code, art. 753), and payments above a limit, VAT included, need a controller's signature.

## Team and contacts

- **Dmitry Konkov** — project lead and architect. Designed and wrote Provero: the core, the rules, the tests, the protocol for 1C. Captain of team AeroBIM.
- **Elena Konkova** — systems engineer, Bauman Moscow State Technical University. Requirements and risks, measurement method, testing and acceptance.

Together the teams AeroBIM and [Kontur](https://github.com/KonkovDV/Kontur) solved the Moscow construction supervision task at the «Лидеры цифровой трансформации» hackathon in 2026. Portfolio: [29 developments for nine industries](https://konkovdv.github.io/demo/). Contact: [konkov-dmitrij@yandex.ru](mailto:konkov-dmitrij@yandex.ru), +7 915 452-88-64, Moscow.

## Rights

The source is published for evaluation under [LicenseRef-Provero-Evaluation](LICENSE); use in operations, pilots included, is by written agreement with the author. Dmitry Konkov wrote the code and holds the rights to it ([NOTICE.md](NOTICE.md)). «1С», GRAND-Smeta and other product names belong to their owners; Provero is not affiliated with them. Companies, tax numbers and amounts in the demo data are fictional.
