<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-on-dark.svg">
    <img src="docs/assets/logo.svg" alt="Проверо.Строй (Provero)" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://konkovdv.github.io/Provero/"><img alt="Сайт" src="https://img.shields.io/badge/%D1%81%D0%B0%D0%B9%D1%82-GitHub_Pages-059669?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/demo.html"><img alt="Демо в браузере" src="https://img.shields.io/badge/%D0%B4%D0%B5%D0%BC%D0%BE-%D0%B2_%D0%B1%D1%80%D0%B0%D1%83%D0%B7%D0%B5%D1%80%D0%B5-0F172A?style=for-the-badge"></a>
  <a href="https://konkovdv.github.io/Provero/pitch.html"><img alt="Презентация, 11 слайдов" src="https://img.shields.io/badge/%D0%BF%D1%80%D0%B5%D0%B7%D0%B5%D0%BD%D1%82%D0%B0%D1%86%D0%B8%D1%8F-11_%D1%81%D0%BB%D0%B0%D0%B9%D0%B4%D0%BE%D0%B2-2563EB?style=for-the-badge"></a>
  <a href="examples/sample_shadow_audit_report.md"><img alt="Образец отчёта" src="https://img.shields.io/badge/%D0%BE%D0%B1%D1%80%D0%B0%D0%B7%D0%B5%D1%86-%D0%BE%D1%82%D1%87%D1%91%D1%82%D0%B0-B45309?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml"><img alt="CI" src="https://github.com/KonkovDV/Provero/actions/workflows/docs-audit.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/pages.yml"><img alt="Pages" src="https://github.com/KonkovDV/Provero/actions/workflows/pages.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/KonkovDV/Provero/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml"><img alt="Secret Scan" src="https://github.com/KonkovDV/Provero/actions/workflows/secret-scan.yml/badge.svg?branch=main"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/KonkovDV/Provero"><img alt="OpenSSF Scorecard" src="https://api.scorecard.dev/projects/github.com/KonkovDV/Provero/badge"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Без внешних библиотек" src="https://img.shields.io/badge/%D0%B2%D0%BD%D0%B5%D1%88%D0%BD%D0%B8%D1%85_%D0%B1%D0%B8%D0%B1%D0%BB%D0%B8%D0%BE%D1%82%D0%B5%D0%BA-0-059669">
  <a href="LICENSE"><img alt="Лицензия для оценки" src="https://img.shields.io/badge/%D0%BB%D0%B8%D1%86%D0%B5%D0%BD%D0%B7%D0%B8%D1%8F-%D0%B4%D0%BB%D1%8F_%D0%BE%D1%86%D0%B5%D0%BD%D0%BA%D0%B8-334155"></a>
</p>

<p align="center">
  <a href="README.en.md">English</a> ·
  <a href="academy/README.md">Материалы для Академии инноваторов</a> ·
  <a href="LIMITS.md">Границы версии</a> ·
  <a href="CLAIMS_REGISTRY.md">Реестр утверждений</a> ·
  <a href="SECURITY.md">Безопасность</a> ·
  <a href="CHANGELOG.md">История изменений</a>
</p>

# Проверо.Строй

**Проверка актов КС-2 до оплаты в 1С.** Программа сверяет акт подрядчика со сметой и с уже оплаченными объёмами и показывает в рублях, где завышены объём или цена, подменён материал или ошибка в арифметике. Работает у заказчика без интернета, на стандартном Python без внешних библиотек. Суммы считает программа по правилам, без нейросети.

> [!NOTE]
> Версия 0.1, MVP. На настоящих архивах заказчиков программу ещё не проверяли, клиентов и выручки пока нет. Что программа умеет и чего не умеет, описано ниже и в [LIMITS.md](LIMITS.md). Если какой-то документ расходится с LIMITS.md, верен LIMITS.md.

