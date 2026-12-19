# PROVENANCE — Происхождение кода, данных и заимствованных решений

Документ фиксирует происхождение каждого слоя **«Проверо.Строй» (`provero-mvk`)** по стандарту `KonkovDV/Etalon` и `KonkovDV/RailBreak`.

## 1. Исполняемое ядро `provero/` (0 сторонних runtime-зависимостей)

Весь код `provero/` написан на чистой стандартной библиотеке Python 3.11+ (`dependencies = []` в [pyproject.toml](pyproject.toml), машиночитаемый SBOM — в [sbom.cdx.json](sbom.cdx.json)).

| Модуль | Происхождение и перенос SOTA-решений из портфеля `KonkovDV` |
| :--- | :--- |
| [provero/strict_json.py](provero/strict_json.py) | Чистый перенос паттернов **RFC 7493 (I-JSON)** и **RFC 8785 (JCS)** из `KonkovDV/Mandat` (`strictjson.py`, `jcs.py`) и `KonkovDV/Poruchenie` (`canonical.py`). Отклоняет дубликаты ключей, `NaN`/`Infinity`, одиночные суррогаты и выход за пределы `±(2^53 - 1)`. |
| [provero/notary.py](provero/notary.py) | Независимый верификатор «Нотариус» по паттерну **AST-изолированного двойного пересчёта** из `KonkovDV/Poruchenie` (`checker.py`) и `KonkovDV/SynAPS`. Изоляция импортов закреплена автотестом `test_notary_ast_isolation`. |
| [provero/anonymizer.py](provero/anonymizer.py) | Локальный клиентский анонимайзер смет/КС-2/КС-6а по паттерну `KonkovDV/SynAPS-ProgramPlan` (`scripts/anonymize_program.py`). Таблица обратного соответствия не записывается на диск. |
| [provero/evidence_ledger.py](provero/evidence_ledger.py) | Точное дерево **RFC 6962 / RFC 9162** (включая компактные доказательства включения без указания направления и доказательства согласованности $O(\log n)$) по паттерну `KonkovDV/Mandat` (`audit/merkle.py`). |
| [provero/gge_parser.py](provero/gge_parser.py), [unit_normalizer.py](provero/unit_normalizer.py), [tabular_io.py](provero/tabular_io.py) | Оригинальная clean-room реализация парсера Минстроя РИМ/БИМ 783/пр, «Гранд-Сметы», `.xlsx` и `cp1251` CSV из 1С на точной арифметике `Decimal` (включая НДС 22% по 425-ФЗ и корректировочные акты СТОРНО). |
| [provero/camel_guard.py](provero/camel_guard.py), [mandat_engine.py](provero/mandat_engine.py), [wdl.py](provero/wdl.py), [kernel.py](provero/kernel.py) | Оригинальная clean-room реализация ядра; проектные ориентиры — архитектурные инварианты `KonkovDV/Mandat` и `KonkovDV/Vesta` (подтверждённые commit SHA приведены в [NOTICE.md](NOTICE.md)). |
| [provero/onec_bridge.py](provero/onec_bridge.py), [report_generator.py](provero/report_generator.py), [messages_ru.py](provero/messages_ru.py) | Оригинальная clean-room реализация обменного протокола `Provero.1C.ПротоколВерификацииКС2.v1`, генератора управленческих отчётов Shadow Audit (Markdown/HTML) и русских обоснований находок для отчёта CFO и протокола 1С (те же формулировки, что в браузерном демо). |

## 2. Контракты, доказуемость и безопасность CI

| Артефакт | Источник паттерна |
| :--- | :--- |
| [schemas/](schemas/) (`1c_protocol.schema.json`, `evidence_bundle.schema.json`) | Паттерн JSON Schema контрактов из `KonkovDV/Kontur` (`contracts/schemas/`). |
| [CLAIMS_REGISTRY.md](CLAIMS_REGISTRY.md), [BANNED_CLAIMS.txt](BANNED_CLAIMS.txt), [evidence.json](evidence.json), `scripts/lint_claims.py`, `scripts/build_evidence.py` | Стандарт доказуемости из `KonkovDV/Mandat`, `KonkovDV/SynAPS-ProgramPlan` и `KonkovDV/Etalon`. |
| [sbom.cdx.json](sbom.cdx.json) | Формат CycloneDX 1.5 из `KonkovDV/SynAPS-ProgramPlan`. |
| [.gitleaks.toml](.gitleaks.toml), [.github/workflows/secret-scan.yml](.github/workflows/secret-scan.yml) | SHA-256-закреплённое сканирование секретов по всей истории git из `KonkovDV/Mandat`. |
| [requirements/](requirements/) (`*.lock` с хешами), [.github/workflows/security.yml](.github/workflows/security.yml) | Установка инструментов CI только по хешам (`pip install --require-hashes`) и `pip-audit` по каждому lock-файлу — из `KonkovDV/Mandat` и `KonkovDV/SynAPS-ProgramPlan`. |
| `scripts/check_links.py`, `scripts/check_repo.py`, `scripts/check_application.py`, `scripts/check_site.py` | Проверки ссылок, обязательных файлов, числа знаков в текстах заявки и сайта на 7 ширинах экрана — из `KonkovDV/SynAPS-ProgramPlan` и `KonkovDV/Synergy`. |

## 3. Данные и фикстуры

Все файлы в [examples/](examples/) и тест-корпусе [reliability_lab/](reliability_lab/) являются **синтетическими и эталонно-форматными** (не содержат персональных данных, реальных коммерческих тайн или смет заказчиков). Кроссплатформенные `SHA-256` эталонных фикстур закреплены в [evidence.json](evidence.json).

## 4. Сторонние зависимости и базовый образ

* **Runtime (`dependencies`):** отсутствуют (`0` пакетов).
* **Dev/CI only:** `pytest`, `ruff`, `mypy`, `bandit`, `setuptools`; для проверки сайта — `playwright`, для аудита зависимостей — `pip-audit` и `cyclonedx-bom`. Все версии и хеши закреплены в [requirements/](requirements/) и не включаются в runtime-поставку.
* **Контейнер:** `python:3.12-slim` с пиннингом по `sha256`-digest в [Dockerfile](Dockerfile).
