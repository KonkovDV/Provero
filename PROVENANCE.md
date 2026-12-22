# PROVENANCE — Происхождение кода, данных и заимствованных решений

Документ фиксирует происхождение каждого слоя **«Проверо.Строй» (`provero-mvk`)** по стандарту `KonkovDV/Etalon` и `KonkovDV/RailBreak`.

## 1. Исполняемое ядро `provero/` (0 сторонних runtime-зависимостей)

Весь код `provero/` написан на чистой стандартной библиотеке Python 3.11+ (`dependencies = []` в [pyproject.toml](pyproject.toml), машиночитаемый SBOM — в [sbom.cdx.json](sbom.cdx.json)).

| Модуль | Откуда пришли решения: собственные проекты основателя `KonkovDV` |
| :--- | :--- |
| [provero/strict_json.py](provero/strict_json.py) | Чистый перенос паттернов **RFC 7493 (I-JSON)** и **RFC 8785 (JCS)** из `KonkovDV/Mandat` (`strictjson.py`, `jcs.py`) и `KonkovDV/Poruchenie` (`canonical.py`). Отклоняет дубликаты ключей, `NaN`/`Infinity`, одиночные суррогаты и выход за пределы `±(2^53 - 1)`. |
| [provero/notary.py](provero/notary.py) | Независимая проверка протокола по паттерну **AST-изолированного двойного пересчёта** из `KonkovDV/Poruchenie` (`checker.py`) и `KonkovDV/SynAPS`. Изоляция импортов закреплена автотестом `test_notary_ast_isolation`. |
| [provero/anonymizer.py](provero/anonymizer.py) | Локальный клиентский анонимайзер смет/КС-2/КС-6а по паттерну `KonkovDV/SynAPS-ProgramPlan` (`scripts/anonymize_program.py`). Таблица обратного соответствия не записывается на диск. |
| [provero/evidence_ledger.py](provero/evidence_ledger.py) | Точное дерево **RFC 6962 / RFC 9162** (включая компактные доказательства включения без указания направления и доказательства согласованности за O(log n) шагов) по паттерну `KonkovDV/Mandat` (`audit/merkle.py`). |
| [provero/audit.py](provero/audit.py), [rules.py](provero/rules.py), [linking.py](provero/linking.py), [journal.py](provero/journal.py), [order.py](provero/order.py), [estimate.py](provero/estimate.py), [act.py](provero/act.py), [figures.py](provero/figures.py), [keys.py](provero/keys.py), [grades.py](provero/grades.py), [strict_xml.py](provero/strict_xml.py), [gge_parser.py](provero/gge_parser.py), [unit_normalizer.py](provero/unit_normalizer.py), [tabular_io.py](provero/tabular_io.py) | Написано с нуля: правила проверки, разбор смет по схеме Минстроя и простого XML, Excel и CSV из 1С в cp1251 на точной десятичной арифметике, включая НДС 22 % по 425-ФЗ и сторно. |
| [provero/camel_guard.py](provero/camel_guard.py), [mandat_engine.py](provero/mandat_engine.py), [wdl.py](provero/wdl.py), [kernel.py](provero/kernel.py) | Написано с нуля. Ориентиры — правила, проверенные в проектах основателя `KonkovDV/Mandat` и `KonkovDV/Vesta`; коммиты, на которые мы опирались, перечислены в [NOTICE.md](NOTICE.md). |
| [provero/onec_bridge.py](provero/onec_bridge.py), [report_generator.py](provero/report_generator.py), [messages_ru.py](provero/messages_ru.py) | Написано с нуля: протокол обмена `Provero.1C.ПротоколВерификацииКС2.v2`, отчёт для финансового директора в Markdown и HTML и русские пояснения к находкам. Демо в браузере запускает эту же программу. |
| [site/demo.py](site/demo.py), [site/assets/js/demo.js](site/assets/js/demo.js) | Написано с нуля: страница демо запускает `provero audit` в браузере на Pyodide, сама она только читает файлы посетителя и показывает ответ. Правил проверки на JavaScript нет. |
| [provero/lot.py](provero/lot.py), [lot_page.py](provero/lot_page.py), [integrations/1c/provero_lot.bsl](integrations/1c/provero_lot.bsl) | Написано с нуля. Шанс u / (u + F) и теоремы о договоре выведены здесь ([docs/FORMAL_MODEL.md](docs/FORMAL_MODEL.md), теоремы 11–13), турнир — из работы Сринивасана 2001 года, публичная случайность из рыночных данных — идея Кларка и Хенгартнера 2010 года; ссылки — в [docs/LOT.md](docs/LOT.md). Курсы в `examples/` — файл Банка России без изменений. |
| [provero/model_matches.py](provero/model_matches.py) | Написано с нуля. Идеи: правило «пока человек не подтвердил, вердикт с моделью равен вердикту без неё» из `KonkovDV/Mandat` (ADR о том, кто выносит вердикт); подтверждение, привязанное хешем к тому, что подтверждают, и отдельный канал, в который не пишет другая сторона, — из `KonkovDV/Poruchenie`. |

### Модуль `provero_ai`, версия 0.2 (необязательный)