<p align="center">
  <a href="https://konkovdv.github.io/Provero/report.html"><img src="docs/assets/demo-report.png" alt="Отчёт «Проверо.Строй» по демо-акту: предъявлено 4 598 333,70 ₽, доказанная переплата 1 365 000,00 ₽, риск подмены материала 485 000,06 ₽, решение — оплату остановить" width="760"></a>
</p>
<p align="center"><sub>Отчёт для финансового директора по демо-акту. Данные модельные, отчёт собран кодом этой версии.</sub></p>

## Задача

Застройщик или технический заказчик каждый месяц платит подрядчикам по актам КС-2. Акт сверяют со сметой вручную, в Excel: десятки строк, разные единицы (м³ и 100 м³, т и кг), объёмы прошлых месяцев, сторно. У застройщика АПРИ на проверку одного акта уходило 40–60 минут. С 2026 года работы облагаются НДС 22 %, а многие сметы посчитаны ещё с 20 %.

Ошибиться можно в обе стороны. Пропущенное завышение оплачивают: Счётная палата в 2025 году нашла в дорожных контрактах трёх регионов нарушений на 7,1 млрд ₽, среди них завышенные объёмы и оплату невыполненных работ. Вернуть деньги после подписания акта можно только претензией или через суд. Остановленный по ошибке честный акт задерживает деньги подрядчику и саму стройку. Поэтому мало сказать «нашли расхождение»: к каждой находке нужен расчёт, который финансовый директор или сметчик проверит сам.

## Что делает программа

| Шаг | Что происходит |
| --- | --- |
| Читает | смету в XML по схемам Минстроя (ресурсно-индексный и базисно-индексный методы) или из «Гранд-Сметы», в UTF-8 или windows-1251; акты КС-2 в Excel (`.xlsx`) или CSV из 1С, в том числе по унифицированной форме: номер и дата акта из шапки, разделы, строка НДС; журнал КС-6а в Excel, CSV или JSON |
| Сверяет | накопленный объём с лимитом сметы, марку материала (из графы или из наименования работы), цену после пересчёта единиц, арифметику строк и итогов, НДС по ставке на дату акта, повторные номера актов, сторно |
| Разделяет | доказанную переплату (видно по документам) и риск, который проверяют на объекте, например подмену марки материала |
| Объясняет | каждую находку: сумма в рублях и пояснение на русском |
| Отдаёт | отчёт для финансового директора и протокол для 1С с подписью HMAC: если протокол изменить по дороге, подпись не сойдётся |
| Записывает | каждый вывод в журнал проверок на дереве Меркла (RFC 6962), если задан файл журнала (`--ledger-file`): подменённую запись видно по корню дерева |

## Что уже работает

Все числа ниже собираются в [evidence.json](evidence.json) и сверяются с текстами в CI (`python scripts/build_evidence.py --verify`). Источник и команда для каждого — в [реестре утверждений](CLAIMS_REGISTRY.md).

| Результат | Значение | Что это значит |
| --- | --- | --- |
| Автотесты | 151 автотест | проходят при каждом изменении на Python 3.11–3.13, на Windows и в Docker без сети |
| Тест-стенд | 600 синтетических пакетов сверки КС-2 | ни один из 406 пакетов с ошибкой не пропущен к оплате, ни один из 194 чистых не остановлен. Пакеты сгенерированы, реальных архивов программа ещё не видела |
| Атаки через данные подрядчика | 200 из 200 заблокированы | текст из файла подрядчика не меняет правила проверки; 50 из этих атак не поймал бы ни один фильтр по шаблонам слов |
| Подделка журнала | 50 из 50 найдены | правку записи администратором базы видно по корню дерева |
| Время проверки пакета | 95 % пакетов быстрее 0,21 мс | на тест-стенде; реальные акты крупнее, и проверка будет дольше |
| Внешние библиотеки | 0 | только стандартная библиотека Python 3.11+, меньше того, что должна проверить служба безопасности |

Подробный отчёт стенда — [reliability_lab/reports/BENCHMARK_REPORT.md](reliability_lab/reports/BENCHMARK_REPORT.md).

