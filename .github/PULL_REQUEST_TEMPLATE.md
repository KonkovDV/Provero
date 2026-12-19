## Суть изменения

Опишите, какую задачу, формат сметы или проблему безопасности закрывает этот PR.

## Чек-лист перед слиянием

- [ ] `dependencies = []` в `pyproject.toml` сохранён (0 сторонних runtime-пакетов)
- [ ] `ruff check provero reliability_lab tests scripts` и `mypy provero` и `bandit -r provero -ll` проходят без ошибок
- [ ] `pytest -v` и `python -m reliability_lab.runner --enforce-gates --out-dir var/bench` проходят
- [ ] `python scripts/build_evidence.py --verify` и `python scripts/lint_claims.py` проходят
- [ ] В изменениях нет неанонимизированных ПДн, ИНН и реквизитов заказчиков
