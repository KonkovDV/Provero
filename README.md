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

**Проверяет акт КС-2 до оплаты в 1С и показывает, сколько в нём лишнего.** Программа сверяет каждую строку акта со сметой и журналом КС-6а и находит бетон сверх сметы, арматуру другой марки, завышенную цену, ошибку в итоге. У каждой находки есть сумма в рублях и расчёт. А какие работы измерить на объекте, выбирает [жребий](docs/LOT.md), который никто не может подстроить. Программа стоит у заказчика и работает без интернета.

**MVP работает:** откройте [демо в браузере](https://konkovdv.github.io/Provero/demo.html) и проверьте акт сами, а потом [попробуйте его завысить](https://konkovdv.github.io/Provero/lot.html). Весной 2027 года проводим первые платные аудиты архивов, по 48 часов на объект.

<p align="center">
  <a href="https://konkovdv.github.io/Provero/report.html"><img src="docs/assets/demo-report.png" alt="Отчёт «Проверо.Строй» по демо-акту: предъявлено 4 598 333,70 ₽, переплата по расчёту 1 365 000,00 ₽, резерв по марке материала 485 000,06 ₽, решение — оплату остановить" width="760"></a>
</p>
<p align="center"><sub>Отчёт для финансового директора по демо-акту. Данные модельные, отчёт — вывод программы.</sub></p>

## С чего начать

| Кто вы | Что прочитать | Что открыть |
| --- | --- | --- |
| Жюри Академии инноваторов | [материалы заявки](academy/README.md), [критерии и доказательства](docs/JURY.md) | [презентация](https://konkovdv.github.io/Provero/pitch.html) |
| Эксперт «1С / AI StartUP Challenge» | [требования и ответы](academy/3-other-programs/1c-ai-challenge/README.md), [как 1С принимает протокол](integrations/1c/README.md) | [презентация для 1С](https://konkovdv.github.io/Provero/pitch-1c.html) |
| Финансовый директор | [задача](#задача) и [трудные вопросы](docs/QUESTIONS.md) | [образец отчёта](https://konkovdv.github.io/Provero/report.html) |
| Сметчик | [каталог правил проверки](docs/RULES.md) | [проверка своих файлов](https://konkovdv.github.io/Provero/demo.html) прямо в браузере |
| Служба безопасности | [SECURITY.md](SECURITY.md), [справка для пилота](docs/pilot_security_brief.md) | [запуск в Docker без сети](#как-попробовать) |
| Юрист | [правовые вопросы пилота](docs/pilot_legal.md), [права на код](NOTICE.md) | [лицензия](LICENSE) |
| Разработчик | [как устроено](#как-устроено), [CONTRIBUTING.md](CONTRIBUTING.md) | `make check` |

## Задача

Застройщик каждый месяц платит подрядчикам по актам КС-2. Акт сверяют со сметой вручную, в Excel: десятки строк, разные единицы, объёмы прошлых месяцев, сторно. У застройщика АПРИ на один акт уходило 40–60 минут ([кейс Napoleon IT](https://napoleonit.ru/blog/case-apri)). Что проглядели, то оплатили: Счётная палата в 2025 году нашла в дорожных контрактах трёх регионов нарушений на 7,1 млрд ₽, среди них завышенные объёмы и оплата невыполненных работ. Когда акт подписан, деньги возвращают претензией или через суд.

ИИ поднял ставки. Правдоподобный акт и фотографию работ он теперь делает за минуту: в опросе Уральского федерального университета люди приняли за настоящие 50,6 % снимков стройки, которые создал ИИ. Поэтому «Проверо.Строй» проверяет дважды. Документы сверяет по каждой строке, а объём на объекте — выборочным обмером, который нельзя предсказать.

## Что делает программа

| Шаг | Что происходит |
| --- | --- |
| Читает | Смету в XML по схеме Минстроя, как её выгружают «ГРАНД-Смета» и другие сметные программы, или таблицей в Excel и CSV. Акт КС-2 и журнал КС-6а из 1С: своей таблицей или по официальным формам |
| Сверяет | Накопленный объём с лимитом сметы, цену после пересчёта единиц, марку материала, арифметику строк и итогов, НДС на дату акта, повторный номер, сторно |
| Разделяет | Переплату, которую видно по документам, и то, что надо посмотреть на объекте, например марку арматуры |
| Объясняет | Каждую находку: сумма, расчёт и номер правила из [каталога](docs/RULES.md) |
| Отвечает 1С | Протоколом «платить» или «остановить» с контрольным кодом на ключе заказчика: исправленный по дороге протокол проверку не пройдёт |
| Записывает | Каждый вывод в журнал проверок. Контрольное число журнала хранится отдельно, и любая правка видна |
| Бросает жребий | [«Проверо.Жребий»](docs/LOT.md) выбирает несколько позиций для обмера. Чем дороже позиция, тем выше её шанс, а выбор делают курсы Банка России, установленные уже после закрытия списка. Завышать подрядчику становится невыгодно |

## Что уже работает

Каждое число можно повторить: команда или источник — в [реестре утверждений](CLAIMS_REGISTRY.md).

| Результат | Значение | Что это значит |
| --- | --- | --- |
| Тест-стенд | 600 синтетических пакетов сверки КС-2 | все 406 пакетов с ошибками остановлены, все 194 чистых пропущены к оплате; следующими идут архивы заказчиков |
| Жребий для обмеров | лучший план завышения приносит подрядчику в среднем 0 ₽ | учебный акт на 4,3 млн ₽, штраф 1 млн ₽; если измерять две самые дорогие позиции, тот же подрядчик выигрывает 1,6 млн ₽. Доказано теоремами 11–13 ([расчёт](docs/LOT.md), [сыграйте за подрядчика](https://konkovdv.github.io/Provero/lot.html)) |
| Атаки через данные подрядчика | 200 из 200 отбиты | текст из файла подрядчика правил проверки не меняет |
| Подделка журнала | 50 из 50 найдены | правку, которую внёс даже администратор базы, видно по контрольному числу |
| Автотесты | 1135 автотестов | проходят при каждом изменении на Python 3.11–3.14, на Windows и в Docker без сети |
| Внешние библиотеки ядра | 0 | хватает стандартной библиотеки Python: служба безопасности прочитает весь код целиком |
| Astra Linux 1.8 | ядро и автотесты проходят | системный Python 3.11 из репозитория Astra ([`make astra-check`](scripts/astra_check.sh)) |
| Большие архивы | 12 актов по 1 000 строк против сметы на 5 000 позиций — меньше чем за секунду | ядро вместе с протоколом для 1С, на одном ядре процессора ([отчёт](reliability_lab/reports/SCALE_REPORT.md)) |
| Рост времени | вдвое больше строк — вдвое дольше | измерено до 4 000 строк против 20 000 позиций ([отчёт](reliability_lab/reports/SCALE_REPORT.md)) |
| Модуль ИИ | нужная позиция сметы среди трёх показанных у 155 строк из 155 | синтетические строки «своими словами», план замера записан до прогона, выбирает человек ([карточка модели](docs/MODEL_CARD.md), [отчёт замера](reliability_lab/reports/AI_MATCHING_REPORT.md)) |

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

Отдельный раздел отчёта подсказывает, что добавить для полной проверки: в этом примере — строку «Итого» в акт и список уже принятых актов.

Акт по унифицированной форме КС-2, как его печатает 1С, проверяется так же, в том числе по смете в формате Минстроя: `provero audit --gge examples/lsr_bim_1_09.gge --ks2 examples/ks2_unified_form.csv --vat-rate 20`. Номер и дату акта программа берёт из шапки, НДС сверяет по ставке на дату акта. Схема Минстроя ставку НДС не хранит, поэтому её указывают ключом `--vat-rate`.

Госконтракт, где смета, акт и журнал лежат в Excel, а строки названы номером и наименованием, без шифров: `provero audit --gge examples/contract_estimate.xlsx --ks2 examples/contract_ks2.xlsx --ks6a examples/contract_ks6a.xlsx --known-acts 1`. Ставку НДС программа берёт из самой сметы контракта.

Акт сошёлся, а построен ли объём? Программа выберет позиции, которые стоит измерить на объекте:

```bash
provero lot --gge examples/simple_estimate_sections.xml --ks2 examples/ks2_unified_form.csv \
  --no-prior-acts --loss-limit 1000000 --registered 18.12.2026 --out lot.json
provero draw --lot lot.json --rates examples/cbr_rates_2026-12-22.xml --out draw.json --report-html order.html
```

Первая команда запечатывает список с шансами, вторая бросает жребий по курсам Банка России, которые в день списка ещё не были известны. В `order.html` — задание на обмер. Как это устроено и почему завышать становится невыгодно — в [docs/LOT.md](docs/LOT.md).

Убедиться, что протокол дошёл без правок, помогает отдельная команда: `provero verify-protocol --protocol protocol_1c.json`. Ей хватает самого протокола.

<details>
<summary><b>3. В Docker без сети, как у заказчика</b></summary>

```bash
docker build -t provero:local .
docker run --rm --read-only --network none provero:local audit \
  --gge examples/demo_estimate.gge \
  --ks2 examples/ks2_07_overpayment.xml \
  --ks6a examples/ks6a_prior.json --format 1c-json
```

Контейнер работает от непривилегированного пользователя, с файловой системой только для чтения и без сети. Обезличить свой архив перед проверкой: `provero anonymize --gge смета.xml --ks2 акт.xlsx --out-dir обезличено`. Названия, ИНН, телефоны и номера актов заменяются кодами, таблица замен не сохраняется. С ключами `--price-scale 0.87 --shift-days 40` в копии другие цены и даты, а находки те же.

</details>

## Что внутри версии 0.1 и что дальше

- **Файлы.** Сейчас: сметы в XML по схеме Минстроя (проверено по официальной схеме 1.09) и таблицей, акты и журнал в `.xlsx` и CSV. Что программа берёт из каждого — в [описании форматов](docs/FORMATS.md). Во второй половине 2027 года добавляем чтение сканов.
- **Строка без шифра.** Модуль ИИ показывает три ближайшие позиции сметы, человек выбирает, дальше строку проверяют правила. До выбора оплата по ней стоит.
- **Документы и объект.** Документы сверяет программа, объём на объекте подтверждает инженер строительного контроля, и жребий говорит ему, с чего начать. Первый обмер по жребию проводим в пилоте.
- **1С.** [Модуль на языке 1С](integrations/1c/README.md) пропускает к оплате только акт из протокола и только на ту же сумму. Расширение для 1С:ERP УСО 2 собираем во второй половине 2027 года.
- **Решение.** Об оплате решает человек. Платёж выше лимита ждёт подписи контролёра.

Гарантии и границы версии — в [LIMITS.md](LIMITS.md), модель угроз — в [SECURITY.md](SECURITY.md).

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

Начинаем с архива одного завершённого объекта. Заказчик сам обезличивает смету и акты и передаёт нам копию. Через 48 часов он читает отчёт: где переплатил, сколько и почему. 1С при этом трогать не нужно. Дальше программа встаёт на его сервер и проверяет текущие акты, а документы остаются у него. Первые два аудита стоят 200 тыс. ₽, следующие 400–500 тыс. ₽, и эту сумму мы засчитываем в годовой контракт. Условия — на [странице пилота](https://konkovdv.github.io/Provero/pilot.html).

## Трудные вопросы

**Почему суммы считают правила, а ИИ только подсказывает?** Спор о деньгах решает расчёт, который можно повторить. Правила на тех же файлах всегда дают тот же ответ. ИИ работает там, где важен смысл слов: находит в смете работу, которую подрядчик назвал по-своему.

**Чем это лучше Excel и сметчика?** Программа помнит все прошлые акты и проверяет каждую строку за доли секунды. Сметчик получает готовый расчёт и разбирает только расхождения.

**Подрядчик предъявил работу, которую не сделал. Документы сошлись. Что тогда?** Тогда решает [жребий](docs/LOT.md). Из акта в 500 строк он выбирает 4–5, инженер их измеряет, и рисковать подрядчику невыгодно.

**Куда уходят данные?** Остаются у заказчика: программа работает на его сервере без сети. Для аудита он обезличивает архив сам.

Все вопросы жюри, финансового директора, службы безопасности и юриста — в [docs/QUESTIONS.md](docs/QUESTIONS.md).

## Команда

<table>
<tr>
<td width="50%" valign="top"><img src="site/assets/team/dmitrij-konkov.webp" alt="Дмитрий Коньков" width="96" align="left"><p><b>Дмитрий Коньков</b></p><p>Руководитель проекта, архитектор. Придумал и написал «Проверо.Строй»: сверку, жребий, протокол для 1С. Капитан команды AeroBIM.</p></td>
<td width="50%" valign="top"><img src="site/assets/team/elena-konkova.webp" alt="Елена Конькова" width="96" align="left"><p><b>Елена Конькова</b></p><p>Системный инженер. Требования и риски, методика измерений, испытания и приёмка. МГТУ им. Н. Э. Баумана.</p></td>
</tr>
</table>

В сентябре 2026 года мы вместе решали на хакатоне «Лидеры цифровой трансформации» задачу Мосгосстройнадзора: сверяли проектную, рабочую и исполнительную документацию ([Kontur](https://github.com/KonkovDV/Kontur)). Оттуда главное правило «Проверо.Строй»: программа говорит «можно платить», только когда видит журнал уже принятых работ. Другие наши разработки — в [портфеле](https://konkovdv.github.io/demo/).

## Контакты

Дмитрий Коньков, руководитель проекта: [konkov-dmitrij@yandex.ru](mailto:konkov-dmitrij@yandex.ru), +7 915 452-88-64, [github.com/KonkovDV](https://github.com/KonkovDV). Команда работает в Москве.

## Документы

- [academy/](academy/README.md) — заявка в 11-й поток Академии инноваторов: презентация, текст выступления, тексты анкеты.
- [academy/3-other-programs/1c-ai-challenge](academy/3-other-programs/1c-ai-challenge/README.md) — заявка в «1С / AI StartUP Challenge»: презентация, приложение, ответы для формы.
- [docs/JURY.md](docs/JURY.md) — критерии отбора и доказательство по каждому.
- [docs/QUESTIONS.md](docs/QUESTIONS.md) — трудные вопросы и ответы.
- [docs/LOT.md](docs/LOT.md) — жребий: что измерить на объекте, чтобы завышать стало невыгодно.
- [docs/RULES.md](docs/RULES.md) — каталог правил проверки, [docs/FORMAL_MODEL.md](docs/FORMAL_MODEL.md) — те же правила формулами и доказательства того, что обещает «можно платить».
- [docs/FORMATS.md](docs/FORMATS.md) — что программа берёт из сметы, акта и журнала.
- [docs/field_runs.md](docs/field_runs.md) — прогоны на настоящих файлах из открытых источников.
- [docs/pilot_security_brief.md](docs/pilot_security_brief.md) и [docs/field_pilot_runbook.md](docs/field_pilot_runbook.md) — пилот: требования и порядок работ.
- [CHANGELOG.md](CHANGELOG.md) — история изменений, [CONTRIBUTING.md](CONTRIBUTING.md) — правила для всех, кто меняет код или тексты.

## Права

Исходный код опубликован для оценки по лицензии [LicenseRef-Provero-Evaluation](LICENSE); в работе, в том числе на пилоте, программу используют по письменному договору с автором. Код написал Дмитрий Коньков, права на него — у автора ([NOTICE.md](NOTICE.md)). «1С», «ГРАНД-Смета» и названия других программ принадлежат их правообладателям, «Проверо.Строй» — самостоятельный продукт. Организации, ИНН и суммы в демо-данных вымышлены.

История проекта до публикации — в [archive/](archive/README.md).
