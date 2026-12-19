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

**Checks construction work acts (KS-2) against the approved estimate before they are paid in 1C.** It compares each line of a contractor's act with the estimate and with the volumes already paid, and shows in roubles where a volume is over the limit, a material grade was swapped, or a price, the arithmetic or VAT is wrong. It runs on the customer's machine without network access, on the Python standard library alone; the money is computed by code, not by a neural network.

> [!NOTE]
> Version 0.1, an MVP. There are no pilots on customer archives, no customers and no revenue yet. The Russian documents are the primary ones; [LIMITS.md](LIMITS.md) is the source of truth on what the program does and does not do.

## What it does

| Step | What happens |
| --- | --- |
| Reads | Russian Ministry of Construction estimate XML (order 783/пр), Grand-Smeta exports, Excel and CSV from 1C, the KS-6a running tally |
| Checks | cumulative volume against the estimate limit, material grade, price after unit conversion, line and total arithmetic, VAT at 20 and 22 %, repeated act numbers, reversals |
| Separates | overpayment proven by the documents from risk that has to be checked on site, such as a swapped material grade |
| Explains | every finding with an amount in roubles and a reason in Russian |
| Produces | a report for the finance director and an HMAC-signed protocol for 1C: change the protocol in transit and the signature fails |
| Records | each verdict in a Merkle-tree log (RFC 6962), where an edited record shows in the root |

## What works now

Every number below is collected in [evidence.json](evidence.json) and checked against the texts in CI.

| Result | Value | What it means |
| --- | --- | --- |
| Automated tests | 118 automated tests | pass on every change on Python 3.11–3.13, on Windows and in a Docker container without network |
| Test bench | 1,050 synthetic cases | no defective package is passed for payment and no clean one is stopped. The cases are generated; the program has not seen a real archive yet |
| Attacks through contractor data | 200 of 200 blocked | text in a contractor's file cannot change the checking rules; 50 attacks avoid any regular expression |
| Log tampering | 50 of 50 found | an edit by a database administrator shows in the tree root |
| Time per package | p95 0.20 ms | on the test bench; real acts are larger and will take longer |

## Try it

The [browser demo](https://konkovdv.github.io/Provero/demo.html) checks a demo act or your own anonymised XML and CSV; files stay on your computer. Locally, with Python 3.11 or newer:

```bash
git clone https://github.com/KonkovDV/Provero.git
cd Provero
python -m pip install -e .
PROVERO_SIGNING_KEY=demo-key provero audit \
  --gge examples/moscow_minstroy_rim_301.gge.xml \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json \
  --format 1c-json --out protocol_1c.json --report-md report.md
```

Exit code 2 means "stop the payment", 0 means "fine to pay", 1 means a file could not be read. On the demo act the report shows 1 365 000,00 ₽ of proven overpayment and 485 000,06 ₽ of material-swap risk. `provero verify-protocol --protocol protocol_1c.json` checks the protocol on its own, without the checking core.

## What it does not do

- It does not read scans: it needs XML, Excel or CSV. Scans are planned for version 0.2.
- It does not check that work was actually done or that materials have no hidden defects; that is on-site construction control.
- It does not check the estimate itself: the approved estimate is taken as correct.
- It does not install into 1C: the protocol is loaded into 1C as a file. A 1C extension is planned for 0.2.
- It does not replace a person's decision: payments above a limit need a controller's signature.

## Licence and author

The source is available for evaluation and pilots under [LicenseRef-Provero-Evaluation](LICENSE); it is not an open-source licence. Companies, tax numbers and amounts in the demo data are fictional. Author: Dmitry Konkov, [github.com/KonkovDV](https://github.com/KonkovDV).
