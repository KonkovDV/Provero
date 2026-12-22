# Lock-файлы зависимостей

Ядро `provero/` работает на стандартной библиотеке Python (`dependencies = []` в `pyproject.toml`). Lock-файлы закрепляют инструменты, которыми CI проверяет код, сайт и пакет заявки. Все файлы — с хешами (`--require-hashes`), общие для Python 3.11 и новее (`--universal`); CI ставит их на 3.11, 3.12, 3.13 и 3.14.

- `dev.lock` — `pytest`, `ruff`, `mypy`, `bandit` из extra `[dev]`.
- `build.lock` — сборочный бэкенд `setuptools` из `build.in`; пакет ставится с `--no-build-isolation`, иначе pip скачал бы бэкенд без хешей.
- `site.lock` — Playwright для `scripts/check_site.py` и экспорта PDF из `site/pitch.html` (`site.in`).
- `tools.lock` — `pip-audit` и `cyclonedx-bom` для `.github/workflows/security.yml` (`tools.in`); ставится в отдельное окружение.
- `ai.lock` — onnxruntime, tokenizers и numpy для необязательного модуля `provero_ai`, версия 0.2 (`ai.in`). Ядро их не использует; `pip-audit` проверяет и этот файл.

Пакеты npm закреплены хешами в [scripts/package-lock.json](../scripts/package-lock.json): Pyodide, на котором программа работает на странице демо, и axe-core для проверки доступности сайта. `make site` ставит их сам, сценарии пакетов при установке не запускаются.

Установка, как в CI:

```bash
python -m pip install --require-hashes -r requirements/dev.lock -r requirements/build.lock
python -m pip install --no-deps --no-build-isolation -e .
```

Пересборка после изменения `pyproject.toml` или `*.in`:

```bash
uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --generate-hashes -o requirements/dev.lock
uv pip compile requirements/build.in --universal --python-version 3.11 --generate-hashes -o requirements/build.lock
uv pip compile requirements/site.in --universal --python-version 3.11 --generate-hashes -o requirements/site.lock
uv pip compile requirements/tools.in --universal --python-version 3.11 --generate-hashes -o requirements/tools.lock
uv pip compile requirements/ai.in --universal --python-version 3.11 --generate-hashes -o requirements/ai.lock
```

После пересборки `make check` должен пройти с новыми версиями: новый `ruff` может по-другому форматировать код, новый `mypy` — найти новые ошибки.
