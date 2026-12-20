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
> Version 0.1, an MVP. The program has not yet been run on a real customer archive, and there are no customers and no revenue. The Russian documents are the primary ones; [LIMITS.md](LIMITS.md) is the source of truth on what the program does and does not do.

## What it does

| Step | What happens |
| --- | --- |
| Reads | the estimate as Russian Ministry of Construction local estimate XML (checked against the official XSD 1.09) or a Grand-Smeta export, in UTF-8 or windows-1251; KS-2 acts as Excel (`.xlsx`) or CSV from 1C, the unified KS-2 form included (act number and date from its heading, sections, the VAT row), or as XML in the program's own format; the KS-6a running tally as a table or the official monthly form |
| Checks | cumulative volume against the estimate limit, material grade (from its column or from the work name), price after unit conversion, line arithmetic and the act's printed totals, VAT at the rate in force on the act date, repeated act numbers, reversals |
| Separates | overpayment shown by the calculation from risk that has to be checked on site, such as a different material grade |
| Explains | every finding with an amount in roubles and a reason in Russian |
| Produces | a report for the finance director and a protocol for 1C sealed with an HMAC code: change the protocol in transit and the code fails. It is not an electronic signature |
| Records | each verdict in a Merkle-tree log (RFC 6962) when a log file is given (`--ledger-file`); an edited record shows in the root if the root is kept elsewhere |

## What works now

Every number below is collected in [evidence.json](evidence.json) and checked against the texts in CI.

| Result | Value | What it means |
| --- | --- | --- |
| Automated tests | 294 automated tests | pass on every change on Python 3.11–3.13, on Windows and in a Docker container without network |
| Test bench | 600 synthetic KS-2 packages | none of the 406 defective packages is passed for payment and none of the 194 clean ones is stopped. The packages are generated; the program has not seen a real archive yet |
| Attacks through contractor data | 200 of 200 blocked | text in a contractor's file cannot change the checking rules; 50 of these attacks would pass any keyword filter |
| Log tampering | 50 of 50 found | an edit by a database administrator shows in the tree root |
| Time per package | p95 0.25 ms | on the test bench; real acts are larger and will take longer |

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
  --ledger-file journal.jsonl \
  --format 1c-json --out protocol_1c.json --report-md report.md
```

Exit code 0 means "fine to pay"; 2 means "stop the payment", including when the estimate or act XML is damaged; 1 means an Excel, CSV or JSON input could not be read, with the reason given in Russian. On the demo act the report shows 1 365 000,00 ₽ of proven overpayment and 485 000,06 ₽ of material-swap risk. `provero verify-protocol --protocol protocol_1c.json` checks the protocol on its own, without the checking core.

## What it does not do

- It does not read scans: it needs XML, Excel or CSV. Scans are planned for version 0.2.
- It does not check that work was actually done or that materials have no hidden defects; that is on-site construction control.
- It does not check the estimate itself: the approved estimate is taken as correct.
- It does not install into 1C: the protocol is loaded into 1C as a file. A 1C extension is planned for 0.2.
- It does not replace a person's decision. Its output is advice: the customer's authorized officer decides, and a refusal to accept the works is sent to the contractor as a reasoned refusal (Russian Civil Code, art. 753). Payments above a limit, VAT included, need a controller's signature.

## Licence and author

The source is published for evaluation under [LicenseRef-Provero-Evaluation](LICENSE). It is not an open-source licence: use in operations, pilots included, needs a written agreement with the author. «1С», Grand-Smeta and other product names belong to their owners; Provero is not affiliated with them. Companies, tax numbers and amounts in the demo data are fictional. Author: Dmitry Konkov, [github.com/KonkovDV](https://github.com/KonkovDV).
