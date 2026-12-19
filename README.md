<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-on-dark.svg">
    <img src="docs/assets/logo.svg" alt="Проверо.Строй (Provero)" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://konkovdv.github.io/Provero/"><img alt="Сайт GitHub Pages" src="https://img.shields.io/badge/%D1%81%D0%B0%D0%B9%D1%82-GitHub_Pages-059669?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/demo.html"><img alt="Интерактивное демо" src="https://img.shields.io/badge/%D0%B4%D0%B5%D0%BC%D0%BE-%D0%BE%D1%84%D0%BB%D0%B0%D0%B9%D0%BD_%D1%81%D1%82%D0%B5%D0%BD%D0%B4-0F172A?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/pitch.html"><img alt="Презентация 11 слайдов" src="https://img.shields.io/badge/%D0%BF%D0%B8%D1%82%D1%87--%D0%B4%D0%B5%D0%BA-11_%D1%81%D0%BB%D0%B0%D0%B9%D0%B4%D0%BE%D0%B2_%2F_PDF-2563EB?style=for-the-badge"></a>
  <a href="examples/sample_shadow_audit_report.md"><img alt="Отчёт CFO" src="https://img.shields.io/badge/%D0%BE%D1%82%D1%87%D1%91%D1%82_CFO-Shadow_Audit-B45309?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml"><img alt="CI" src="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/pages.yml"><img alt="Pages" src="https://github.com/KonkovDV/Provero/actions/workflows/pages.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml"><img alt="Secret Scan" src="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml/badge.svg?branch=main"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/KonkovDV/Provero"><img alt="OpenSSF Scorecard" src="https://api.scorecard.dev/projects/github.com/KonkovDV/Provero/badge"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="0 Runtime Dependencies" src="https://img.shields.io/badge/runtime_deps-0_stdlib_only-059669">
  <a href="Dockerfile"><img alt="Air-Gapped Docker" src="https://img.shields.io/badge/Docker-read--only_%7C_pinned-2496ED?logo=docker&logoColor=white"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/License-Evaluation-334155"></a>
</p>

<p align="center">
  <a href="README.en.md">English version</a> ·
  <a href="CLAIMS_REGISTRY.md">Реестр утверждений</a> ·
  <a href="evidence.json"><code>evidence.json</code></a> ·
  <a href="PROVENANCE.md">Происхождение и IP</a> ·
  <a href="sbom.cdx.json">SBOM</a> ·
  <a href="LIMITS.md">Границы применимости</a> ·
  <a href="CHANGELOG.md">История изменений</a>
</p>