## Как попробовать

**1. В браузере, ничего не устанавливая.** [Демо](https://konkovdv.github.io/Provero/demo.html) проверяет демонстрационный акт или ваши обезличенные XML и CSV, в том числе акт по форме КС-2 из 1С. Файлы не покидают компьютер: расчёт идёт в браузере.

**2. На своём компьютере.** Нужен Python 3.11 или новее.

```bash
git clone https://github.com/KonkovDV/Provero.git
cd Provero
python -m pip install -e .
PROVERO_SIGNING_KEY=demo-key provero audit \
  --gge examples/moscow_minstroy_rim_301.gge.xml \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json \
  --ledger-file journal.jsonl \
  --format 1c-json --out protocol_1c.json --report-md report.md
```

Код выхода 0 означает «можно платить», 2 — «оплату остановить», в том числе когда XML сметы или акта повреждён. Код 1 значит, что не прочитан файл Excel, CSV или JSON; сообщение об этом выводится на русском. В `report.md` будет такой итог:

```text
| Подтверждённая переплата: объём, цена, арифметика | **1 365 000,00 ₽** |
| Риск подмены материала, нужен акт технадзора | **485 000,06 ₽** |
| Остановлено до устранения расхождений | **1 850 000,06 ₽** |
```

Акт по унифицированной форме КС-2, как его печатает 1С, проверяется так же: `provero audit --gge examples/grand_smeta_export.xml --ks2 examples/ks2_unified_form.csv`. Номер и дату акта программа берёт из шапки, НДС сверяет по ставке на дату акта.

Проверить, что протокол не меняли после проверки, можно отдельной командой: `provero verify-protocol --protocol protocol_1c.json`. Ей нужен только сам протокол, а не ядро программы.

<details>
<summary><b>3. В Docker без сети, как у заказчика</b></summary>

```bash
docker build -t provero:local .
docker run --rm --read-only --network none provero:local audit \
  --gge examples/moscow_minstroy_rim_301.gge.xml \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json --format 1c-json
```

Контейнер работает от непривилегированного пользователя, с файловой системой только для чтения и без сети. Обезличить свой архив перед проверкой: `provero anonymize --gge смета.xml --ks2 акт.xlsx --out-dir обезличено`. Названия, ИНН, телефоны и номера актов заменяются кодами, таблица замен не сохраняется.

</details>

## Чего программа не делает

- Не читает сканы: нужны XML, Excel или CSV. Распознавание сканов запланировано на версию 0.2.
- Не читает файлы Excel 97–2003 (`.xls`): их нужно пересохранить в `.xlsx`. Не читает сметы в формате Мосгосэкспертизы (`.MGE`) и полный бланк журнала КС-6а с помесячными графами.
- Не сопоставляет строку акта без шифра расценки: если вместо шифра стоит «--», программа говорит об этом и останавливает оплату по строке.
- Не проверяет, выполнены ли работы на самом деле и нет ли скрытых дефектов. Это работа строительного контроля на объекте.
- Не проверяет саму смету: программа сверяет акт с утверждённой сметой и считает её верной.
- Не ставит расширение в 1С: протокол загружается в 1С файлом. Расширение — в версии 0.2, пример приёма протокола — в [integrations/1c](integrations/1c/README.md).
- Не заменяет решение человека: финансовый директор видит расчёт и решает сам. Платёж выше лимита протокол помечает как требующий подписи контролёра; выполнит ли 1С этот запрет, зависит от её настройки.

Полный список — в [LIMITS.md](LIMITS.md), модель угроз — в [SECURITY.md](SECURITY.md).

## Как устроено

| Модуль | Что делает |
| --- | --- |
| [gge_parser.py](provero/gge_parser.py) | читает сметы и акты, сверяет строки, считает переплату |
| [tabular_io.py](provero/tabular_io.py) | читает Excel и CSV из 1С, защищён от файлов-ловушек (zip-бомб) |
| [unit_normalizer.py](provero/unit_normalizer.py) | пересчитывает единицы: 100 м³ и м³, т и кг, 1000 шт. и шт. |
| [kernel.py](provero/kernel.py) | собирает вердикт и применяет лимит, выше которого нужна подпись контролёра |
| [onec_bridge.py](provero/onec_bridge.py) | пишет протокол для 1С и подписывает его HMAC-SHA256 |
| [notary.py](provero/notary.py) | независимо проверяет протокол и доказательство записи в журнале |
| [evidence_ledger.py](provero/evidence_ledger.py) | журнал проверок на дереве Меркла по RFC 6962 и RFC 9162 |
| [anonymizer.py](provero/anonymizer.py) | обезличивает архив у заказчика так, что находки не меняются |
| [report_generator.py](provero/report_generator.py) | отчёт для финансового директора в Markdown и HTML |
| [camel_guard.py](provero/camel_guard.py) | запрещает данным из файла подрядчика менять реквизиты и одобрять платежи; задел для будущего распознавания сканов |

Остальные модули: [cli.py](provero/cli.py) — командная строка, [messages_ru.py](provero/messages_ru.py) — пояснения на русском, [wdl.py](provero/wdl.py) — описание правила проверки, [strict_json.py](provero/strict_json.py) — строгий разбор JSON, [mandat_engine.py](provero/mandat_engine.py) — проверка полномочий подписанта. Последний модуль не входит в заявку и в продукт версии 0.1: это задел на будущее.

Формат протокола для 1С описан схемой [schemas/1c_protocol.schema.json](schemas/1c_protocol.schema.json), и тесты сверяют с ней настоящий вывод программы.

## Для жюри и экспертов

- [academy/](academy/README.md) — презентация, текст выступления и тексты анкеты для 11-го потока Академии инноваторов.
- [docs/JURY.md](docs/JURY.md) — каждый критерий отбора: что сделано и как это проверить.
- [docs/QUESTIONS.md](docs/QUESTIONS.md) — трудные вопросы жюри, финансового директора, службы безопасности и юриста.
- [docs/field_runs.md](docs/field_runs.md) — прогоны на открытых настоящих файлах: что программа прочитала, что исправлено, чего пока нет.
- [docs/pilot_security_brief.md](docs/pilot_security_brief.md) и [docs/field_pilot_runbook.md](docs/field_pilot_runbook.md) — что нужно для пилота и как он проходит по шагам.

## Пилот

Пилот начинается с аудита архива одного завершённого объекта за 48 часов. Заказчик обезличивает смету и акты на своём компьютере и передаёт нам копию, мы возвращаем отчёт, где каждое расхождение показано с суммой и обоснованием. Подключаться к 1С не нужно. Дальше программа ставится на сервер заказчика и без интернета проверяет текущие акты: данные никуда не уходят. Первые два аудита стоят 200 тыс. ₽, дальше 400–500 тыс. ₽, и сумма засчитывается в годовой контракт. Условия — на [странице пилота](https://konkovdv.github.io/Provero/pilot.html).

## Проверки перед изменением

```bash
make check        # ruff, mypy, bandit, автотесты, тест-стенд, сверка чисел, формулировки и стиль
make site-check   # сборка сайта и проверка в браузере на 8 ширинах экрана, в двух темах, с axe
```

Правила для тех, кто меняет код или тексты, — в [CONTRIBUTING.md](CONTRIBUTING.md) и [AGENTS.md](AGENTS.md).

## Лицензия и автор

Исходный код открыт для оценки и пилотов по лицензии [LicenseRef-Provero-Evaluation](LICENSE); это не открытая лицензия. Организации, ИНН и суммы в демо-данных вымышлены. Автор — Дмитрий Коньков, [github.com/KonkovDV](https://github.com/KonkovDV).

Черновики первых месяцев лежат в [archive/](archive/README.md). Это история проекта, на неё тексты не опираются.
