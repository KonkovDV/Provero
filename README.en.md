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

**Checks a construction work act (KS-2) before it is paid in 1C and shows how much of it is too much.** The program compares every line of the act with the estimate and the KS-6a journal and finds concrete over the estimate, rebar of another grade, an inflated price, a wrong total. Every finding comes with an amount in roubles and a calculation. And which works to measure on site is chosen by a [draw](docs/LOT.md) that nobody can rig. The program runs at the customer's site, without the internet.

**The MVP works:** open the [demo in your browser](https://konkovdv.github.io/Provero/demo.html) and check an act yourself, then [try to inflate one](https://konkovdv.github.io/Provero/lot.html). Paid archive audits start in spring 2027, 48 hours per project.

<p align="center">
  <a href="https://konkovdv.github.io/Provero/report.html"><img src="docs/assets/demo-report.png" alt="The report on the demo act: 4 598 333,70 roubles claimed, 1 365 000,00 of calculated overpayment, 485 000,06 set aside for a material grade, the decision is to stop the payment" width="760"></a>
</p>
<p align="center"><sub>The report for the finance director on the demo act. The data are a model, the report is the program's own output.</sub></p>

> [!NOTE]
> The Russian documents are the primary ones. [LIMITS.md](LIMITS.md) says what this version guarantees, what people confirm and what comes in 2027.

## The problem

Every month a developer pays its contractors by KS-2 acts. Someone compares each act with the estimate by hand, in Excel: dozens of lines, different units, the volumes of past months, reversals. At the developer APRI one act took 40–60 minutes ([Napoleon IT's case, in Russian](https://napoleonit.ru/blog/case-apri)). What nobody noticed gets paid: in 2025 the Accounts Chamber found violations worth 7.1 billion roubles in the road contracts of three regions, inflated volumes and payment for undone works among them.

AI has raised the stakes. It makes a plausible act or a photo of finished works in a minute: in a survey of the Ural Federal University people took 50.6 % of the AI-made construction photos for real ones. So Provero.Stroy checks twice. It compares the documents line by line, and it sends an engineer to measure a few positions that nobody can predict.

## What it does

| Step | What happens |
| --- | --- |
| Reads | The estimate as XML by the schema of the Russian Ministry of Construction, the way GRAND-Smeta and other estimate programs export it, or as a table in Excel and CSV. The KS-2 act and the KS-6a journal from 1C, as a table or in the official forms |
| Compares | The cumulative volume with the estimate limit, the price after unit conversion, the material grade, the arithmetic of lines and totals, VAT on the date of the act, repeated act numbers, reversals |
| Separates | The overpayment that the documents show from what has to be looked at on site, such as the grade of the rebar |
| Explains | Every finding: the amount, the calculation and the number of the rule in the [catalogue](docs/RULES.md) |
| Answers 1C | With a protocol "pay" or "stop", sealed with a code on the customer's key: a protocol changed on the way fails the check |
| Records | Every verdict in a log. Its control number is kept elsewhere, so any edit shows |
| Draws the lot | [Provero.Lot](docs/LOT.md) chooses a few positions to measure. The dearer the position, the higher its chance, and the choice is made by the exchange rates that the Bank of Russia sets after the list is sealed. Overstating stops paying off for the contractor |

## What works now

Every number can be repeated: the command or the source is in the [claims registry](CLAIMS_REGISTRY.md).

| Result | Value | What it means |
| --- | --- | --- |
| Test bench | 600 synthetic KS-2 packages | all 406 packages with errors stopped, all 194 clean ones passed for payment; customer archives come next |
| The draw | the contractor's best plan to overstate earns 0 roubles on average | a sample act of 4.3 million roubles, a penalty of 1 million; when the two dearest positions are measured instead, the same contractor earns 1.6 million. Proved as theorems 11–13 ([calculation](docs/LOT.md)) |
| Attacks through contractor data | 200 of 200 stopped | text in a contractor's file leaves the checking rules intact |
| Log tampering | 50 of 50 found | even an edit by the database administrator shows in the control number |
| Automated tests | 1123 automated tests | pass on every change on Python 3.11–3.14, on Windows and in Docker without a network |
| Third-party libraries in the core | 0 | the Python standard library is enough: security can read the whole code |
| Astra Linux 1.8 | the core and the tests pass | the system Python 3.11 from the Astra repository ([`make astra-check`](scripts/astra_check.sh)) |
| Large archives | 12 acts of 1,000 lines against an estimate of 5,000 positions in under a second | the core with the 1C protocol on one CPU core ([report](reliability_lab/reports/SCALE_REPORT.md)) |
| Growth of time | twice the lines take twice the time | measured up to 4,000 lines against 20,000 positions ([report](reliability_lab/reports/SCALE_REPORT.md)) |
| AI module | the right estimate position among the three shown for 155 of 155 lines | synthetic lines in the contractor's own words, the plan written before the run, a person chooses ([model card](docs/MODEL_CARD.md)) |

## Try it

**1. In the browser, with nothing to install.** The [demo page](https://konkovdv.github.io/Provero/demo.html) runs the program of this repository: Python works inside the browser. Check the demo act or your own files: an estimate in `.gge`, Excel or XML, acts and a journal in Excel, CSV and XML. The page closes its own access to the network before it reads them, so they stay on your computer.

**2. On your computer.** Python 3.11 or newer.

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

Exit code 0 means "fine to pay", 2 means "stop the payment", a damaged estimate or act XML included, and 1 means that an Excel, CSV or JSON file was not read; the message in Russian says what to fix. On the demo act the report shows 1 365 000,00 ₽ of calculated overpayment and 485 000,06 ₽ set aside until the material is checked on site.

The act agrees with the estimate, but are the works done? The program chooses the positions to measure:

```bash
provero lot --gge examples/simple_estimate_sections.xml --ks2 examples/ks2_unified_form.csv \
  --no-prior-acts --loss-limit 1000000 --registered 18.12.2026 --out lot.json
provero draw --lot lot.json --rates examples/cbr_rates_2026-12-22.xml --out draw.json --report-html order.html
```

The first command seals the list with the chances, the second draws the lot by the rates of the Bank of Russia that were unknown on the day of the list. `order.html` tells the engineer what to measure. Two separate commands, `provero verify-protocol` and `provero verify-lot`, repeat the answer without the core of the program.

## Version 0.1 and what comes next

- **Files.** Today: estimates in the Ministry's XML (checked against the official schema 1.09) and as tables, acts and the journal in `.xlsx` and CSV ([field by field, in Russian](docs/FORMATS.md)). Reading scans comes in the second half of 2027.
- **A line without a code.** The AI module shows the three closest estimate positions, a person chooses, and the rules check the line. Until then the line holds the payment.
- **Documents and the site.** The program compares the documents, a construction control engineer confirms the volume on site, and the draw says where to start. The first measurement by lot is part of the pilot.
- **1C.** A [module in the 1C language](integrations/1c/README.md) lets through only the act named in the protocol and only for the same sum. The extension for 1C:ERP comes in the second half of 2027.
- **Decision.** A person decides about the payment. A payment above the limit waits for a controller's signature.

## Team and contacts

- **Dmitry Konkov** — project lead and architect. Designed and wrote Provero.Stroy: the check, the draw, the protocol for 1C. Captain of team AeroBIM.
- **Elena Konkova** — systems engineer, Bauman Moscow State Technical University. Requirements and risks, measurement method, testing and acceptance.

In September 2026 we worked together on the task of the Moscow construction supervision at the «Лидеры цифровой трансформации» hackathon: comparing design, working and as-built documents ([Kontur](https://github.com/KonkovDV/Kontur)). Our other projects are in the [portfolio](https://konkovdv.github.io/demo/).

Write to [konkov-dmitrij@yandex.ru](mailto:konkov-dmitrij@yandex.ru) or call +7 915 452-88-64. We work in Moscow.

## Rights

The source is published for evaluation under [LicenseRef-Provero-Evaluation](LICENSE); use in operations, pilots included, is by written agreement with the author. Dmitry Konkov wrote the code and holds the rights to it ([NOTICE.md](NOTICE.md)). «1С», GRAND-Smeta and other product names belong to their owners; Provero.Stroy is an independent product. Companies, tax numbers and amounts in the demo data are fictional.
