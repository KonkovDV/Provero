# Пилот «Проверо.Строй»: справка для службы безопасности и ИТ

Одна страница для службы экономической и информационной безопасности заказчика перед Shadow Audit или пилотом. Веб-версия — раздел «Шесть вопросов» на странице [«Пилот»](https://konkovdv.github.io/Provero/pilot.html#security). Всё, что здесь сказано, проверяется по исходному коду и конвейеру CI; ссылки ведут на места проверки.

## Что запускается и где

- Docker-образ из [Dockerfile](../Dockerfile) этого репозитория: базовый образ закреплён по SHA-256, пакет собирается из lock-файла с хешами и ставится без сети. Сторонних библиотек при работе нет (`dependencies = []` в `pyproject.toml`), состав зафиксирован в [sbom.cdx.json](../sbom.cdx.json).
- Запуск на компьютере или сервере заказчика:

```bash
docker run --rm --read-only --network none --cap-drop ALL --security-opt no-new-privileges \
  -v "$PWD/flow:/flow" provero-mvk audit --gge /flow/estimate.xml --ks2 /flow/act.xlsx --format 1c-json --out /flow/protocol.json
```

  Нет сети, корневая файловая система только на чтение, все привилегии Linux сняты, пользователь — непривилегированный `10001`. Именно так образ запускается в CI при каждом изменении (задание `docker` в [docs-audit.yml](../.github/workflows/docs-audit.yml)).

## Шесть вопросов

| Вопрос | Ответ | Где проверить |
|---|---|---|
| Данные уйдут наружу? | Нет: у контейнера нет сети. Для Shadow Audit заказчик сам обезличивает архив, таблица замен нигде не сохраняется | `--network none`; [provero/anonymizer.py](../provero/anonymizer.py), [tests/test_anonymizer_invariance.py](../tests/test_anonymizer_invariance.py) |
| Нейросеть ошибётся в деньгах? | Нейросети в расчёте нет: суммы считает код на точной десятичной арифметике, одинаковый вход даёт одинаковый ответ | Поле `ВызововLLMНаСмете: 0` в каждом протоколе; [provero/gge_parser.py](../provero/gge_parser.py) |
| Что-то изменится в 1С? | Нет: в v0.1 подключения к 1С нет, протокол — файл JSON по [схеме](../schemas/1c_protocol.schema.json), его загружают сами | [tests/test_output_schemas.py](../tests/test_output_schemas.py) |
| Как понять, что отчёт не подменили? | Протокол подписан HMAC-SHA256 ключом заказчика, выводы записаны в журнал Меркла (RFC 6962), `provero verify-protocol` проверяет подпись, свежесть и журнал отдельно от ядра | [provero/notary.py](../provero/notary.py) |
| Что внутри образа? | Исходный код открыт для проверки, SBOM, Dockerfile и lock-файлы в репозитории; CodeQL, Scorecard, gitleaks и pip-audit в CI | [SECURITY.md](../SECURITY.md) |
| Что останется у нас после пилота? | Ничего: отчёты, протоколы и журнал остаются у заказчика, копий мы не храним | — |

## Ключ подписи

Ключ HMAC создаёт и хранит заказчик; в контейнер он передаётся переменной `PROVERO_SIGNING_KEY` или файлом (`--signing-key-file`), в протокол и журнал не попадает. Без ключа протокол не подписывается, и `verify-protocol --require-hmac` его отклонит.

## Чего в v0.1 нет

Распознавания сканов (OCR), расширения для 1С (`.cfe`), хранилища WORM и проверки на живых архивах до пилота. Подробно — [LIMITS.md](../LIMITS.md).
