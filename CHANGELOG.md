# История изменений (Changelog)

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/), нумерация версий следует [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Добавлено (перенос SOTA-решений из портфеля `KonkovDV`, 0 runtime-зависимостей)
- `provero/strict_json.py` — строгий парсер **RFC 7493 (I-JSON)** и канонизатор **RFC 8785 (JCS)** по паттернам `KonkovDV/Mandat` и `KonkovDV/Poruchenie`.
- `provero/notary.py` и команда `provero verify-protocol` — **AST-изолированный независимый верификатор «Нотариус»** для протокола 1С (проверка подписи, копеечных сумм, fail-closed флага и RFC 9162 включений).
- `provero/anonymizer.py` и команда `provero anonymize` — локальный клиентский анонимайзер `.gge`/XML, КС-2 CSV и КС-6а JSON (без сохранения обратной таблицы на диск, со сдвигом дат и масштабированием цен) по паттерну `KonkovDV/SynAPS-ProgramPlan`.
- `provero/evidence_ledger.py` — компактные доказательства включения (RFC 9162 §2.1.3) и доказательства согласованности дерева Меркла (RFC 6962 §2.1.2).
- `schemas/` (JSON Schema контракты из `KonkovDV/Kontur`), `sbom.cdx.json` (CycloneDX 1.5), `PROVENANCE.md` (`Etalon`/`RailBreak`), `Makefile`, `provero/py.typed`, `.gitleaks.toml` и `.github/workflows/secret-scan.yml` (`Mandat`).
- Расширение тестового набора до **62 автотестов `pytest`** (`tests/test_sota_modules.py`, включая AST-границу изоляции «Нотариуса»).

### Планируется (`v0.2.0` — пилоты H1 2027)
- Локальный on-premise OCR/VLM-контур для неструктурированных PDF-сканов договоров (с изоляцией ИИ от платёжных действий).
- Штатное расширение `1С` (`.cfe`) для прямой загрузки подписанного протокола в `1С:ERP` / `1С:УСО`.
- Промышленный WORM-контур через репликацию корневых хэшей в `S3 Object Lock` / корпоративный SIEM.

## [0.1.0] - 2026-12-18

### Добавлено
- Исполняемый Python MVP `provero/` с нулём сторонних runtime-зависимостей (`dependencies = []`):
  - Детерминированный парсер `.gge` (Минстрой Приказ № 783/пр РИМ/БИМ/ВОР), многораздельной «Гранд-Сметы», Excel `.xlsx` (потоковая защита от zip-бомб 25 МиБ и `MAX_COLS = 256`) и `cp1251`/UTF-8 `CSV` из 1С (`gge_parser.py`, `tabular_io.py`, `unit_normalizer.py`).
  - Поддержка масштабирования единиц РФ (`100 м3 ↔ м³`, `1000 шт ↔ шт.`, `кг ↔ тн`, отделение `компл` от `шт`), индексов (`PriceIndex > 0`), корректировочных актов `STORNO` (`refActId`, защита от ценового арбитража и повтора) и ставок **НДС 0% / 20% / 22% (425-ФЗ)**.
  - Раздельный учёт подтверждённой переплаты (`confirmed_overpayment_rub`) и оценочного риска подмены материала (`estimated_material_risk_rub`).
  - Подписанный обменный JSON-протокол для 1С (`onec_bridge.py`: `Provero.1C.ПротоколВерификацииКС2.v1`, UUID4 nonce, UTC freshness, `SHA-256`, `HMAC-SHA256` через `PROVERO_SIGNING_KEY` или `--signing-key-file`).
  - Генератор управленческих отчётов Shadow Audit для CFO в Markdown и XSS-экранированном офлайн-HTML (`report_generator.py`, образец в `examples/sample_shadow_audit_report.md`).
  - Структурная taint-изоляция `CaMeLGuard` (`A0–A5`, Hard Ruin), точное дерево Меркла `RFC 6962` (`evidence_ledger.py`), валидатор `WDL 1.0` (`wdl.py`) и модуль Фазы 2 `mandat_engine.py`.
- Внутренний тест-стенд `reliability_lab/` (1 050 кейсов, вкл. 80 кейсов на реальных форматах РФ и 50/50 структурных обходов без regex) и **55 автотестов `pytest`**.
- Статический контроль (`ruff`, `mypy`, `bandit`), `CodeQL`, `OpenSSF Scorecard`, закреплённый по SHA-256 digest `--read-only --network none` Docker-образ.
- Реестр утверждений (`CLAIMS_REGISTRY.md`), автоматический контроль запрещённых формулировок (`BANNED_CLAIMS.txt` + `scripts/lint_claims.py`) и машиночитаемый `evidence.json`.
- Автономная веб-витрина GitHub Pages (`site/index.html`, `site/demo.html` с офлайн-проверкой локальных XML/CSV, `site/pitch.html` с 12 слайдами 16:9 и экспортом в PDF).
