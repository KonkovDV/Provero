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
  <a href="https://konkovdv.github.io/Provero/pitch-1c.html"><img alt="Презентация для 1С" src="https://img.shields.io/badge/%D0%BF%D1%80%D0%B5%D0%B7%D0%B5%D0%BD%D1%82%D0%B0%D1%86%D0%B8%D1%8F-%D0%B4%D0%BB%D1%8F_1%D0%A1-B91C1C?style=for-the-badge"></a>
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
  <a href="academy/README.md">Академия инноваторов</a> ·
  <a href="academy/3-other-programs/1c-ai-challenge/README.md">«1С / AI StartUP Challenge»</a> ·
  <a href="LIMITS.md">Границы версии</a> ·
  <a href="CLAIMS_REGISTRY.md">Реестр утверждений</a> ·
  <a href="SECURITY.md">Безопасность</a> ·
  <a href="CHANGELOG.md">История изменений</a>
</p>

# Проверо.Строй

**Проверка актов КС-2 до оплаты в 1С.** Программа сверяет акт подрядчика со сметой и с уже оплаченными объёмами и показывает переплату в рублях: лишний объём, завышенную цену, другой материал, ошибки в арифметике. Работает у заказчика без интернета. Суммы считают правила; модель предлагает позицию сметы для строки без шифра, решает человек.

**Статус: версия 0.1, MVP.** Код проверяется при каждом изменении, попробовать программу можно прямо в браузере. Следующий шаг — аудит архива первого заказчика за 48 часов. Границы версии описаны в [LIMITS.md](LIMITS.md).

<p align="center">
  <a href="https://konkovdv.github.io/Provero/report.html"><img src="docs/assets/demo-report.png" alt="Отчёт «Проверо.Строй» по демо-акту: предъявлено 4 598 333,70 ₽, переплата по расчёту 1 365 000,00 ₽, резерв по марке материала 485 000,06 ₽, решение — оплату остановить" width="760"></a>
</p>
<p align="center"><sub>Отчёт для финансового директора по демо-акту. Данные модельные, отчёт — вывод программы.</sub></p>

## С чего начать