| Что | Откуда пришли решения |
| :--- | :--- |
| [provero_ai/model.py](provero_ai/model.py), [matcher.py](provero_ai/matcher.py) | Написано с нуля. Модель multilingual-e5-small в ONNX на процессоре как необязательная зависимость — идея из `KonkovDV/Svod`; вывод Свода, что сходство само по себе не говорит, есть ли ответ, привёл к правилу отказа и к строкам без верной позиции в замере. Сверка чисел — по разбору ошибок открытого проекта поиска по ГЭСН, где числа в наименовании сбивали поиск. |
| [provero_ai/evaluate.py](provero_ai/evaluate.py) | Написано с нуля. Выбор порога — процедура Learn then Test (Angelopoulos, Bates и соавторы, 2021) и отбор с гарантированным риском (Geifman, El-Yaniv, 2017); план замера до прогона — по `KonkovDV/fsp-talent`; пересчёт отчёта из записанных результатов без модели — по `KonkovDV/Svod` и `KonkovDV/Poruchenie`. |
| [data/ai/](data/ai/README.md) | Наименования ГЭСН-2020 — официальный документ Минстроя России; строки актов написали две языковые модели других семейств, сырые ответы сохранены. |
| [integrations/1c/provero_client.bsl](integrations/1c/provero_client.bsl), [tests/test_onec_bsl.py](tests/test_onec_bsl.py) | Модуль написан с нуля; проверка в OneScript без платформы 1С и обе найденные в нём ошибки — из разбора интеграций с 1С в проектах основателя. |

## 2. Контракты, доказуемость и безопасность CI

| Артефакт | Источник паттерна |
| :--- | :--- |
| [schemas/](schemas/) (`1c_protocol.schema.json`, `evidence_bundle.schema.json`) | Паттерн JSON Schema контрактов из `KonkovDV/Kontur` (`contracts/schemas/`). |
| [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md), [BANNED_CLAIMS.txt](BANNED_CLAIMS.txt), [evidence.json](evidence.json), `scripts/lint_claims.py`, `scripts/build_evidence.py` | Стандарт доказуемости из `KonkovDV/Mandat`, `KonkovDV/SynAPS-ProgramPlan` и `KonkovDV/Etalon`. |
| [sbom.cdx.json](sbom.cdx.json) | Формат CycloneDX 1.5 из `KonkovDV/SynAPS-ProgramPlan`. |
| [.gitleaks.toml](.gitleaks.toml), [.github/workflows/secret-scan.yml](.github/workflows/secret-scan.yml) | SHA-256-закреплённое сканирование секретов по всей истории git из `KonkovDV/Mandat`. |
| [requirements/](requirements/) (`*.lock` с хешами), [.github/workflows/security.yml](.github/workflows/security.yml) | Установка инструментов CI только по хешам (`pip install --require-hashes`) и `pip-audit` по каждому lock-файлу — из `KonkovDV/Mandat` и `KonkovDV/SynAPS-ProgramPlan`. |
| [scripts/check_nda.py](scripts/check_nda.py) | Идея из `KonkovDV/AeroBIM` (`scripts/scan_nda_gate_patterns.py`): список имён под NDA лежит вне git, проверка печатает только место. Код новый. |
| [docs/interview_protocol.md](docs/interview_protocol.md), [docs/field_pilot_runbook.md](docs/field_pilot_runbook.md) | Протоколы интервью и замера «до и после» из `KonkovDV/AeroBIM` и порядок работы с данными из `KonkovDV/Kontur` (идеи, текст новый). |
| [provero/kernel.py](provero/kernel.py) (подпись контролёра без журнала КС-6а), [provero/grades.py](provero/grades.py) (`grade_above`) | Правило «нет данных — нет вывода «в порядке»» из `KonkovDV/AeroBIM` и `KonkovDV/Kontur`; направление замены марки — из правила KR-055 `KonkovDV/Kontur`. Код новый. |
| [reliability_lab/runner.py](reliability_lab/runner.py) (`wilson_upper`), [scripts/lint_claims.py](scripts/lint_claims.py) (`ACCURACY`) | Интервал Уилсона из `KonkovDV/AeroBIM` (`study_design.py`), общий запрет заявлений о точности из `KonkovDV/Kontur` (`check_claims.py`). Код новый. |
| `scripts/check_links.py`, `scripts/check_repo.py`, `scripts/check_application.py`, `scripts/check_site.py` | Проверки ссылок, обязательных файлов, числа знаков в текстах заявки и сайта на 8 ширинах экрана — из `KonkovDV/SynAPS-ProgramPlan` и `KonkovDV/Synergy`. |

## 3. Данные и фикстуры

Все файлы в [examples/](examples/) и тест-корпусе [reliability_lab/](reliability_lab/) синтетические и записаны в настоящих форматах; персональных данных, коммерческих тайн и смет заказчиков в них нет. Кроссплатформенные `SHA-256` эталонных фикстур закреплены в [evidence.json](evidence.json).

QR-код со ссылкой на сайт (`site/assets/qr-provero.svg`, последний слайд презентации для «1С / AI StartUP Challenge») построен один раз библиотекой `segno` (лицензия BSD) в отдельном окружении. В проект и в поставку библиотека не входит.

## 4. Сторонние зависимости и базовый образ

* **Runtime (`dependencies`):** отсутствуют (`0` пакетов).
* **Dev/CI only:** `pytest`, `ruff`, `mypy`, `bandit`, `setuptools`; для проверки сайта — `playwright` и `axe-core`, для аудита зависимостей — `pip-audit` и `cyclonedx-bom`. Все версии и хеши закреплены в [requirements/](requirements/) и [scripts/package-lock.json](scripts/package-lock.json) и не включаются в runtime-поставку.
* **Сайт:** странице демо нужен Pyodide (CPython в WebAssembly, MPL-2.0), закреплённый там же; условия — в [NOTICE.md](NOTICE.md).
* **Контейнер:** `python:3.12-slim` с пиннингом по `sha256`-digest в [Dockerfile](Dockerfile).
