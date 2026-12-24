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

**Checks a construction work act (KS-2) before it is paid in 1C and shows how much of it is too much.**

A contractor sends an act for 4.6 million roubles. The estimate allows 1,140 m³ of concrete, and together with the past acts the contractor has now claimed 1,560. Provero.Stroy compares the act with the estimate and the KS-6a journal, finds 1,365,000 roubles too many and answers 1C: stop the payment. Another 485,000 roubles wait for a look at the site, because the rebar in the act is of another grade. Under every sum there is a calculation that an estimator can repeat on a pocket calculator.

This is our demo act. **[Check it yourself](https://konkovdv.github.io/Provero/demo.html)** in your browser, then **[try to inflate one](https://konkovdv.github.io/Provero/lot.html)**: what gets measured on site is decided by a draw that nobody can rig. The customer installs the program on its own server, and it works without the internet.

<p align="center">
  <a href="https://konkovdv.github.io/Provero/report.html"><img src="docs/assets/demo-report.png" alt="The report on the demo act: 4 598 333,70 roubles claimed, 1 365 000,00 of calculated overpayment, 485 000,06 set aside for a material grade, the decision is to stop the payment" width="760"></a>
</p>
<p align="center"><sub>The top of the report the finance director reads. The data are a model, the report is the program's own output.</sub></p>

> [!NOTE]
> The Russian documents are the primary ones. [LIMITS.md](LIMITS.md) says what this version guarantees, what people confirm and what comes in 2027.

## The problem

Every month a developer pays its contractors by KS-2 acts. An estimator compares each act with the estimate in Excel: dozens of lines, different units, the volumes of past months, reversals. At the developer APRI one act took 40–60 minutes ([Napoleon IT's case, in Russian](https://napoleonit.ru/blog/case-apri)). What nobody noticed gets paid. In 2025 the Accounts Chamber found 3.1 billion roubles of inflated volumes, undone works and works out of contract in the road contracts of three regions. Once the money is gone, it comes back through claims and courts.

AI has raised the stakes. It makes a plausible act or a photo of finished works in a minute: in a survey of the Ural Federal University a construction photo made or altered by AI was taken for a real one in 50.6 % of cases. So Provero.Stroy checks twice: the documents line by line, the volume on site by measurements that nobody can predict.

## How it works

1. **The customer gives three files:** the estimate, the KS-2 act and the KS-6a journal. XML by the schema of the Russian Ministry of Construction, the way GRAND-Smeta and other estimate programs export it, Excel and CSV from 1C and the official forms all work ([field by field, in Russian](docs/FORMATS.md)).
2. **The program compares every line:** the volume since the start of the works, the price after unit conversion, the material grade, the arithmetic, VAT on the date of the act, repeated act numbers, reversals. For a line without a code a local AI model shows the three closest estimate positions, and a person chooses.
3. **The finance director reads the report.** Every finding has a sum, a calculation and the number of a [rule](docs/RULES.md) to quote in the refusal.
4. **1C gets a protocol,** pay or stop, sealed with a code on the customer's key. A protocol changed on the way fails the check, and only the act it names, for the same sum, opens the payment.
5. **The engineer goes to the site with a short list** made by the draw: 4–5 positions of an act with 500 lines.

## What it finds

Every example is the program's answer to an act from [examples](examples/), and a test keeps it so.

| What is wrong | Example | What the program answers |
| --- | --- | --- |
| Volume over the estimate | 1,140 m³ of concrete in the estimate, 1,560 m³ claimed with the past acts | 1 365 000,00 ₽ of overpayment |
| Another grade | rebar A500C in the estimate, A400 in the act | 485 000,06 ₽ set aside until someone looks at the site |
| Inflated price | 200 m³ of masonry at 4,250 ₽, 4,100 ₽ in the estimate | 30 000,00 ₽ of overpayment |
| A line that does not add up | 45 t at 38,039.22 ₽ make 1,711,764.90 ₽, the act says 1,811,764.90 ₽ | 100 000,00 ₽ of overpayment |
| The wrong VAT rate | works accepted on 31 December 2025, taxed at 22 % | 85 735,30 ₽ of extra tax |
| Work outside the estimate | 100 m² of wall tiles at 1,850 ₽ added to the act | 185 000,00 ₽, the whole line stopped |
| A repeated act | act No. 7 was accepted before | 4 286 764,90 ₽, the whole act stopped |

## The draw: why overstating stops paying off

The documents agree, but were the works done? Only the site can tell, and there is no time to measure everything. Measure the dearest positions every time, and the contractor inflates the others. [Provero.Lot](docs/LOT.md) gives every position a chance to be measured: the dearer it is, the higher the chance. The choice is made by the exchange rates that the Bank of Russia sets after the list is sealed.

| Which two positions of four are measured | What overstating brings on average |
| --- | --- |
| the dearest | 1,600,000 ₽ |
| random ones | 355,882 ₽ |
| those the draw names | **0 ₽** |

This is a sample act of 4.3 million roubles with a penalty of 1 million; the contractor knows the rules and picks the best plan. The zero is proved for any plan ([theorems 11–13](docs/FORMAL_MODEL.md)).

## What works now

Every number can be repeated: the command or the source is in the [claims registry](CLAIMS_REGISTRY.md).

| What was checked | What came out |
| --- | --- |
| 600 synthetic KS-2 packages | all 406 with errors stopped, all 194 clean ones passed for payment |
| 200 attacks through contractor files | all stopped: text in a file leaves the checking rules intact |
| 50 forgeries of the log | all found: the control number is kept elsewhere, so even an edit by the database administrator shows |
| 1427 automated tests | pass on every change on Python 3.11–3.14, on Windows and on [Astra Linux 1.8](scripts/astra_check.sh) |
| 1,063 small mistakes we made in the core on purpose, one at a time | all noticed except 13, and those 13 change no answer ([report, in Russian](reliability_lab/reports/MUTATION_REPORT.md)) |
| The customer's flow in Docker without a network | archive anonymized, checked, protocol verified by a separate command; on every change |
| Two modules in the 1C language | run in OneScript on real protocols; the BSL Language Server finds nothing to remark on ([how to connect, in Russian](integrations/1c/README.md)) |
| A year of one project | 12 acts of 1,000 lines against an estimate of 5,000 positions in under a second on one CPU core ([report](reliability_lab/reports/SCALE_REPORT.md)) |
| The AI module on 155 synthetic lines in the contractor's own words | the right estimate position was among the three shown for all 155 ([model card](docs/MODEL_CARD.md)) |
| Third-party libraries in the core | zero: the Python standard library is enough, and security can read the whole code |

Customer archives come next.

## Try it

**In the browser, with nothing to install.** The [demo page](https://konkovdv.github.io/Provero/demo.html) runs the program of this repository: Python works inside the browser. Check the demo act or your own files: an estimate in `.gge`, Excel or XML, acts and a journal in Excel, CSV and XML. The page closes its own access to the network before it reads them, so they stay on your computer.

**On your computer.** Python 3.11 or newer is all you need.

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

`report.md` is the report from the picture above, `protocol_1c.json` is the answer for 1C. Exit code 2 means "stop the payment", 0 means "fine to pay", 1 means that an Excel, CSV or JSON file could not be read, and the message in Russian says why.

The act agrees with the estimate, but are the works done? The first command seals the list of positions with their chances, the second draws the lot by the rates of the Bank of Russia that were unknown on the day of the list. `order.html` tells the engineer what to measure:

```bash
provero lot --gge examples/simple_estimate_sections.xml --ks2 examples/ks2_unified_form.csv \
  --no-prior-acts --loss-limit 1000000 --registered 18.12.2026 --out lot.json
```

```bash
provero draw --lot lot.json --rates examples/cbr_rates_2026-12-22.xml \
  --out draw.json --report-html order.html
```

Two separate commands, `provero verify-protocol` and `provero verify-lot`, repeat the answer without the core of the program. The first one asks for the key the protocol is signed with: anyone can count the checksum of a changed file again, and only the owner of the key can sign it.

## Now and in 2027

| | Version 0.1 | Next |
| --- | --- | --- |
| Files | estimates in the Ministry's XML and as tables, acts and the journal in Excel and CSV | scans, second half of 2027 |
| 1C | two modules in the 1C language: the protocol and the draw | in spring a run on the 1C platform and on a copy of a customer's database, in the second half of the year an extension for 1C:ERP |
| Measuring | the draw in the command line, in 1C and on the site | the first measurement on site, in the pilot |
| AI | shows the three closest positions, a person chooses | a measurement on a customer's archive |
| Decision | a person decides, a payment above the limit waits for a controller's signature | it stays that way |

Paid archive audits start in spring 2027: 48 hours per project, 200,000 roubles for the first two customers, then 400,000–500,000, credited towards the yearly contract.

## Team and contacts

- **Dmitry Konkov** — project lead and architect. Designed Provero.Stroy and answers for its code: the check, the draw, the protocol for 1C. Leads the first sales.
- **Elena Konkova** — systems engineer, Bauman Moscow State Technical University. Requirements and risks, measurement method, testing and acceptance.

We know construction from our own programs. [AeroBIM](https://github.com/KonkovDV/AeroBIM) compares a building model with drawings and schedules before the state review, and in September 2026, at the «Лидеры цифровой трансформации» hackathon, we worked on the task of the Moscow construction supervision: comparing design, working and as-built documents by 132 parameters ([Kontur](https://github.com/KonkovDV/Kontur)). Our other projects are in the [portfolio](https://konkovdv.github.io/demo/).

Write to [konkov-dmitrij@yandex.ru](mailto:konkov-dmitrij@yandex.ru) or call +7 915 452-88-64. We work in Moscow.

## Rights

The source is published for evaluation under [LicenseRef-Provero-Evaluation](LICENSE); use in operations, pilots included, is by written agreement with the rights holder, Dmitry Konkov ([NOTICE.md](NOTICE.md)). «1С», GRAND-Smeta and other product names belong to their owners; Provero.Stroy is an independent product. Companies, tax numbers and amounts in the demo data are fictional.
