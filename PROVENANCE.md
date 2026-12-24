# Откуда взяты код, данные и решения

Здесь для каждого модуля, формата и набора данных записано, что написано с нуля, что пришло из других проектов основателя и какая работа подсказала решение. Права на код и лицензии сторонних программ — в [NOTICE.md](NOTICE.md).

## 1. Ядро `provero/`

Весь код написан на стандартной библиотеке Python 3.11+ (`dependencies = []` в [pyproject.toml](pyproject.toml), состав поставки — в [sbom.cdx.json](sbom.cdx.json)).

| Модуль | Откуда решения |
| :--- | :--- |
| [audit.py](provero/audit.py), [rules.py](provero/rules.py), [linking.py](provero/linking.py), [order.py](provero/order.py), [figures.py](provero/figures.py), [keys.py](provero/keys.py), [grades.py](provero/grades.py), [unit_normalizer.py](provero/unit_normalizer.py) | Написано с нуля: правила проверки, поиск позиции сметы, порядок актов, точная десятичная арифметика, шифры, марки и единицы, НДС 22 % по 425-ФЗ и сторно. |
| [estimate.py](provero/estimate.py), [act.py](provero/act.py), [journal.py](provero/journal.py), [strict_xml.py](provero/strict_xml.py), [gge_parser.py](provero/gge_parser.py) | Написано с нуля: смета по схеме Минстроя и в простом XML, акт, журнал КС-6а. |
| [spreadsheet.py](provero/spreadsheet.py), [table_layout.py](provero/table_layout.py), [act_table.py](provero/act_table.py), [journal_table.py](provero/journal_table.py), [journal_volumes.py](provero/journal_volumes.py), [periods.py](provero/periods.py), [estimate_table.py](provero/estimate_table.py), [tabular_io.py](provero/tabular_io.py) | Написано с нуля: Excel и CSV из 1С, унифицированная форма КС-2, официальный бланк КС-6а и разбор периодов, смета контракта таблицей. |
| [anonymizer.py](provero/anonymizer.py), [masking.py](provero/masking.py), [price_scale.py](provero/price_scale.py) | Обезличивание у заказчика по образцу `KonkovDV/SynAPS-ProgramPlan` (`scripts/anonymize_program.py`): таблица замен на диск не пишется. Согласованное умножение цен и проверка копии (теорема 10) написаны с нуля. |
| [strict_json.py](provero/strict_json.py) | Строгий JSON по **RFC 7493 (I-JSON)** и **RFC 8785 (JCS)** перенесён из `KonkovDV/Mandat` (`strictjson.py`, `jcs.py`) и `KonkovDV/Poruchenie` (`canonical.py`): повторные ключи, `NaN`, `Infinity`, одиночные суррогаты и числа за пределами `±(2^53 - 1)` отклоняются. |
| [notary.py](provero/notary.py) | Отдельная проверка протокола и жребия. Приём — двойной пересчёт кодом без общих импортов — из `KonkovDV/Poruchenie` (`checker.py`) и `KonkovDV/SynAPS`. Границу держит автотест `test_notary_ast_isolation`. |
| [evidence_ledger.py](provero/evidence_ledger.py) | Журнал на дереве Меркла по **RFC 6962 и RFC 9162**, с короткими доказательствами включения и согласованности, по образцу `KonkovDV/Mandat` (`audit/merkle.py`). |
| [camel_guard.py](provero/camel_guard.py), [mandat_engine.py](provero/mandat_engine.py), [wdl.py](provero/wdl.py), [kernel.py](provero/kernel.py) | Написано с нуля. Ориентиры — правила, проверенные в проектах основателя `KonkovDV/Mandat` и `KonkovDV/Vesta`; их состояние записано в [NOTICE.md](NOTICE.md). |
| [cli.py](provero/cli.py), [onec_bridge.py](provero/onec_bridge.py), [report_generator.py](provero/report_generator.py), [page.py](provero/page.py), [messages_ru.py](provero/messages_ru.py) | Написано с нуля: командная строка, протокол обмена `Provero.1C.ПротоколВерификацииКС2.v2`, отчёт для финансового директора в Markdown и HTML, русские пояснения к находкам. |
| [lot.py](provero/lot.py), [lot_page.py](provero/lot_page.py), [integrations/1c/provero_lot.bsl](integrations/1c/provero_lot.bsl) | Написано с нуля. Шанс u / (u + F) и теоремы о договоре выведены здесь ([docs/FORMAL_MODEL.md](docs/FORMAL_MODEL.md), теоремы 11–13). Турнир — из работы Сринивасана 2001 года, публичная случайность из рыночных данных — идея Кларка и Хенгартнера 2010 года; ссылки — в [docs/LOT.md](docs/LOT.md). Курсы в `examples/` — файл Банка России без изменений. |
| [model_matches.py](provero/model_matches.py) | Написано с нуля. Правило «до подтверждения человеком вердикт такой же, как без модели» — из `KonkovDV/Mandat`. Подтверждение, привязанное хешем к тому, что подтверждают, и отдельный канал, закрытый для другой стороны, — из `KonkovDV/Poruchenie`. |
| [site/demo.py](site/demo.py), [site/assets/js/demo.js](site/assets/js/demo.js) | Написано с нуля: страница демо запускает `provero audit` в браузере на Pyodide, сама она читает файлы посетителя и показывает ответ. |
| [site/lot.py](site/lot.py), [site/assets/js/lot.js](site/assets/js/lot.js) | Написано с нуля: страница, где посетитель играет за подрядчика. Шансы и жребии считает [lot.py](provero/lot.py) при сборке сайта. Курсы 2026 года в [site/cbr_rates_2026.csv](site/cbr_rates_2026.csv) опубликовал [Банк России](https://www.cbr.ru/currency_base/dynamics/). |

### Модуль подсказок `provero_ai`, версия 0.2

| Что | Откуда решения |
| :--- | :--- |
| [model.py](provero_ai/model.py), [matcher.py](provero_ai/matcher.py), [proposals.py](provero_ai/proposals.py), [__main__.py](provero_ai/__main__.py) | Написано с нуля. Идея держать multilingual-e5-small в ONNX на процессоре как необязательную зависимость — из `KonkovDV/Svod`. Оттуда же вывод, что по одному сходству не видно, есть ли ответ: поэтому модель умеет молчать, а в замере есть строки без верной позиции. Сверка чисел — по разбору ошибок открытого проекта поиска по ГЭСН, где поиск сбивали числа в наименовании. |
| [evaluate.py](provero_ai/evaluate.py) | Написано с нуля. Выбор порога — процедура Learn then Test (Angelopoulos, Bates и соавторы, 2021) и отбор с гарантированным риском (Geifman, El-Yaniv, 2017). План замера до прогона — по `KonkovDV/fsp-talent`, пересчёт отчёта из записанных результатов без модели — по `KonkovDV/Svod` и `KonkovDV/Poruchenie`. |
| [data/ai/](data/ai/README.md) | Наименования ГЭСН-2020 — официальный документ Минстроя России. Строки актов написали две языковые модели других семейств, сырые ответы сохранены. |

## 2. Интеграция, проверки и CI

| Что | Откуда решения |
| :--- | :--- |
| [integrations/1c/provero_client.bsl](integrations/1c/provero_client.bsl), [tests/test_onec_bsl.py](tests/test_onec_bsl.py) | Модуль написан с нуля. Приём — выполнять код 1С в OneScript при каждом изменении — из интеграций с 1С в проектах основателя. |
| [scripts/lint_bsl.py](scripts/lint_bsl.py) | Код новый, анализатор — [BSL Language Server](https://github.com/1c-syntax/bsl-language-server) сообщества разработчиков 1С. |
| [reliability_lab/](reliability_lab/): [packages.py](reliability_lab/packages.py), [oracle.py](reliability_lab/oracle.py), [properties.py](reliability_lab/properties.py), [small.py](reliability_lab/small.py), [mutation.py](reliability_lab/mutation.py), [differential.py](reliability_lab/differential.py), [scale.py](reliability_lab/scale.py), [speed.py](reliability_lab/speed.py), [runner.py](reliability_lab/runner.py) | Написано с нуля: случайные пакеты, вторая реализация правил по формулам, обещания программы как проверки, полный перебор маленьких пакетов, внесение ошибок в ядро, сверка версий, время и скорость. Граница интервала Уилсона — из `KonkovDV/AeroBIM` (`study_design.py`). |
| [schemas/](schemas/) | JSON-схемы протокола и сводки доказательств — по образцу `KonkovDV/Kontur` (`contracts/schemas/`). |
| [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md), [BANNED_CLAIMS.txt](BANNED_CLAIMS.txt), [evidence.json](evidence.json), `scripts/lint_claims.py`, `scripts/build_evidence.py` | Правило «каждое число можно воспроизвести» — из `KonkovDV/Mandat`, `KonkovDV/SynAPS-ProgramPlan` и `KonkovDV/Etalon`; общий запрет заявлений о точности — из `KonkovDV/Kontur` (`check_claims.py`), код новый. |
| [sbom.cdx.json](sbom.cdx.json), [requirements/](requirements/), [.github/workflows/security.yml](.github/workflows/security.yml), [.gitleaks.toml](.gitleaks.toml), [.github/workflows/secret-scan.yml](.github/workflows/secret-scan.yml) | CycloneDX 1.5, установка инструментов только по хешам, `pip-audit` по каждому lock-файлу и поиск секретов по всей истории — из `KonkovDV/Mandat` и `KonkovDV/SynAPS-ProgramPlan`. |
| [scripts/check_nda.py](scripts/check_nda.py) | Идея из `KonkovDV/AeroBIM` (`scripts/scan_nda_gate_patterns.py`): список имён под NDA лежит вне git, проверка печатает место находки. Код новый. |
| `scripts/check_links.py`, `scripts/check_repo.py`, `scripts/check_application.py`, `scripts/check_site.py` | Проверки ссылок, обязательных файлов, числа знаков в текстах заявки и сайта на разных экранах — из `KonkovDV/SynAPS-ProgramPlan` и `KonkovDV/Synergy`. |
| [kernel.py](provero/kernel.py) (подпись контролёра без журнала КС-6а), [grades.py](provero/grades.py) (`grade_above`) | Правило «вывод «в порядке» требует данных» — из `KonkovDV/AeroBIM` и `KonkovDV/Kontur`; направление замены марки — из правила KR-055 `KonkovDV/Kontur`. Код новый. |
| [docs/interview_protocol.md](docs/interview_protocol.md), [docs/field_pilot_runbook.md](docs/field_pilot_runbook.md) | Протоколы интервью и замера «до и после» — из `KonkovDV/AeroBIM`, порядок работы с данными — из `KonkovDV/Kontur`; тексты новые. |

## 3. Данные

Файлы в [examples/](examples/) и пакеты стенда [reliability_lab/](reliability_lab/) синтетические, форматы настоящие: люди, организации, объекты и суммы вымышлены. SHA-256 эталонных файлов записаны в [evidence.json](evidence.json).

QR-код со ссылкой на сайт (`site/assets/qr-provero.svg`, последний слайд презентации для «1С / AI StartUP Challenge») построен библиотекой `segno` (лицензия BSD) в отдельном окружении.

## 4. Сторонние программы

* **Ядро:** только стандартная библиотека Python.
* **Проверки и CI:** `pytest`, `ruff`, `mypy`, `bandit`, `setuptools`; для сайта — `playwright` и `axe-core`, для аудита зависимостей — `pip-audit` и `cyclonedx-bom`. Версии и хеши закреплены в [requirements/](requirements/) и [scripts/package-lock.json](scripts/package-lock.json), в поставку эти программы не входят.
* **Модули 1С:** OneScript 2.2.1 выполняет их (MPL-2.0), BSL Language Server 1.0.7 проверяет код (LGPL-3.0). Оба закреплены по SHA-256, работают только в проверках и в поставку не входят.
* **Сайт:** странице демо нужен Pyodide (CPython в WebAssembly, MPL-2.0), закреплённый там же; условия — в [NOTICE.md](NOTICE.md).
* **Контейнер:** `python:3.12-slim`, закреплён по SHA-256 в [Dockerfile](Dockerfile).