| Кто вы | Что прочитать | Что открыть |
| --- | --- | --- |
| Жюри Академии инноваторов | [материалы заявки](academy/README.md), [критерии и доказательства](docs/JURY.md) | [презентация](https://konkovdv.github.io/Provero/pitch.html) |
| Эксперт «1С / AI StartUP Challenge» | [заявка и сводка Положения](academy/3-other-programs/1c-ai-challenge/README.md), [как 1С принимает протокол](integrations/1c/README.md) | [презентация для 1С](https://konkovdv.github.io/Provero/pitch-1c.html) |
| Финансовый директор | [задача](#задача) и [трудные вопросы](docs/QUESTIONS.md) | [образец отчёта](https://konkovdv.github.io/Provero/report.html) |
| Сметчик | [каталог правил проверки](docs/RULES.md) | [проверка своих файлов](https://konkovdv.github.io/Provero/demo.html) прямо в браузере |
| Служба безопасности | [SECURITY.md](SECURITY.md), [справка для пилота](docs/pilot_security_brief.md) | [запуск в Docker без сети](#как-попробовать) |
| Юрист | [правовые вопросы пилота](docs/pilot_legal.md), [права на код](NOTICE.md) | [лицензия](LICENSE) |
| Разработчик | [как устроено](#как-устроено), [CONTRIBUTING.md](CONTRIBUTING.md) | `make check` |

## Задача

Застройщик или технический заказчик каждый месяц платит подрядчикам по актам КС-2. Акт сверяют со сметой вручную, в Excel: десятки строк, разные единицы (м³ и 100 м³, т и кг), объёмы прошлых месяцев, сторно. У застройщика АПРИ на проверку одного акта уходило 40–60 минут ([кейс Napoleon IT](https://napoleonit.ru/blog/case-apri)). С 2026 года работы облагаются НДС 22 %, а многие сметы посчитаны с 20 %.

Ошибиться можно в обе стороны. Пропущенное завышение оплачивают: Счётная палата в 2025 году нашла в дорожных контрактах трёх регионов нарушений на 7,1 млрд ₽, среди них завышенные объёмы и оплату невыполненных работ. Вернуть деньги после подписания акта можно только претензией или через суд. Остановленный по ошибке честный акт задерживает деньги подрядчику и саму стройку. Поэтому к каждой находке нужен расчёт, который финансовый директор или сметчик проверит сам.

## Что делает программа

| Шаг | Что происходит |
| --- | --- |
| Читает | смету в XML по схеме Минстроя: такой файл выгружают «ГРАНД-Смета» и другие сметные программы (проверено по официальной схеме версии 1.09); смету контракта и другие сметы таблицей, в Excel или CSV; акты КС-2 в Excel (`.xlsx`) или CSV из 1С, в том числе по унифицированной форме: номер и дата акта из шапки, разделы, строка НДС; журнал КС-6а таблицей или по официальному бланку с помесячными графами |
| Сверяет | накопленный объём с лимитом сметы, марку материала (из графы или из наименования работы), цену после пересчёта единиц (в том числе «100 м3 бетона» и «м3»), арифметику строк и итогов, НДС по ставке на дату акта, повторные номера актов, сторно. Строку без шифра программа сопоставляет по номеру позиции сметы |
| Разделяет | переплату по расчёту (видно по документам) и риск, который проверяют на объекте, например другую марку материала |
| Объясняет | каждую находку: сумма в рублях, пояснение на русском и номер правила из [каталога](docs/RULES.md) |
| Отдаёт | отчёт для финансового директора и протокол для 1С с контрольным кодом на ключе заказчика: изменённый по дороге протокол проверку не пройдёт |
| Записывает | каждый вывод в журнал проверок, где правку записи видно по контрольному числу, если его хранят отдельно |
| Выбирает, что измерить | прототип [«Проверо.Жребий»](docs/LOT.md): несколько позиций акта для обмера на объекте. Шансы подобраны так, что завышать подрядчику невыгодно, а подстроить выбор не может ни одна сторона |

## Что уже работает

Источник и команда для каждого числа — в [реестре утверждений](CLAIMS_REGISTRY.md); автоматические проверки сверяют числа в текстах с кодом при каждом изменении.

| Результат | Значение | Что это значит |
| --- | --- | --- |
| Тест-стенд | 600 синтетических пакетов сверки КС-2 | все 406 пакетов с ошибкой остановлены, все 194 чистых пропущены к оплате; на архиве заказчика программу проверит пилот |
| Атаки через данные подрядчика | 200 из 200 заблокированы | текст из файла подрядчика не меняет правила проверки, в том числе 50 попыток из пяти разных писем без подозрительных слов |
| Подделка журнала | 50 из 50 найдены | правку записи администратором базы видно по контрольному числу журнала |
| Автотесты | 954 автотеста | проходят при каждом изменении на Python 3.11–3.14, на Windows и в Docker без сети |
| Внешние библиотеки ядра | 0 | только стандартная библиотека Python: службе безопасности достаточно проверить код проекта |
| Astra Linux 1.8 | ядро и автотесты проходят | системный Python 3.11 из репозитория Astra, без сторонних пакетов; проверяется в CI ([`make astra-check`](scripts/astra_check.sh)) |
| Большие архивы | 12 актов по 1 000 строк против сметы на 5 000 позиций — меньше чем за секунду | ядро вместе с протоколом для 1С, на одном ядре процессора ([отчёт](reliability_lab/reports/SCALE_REPORT.md)) |
| Рост времени | пропорционален размеру пакета | пакет удваивается три раза, до 4 000 строк против 20 000 позиций; строка без шифра находит позицию по индексу, а не перебором сметы ([отчёт](reliability_lab/reports/SCALE_REPORT.md)) |
| Скорость без смены языка | те же находки, байт в байт | ускоренное ядро сверено с прежней версией на одних и тех же входах ([сверка](reliability_lab/reports/differential/9e73f60..0a1a2dc.md)); прототип на Rust быстрее, но вызов из 1С ускорил бы мало: основное время уходит на запуск Python ([расчёт по закону Амдала](reliability_lab/reports/SPEED_REPORT.md)) |
| Модуль ИИ | верная позиция среди трёх показанных у 155 строк из 155 | синтетические строки «своими словами», план замера записан до прогона, позицию подтверждает человек ([карточка модели](docs/MODEL_CARD.md), [отчёт замера](reliability_lab/reports/AI_MATCHING_REPORT.md)) |

Подробный отчёт стенда — [reliability_lab/reports/BENCHMARK_REPORT.md](reliability_lab/reports/BENCHMARK_REPORT.md).

## Как попробовать

**1. В браузере, ничего не устанавливая.** [Страница демо](https://konkovdv.github.io/Provero/demo.html) запускает саму программу из этого репозитория: Python работает внутри браузера. Можно проверить демонстрационный акт или свои файлы: смету в `.gge`, Excel или XML, акты и журнал в Excel, CSV и XML. До чтения файлов страница закрывает себе сеть, поэтому они остаются на вашем компьютере.

**2. На своём компьютере.** Нужен Python 3.11 или новее.

```bash
git clone https://github.com/KonkovDV/Provero.git
cd Provero
python -m pip install -e .
PROVERO_SIGNING_KEY=demo-key-for-examples-only-not-a-secret provero audit \
  --gge examples/demo_estimate.gge \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json \
  --ledger-file journal.jsonl \
  --format 1c-json --out protocol_1c.json --report-md report.md
```

Код выхода 0 означает «можно платить», 2 — «оплату остановить», в том числе когда XML сметы или акта повреждён. Код 1 значит, что не прочитан файл Excel, CSV или JSON; сообщение об этом выводится на русском. В `report.md` будет такой итог:

```text
| Предъявлено к оплате, без НДС | 4 598 333,70 ₽ |
| Из них подтверждают смета и журнал КС-6а, считая с резервом | 3 233 333,70 ₽ |
| Переплата по расчёту: объём, цена, арифметика | **1 365 000,00 ₽** |
| Резерв: марка материала не та, оценка до проверки на объекте | **485 000,06 ₽** |
| Остановлено до устранения расхождений | **1 850 000,06 ₽** |
```

Отдельный раздел отчёта называет то, что проверить не удалось: в этом примере в акте нет «Итого», а список уже принятых актов не передан.

Акт по унифицированной форме КС-2, как его печатает 1С, проверяется так же, в том числе по смете в формате Минстроя: `provero audit --gge examples/lsr_bim_1_09.gge --ks2 examples/ks2_unified_form.csv --vat-rate 20`. Номер и дату акта программа берёт из шапки, НДС сверяет по ставке на дату акта. В схеме Минстроя ставки НДС нет, поэтому её указывают ключом `--vat-rate`.

Госконтракт, где и смета, и акт, и журнал лежат в Excel, а шифров расценок нет вовсе: `provero audit --gge examples/contract_estimate.xlsx --ks2 examples/contract_ks2.xlsx --ks6a examples/contract_ks6a.xlsx --known-acts 1`. Ставку НДС программа берёт из самой сметы контракта.

Акт сошёлся, а построен ли объём? Программа выберет позиции, которые стоит измерить на объекте:

```bash
provero lot --gge examples/simple_estimate_sections.xml --ks2 examples/ks2_unified_form.csv \
  --no-prior-acts --loss-limit 1000000 --registered 18.12.2026 --out lot.json
provero draw --lot lot.json --rates examples/cbr_rates_2026-12-22.xml --out draw.json --report-html order.html
```

Первая команда запечатывает список с шансами, вторая бросает жребий по курсам Банка России, которые в день списка ещё не были известны. В `order.html` — задание на обмер. Как это устроено и почему завышать становится невыгодно — в [docs/LOT.md](docs/LOT.md).

Проверить, что протокол не меняли после проверки, можно отдельной командой: `provero verify-protocol --protocol protocol_1c.json`. Ей нужен только сам протокол, а не ядро программы.

<details>
<summary><b>3. В Docker без сети, как у заказчика</b></summary>

```bash
docker build -t provero:local .
docker run --rm --read-only --network none provero:local audit \
  --gge examples/demo_estimate.gge \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json --format 1c-json
```

Контейнер работает от непривилегированного пользователя, с файловой системой только для чтения и без сети. Обезличить свой архив перед проверкой: `provero anonymize --gge смета.xml --ks2 акт.xlsx --out-dir обезличено`. Названия, ИНН, телефоны и номера актов заменяются кодами, таблица замен не сохраняется.

</details>

## Границы версии 0.1

- **Форматы.** Программа читает сметы в XML, акты и журнал КС-6а в `.xlsx` и CSV; что она берёт из каждого файла — в [описании форматов](docs/FORMATS.md). Файлы Excel 97–2003 (`.xls`) пересохраняют в `.xlsx`. Распознавание сканов — в следующей версии.
- **Схемы Минстроя.** Разбор проверен по официальной схеме версии 1.09. Нужна смета с текущей стоимостью по каждой позиции: цену программа берёт из сметы, а не собирает сама. Сметы в формате Мосгосэкспертизы (`.MGE`) подключим, когда схема будет опубликована.
- **Строка без шифра.** Если вместо шифра стоит «--», программа останавливает оплату по строке. Позицию для неё предлагает экспериментальный модуль ИИ, и строку проверяют правила после подтверждения человека: [карточка модели](docs/MODEL_CARD.md), [отчёт замера](reliability_lab/reports/AI_MATCHING_REPORT.md).
- **Документы и объект.** Программа сверяет документы с утверждённой сметой. Объём и скрытые работы на объекте подтверждает строительный контроль, саму смету — экспертиза. Какие позиции инженеру измерить, выбирает [«Проверо.Жребий»](docs/LOT.md).
- **1С.** Протокол загружается в 1С файлом, а [модуль на языке 1С](integrations/1c/README.md) разрешает оплату только акта из протокола с той же суммой. Расширение для 1С — в следующей версии.
- **Решение.** Решение об оплате принимает человек: финансовый директор видит расчёт, платёж выше лимита протокол помечает как требующий подписи контролёра.

Все границы — в [LIMITS.md](LIMITS.md), модель угроз — в [SECURITY.md](SECURITY.md).

## Как устроено

| Модуль | Что делает |
| --- | --- |
| [estimate.py](provero/estimate.py), [estimate_table.py](provero/estimate_table.py), [act.py](provero/act.py) | читают смету по схеме Минстроя, таблицей и в простом XML, строки и итоги акта |
| [linking.py](provero/linking.py), [journal.py](provero/journal.py) | находят позицию сметы для строки акта и объём, уже принятый по ней по КС-6а |
| [rules.py](provero/rules.py) | правила R-01…R-21, каждое отдельной функцией: числа на входе, расхождение на выходе |
| [audit.py](provero/audit.py), [order.py](provero/order.py) | один проход по актам: накопленные объёмы, суммы актов, переплата; очередь актов — по датам, а не по порядку файлов |
| [figures.py](provero/figures.py), [keys.py](provero/keys.py), [grades.py](provero/grades.py) | точные числа и допуски; когда два написания шифра, номера или марки — одно и то же |
| [tabular_io.py](provero/tabular_io.py), [spreadsheet.py](provero/spreadsheet.py) | читают Excel и CSV из 1С, защищены от файлов-ловушек (zip-бомб) |
| [table_layout.py](provero/table_layout.py), [act_table.py](provero/act_table.py), [journal_table.py](provero/journal_table.py) | понимают таблицы КС-2 и КС-6а: заголовки, итоги, разделы, подписи |
| [unit_normalizer.py](provero/unit_normalizer.py) | пересчитывает единицы: 100 м³ и м³, т и кг, 1000 шт. и шт. |
| [kernel.py](provero/kernel.py) | собирает вердикт и применяет лимит, выше которого нужна подпись контролёра |
| [onec_bridge.py](provero/onec_bridge.py) | пишет протокол для 1С и подписывает его HMAC-SHA256 |
| [lot.py](provero/lot.py), [lot_page.py](provero/lot_page.py) | «Проверо.Жребий»: список позиций с шансами, жребий по курсам Банка России, задание на обмер |
| [notary.py](provero/notary.py) | независимо проверяет протокол, жребий и доказательство записи в журнале |
| [evidence_ledger.py](provero/evidence_ledger.py) | журнал проверок на дереве Меркла по RFC 6962 и RFC 9162 |
| [anonymizer.py](provero/anonymizer.py), [masking.py](provero/masking.py), [price_scale.py](provero/price_scale.py) | обезличивают архив у заказчика так, что находки не меняются, и проверяют это до записи копии |
| [report_generator.py](provero/report_generator.py) | отчёт для финансового директора в Markdown и HTML |
| [camel_guard.py](provero/camel_guard.py) | запрещает данным из файла подрядчика менять реквизиты и одобрять платежи; готов к распознаванию сканов |

Остальные модули: [cli.py](provero/cli.py) — командная строка, [messages_ru.py](provero/messages_ru.py) — пояснения на русском, [wdl.py](provero/wdl.py) — описание правила проверки, [strict_json.py](provero/strict_json.py) и [strict_xml.py](provero/strict_xml.py) — строгий разбор JSON и XML, [gge_parser.py](provero/gge_parser.py) — всё ядро проверки под одним именем. Модуль [provero_ai](provero_ai/) — экспериментальная подсказка позиции сметы для строки без шифра.

Формат протокола для 1С описан схемой [schemas/1c_protocol.schema.json](schemas/1c_protocol.schema.json), и тесты сверяют с ней настоящий вывод программы.

## Пилот

Пилот начинается с аудита архива одного завершённого объекта за 48 часов. Заказчик обезличивает смету и акты на своём компьютере и передаёт нам копию, мы возвращаем отчёт, где каждое расхождение показано с суммой и обоснованием. Подключаться к 1С не нужно. Дальше программа ставится на сервер заказчика и без интернета проверяет текущие акты: данные никуда не уходят. Первые два аудита стоят 200 тыс. ₽, дальше 400–500 тыс. ₽, и сумма засчитывается в годовой контракт. Условия — на [странице пилота](https://konkovdv.github.io/Provero/pilot.html).

## Трудные вопросы

**Почему суммы считает не нейросеть?** Деньги должны совпадать при каждом прогоне и пересчитываться вручную. Правила дают на тех же файлах тот же ответ, а модель работает там, где у строки нет шифра: предлагает позицию сметы, и её подтверждает человек.

**Чем это лучше Excel и сметчика?** Программа проверяет каждую строку каждого акта с учётом всех прошлых актов и прикладывает расчёт к каждой находке. Сметчик смотрит только расхождения.

**Данные уйдут наружу?** Программа работает на сервере заказчика без сети. Для аудита архив обезличивают у заказчика, таблица замен нигде не сохраняется.

**Что получает 1С?** Протокол с контрольным кодом, привязанный к смете и к каждому акту. Модуль на языке 1С разрешает оплату только акта из протокола с той же суммой.

Все вопросы жюри, финансового директора, службы безопасности и юриста — в [docs/QUESTIONS.md](docs/QUESTIONS.md).

## Команда

<table>
<tr>
<td width="50%" valign="top"><img src="site/assets/team/dmitrij-konkov.webp" alt="Дмитрий Коньков" width="96" align="left"><p><b>Дмитрий Коньков</b></p><p>Руководитель проекта, архитектор. Спроектировал и написал «Проверо.Строй»: ядро, правила, тесты, протокол для 1С. Капитан команды AeroBIM.</p></td>
<td width="50%" valign="top"><img src="site/assets/team/elena-konkova.webp" alt="Елена Конькова" width="96" align="left"><p><b>Елена Конькова</b></p><p>Системный инженер. Требования и риски, методика измерений, испытания и приёмка. МГТУ им. Н. Э. Баумана.</p></td>
</tr>
</table>

Вместе — команды AeroBIM и [Kontur](https://github.com/KonkovDV/Kontur): задача Мосгосстройнадзора на хакатоне «Лидеры цифровой трансформации» 2026 года. ИИ-решения команды в публичных репозиториях — [Kontur](https://github.com/KonkovDV/Kontur), [Poruchenie](https://github.com/KonkovDV/Poruchenie), [Svod](https://github.com/KonkovDV/Svod), [Mandat](https://github.com/KonkovDV/Mandat): модель читает или предлагает, решение и деньги остаются за правилами и человеком. Портфель — [29 разработок для девяти отраслей](https://konkovdv.github.io/demo/).

## Контакты

Дмитрий Коньков, руководитель проекта: [konkov-dmitrij@yandex.ru](mailto:konkov-dmitrij@yandex.ru), +7 915 452-88-64, [github.com/KonkovDV](https://github.com/KonkovDV). Команда работает в Москве.

## Документы

- [academy/](academy/README.md) — заявка в 11-й поток Академии инноваторов: презентация, текст выступления, тексты анкеты.
- [academy/3-other-programs/1c-ai-challenge](academy/3-other-programs/1c-ai-challenge/README.md) — заявка в «1С / AI StartUP Challenge»: презентация, ответы для формы, сводка Положения.
- [docs/JURY.md](docs/JURY.md) — критерии отбора: что сделано и как это проверить.
- [docs/QUESTIONS.md](docs/QUESTIONS.md) — трудные вопросы и ответы.
- [docs/RULES.md](docs/RULES.md) — каталог правил проверки, [docs/FORMAL_MODEL.md](docs/FORMAL_MODEL.md) — те же правила формулами и доказательства того, что обещает «можно платить».
- [docs/FORMATS.md](docs/FORMATS.md) — что программа берёт из сметы, акта и журнала.
- [docs/LOT.md](docs/LOT.md) — «Проверо.Жребий», прототип: какие позиции измерить на объекте, чтобы завышать стало невыгодно.
- [docs/field_runs.md](docs/field_runs.md) — прогоны на открытых настоящих файлах.
- [docs/pilot_security_brief.md](docs/pilot_security_brief.md) и [docs/field_pilot_runbook.md](docs/field_pilot_runbook.md) — пилот: требования и порядок работ.
- [CHANGELOG.md](CHANGELOG.md) — история изменений, [CONTRIBUTING.md](CONTRIBUTING.md) — правила для всех, кто меняет код или тексты.

## Права

Исходный код опубликован для оценки по лицензии [LicenseRef-Provero-Evaluation](LICENSE); в работе, в том числе на пилоте, программу используют по письменному договору с автором. Код написал Дмитрий Коньков, права на него — у автора ([NOTICE.md](NOTICE.md)). Публичный репозиторий открыт 18 декабря 2026 года; ядро собрано из проверенных приёмов проектов автора, источники с коммитами перечислены в NOTICE.md. «1С», «ГРАНД-Смета» и названия других программ — обозначения их правообладателей; «Проверо.Строй» с ними не связано. Организации, ИНН и суммы в демо-данных вымышлены.

Черновики первых месяцев хранятся в [archive/](archive/README.md) как история проекта.
