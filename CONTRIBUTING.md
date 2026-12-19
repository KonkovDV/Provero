# Участие в разработке и ревью (Contributing)

Репозиторий `KonkovDV/Provero` открыт для независимой технической экспертизы, проверки воспроизводимости тестов и предложений по улучшению поддержки реальных форматов российских строительных смет и выгрузок 1С.

## Принципы разработки

1. **Ноль сторонних runtime-зависимостей:** в `pyproject.toml` секция `dependencies = []` остаётся пустой; все проверки и линтеры размещаются строго в `[project.optional-dependencies] dev`.
2. **Детерминизм в деньгах:** вся финансовая и сметная арифметика выполняется на `decimal.Decimal` с явной проверкой `is_finite()`, без `float` и без вызовов LLM.
3. **Доказуемость каждого утверждения:** любые числа и формулировки в документации проверяются через `CLAIMS_REGISTRY.md`, `BANNED_CLAIMS.txt` и `evidence.json`.

## Локальная проверка перед Pull Request

```bash
pip install -e ".[dev]"
ruff check provero reliability_lab tests scripts
mypy provero
bandit -r provero -ll
pytest -v
python -m reliability_lab.runner --enforce-gates --out-dir var/bench
python scripts/build_evidence.py --verify
python scripts/lint_claims.py
```

## Обезличенные примеры смет

Если вы хотите добавить новый реальный диалект выгрузки `.gge`, «Гранд-Сметы», Excel или CSV из 1С — обязательно удалите все названия юрлиц, ИНН, ФИО, адреса и реквизиты перед отправкой (подробнее — [SECURITY.md](SECURITY.md)).
