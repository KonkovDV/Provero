# Проверо (`Provero`) — Детерминированный сметный файрвол перед оплатой в 1С (`Проверо.Строй`)

[![GitHub Pages](https://img.shields.io/badge/GitHub%20Pages-Live%20Showcase-059669?style=flat-square&logo=githubpages)](https://konkovdv.github.io/Provero/)
[![Interactive Demo](https://img.shields.io/badge/Live%20Demo-4--Mode%20Sandbox-0F172A?style=flat-square)](https://konkovdv.github.io/Provero/demo.html)
[![Pitch Deck](https://img.shields.io/badge/Pitch%20Deck-12%20Slides%20%2F%20PDF-2563EB?style=flat-square)](https://konkovdv.github.io/Provero/pitch.html)
[![CI Tests & Lab](https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml/badge.svg)](https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml)
[![Deploy Pages](https://github.com/KonkovDV/Provero/actions/workflows/pages.yml/badge.svg)](https://github.com/KonkovDV/Provero/actions/workflows/pages.yml)
[![On-Premise](https://img.shields.io/badge/On--Premise-1С%20%7C%20.gge%20%7C%20Гранд--Смета%20%7C%20Docker-334155?style=flat-square)](SECURITY.md)

> **Единое продуктовое остриё — `Проверо.Строй` · «Находим и доказываем необоснованные выплаты по строительным актам КС-2 до того, как деньги уйдут из 1С».**
> Полностью автономный on-premise продукт **«Проверо» (`Provero`)** *(от рус. «проверка» и лат. pro vero — «за истину»; 100% Clean-Room IP; основатель — **Дмитрий Владимирович Коньков**, [`github.com/KonkovDV`](https://github.com/KonkovDV))*.

### Быстрый вход для экспертов акселераторов, корпоративных заказчиков и инвесторов

| Ресурс | Назначение | Ссылка |
| :--- | :--- | :--- |
| **Витрина проекта + Калькулятор ROI** | 10-секундный обзор «Проверо», матрица зрелости и живой калькулятор окупаемости | **[konkovdv.github.io/Provero](https://konkovdv.github.io/Provero/)** *(локально: [site/index.html](site/index.html))* |
| **Интерактивное демо (4 режима)** | Бизнес (КС-2 `.gge` 1.85 млн ₽), Защита от атак PDF, Банк (`Mandat`) и Статус зрелости / CI | **[konkovdv.github.io/Provero/demo.html](https://konkovdv.github.io/Provero/demo.html)** *(локально: [site/demo.html](site/demo.html))* |
| **Отчёт `Provero Reliability Lab` (CI)** | Внутренний тест-стенд **1 050 кейсов** (вкл. 80 на реальных форматах РФ и 50/50 обходов без regex, `p95 = 0.20 мс`) | **[reliability_lab/reports/BENCHMARK_REPORT.md](reliability_lab/reports/BENCHMARK_REPORT.md)** |
| **Образец отчёта CFO (Shadow Audit)** | Готовый протокол для финансового директора с раздельным учётом переплат, 1С-статусом и RFC 6962 | **[examples/sample_shadow_audit_report.md](examples/sample_shadow_audit_report.md)** |
| **12-слайдовая презентация (16:9 + PDF)** | Интерактивный питч-дек с 5-целевым переключателем 12-го слайда и экспортом в PDF | **[konkovdv.github.io/Provero/pitch.html](https://konkovdv.github.io/Provero/pitch.html)** *(локально: [site/pitch.html](site/pitch.html))* |
| **Универсальный One-Pager и `LIMITS.md`** | Паспорт стартапа, юнит-экономика, `Verification SLA` и инженерно-правовые границы | **[startup/01_startup_one_pager.md](startup/01_startup_one_pager.md)** · **[LIMITS.md](LIMITS.md)** |
| **Мультиакселераторный комплект (2027)** | Подачи в МТС StartUp Hub, «1С: ИИ Вызов» / Сколково, Build UP / ДОМ.РФ, МИК, ФСИ, ФРИИ, Sber500 | **[startup/10_multi_accelerator_submission_kit.md](startup/10_multi_accelerator_submission_kit.md)** |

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
| **1. Реализовано в `v0.1` и проверяется в CI (декабрь 2026)** | Исполняемый Python MVP ([provero/](provero/)): валидатор `WDL 1.0`, детерминированный парсер `.gge` (Минстрой РИМ/БИМ 783/пр, Гранд-Смета, Excel `.xlsx`, 1С CSV, **НДС 20%/22% 425-ФЗ**) на `Decimal`, подписанный JSON-протокол для `1С:ERP`/`1С:УСО` ([onec_bridge.py](provero/onec_bridge.py)), генератор отчётов CFO ([report_generator.py](provero/report_generator.py)), структурная taint-изоляция `CaMeL` + `A0–A5`, fail-safe `Mandat`, `RFC 6962 Merkle Ledger`, CLI, [Dockerfile](Dockerfile) с SHA-256 пиннингом, **55 автотестов** [pytest](tests/test_provero_mvk.py) (`F-01..F-24`, `N-01..N-12`, `425-ФЗ`), **`ruff` + `mypy` + `bandit`** и внутренний тест-стенд **1 050 кейсов** [Reliability Lab](reliability_lab/reports/BENCHMARK_REPORT.md) (вкл. 80 кейсов на реальных форматах РФ и **50/50 структурных обходов без regex**) | `ruff`, `mypy`, `bandit`, `pytest -v` и `python -m reliability_lab.runner --enforce-gates` (исполняется в GitHub Actions CI) |
| **2. Этап `v0.2` и полевая калибровка (H1 2027)** | Обкатка парсера на 2–3 живых архивах заказчиков, подключение локального OCR/VLM-контура для PDF-сканов договоров, штатное расширение `1С` (`.cfe`) и промышленный WORM (`S3 Object Lock` / SIEM) | 2–4 платных 48-часовых Shadow Audit (`0.8–1.2 млн ₽`) + 1–2 пилота на площадках МИК |
| **3. Платформенный горизонт (2028–2031)** | Горизонтальный шлюз `Provero Guard` (MCP/A2A), распределённый кластер `Temporal + PostgreSQL + Cedar`, экспорт в MENA, киберфизический контур (`VDA 5050` / `Open-RMF`) и межорганизационный клиринг | Архитектурные спецификации [docs/01–18](docs/04_master_architecture.md) |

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
| **1. Реализовано в коде MVK и проверяется в CI** | Python 3.11+ (`0` сторонних runtime-зависимостей), `WDL 1.0-rc` валидатор, `.gge` (MVK + Минстрой РИМ/БИМ/ВОР 783/пр + Гранд-Смета + `.xlsx`/CSV), `Decimal`, `CaMeL` allowlist + taint tracking + `A0–A5`, fail-safe `Mandat` (контрольная сумма ИНН ФНС), точный `RFC 6962` Merkle Ledger (с опциональным JSONL и HMAC-якорением), подписанный адаптер `1С:ERP/УСО` (`onec_bridge.py`, UUID4 nonce + UTC timestamp + HMAC), `Dockerfile` (digest-pinning + `--read-only --network none` в CI), `ruff` + `mypy` + `bandit`, `FIPS 180-4 SHA-256` + CSP в браузерной песочнице | `provero/`, `tests/` (55 `pytest`), `reliability_lab/` (1 050 кейсов), `docker build` + GitHub Actions CI |
| **2. Действующие MIT-прототипы основателя (TRL 4)** | `PostgreSQL + Transactional Outbox + Tool Approval Gate` (`Vesta`), `39 правил МЧД/ЕГРЮЛ/Устав + OpenAPI 3.1` (`Mandat`), `ISO-19650 / IFC / React Diff UI` (`AeroBIM`), `W3C VC 2.0 + 152-ФЗ` (`fsp-talent`), `ROS 2 + Isaac Sim` (`DeftSort`) | Реестр commit SHA в [NOTICE.md](NOTICE.md) и [docs/18](docs/18_founder_engineering_assets_and_ip_audit.md) |
| **3. Выбрано для промышленного релиза (2027–2028)** | `Temporal` (durable execution), `Cedar / OPA` (политики), `MCP / A2A` шлюз (`Provero Guard`), `SPIFFE` (идентичность сервисов), `OpenTelemetry GenAI`, локальные open-weights LLM (vLLM) | [docs/04](docs/04_master_architecture.md), [docs/06](docs/06_verification_trust_security.md), [docs/10](docs/10_strategy_wedge_and_roadmap_5y.md) |
| **4. Исследовательский горизонт (2029–2031)** | `OCEL 2.0` process mining, `VDA 5050` / `Open-RMF` / `Simplex Safety` (Physical AI), формальная верификация TLA+/Lean 4, межорганизационный клиринг | [docs/07](docs/07_physical_ai_and_robotics.md), [docs/05](docs/05_wdl_and_formal_model.md) |

### Научно-архитектурный фундамент (*Double-Entry Work*)

К концу 2026 года, по данным отчёта *MIT Project NANDA (2025)* (выборка: >300 раскрытых инициатив, 52 интервью, 153 руководителя), **95% обследованных организаций** не получили измеримой отдачи на P&L от GenAI-инвестиций, **>40% агентных проектов** рискуют быть отменены к концу 2027 года (*Gartner, июнь 2025*), а 15-шаговый ИИ-агент с независимой точностью 95% на шаг имеет сквозную надёжность лишь **$0.95^{15} = 46.3\%$** (теория O-Ring М. Кремера). По аналогии с двойной бухгалтерией Луки Пачоли (1494) «Проверо» реализует **двойную запись для исполнения работы (*Double-Entry Work*)** и **модель надёжности фон Неймана (1956)**: в расчётной марковской модели (при независимости шагов и детерминированном контроле) целевая сквозная надёжность 15-шаговой цепочки оценивается в **99.10%** — это *теоретическая инженерная гипотеза*, подлежащая полевой проверке с оценкой корреляции ошибок (вывод — в [docs/12](docs/12_first_principles_and_reliability_theory.md) и [docs/15](docs/15_factcheck_operations_and_branding.md)), тогда как детерминированный контур MVK уже эмпирически подтвердил **`0.00% FAR`** на 1 050 синтетических кейсах в CI:

$$\text{Intent} \xrightarrow{\text{WDL 1.0}} \text{Work Graph} \xrightarrow{\text{Authority + CaMeL}} \text{Hybrid Execution} \xrightarrow{\text{Indep. VAL 0–4}} \text{Evidence Ledger} \xrightarrow{\text{CVaR Economics}} \text{Verified Value}$$

---

## 2. Структура репозитория

```text
Provero/
├── README.md                       # Главная витрина, матрица зрелости и быстрый старт
├── LICENSE                         # All Rights Reserved + право экспертизы для МИК, ФСИ и инвесторов
├── NOTICE.md                       # Декларация Clean-Room IP и атрибуция MIT-модулей основателя
├── SECURITY.md                     # Модель безопасности (152-ФЗ, 716-П, OWASP Agentic 2026)
├── LIMITS.md                       # Честные инженерные, математические и правовые границы системы
├── CITATION.cff                    # Метаданные академического цитирования
├── Dockerfile                      # Air-gapped on-premise контейнер (непривилегированный пользователь)
├── pyproject.toml                  # Метаданные Python-пакета provero-mvk и настройки pytest
├── provero/                        # Исполняемый Minimal Viable Kernel (Clean-Room Python 3.11+)
│   ├── wdl.py                      # Исполняемый валидатор инвариантов WDL 1.0 и шкалы VAL 0–4
│   ├── gge_parser.py               # Сметный файрвол: .gge РИМ/БИМ, Гранд-Смета, разделы, индексы, НДС, сторно
│   ├── unit_normalizer.py          # Нормализация и масштабирование единиц РФ (100 м3 ↔ м³/куб.м, кг ↔ тн)
│   ├── tabular_io.py               # Stdlib-парсер Excel (.xlsx с защитой от zip-бомб) и cp1251/UTF-8 CSV из 1С
│   ├── camel_guard.py              # Структурная taint-изоляция CaMeL + allowlist ролей + матрица A0–A5
│   ├── mandat_engine.py            # Фаза 2: fail-safe движок полномочий (ИНН ФНС, уставы, поверх операторов МЧД)
│   ├── evidence_ledger.py          # Точный RFC 6962 Merkle Evidence Ledger (JSONL + HMAC-якорение + RLock)
│   ├── onec_bridge.py              # Подписанный адаптер обмена с 1С:УСО / 1С:ERP (`--format 1c-json`)
│   ├── report_generator.py         # Генератор управленческих отчётов Shadow Audit (Markdown + offline HTML)
│   ├── kernel.py                   # Сквозной оркестратор Double-Entry Work (решётка приоритетов вердиктов)
│   └── cli.py                      # CLI (`audit` XML/XLSX/CSV + `--report-md`/`--report-html` + `mandat`)
├── reliability_lab/                # Внутренний тест-стенд (1 050 кейсов, 80 реальных форматов, 50 обходов без regex)
│   ├── runner.py                   # Воспроизводимый раннер с жёсткими порогами CI (`--enforce-gates`)
│   └── reports/                    # Автоматические отчёты BENCHMARK_REPORT.md и latest_benchmark.json
├── tests/                          # 55 автотестов pytest (Гранд-Смета, .gge РИМ/БИМ, НДС 22% 425-ФЗ, XLSX/CSV, сторно, F-01..F-24, N-01..N-12)
├── examples/                       # Фикстуры (.gge, Гранд-Смета, 425-ФЗ НДС 22%, 1С CSV) + sample_shadow_audit_report.md
├── .github/workflows/
│   ├── pages.yml                   # Автодеплой каталога site/ на GitHub Pages
│   └── docs-audit.yml              # CI: ruff + mypy + bandit + 55 pytest + Reliability Lab (1 050) + Docker + аудит ссылок
├── site/                           # Автономная витрина GitHub Pages (работает и 100% офлайн)
│   ├── index.html                  # Лендинг, матрица зрелости и интерактивный калькулятор ROI
│   ├── demo.html                   # 4-режимный «Режим жюри» (Бизнес, ИБ, Банк, CI-бенчмарк)
│   ├── pitch.html                  # 12-слайдовая презентация 16:9 с 1-кликовым экспортом в PDF
│   └── assets/styles.css           # Дизайн-система «Проверо»
├── startup/                        # Конкурсный пакет 11-го потока «Академии инноваторов» (S1–S9)
└── docs/                           # Академическая, архитектурная и инвестиционная база (01–18)
```

### Локальный запуск стенда и экспорт презентации в PDF

* **Автономный «Режим жюри»:** откройте локальный файл [site/demo.html](site/demo.html) в любом современном браузере — все три сценария проверки, хэширование `SHA-256` и выгрузка `Evidence Bundle (.json)` работают полностью офлайн без сервера и интернета.
* **Экспорт презентации PDF под любую программу:** откройте [site/pitch.html](site/pitch.html) в Chrome/Edge, выберите нужный пресет 12-го слайда (Универсальный, «1С: ИИ Вызов» / Сколково, Build UP / ДОМ.РФ, Корпоративные акселераторы или МИК), нажмите **«Сохранить в PDF (16:9)»** (`Ctrl+P`), выберите *Поля: Нет* и включите *Фоновая графика*.

---

## 3. Пакет стартапа: универсальная основа и профильные треки (`startup/`)

Применена **двухслойная подача (принцип «Айсберга»)**: материалы первого эшелона (`S1`, `S3`, `S4`, `S10`, `site/`) читаются за 10 секунд на языке денег и рисков без привязки к одному акселератору, а профильные адаптеры (`S2`, `S5`, `S8`, `S9` для МИК) и глубокая база (`S6`, `docs/01–18`) вынесены в отдельные модули:

| № | Файл | Содержание | Назначение |
| :-: | :--- | :--- | :--- |
| **S1** | [01_startup_one_pager.md](startup/01_startup_one_pager.md) | **Универсальный One-Pager:** 10-секундная суть `Проверо.Строй`, макроданные ЦБ РФ, 48ч аудит, мост `Проверо.Мандат` и вехи H1 2027 | Рассылка в любые акселераторы, корпорации, банки и фонды |
| **S3** | [03_pitch_deck_12_slides.md](startup/03_pitch_deck_12_slides.md) | **Автономный питч-дек (12 слайдов):** единый флагман `Проверо.Строй` + расширение `Проверо.Мандат` (7.8 $\rightarrow$ 25.8 млн ₽/банк) + модульный Слайд 12 | Текстовая основа (интерактивная PDF-вёрстка — в [site/pitch.html](site/pitch.html)) |
| **S4** | [04_pitch_script_and_qa.md](startup/04_pitch_script_and_qa.md) | **Скрипты выступления (1 мин и 3 мин) + 20 ответов на острые вопросы** (экономика, 1С, команда, `Verification SLA`, ИБ и Pre-Seed) | Подготовка к защитам, корпоративным встречам и Демо-дням |
| **S6** | [06_vc_data_room_and_investor_prep.md](startup/06_vc_data_room_and_investor_prep.md) | **Комплект к венчурным фондам:** структура VC Data Room (12 разделов), Partner Meeting, 3-сценарная финмодель, каптейбл и 15 пунктов DD | Подготовка к Pre-Seed (35–60 млн ₽) |
| **S7** | [07_custdev_loi_and_cto_kit.md](startup/07_custdev_loi_and_cto_kit.md) | **Операционный комплект:** карта ЛПР, скрипты CustDev, шаблон LoI, шаблон эдвайзера, 3-ролевой план команды, **`Verification SLA`** и чек-лист ФСИ | Продажи Shadow Audit, команда и подача в ФСИ «Старт-ИИ-1» |
| **S10** | [10_multi_accelerator_submission_kit.md](startup/10_multi_accelerator_submission_kit.md) | **Мультиакселераторный комплект (Дек 2026 — Q2 2027):** календарь 3 волн (МТС StartUp Hub, «1С: ИИ Вызов» / Сколково, Build UP / ДОМ.РФ, Yandex Cloud Boost, ФРИИ «Спринт», Sber500, ФСИ, МИК) и матрица совместимости грантов | Параллельная подача в ведущие акселераторы и гранты |
| **S11** | [11_1c_ai_challenge_and_skolkovo_application.md](startup/11_1c_ai_challenge_and_skolkovo_application.md) | **Готовые заявки: «1С: ИИ Вызов» (до 24.01.2027, до 10 млн ₽) и Резидентство «Сколково» (ФЗ-244):** треки «Данные, безопасность и доверие» + «Отраслевые сценарии», интеграция `onec_bridge.py`, 4 критерия коллегии и чек-лист ОКВЭД 72 / Устава | Подача в «1С: ИИ Вызов» и коллегию Сколково |
| **S12** | [12_mts_startup_hub_and_buildup_application.md](startup/12_mts_startup_hub_and_buildup_application.md) | **Готовые заявки: МТС StartUp Hub («МТС КорпТех»), Build UP (ДОМ.РФ) и Yandex Cloud Boost:** 2 сценария синергии с МТС, таблица KPI 48ч пилота, пакет под 214-ФЗ девелоперов и обоснование GPU-гранта | Немедленная подача в МТС (дек 2026), Build UP и YC Boost |
| **S2 / S5 / S8 / S9** | [S2](startup/02_ai_cohort11_application.md) · [S5](startup/05_action_plan_to_jan25.md) · [S8](startup/08_top10_demo_day_playbook.md) · [S9](startup/09_jury_scoring_mastery_and_demo_spec.md) | **Профильный трек «Академии инноваторов» МИК (11 поток, до 25.01.2027):** анкета и Мотивационное письмо (`S2`), 38-дневный календарь (`S5`), плейбук 5 ворот Топ-10 (`S8`) и матрица готовности (`S9`) | Специализированный комплект под портал `i.moscow/academy` |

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
| **Ключевая метрика (North Star)** | `Risk-Adjusted Cost per Verified Outcome` | [01](docs/01_essence_and_philosophy.md), [09](docs/09_vc_investment_memo.md) |
| **Флагман и мост 214-ФЗ** | **`Проверо.Строй` (быстрый кэш, 0 ПДн, вне `1С:РПД` 3.50 ₽/стр.):** продажа контролирующей стороне (**CFO/СЭБ/КРУ, строймониторинг, банки 214-ФЗ**) — сверка КС-2/КС-3 против `.gge` через **48ч Shadow Audit** $\rightarrow$ **`Проверо.Мандат` (в тех же банках 214-ФЗ, MIT-модуль `Mandat`)** $\rightarrow$ **`Provero Guard` (2028+)** | [S1](startup/01_startup_one_pager.md), [16](docs/16_strategic_synthesis_and_dual_track_gtm.md), [18](docs/18_founder_engineering_assets_and_ip_audit.md) |
| **Юнит-экономика (Флагман / Мост)** | **`Проверо.Строй`:** прямая экономия ФОТ **9.1 млн ₽/год** > подписки **7.8 млн ₽ ARR** (маржа **77%**) + **20–50 млн ₽/год** кэша (**ROI 4×–8×**) · **`Проверо.Мандат`:** TCO `1 500 ₽ → 400 ₽` (экономия **66 млн ₽/год**, **+18 млн ₽ ARR**, маржа **82%**) = **25.8 млн ₽ ARR с банка** | [09](docs/09_vc_investment_memo.md), [15](docs/15_factcheck_operations_and_branding.md) |
| **Неразмываемый ресурс + Pre-Seed (2027)** | АИ 11 поток (0%) + бесплатный пилот МИК (>200 площадок, вкл. федеральные и ИЦ «Сколково») + грант МИК на пилот (до 2 млн ₽, аванс 50% после Роспатента и TRL 6) + **ФСИ «Старт-ИИ-1» (до 5 млн ₽)** + Yandex Cloud (~485 тыс. ₽) + призовой фонд МВФ (до 1 млн ₽) + платные Shadow Audits (**8–10+ млн ₽**) $\rightarrow$ **Pre-Seed 35–60 млн ₽** (май 2027) | [S9](startup/09_jury_scoring_mastery_and_demo_spec.md), [09](docs/09_vc_investment_memo.md), [17](docs/17_academy_cohorts_8_9_10_and_global_benchmarks.md) |
| **Канонический прогноз ARR (2027–2031)** | **2027:** 42 млн ₽ $\rightarrow$ **2028:** 240 млн ₽ $\rightarrow$ **2029:** 765 млн ₽ $\rightarrow$ **2030:** 1 680 млн ₽ $\rightarrow$ **2031:** **2 875 млн ₽ ARR** (вкл. \$12–20M MENA), **EBITDA +490 млн ₽** | [S6](startup/06_vc_data_room_and_investor_prep.md), [10](docs/10_strategy_wedge_and_roadmap_5y.md) |

---

## 6. Аналитическая и архитектурная база знаний (`docs/`)

| № | Файл | Содержание | Целевая аудитория |
| :-: | :--- | :--- | :--- |
| **01** | [01_essence_and_philosophy.md](docs/01_essence_and_philosophy.md) | Суть модели работы и 10 академических столпов (Коуз, Хайек, Пачоли, Кремер/фон Нейман, Закон Верификатора, Виноград–Флорес и Сингх, Бир VSM / Эшби, Хольмстрём / Гудхарт, Бейнбридж / Канеман *Noise*, ван дер Аалст OCPM) | Академический аудит / Стратегия |
| **02** | [02_audit_and_red_team.md](docs/02_audit_and_red_team.md) | Реестр критических рисков, архитектурные ограничения, чистота IP, Open-Core границы и брендовая гигиена | Риск-аудит / Юрист IP / VC |
| **03** | [03_futurology_5_year_horizon.md](docs/03_futurology_5_year_horizon.md) | Прогноз на 5 лет (2026–2031): структурные сдвиги, протоколы (`MCP`, `A2A`, `AP2`, `VDA 5050`), регуляторика (`EU AI Act`, `EU 2024/2853`, `NIST`, `716-П`, `ISO 10218:2025`) и 4 макросценария | Стратегия / Инвесторы |
| **04** | [04_master_architecture.md](docs/04_master_architecture.md) | 5-плоскостная архитектура, распределённая согласованность (`Transactional Outbox`, `Fencing Tokens`, `CAS`), `Fast/Deep-Path`, модульный MVK (6 модулей) и технологический стек | Главный архитектор / CTO |
| **05** | [05_wdl_and_formal_model.md](docs/05_wdl_and_formal_model.md) | Формальная онтология (10 сущностей), 4 теоремы корректности (решётка Denning / Myers–Liskov), спецификация `WDL 1.0` (примеры КС-2/КС-6а и Банк KYB), конечные автоматы и `OCEL 2.0` | Формальные методы / Архитектор |
| **06** | [06_verification_trust_security.md](docs/06_verification_trust_security.md) | Шкала `VAL 0–4`, байесовский оптимальный порог эскалации $\tau^*$, защита `CaMeL`, Zero-Trust (`SPIFFE`, `Cedar`, `RFC 6962 Transparency Log`), `Anti-Rubber-Stamp HITL`, детекция дрейфа `CUSUM` | CISO / Безопасность ИИ |
| **07** | [07_physical_ai_and_robotics.md](docs/07_physical_ai_and_robotics.md) | Киберфизический контур (2028–2031): `Simplex Architecture` (Л. Ша) и CBF, изоляция от Safety PLC (`ISO 10218:2025`), `Leased Autonomy`, `VDA 5050 v3.0`, `Open-RMF`, `VLA` и `World-Model Divergence` | Архитектор робототехники / COO |
| **08** | [08_market_competitors_cases.md](docs/08_market_competitors_cases.md) | Мировые исследования (`MIT NANDA`, `Gartner`, `McKinsey`, `CMU`), корпоративные кейсы, конкуренты (включая `1С:РПД`, `ЦУС`/`Exon`/`Tangl`/`Larix`/`КПСР ГГЭ`, `m4d.nalog.gov.ru`/`Контур`/`СБИС` и `Check Point/Lakera`, `Palo Alto/Protect AI`), Bottom-Up TAM/SAM/SOM | Рыночный аналитик / VC |
| **09** | [09_vc_investment_memo.md](docs/09_vc_investment_memo.md) | Инвестиционный меморандум: защитный ров **7 Powers**, риск-взвешенная юнит-экономика (`CVaR`), механизм-дизайн (IR/IC), траектория раундов и ответы на 10 вопросов инвесткомитета | Партнёр VC / CFO |
| **10** | [10_strategy_wedge_and_roadmap_5y.md](docs/10_strategy_wedge_and_roadmap_5y.md) | Стратегия клиньев, интеграция с 11-м потоком АИ, 5-летняя дорожная карта (2027–2031) с `Gate 0–5`, экспорт в MENA и 7 правил управления продуктом | CEO / Основатель |
| **11** | [11_glossary_and_references.md](docs/11_glossary_and_references.md) | Единый глоссарий и библиография научных публикаций, отраслевых отчётов, протоколов и нормативных актов | Справочник |
| **12** | [12_first_principles_and_reliability_theory.md](docs/12_first_principles_and_reliability_theory.md) | Фундаментальный манифест: *Double-Entry Work* (Пачоли 1494), O-Ring Кремера и надёжность фон Неймана, авиация (*Fly-by-Wire*), Кривая J Бринйолфссона, 3 смежных рынка | Основатель / Партнёр VC |
| **13** | [13_industry_analysis_6_verticals.md](docs/13_industry_analysis_6_verticals.md) | Отраслевой анализ болей 6 секторов (`LexisNexis`, `Ardent Partners`, `WorldCC`, `Siemens`, `CAQH`, ОЦО) и матрица приоритетов выхода | Отраслевой стратег / B2B Sales |
| **14** | [14_global_megatrends_ai_insurance_and_vc_comps.md](docs/14_global_megatrends_ai_insurance_and_vc_comps.md) | Мегатренды 2026–2031: Sequoia *Services-as-Software* (\$6+ трлн), Директива ЕС 2024/2853, страхование ИИ (`Armilla AI`, `Munich Re`), венчурные аналоги (`Temporal $12.55B`, `Sierra $30B`, `Harvey $15.5B`, `Glean $7.2B`) | Партнёр VC / Стратег |
| **15** | [15_factcheck_operations_and_branding.md](docs/15_factcheck_operations_and_branding.md) | Реестр верифицированных фактов, точная марковская формула надёжности, `Fast/Deep-Path`, 48-часовой Shadow Audit, `ФСИ «Старт-ИИ-1»` и брендовая стратегия «Проверо» | CEO / Операционное управление |
| **16** | [16_strategic_synthesis_and_dual_track_gtm.md](docs/16_strategic_synthesis_and_dual_track_gtm.md) | Системный синтез стратегии: отстройка от `1С:РПД` (3.50 ₽/стр.), карта `MCP Security`, двухконтурный выход и 5 приоритетных действий до 25 января | Основатель / Руководство |
| **17** | [17_academy_cohorts_8_9_10_and_global_benchmarks.md](docs/17_academy_cohorts_8_9_10_and_global_benchmarks.md) | Эмпирический разбор награждений 8–10 потоков АИ (все 9 лауреатов МВФ), макроданные ЦБ РФ и Москвы (2026), пилоты и гранты МИК, мировые сделки 2025–2026 (`Trimble/Document Crunch`, `Trunk Tools`, `Check Point/Lakera`, `Palo Alto/Protect AI`) и стандарты (`OWASP Agentic 2026`, `NIST`) | Основатель / Отбор МИК / VC |
| **18** | [18_founder_engineering_assets_and_ip_audit.md](docs/18_founder_engineering_assets_and_ip_audit.md) | Аудит 29 публичных репозиториев основателя (`KonkovDV`), готовые MIT-модули TRL 4 (`Vesta`, `Mandat`, `AeroBIM`, `SynAPS`, `fsp-talent`, `DeftSort`), Clean-Room IP Firewall и OSINT-проверка бренда | Основатель / Юрист IP / VC |

---

## 7. Маршруты чтения по задачам

* **Подача в акселераторы и корпоративные пилоты (Дек 2026 — Q2 2027):** [Витрина](site/index.html) $\rightarrow$ [Интерактивное демо](site/demo.html) $\rightarrow$ [Презентация 12 слайдов / PDF](site/pitch.html) $\rightarrow$ [S10 (Мультиакселераторный комплект: МТС, 1С/Сколково, Build UP, МИК, ФСИ, ФРИИ, Sber500)](startup/10_multi_accelerator_submission_kit.md) $\rightarrow$ [S7 (CustDev, LoI, Verification SLA, команда)](startup/07_custdev_loi_and_cto_kit.md) $\rightarrow$ [S2 (Профильный трек МИК)](startup/02_ai_cohort11_application.md).
* **Инвестиционная оценка (VC Due Diligence):** [12 (Манифест)](docs/12_first_principles_and_reliability_theory.md) $\rightarrow$ [14 (Мегатренды и аналоги)](docs/14_global_megatrends_ai_insurance_and_vc_comps.md) $\rightarrow$ [S6 (VC Data Room)](startup/06_vc_data_room_and_investor_prep.md) $\rightarrow$ [09 (Инвестмемо и экономика)](docs/09_vc_investment_memo.md) $\rightarrow$ [18 (Аудит IP и TRL 4)](docs/18_founder_engineering_assets_and_ip_audit.md).
* **Техническая и ИБ-экспертиза (CTO / Архитектор / CISO):** [SECURITY.md](SECURITY.md) $\rightarrow$ [LIMITS.md](LIMITS.md) $\rightarrow$ [04 (5-плоскостная архитектура)](docs/04_master_architecture.md) $\rightarrow$ [05 (WDL 1.0 и 4 теоремы)](docs/05_wdl_and_formal_model.md) $\rightarrow$ [06 (CaMeL, порог $\tau^*$, RFC 6962)](docs/06_verification_trust_security.md) $\rightarrow$ [07 (Simplex / Physical AI)](docs/07_physical_ai_and_robotics.md).
