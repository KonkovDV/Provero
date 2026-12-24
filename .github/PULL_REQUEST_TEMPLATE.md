## Суть изменения

Опишите, какую задачу, формат сметы или проблему безопасности закрывает этот PR.

## Чек-лист перед слиянием

- [ ] `dependencies = []` в `pyproject.toml` сохранён (0 сторонних библиотек в ядре)
- [ ] `make check` проходит без ошибок (`ruff`, `mypy`, `bandit`, `pytest`, тест-стенд, `evidence.json`, утверждения, стиль)
- [ ] Если менялись файлы `integrations/1c/*.bsl` — `make bsl` и тесты в OneScript проходят без замечаний
- [ ] `python scripts/check_links.py`, `python scripts/check_repo.py` и `python scripts/check_application.py` проходят
- [ ] В изменениях нет реальных ПДн, ИНН, ФИО и реквизитов заказчиков