> **«Проверо.Строй» (`Provero`) — детерминированный on-premise сметный файрвол перед оплатой строительных актов КС-2 в 1С.**
> Находим и доказываем необоснованные выплаты до того, как деньги уйдут из 1С — без облаков, без сторонних runtime-зависимостей и без галлюцинаций ИИ. Основатель: **Дмитрий Владимирович Коньков** ([`github.com/KonkovDV`](https://github.com/KonkovDV)).

### Быстрый вход для экспертов, заказчиков и инвесторов

| Ресурс | Назначение | Ссылка |
| :--- | :--- | :--- |
| **Витрина проекта + Калькулятор ROI** | 10-секундный обзор «Проверо.Строй», матрица зрелости и калькулятор окупаемости | **[konkovdv.github.io/Provero](https://konkovdv.github.io/Provero/)** *(локально: [site/index.html](site/index.html))* |
| **Интерактивное демо (офлайн в браузере)** | Проверка КС-2 + `.gge` (`1 365 000 ₽` + `485 000 ₽`), загрузка своих XML/CSV, протокол 1С | **[konkovdv.github.io/Provero/demo.html](https://konkovdv.github.io/Provero/demo.html)** *(локально: [site/demo.html](site/demo.html))* |
| **11-слайдовая презентация (16:9 + PDF)** | Питч-дек под 11-й поток МИК и пилоты с экспортом в PDF в 1 клик (готовые PDF — в [academy/](academy/)) | **[konkovdv.github.io/Provero/pitch.html](https://konkovdv.github.io/Provero/pitch.html)** *(локально: [site/pitch.html](site/pitch.html))* |
| **Образец отчёта CFO (Shadow Audit)** | Готовый управленческий протокол с раздельным учётом переплат, 1С-статусом и RFC 6962 | **[examples/sample_shadow_audit_report.md](examples/sample_shadow_audit_report.md)** |
| **Реестр утверждений и `evidence.json`** | Каждое число с командой воспроизведения, источником и CI-проверкой `BANNED_CLAIMS.txt` | **[CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md)** · **[evidence.json](evidence.json)** |
| **Отчёт `Provero Reliability Lab` (CI)** | Внутренний тест-стенд **1 050 кейсов** (вкл. 80 на реальных форматах РФ и 50/50 обходов без regex) | **[reliability_lab/reports/BENCHMARK_REPORT.md](reliability_lab/reports/BENCHMARK_REPORT.md)** |
| **Паспорт стартапа, заявка МИК и `LIMITS.md`** | One-Pager, заявка 11-го потока, 12 ответов Murder Board и честные границы системы | **[startup/01](archive/startup/01_startup_one_pager.md)** · **[startup/02](archive/startup/02_ai_cohort11_application.md)** · **[LIMITS.md](LIMITS.md)** |

---

## 1. Суть продукта за 10 секунд: сметный файрвол перед оплатой в 1С

**«Проверо.Строй»** — узкий, детерминированный on-premise **сметный файрвол** (`--read-only --network none` Docker, `0` сторонних runtime-зависимостей), который работает поверх `1С:ERP`/`1С:УСО`, «Гранд-Сметы» и строительных СОД (`Pragmacore`, `ЦУС`, `Экзон`, `Sarex`, `Tangl`, `Larix`) без их замены:

* **Главный инженерный барьер — устойчивость к «зоопарку» реальных строительных форматов:** ядро `provero/` на точной арифметике `Decimal` (`0` вызовов LLM в деньгах) переваривает **4 реальных формата выгрузок**:
  1. Официальные иерархические XML-сметы Минстроя Приказа № 783/пр (`.gge` РИМ `LocalEstimateResourceIndexMethod`, БИМ, обязательный с 11.01.2025 XML ВОР для госэкспертизы);
  2. Многораздельные выгрузки **«Гранд-Сметы»** (`<Document><Chapters><Chapter><Position>`, составные ключи `раздел::код`, базисно-индексный пересчёт `<PriceIndex>` и сверка **НДС 0%/20%/22% по 425-ФЗ**);
  3. **Excel `.xlsx`** (безопасный stdlib-парсер с потоковой защитой от zip-бомб и невычисленных формул) и **`;`-разделённые `cp1251` / UTF-8 CSV** выгрузки КС-2 и КС-6а из 1С;
  4. **Российские единицы измерения и корректировки:** автоматическая конвертация масштабированных расценок ГЭСН/ФЕР (`100 м3` ↔ `м³` / `куб.м`, `1000 шт` ↔ `шт.`, `кг` ↔ `тн`), защита от двойного актирования, верификация корректировочных актов **СТОРНО** (`actType="STORNO" refActId="..."`) и раздельное отражение подтверждённой переплаты и оценочного риска подмены материала.
* **Вход без интеграции (48 часов прогона архива):** заказчик передаёт обезличенный архив 1 объекта в изолированный read-only контейнер и получает управленческий отчёт CFO (Markdown/HTML) и подписанный обменный JSON-протокол `Provero.1C.ПротоколВерификацииКС2.v1` (`HMAC-SHA256`, флаг `ЗапретОплаты`). Первые 2 референс-аудита — **200 тыс. ₽**, стандарт — **400–500 тыс. ₽** (зачёт в контракт). Два тарифа подписки: **3.0–4.2 млн ₽ ARR** (средний застройщик) и **7.8 млн ₽ ARR** (крупный девелопер / банк 214-ФЗ), маржа ПО **75–80%**.
* **Макротриггер 2026–2027:** объём строительства РФ — **18.82 трлн ₽** (*Росстат, 2025*); по обзору **ЦБ РФ (01.12.2026)** портфель 214-ФЗ достиг **11.6 трлн ₽** при падении покрытия эскроу до **65% (−4.4 п.п.)**; бюджет реновации Москвы на 2026–2028 гг. — **1.43 трлн ₽**; с 01.01.2026 ставка НДС выросла до **22% (425-ФЗ)**. Целевой SAM РФ: **10–20 млрд ₽/год** (~2 500 организаций).
* **Этап `v0.2` (пилоты H1 2027) и Фаза 2 (2028+):** на пилотах добавляются локальный OCR/VLM-контур для неструктурированных PDF-сканов (без прав на платежи), штатное расширение `1С` (`.cfe`) и промышленный WORM (`S3 Object Lock`); на Фазе 2 (2028+) — опция модуля `Проверо.Мандат` в банках 214-ФЗ поверх операторов МЧД (`m4d.nalog.gov.ru`, «Контур», СБИС).

### Прозрачная матрица зрелости: что доказано в CI сегодня vs целевые этапы

| Уровень зрелости | Состав возможностей | Способ независимой проверки |
| :--- | :--- | :--- |
| **1. Реализовано в `v0.1` и проверяется в CI (декабрь 2026)** | Исполняемый Python MVP ([provero/](provero/)): валидатор `WDL 1.0`, детерминированный парсер `.gge` (Минстрой РИМ/БИМ 783/пр, Гранд-Смета, Excel `.xlsx`, 1С CSV, **НДС 20%/22% 425-ФЗ**) на `Decimal`, подписанный JSON-протокол для `1С:ERP`/`1С:УСО` ([onec_bridge.py](provero/onec_bridge.py)), **AST-изолированный верификатор «Нотариус»** ([notary.py](provero/notary.py), `verify-protocol`), **офлайн-анонимайзер архивов** ([anonymizer.py](provero/anonymizer.py), `anonymize`), **Strict I-JSON RFC 7493 / JCS RFC 8785** ([strict_json.py](provero/strict_json.py)), генератор отчётов CFO ([report_generator.py](provero/report_generator.py)), `CaMeL` + `A0–A5`, fail-safe `Mandat`, `RFC 6962 / 9162 Merkle Ledger` (включая компактные доказательства включения и согласованности), JSON Schema ([schemas/](schemas/)), CycloneDX [sbom.cdx.json](sbom.cdx.json), [Dockerfile](Dockerfile) с SHA-256 пиннингом, **112 автотестов** [pytest](tests/), **`ruff` + `mypy` + `bandit` + `gitleaks`**, **1 050 кейсов** [Reliability Lab](reliability_lab/reports/BENCHMARK_REPORT.md) | `make check`, `ruff`, `mypy`, `bandit`, `gitleaks`, `pytest -v` и `reliability_lab.runner --enforce-gates` (исполняется в GitHub Actions CI) |
| **2. Этап `v0.2` и полевая калибровка (H1 2027)** | Обкатка парсера на 2–3 живых архивах заказчиков, подключение локального OCR/VLM-контура для PDF-сканов договоров, штатное расширение `1С` (`.cfe`) и промышленный WORM (`S3 Object Lock` / SIEM) | 2–4 платных 48-часовых Shadow Audit (`0.8–1.2 млн ₽`) + 1–2 пилота на площадках МИК |
| **3. Платформенный горизонт (2028–2031)** | Горизонтальный шлюз `Provero Guard` (MCP/A2A), распределённый кластер `Temporal + PostgreSQL + Cedar`, экспорт в MENA, киберфизический контур (`VDA 5050` / `Open-RMF`) и межорганизационный клиринг | Архитектурные спецификации [docs/01–18](archive/docs/04_master_architecture.md) |

### Быстрый локальный запуск MVK, тестов и `Reliability Lab`

```bash
pip install -e ".[dev]"
ruff check provero reliability_lab tests
mypy provero
bandit -r provero -ll
pytest -v
python -m reliability_lab.runner --enforce-gates
PROVERO_SIGNING_KEY=demo-key python -m provero.cli audit \
  --gge examples/moscow_minstroy_rim_301.gge.xml \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json \
  --format 1c-json \
  --report-md /tmp/shadow_audit_report.md \
  --report-html /tmp/shadow_audit_report.html
```

### Честный статус стандартов и технологий (разделение реализованного и целевого)

| Статус внедрения | Конкретные технологии и стандарты | Где проверяется |
| :--- | :--- | :--- |
| **1. Реализовано в коде MVK и проверяется в CI** | Python 3.11+ (`0` сторонних runtime-зависимостей, `py.typed`, CycloneDX [sbom.cdx.json](sbom.cdx.json)), `WDL 1.0-rc`, `.gge` (783/пр + Гранд-Смета + `.xlsx`/CSV), `Decimal`, `Strict I-JSON RFC 7493` + `JCS RFC 8785`, `AST`-изолированный `Нотариус` (`verify-protocol`), офлайн-анонимайзер (`anonymize`), `CaMeL` + `A0–A5`, fail-safe `Mandat`, `RFC 6962 / 9162` Merkle Ledger (inclusion + consistency), `1С` JSON Schema + `HMAC`, `Dockerfile` (digest-pinning + `--read-only --network none`), `ruff` + `mypy` + `bandit` + `gitleaks` + `CodeQL` + `Scorecard` | `provero/`, `schemas/`, `tests/` (112 `pytest`), `reliability_lab/` (1 050 кейсов), `docker build` + GitHub Actions CI |
| **2. Действующие MIT-прототипы основателя (TRL 4)** | `PostgreSQL + Transactional Outbox + Tool Approval Gate` (`Vesta`), `39 правил МЧД/ЕГРЮЛ/Устав + OpenAPI 3.1` (`Mandat`), `ISO-19650 / IFC / React Diff UI` (`AeroBIM`), `W3C VC 2.0 + 152-ФЗ` (`fsp-talent`), `ROS 2 + Isaac Sim` (`DeftSort`) | Реестр commit SHA в [NOTICE.md](NOTICE.md) и [docs/18](archive/docs/18_founder_engineering_assets_and_ip_audit.md) |
| **3. Выбрано для промышленного релиза (2027–2028)** | `Temporal` (durable execution), `Cedar / OPA` (политики), `MCP / A2A` шлюз (`Provero Guard`), `SPIFFE` (идентичность сервисов), `OpenTelemetry GenAI`, локальные open-weights LLM (vLLM) | [docs/04](archive/docs/04_master_architecture.md), [docs/06](archive/docs/06_verification_trust_security.md), [docs/10](archive/docs/10_strategy_wedge_and_roadmap_5y.md) |
| **4. Исследовательский горизонт (2029–2031)** | `OCEL 2.0` process mining, `VDA 5050` / `Open-RMF` / `Simplex Safety` (Physical AI), формальная верификация TLA+/Lean 4, межорганизационный клиринг | [docs/07](archive/docs/07_physical_ai_and_robotics.md), [docs/05](archive/docs/05_wdl_and_formal_model.md) |

### Научно-архитектурный фундамент (*Double-Entry Work*)

К концу 2026 года, по оценке *Gartner (июнь 2025)*, **более 40% проектов агентного ИИ** рискуют быть свёрнуты к концу 2027 года из-за неконтролируемых ошибок и отсутствия измеримого ROI, а 15-шаговый ИИ-процесс с независимой точностью 95% на шаг имеет сквозную надёжность лишь **$0.95^{15} = 46.3\%$** (теория O-Ring М. Кремера). По аналогии с двойной бухгалтерией Луки Пачоли (1494) «Проверо» реализует **двойную запись для исполнения работы (*Double-Entry Work*)**: в деньгах и количественных лимитах работает строгий детерминированный верификатор на `Decimal` (`0` вызовов LLM), а неструктурированный слой изолирован от платёжного контура (`CaMeL`, `A0–A5`). Внутренний тест-стенд `Reliability Lab` уже подтверждает **`0.00% FAR`** на **1 050 синтетических и реальных форматных кейсах** в CI (границы применимости и отличия тест-стенда от полевой точности — в [LIMITS.md](LIMITS.md)):

$$\text{Intent} \xrightarrow{\text{WDL 1.0}} \text{Work Graph} \xrightarrow{\text{Authority + CaMeL}} \text{Hybrid Execution} \xrightarrow{\text{Indep. VAL 0–4}} \text{Evidence Ledger} \xrightarrow{\text{CVaR Economics}} \text{Verified Value}$$

---

## 2. Структура репозитория

```text
Provero/
├── README.md                       # Главная витрина (RU), матрица зрелости и быстрый старт
├── README.en.md                    # English overview & quickstart
├── CLAIMS_REGISTRY.md              # Реестр утверждений с командами воспроизведения и первоисточниками
├── BANNED_CLAIMS.txt               # Запрещённые формулировки (контролируются в CI)
├── evidence.json                   # Машиночитаемая сводка тестов, метрик и SHA-256 фикстур
├── PROVENANCE.md                   # Происхождение модулей, SOTA-перенос из портфеля KonkovDV и данных
├── sbom.cdx.json                   # Машиночитаемый SBOM CycloneDX 1.5 (0 сторонних runtime-зависимостей)
├── schemas/                        # JSON Schema контракты (1c_protocol, evidence_bundle)
├── Makefile                        # Единые команды проверки (`make check`, `make docker-smoke`)
├── .gitleaks.toml                  # Правила поиска секретов по всей истории git (SHA-256 pinned CI)
├── CHANGELOG.md                    # История релизов (Keep a Changelog)
├── CONTRIBUTING.md                 # Правила разработки и локального прогона проверок
├── CODE_OF_CONDUCT.md              # Кодекс поведения
├── SUPPORT.md                      # Контакты по пилотам, баг-репортам и ИБ
├── LICENSE                         # All Rights Reserved + право экспертизы для МИК, ФСИ и инвесторов
├── NOTICE.md                       # Декларация Clean-Room IP и SBOM (0 runtime-зависимостей)
├── SECURITY.md                     # Модель безопасности и матрица Red-Team RT-01..RT-15
├── LIMITS.md                       # Честные инженерные, математические и правовые границы системы
├── CITATION.cff                    # Метаданные академического цитирования
├── Dockerfile                      # Air-gapped on-premise контейнер (SHA-256 pinned, non-root)
├── scripts/                        # Скрипты доказуемости CI (build_evidence.py, lint_claims.py)
├── pyproject.toml                  # Метаданные Python-пакета provero-mvk и настройки pytest
├── provero/                        # Исполняемый Minimal Viable Kernel (Clean-Room Python 3.11+)
│   ├── wdl.py                      # Исполняемый валидатор инвариантов WDL 1.0 и шкалы VAL 0–4
│   ├── gge_parser.py               # Сметный файрвол: .gge РИМ/БИМ, Гранд-Смета, разделы, индексы, НДС, сторно
│   ├── unit_normalizer.py          # Нормализация и масштабирование единиц РФ (100 м3 ↔ м³/куб.м, кг ↔ тн)
│   ├── tabular_io.py               # Stdlib-парсер Excel (.xlsx с защитой от zip-бомб) и cp1251/UTF-8 CSV из 1С
│   ├── camel_guard.py              # Структурная taint-изоляция CaMeL + allowlist ролей + матрица A0–A5
│   ├── mandat_engine.py            # Фаза 2: fail-safe движок полномочий (ИНН ФНС, уставы, поверх операторов МЧД)
│   ├── evidence_ledger.py          # Точный RFC 6962/9162 Merkle Ledger (inclusion + consistency proofs)
│   ├── strict_json.py              # Strict I-JSON (RFC 7493) и канонизация JCS (RFC 8785)
│   ├── notary.py                   # AST-изолированный верификатор протокола 1С («Нотариус»)
│   ├── anonymizer.py               # Офлайн-анонимайзер архивов смет/КС-2/КС-6а перед пилотом
│   ├── onec_bridge.py              # Подписанный адаптер обмена с 1С:УСО / 1С:ERP (`--format 1c-json`)
│   ├── report_generator.py         # Генератор управленческих отчётов Shadow Audit (Markdown + offline HTML)
│   ├── kernel.py                   # Сквозной оркестратор Double-Entry Work (решётка приоритетов вердиктов)
│   ├── cli.py                      # CLI (`audit`, `anonymize`, `verify-protocol`, `mandat`)
│   └── py.typed                    # Маркер PEP 561 для внешней проверки типов
├── reliability_lab/                # Внутренний тест-стенд (1 050 кейсов, 80 реальных форматов, 50 обходов без regex)
│   ├── runner.py                   # Воспроизводимый раннер с жёсткими порогами CI (`--enforce-gates`)
│   └── reports/                    # Автоматические отчёты BENCHMARK_REPORT.md и latest_benchmark.json
├── tests/                          # 112 автотестов pytest (форматы РФ, 425-ФЗ, AST-изоляция, RFC 8785/9162, анонимайзер, F-01..N-12)
├── examples/                       # Фикстуры (.gge, Гранд-Смета, 425-ФЗ НДС 22%, 1С CSV и .xlsx) + sample_shadow_audit_report.md
├── integrations/1c/                # Эталонный BSL-сниппет приёма протокола в 1С (расширение .cfe — v0.2)
├── .github/workflows/
│   ├── docs-audit.yml              # CI: Python 3.11–3.13, Windows, Docker-цепочка без сети, 112 pytest, Reliability Lab, гейты чисел и утверждений
│   ├── security.yml                # pip-audit по lock-файлам и SBOM (CycloneDX)
│   ├── codeql.yml                  # Статический анализ безопасности CodeQL (Python + JS)
│   ├── scorecard.yml               # Еженедельный аудит цепочки поставок OpenSSF Scorecard
│   ├── secret-scan.yml             # Сканирование секретов gitleaks (SHA-256 pinned) по всей истории git
│   └── pages.yml                   # Сборка сайта из шаблонов, проверка в браузере, деплой из main
├── site/                           # Шаблоны витрины GitHub Pages; числа подставляет scripts/build_site.py (site/README.md)
│   ├── index.html                  # Лендинг и калькулятор окупаемости
│   ├── demo.html                   # Проверка демо-акта и своих файлов в браузере, без сети
│   ├── pilot.html                  # Пилот: шаги, вопросы службы безопасности, цены, ограничения
│   ├── evidence.html               # Числа сборки и как их повторить
│   └── pitch.html                  # Презентация 16:9, 11 слайдов по памятке Академии
├── academy/                        # Пакет подачи: PDF презентации, тексты заявки, чек-лист и сроки (academy/README.md)
├── scripts/                        # Сборка и проверки: evidence, утверждения, ссылки, сайт, презентация, тексты заявки
├── startup/                        # Конкурсный пакет 11-го потока «Академии инноваторов» (S1–S9)
├── docs/                           # Академическая, архитектурная и инвестиционная база (01–18)
└── AGENTS.md                       # Правила для ИИ-агентов, которые работают в репозитории
```

### Локальный запуск стенда и экспорт презентации в PDF

* **Демо локально:** `make site` собирает сайт из шаблонов в `_site/` (числа берутся из `evidence.json`), `make site-check` открывает каждую страницу в браузере на 8 ширинах и в двух темах. Опубликованная версия — [konkovdv.github.io/Provero/demo.html](https://konkovdv.github.io/Provero/demo.html): проверка идёт в браузере, файлы не уходят в сеть.
* **Презентация в PDF:** `make deck` печатает [site/pitch.html](site/pitch.html) в `academy/1-presentation/provero-academy-pitch.pdf` и в варианты для «1С: ИИ Вызов» и МТС StartUp Hub (`academy/3-other-programs/`) и проверяет каждый файл: 11 страниц, 16:9, встроенные шрифты, до 10 МБ.

---

## 3. Пакет стартапа: универсальная основа и профильные треки (`startup/`)

Применена **двухслойная подача (принцип «Айсберга»)**: материалы первого эшелона (`S1`, `S3`, `S4`, `S10`, `site/`) читаются за 10 секунд на языке денег и рисков без привязки к одному акселератору, а профильные адаптеры (`S2`, `S5`, `S8`, `S9` для МИК) и глубокая база (`S6`, `docs/01–18`) вынесены в отдельные модули:

| № | Файл | Содержание | Назначение |
| :-: | :--- | :--- | :--- |
| **S1** | [01_startup_one_pager.md](archive/startup/01_startup_one_pager.md) | **Универсальный One-Pager:** 10-секундная суть `Проверо.Строй`, макроданные ЦБ РФ и Росстата, 48ч Shadow Audit, 2 тарифа и вехи H1 2027 | Рассылка в любые акселераторы, корпорации, банки и фонды |
| **S3** | [03_pitch_deck_12_slides.md](archive/startup/03_pitch_deck_12_slides.md) | **Исходный сценарий питч-дека на 12 слайдов** (версия для подачи — 11 слайдов по памятке Академии, [academy/](academy/README.md)): единый фокус на `Проверо.Строй` (`3.0–4.2` и `7.8 млн ₽ ARR`), НДС 22% (425-ФЗ), карта конкурентов РФ и модульный Слайд 12 | Текстовая основа (интерактивная PDF-вёрстка — в [site/pitch.html](site/pitch.html)) |
| **S4** | [04_pitch_script_and_qa.md](archive/startup/04_pitch_script_and_qa.md) | **Скрипты выступления (1 мин и 3 мин) + 12 ответов Murder Board + 20 возражений** (экономика, 1С, команда, `Verification SLA`, ИБ и Pre-Seed) | Подготовка к защитам, корпоративным встречам и Демо-дням |
| **S6** | [06_vc_data_room_and_investor_prep.md](archive/startup/06_vc_data_room_and_investor_prep.md) | **Комплект к венчурным фондам:** структура VC Data Room (12 разделов), Partner Meeting, 3-сценарная финмодель, каптейбл и 15 пунктов DD | Подготовка к Pre-Seed (35–60 млн ₽) |
| **S7** | [07_custdev_loi_and_cto_kit.md](archive/startup/07_custdev_loi_and_cto_kit.md) | **Операционный комплект:** карта ЛПР, скрипты CustDev, шаблон LoI, шаблон эдвайзера, 3-ролевой план команды, **`Verification SLA`** и чек-лист ФСИ | Продажи Shadow Audit, команда и подача в ФСИ «Старт-ИИ-1» |
| **S10** | [10_multi_accelerator_submission_kit.md](archive/startup/10_multi_accelerator_submission_kit.md) | **Мультиакселераторный комплект (Дек 2026 — Q2 2027):** календарь 3 волн (МТС StartUp Hub, «1С: ИИ Вызов» / Сколково, Build UP / ДОМ.РФ, Yandex Cloud Boost, ФРИИ «Спринт», Sber500, ФСИ, МИК) и матрица совместимости грантов | Параллельная подача в ведущие акселераторы и гранты |
| **S11** | [11_1c_ai_challenge_and_skolkovo_application.md](archive/startup/11_1c_ai_challenge_and_skolkovo_application.md) | **Готовые заявки: «1С: ИИ Вызов» (до 24.01.2027, до 10 млн ₽) и Резидентство «Сколково» (ФЗ-244):** треки «Данные, безопасность и доверие» + «Отраслевые сценарии», интеграция `onec_bridge.py`, 4 критерия коллегии и чек-лист ОКВЭД 72 / Устава | Подача в «1С: ИИ Вызов» и коллегию Сколково |
| **S12** | [12_mts_startup_hub_and_buildup_application.md](archive/startup/12_mts_startup_hub_and_buildup_application.md) | **Готовые заявки: МТС StartUp Hub («МТС КорпТех»), Build UP (ДОМ.РФ) и Yandex Cloud Boost:** 2 сценария синергии с МТС, таблица KPI 48ч пилота, пакет под 214-ФЗ девелоперов и обоснование GPU-гранта | Немедленная подача в МТС (дек 2026), Build UP и YC Boost |
| **S2 / S5 / S8 / S9** | [S2](archive/startup/02_ai_cohort11_application.md) · [S5](archive/startup/05_action_plan_to_jan25.md) · [S8](archive/startup/08_top10_demo_day_playbook.md) · [S9](archive/startup/09_jury_scoring_mastery_and_demo_spec.md) | **Профильный трек «Академии инноваторов» МИК (11 поток, до 25.01.2027):** анкета и Мотивационное письмо (`S2`), 38-дневный календарь (`S5`), плейбук 5 ворот Топ-10 (`S8`) и матрица готовности (`S9`) | Специализированный комплект под портал `i.moscow/academy` |

---

## 4. Архитектурная карта 5 плоскостей

```mermaid
flowchart TB
    U["Бизнес-намерение (Intent) и Владелец ответственности"] --> P2
    P2["Plane 2: Semantic & Intelligence - Intent Compiler, Context Graph, Verified Capability Graph, OCPM"]
    P1["Plane 1: Deterministic Work Kernel - WDL 1.0, Temporal State Machine, Outbox, Commitments, OCEL 2.0"]
    P3["Plane 3: Zero-Trust Authority & Isolation - SPIFFE, МЧД/AP2, Cedar/OPA, CaMeL Control/Data Guard"]
    P4["Plane 4: Universal Execution - Human HITL, AI (MCP/A2A), ERP/RPA, Edge Robots (VDA 5050/Open-RMF)"]
    P5["Plane 5: Independent Assurance & Economics - VAL 0-4 Verifier, RFC 6962 Evidence Ledger, CVaR Economics"]

    P2 --> P1
    P1 <--> P3
    P1 --> P4
    P3 -.->|"Контроль и изоляция вызовов"| P4
    P4 --> P5
    P5 -->|"Вердикт VERIFIED и Acceptance"| P1
    P5 -->|"Обновление Capability Graph"| P2
```

---

## 5. Сводка ключевых показателей модели

| Показатель | Значение в целевой модели | Источник |
| :--- | :--- | :--- |
| **Ключевая метрика (North Star)** | `Risk-Adjusted Cost per Verified Outcome` | [01](archive/docs/01_essence_and_philosophy.md), [09](archive/docs/09_vc_investment_memo.md) |
| **Единый фокус `v0.1` и фазы развития** | **`Проверо.Строй` (`v0.1`, 0 ПДн):** детерминированный сметный файрвол перед `1С` (`.gge`, Гранд-Смета, Excel/CSV, 425-ФЗ НДС 22%) через **48ч Shadow Audit** $\rightarrow$ **`v0.2` (H1 2027):** локальный OCR/VLM, `.cfe` 1С, `S3 Object Lock` $\rightarrow$ **Фаза 2 (2028+):** опция `Проверо.Мандат` поверх операторов МЧД и `Provero Guard` | [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md), [S1](archive/startup/01_startup_one_pager.md), [LIMITS.md](LIMITS.md) |
| **Экономика входа и подписки (целевая модель)** | **48ч Shadow Audit:** первые 2 референс-аудита **200 тыс. ₽**, стандарт **400–500 тыс. ₽** (целевой объём до Демо-дня: **0.8–1.2 млн ₽** за 2–4 аудита). **Годовая подписка on-premise:** **3.0–4.2 млн ₽ ARR** (средний застройщик) и **7.8 млн ₽ ARR** (крупный девелопер / банк 214-ФЗ), целевая валовая маржа ПО **75–80%** *(калибруется по итогам первых пилотов)* | [S1](archive/startup/01_startup_one_pager.md), [S2](archive/startup/02_ai_cohort11_application.md), [S3](archive/startup/03_pitch_deck_12_slides.md) |
| **Рынок и макротриггеры РФ** | Строительство РФ — **18.82 трлн ₽** (*Росстат, 2025*); портфель 214-ФЗ — **11.6 трлн ₽** при падении покрытия эскроу до **65% (−4.4 п.п.)** (*ЦБ РФ, 01.12.2026*); реновация Москвы 2026–2028 — **1.43 трлн ₽**; ставка НДС **22% (425-ФЗ)** с 01.01.2026; целевой SAM РФ — **10–20 млрд ₽/год** (~2 500 компаний) | [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md), [S2](archive/startup/02_ai_cohort11_application.md) |
| **Неразмываемый ресурс и вехи (H1 2027)** | АИ 11 поток (0%) + пилотные площадки МИК + грант МИК на пилот (до 2 млн ₽, аванс 50% после Роспатента и TRL 6) + **ФСИ «Старт-ИИ-1» (до 5 млн ₽)** + платные Shadow Audits (**0.8–1.2 млн ₽**) $\rightarrow$ **Pre-Seed 35–60 млн ₽** при наличии 1–2 оплачиваемых пилотов *(сценарный горизонт 2027–2031 — в [S6](archive/startup/06_vc_data_room_and_investor_prep.md))* | [S9](archive/startup/09_jury_scoring_mastery_and_demo_spec.md), [S6](archive/startup/06_vc_data_room_and_investor_prep.md), [17](archive/docs/17_academy_cohorts_8_9_10_and_global_benchmarks.md) |

---

## 6. Аналитическая и архитектурная база знаний (`docs/`)

| № | Файл | Содержание | Целевая аудитория |
| :-: | :--- | :--- | :--- |
| **01** | [01_essence_and_philosophy.md](archive/docs/01_essence_and_philosophy.md) | Суть модели работы и 10 академических столпов (Коуз, Хайек, Пачоли, Кремер/фон Нейман, Закон Верификатора, Виноград–Флорес и Сингх, Бир VSM / Эшби, Хольмстрём / Гудхарт, Бейнбридж / Канеман *Noise*, ван дер Аалст OCPM) | Академический аудит / Стратегия |
| **02** | [02_audit_and_red_team.md](archive/docs/02_audit_and_red_team.md) | Реестр критических рисков, архитектурные ограничения, чистота IP, Open-Core границы и брендовая гигиена | Риск-аудит / Юрист IP / VC |
| **03** | [03_futurology_5_year_horizon.md](archive/docs/03_futurology_5_year_horizon.md) | Прогноз на 5 лет (2026–2031): структурные сдвиги, протоколы (`MCP`, `A2A`, `AP2`, `VDA 5050`), регуляторика (`EU AI Act`, `EU 2024/2853`, `NIST`, `716-П`, `ISO 10218:2025`) и 4 макросценария | Стратегия / Инвесторы |
| **04** | [04_master_architecture.md](archive/docs/04_master_architecture.md) | 5-плоскостная архитектура, распределённая согласованность (`Transactional Outbox`, `Fencing Tokens`, `CAS`), `Fast/Deep-Path`, модульный MVK (6 модулей) и технологический стек | Главный архитектор / CTO |
| **05** | [05_wdl_and_formal_model.md](archive/docs/05_wdl_and_formal_model.md) | Формальная онтология (10 сущностей), 4 теоремы корректности (решётка Denning / Myers–Liskov), спецификация `WDL 1.0` (примеры КС-2/КС-6а и Банк KYB), конечные автоматы и `OCEL 2.0` | Формальные методы / Архитектор |
| **06** | [06_verification_trust_security.md](archive/docs/06_verification_trust_security.md) | Шкала `VAL 0–4`, байесовский оптимальный порог эскалации $\tau^*$, защита `CaMeL`, Zero-Trust (`SPIFFE`, `Cedar`, `RFC 6962 Transparency Log`), `Anti-Rubber-Stamp HITL`, детекция дрейфа `CUSUM` | CISO / Безопасность ИИ |
| **07** | [07_physical_ai_and_robotics.md](archive/docs/07_physical_ai_and_robotics.md) | Киберфизический контур (2028–2031): `Simplex Architecture` (Л. Ша) и CBF, изоляция от Safety PLC (`ISO 10218:2025`), `Leased Autonomy`, `VDA 5050 v3.0`, `Open-RMF`, `VLA` и `World-Model Divergence` | Архитектор робототехники / COO |
| **08** | [08_market_competitors_cases.md](archive/docs/08_market_competitors_cases.md) | Мировые исследования (`Gartner`, `McKinsey`, `CMU`), корпоративные кейсы, конкуренты (включая `Гранд-Смета`, `Smeta.ru`, `1С:Смета/УСО`, `Pragmacore`, `ЦУС`/`Экзон`/`Sarex`/`Tangl`/`Larix`/`КПСР ГГЭ`, `m4d.nalog.gov.ru`/`Контур`/`СБИС` и `Check Point/Lakera`, `Palo Alto/Protect AI`), Bottom-Up TAM/SAM/SOM | Рыночный аналитик / VC |
| **09** | [09_vc_investment_memo.md](archive/docs/09_vc_investment_memo.md) | Инвестиционный меморандум: защитный ров **7 Powers**, риск-взвешенная юнит-экономика (`CVaR`), механизм-дизайн (IR/IC), траектория раундов и ответы на 10 вопросов инвесткомитета | Партнёр VC / CFO |
| **10** | [10_strategy_wedge_and_roadmap_5y.md](archive/docs/10_strategy_wedge_and_roadmap_5y.md) | Стратегия клиньев, интеграция с 11-м потоком АИ, 5-летняя дорожная карта (2027–2031) с `Gate 0–5`, экспорт в MENA и 7 правил управления продуктом | CEO / Основатель |
| **11** | [11_glossary_and_references.md](archive/docs/11_glossary_and_references.md) | Единый глоссарий и библиография научных публикаций, отраслевых отчётов, протоколов и нормативных актов | Справочник |
| **12** | [12_first_principles_and_reliability_theory.md](archive/docs/12_first_principles_and_reliability_theory.md) | Фундаментальный манифест: *Double-Entry Work* (Пачоли 1494), O-Ring Кремера и надёжность фон Неймана, авиация (*Fly-by-Wire*), Кривая J Бринйолфссона, 3 смежных рынка | Основатель / Партнёр VC |
| **13** | [13_industry_analysis_6_verticals.md](archive/docs/13_industry_analysis_6_verticals.md) | Отраслевой анализ болей 6 секторов (`LexisNexis`, `Ardent Partners`, `WorldCC`, `Siemens`, `CAQH`, ОЦО) и матрица приоритетов выхода | Отраслевой стратег / B2B Sales |
| **14** | [14_global_megatrends_ai_insurance_and_vc_comps.md](archive/docs/14_global_megatrends_ai_insurance_and_vc_comps.md) | Мегатренды 2026–2031: Sequoia *Services-as-Software* (\$6+ трлн), Директива ЕС 2024/2853, страхование ИИ (`Armilla AI`, `Munich Re`), венчурные аналоги (`Temporal $12.55B`, `Sierra $30B`, `Harvey $15.5B`, `Glean $7.2B`) | Партнёр VC / Стратег |
| **15** | [15_factcheck_operations_and_branding.md](archive/docs/15_factcheck_operations_and_branding.md) | Реестр верифицированных фактов, точная марковская формула надёжности, `Fast/Deep-Path`, 48-часовой Shadow Audit, `ФСИ «Старт-ИИ-1»` и брендовая стратегия «Проверо» | CEO / Операционное управление |
| **16** | [16_strategic_synthesis_and_dual_track_gtm.md](archive/docs/16_strategic_synthesis_and_dual_track_gtm.md) | Системный синтез стратегии: отстройка от `1С:РПД` (3.50 ₽/стр.), карта `MCP Security`, двухконтурный выход и 5 приоритетных действий до 25 января | Основатель / Руководство |
| **17** | [17_academy_cohorts_8_9_10_and_global_benchmarks.md](archive/docs/17_academy_cohorts_8_9_10_and_global_benchmarks.md) | Эмпирический разбор награждений 8–10 потоков АИ (все 9 лауреатов МВФ), макроданные ЦБ РФ и Москвы (2026), пилоты и гранты МИК, мировые сделки 2025–2026 (`Trimble/Document Crunch`, `Trunk Tools`, `Check Point/Lakera`, `Palo Alto/Protect AI`) и стандарты (`OWASP Agentic 2026`, `NIST`) | Основатель / Отбор МИК / VC |
| **18** | [18_founder_engineering_assets_and_ip_audit.md](archive/docs/18_founder_engineering_assets_and_ip_audit.md) | Аудит 29 публичных репозиториев основателя (`KonkovDV`), готовые MIT-модули TRL 4 (`Vesta`, `Mandat`, `AeroBIM`, `SynAPS`, `fsp-talent`, `DeftSort`), Clean-Room IP Firewall и OSINT-проверка бренда | Основатель / Юрист IP / VC |
| **П1** | [pilot_security_brief.md](docs/pilot_security_brief.md) | Справка для службы безопасности и ИТ перед пилотом: запуск без сети, шесть вопросов и где проверить каждый ответ |
| **П2** | [field_pilot_runbook.md](docs/field_pilot_runbook.md) | Порядок полевого пилота за 48 часов: комплект файлов, обезличивание, проверка, разбор с заказчиком, итог |
| **П3** | [video_script_90s.md](docs/video_script_90s.md) | Сценарий видео на 90 секунд по демонстрационным файлам |

---

## 7. Маршруты чтения по задачам

* **Подача в акселераторы и корпоративные пилоты (Дек 2026 — Q2 2027):** [Витрина](site/index.html) $\rightarrow$ [Интерактивное демо](site/demo.html) $\rightarrow$ [Презентация 11 слайдов / PDF](site/pitch.html) $\rightarrow$ [Пакет подачи academy/](academy/README.md) $\rightarrow$ [S10 (Мультиакселераторный комплект: МТС, 1С/Сколково, Build UP, МИК, ФСИ, ФРИИ, Sber500)](archive/startup/10_multi_accelerator_submission_kit.md) $\rightarrow$ [S7 (CustDev, LoI, Verification SLA, команда)](archive/startup/07_custdev_loi_and_cto_kit.md) $\rightarrow$ [S2 (Профильный трек МИК)](archive/startup/02_ai_cohort11_application.md).
* **Инвестиционная оценка (VC Due Diligence):** [12 (Манифест)](archive/docs/12_first_principles_and_reliability_theory.md) $\rightarrow$ [14 (Мегатренды и аналоги)](archive/docs/14_global_megatrends_ai_insurance_and_vc_comps.md) $\rightarrow$ [S6 (VC Data Room)](archive/startup/06_vc_data_room_and_investor_prep.md) $\rightarrow$ [09 (Инвестмемо и экономика)](archive/docs/09_vc_investment_memo.md) $\rightarrow$ [18 (Аудит IP и TRL 4)](archive/docs/18_founder_engineering_assets_and_ip_audit.md).
* **Техническая и ИБ-экспертиза (CTO / Архитектор / CISO):** [SECURITY.md](SECURITY.md) $\rightarrow$ [LIMITS.md](LIMITS.md) $\rightarrow$ [04 (5-плоскостная архитектура)](archive/docs/04_master_architecture.md) $\rightarrow$ [05 (WDL 1.0 и 4 теоремы)](archive/docs/05_wdl_and_formal_model.md) $\rightarrow$ [06 (CaMeL, порог $\tau^*$, RFC 6962)](archive/docs/06_verification_trust_security.md) $\rightarrow$ [07 (Simplex / Physical AI)](archive/docs/07_physical_ai_and_robotics.md).
