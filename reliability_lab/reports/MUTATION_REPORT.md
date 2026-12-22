# Заметят ли ошибку в ядре

Отчёт собирает `make mutation`. Ядро с хешем `6c428a7b041f6456834089ab22214d1ae00e8054b8335f348c2d3e1d8431ab13`, случайных пакетов 3 000, seed 20261221.

Тесты проверяют программу, а этот прогон проверяет тесты. В ядро по одной вносят мелкие ошибки: `<` вместо `<=`,
плюс вместо минуса, «и» вместо «или», допуск на копейку больше, пропущенную ветку, забытое накопление. Каждую
испорченную версию судят дважды:

1. случайными пакетами, на которых ядро совпало с независимой моделью `reliability_lab/oracle.py`: другой ответ
   хотя бы на один из них и есть расхождение с моделью;
2. тестами ядра — то, чего пакеты не заметили.

Жребий судят его тесты: они перебирают все исходы для актов до четырёх позиций, а независимый нотариус повторяет
выбор своим кодом.

| Модуль | Испорченных версий | Заметили пакеты | Заметили тесты | Не заметил никто |
| :--- | ---: | ---: | ---: | ---: |
| `provero/rules.py` | 143 | 135 | 8 | 0 |
| `provero/audit.py` | 450 | 427 | 21 | 2 |
| `provero/order.py` | 16 | 11 | 5 | 0 |
| `provero/linking.py` | 155 | 96 | 48 | 11 |
| `provero/journal.py` | 109 | 85 | 24 | 0 |
| `provero/lot.py` | 190 | 0 | 187 | 3 |
| Всего | 1063 | 754 | 293 | 16 |

## Чего не заметил никто

Такая ошибка либо не меняет ни одного ответа, либо показывает случай, о котором никто не подумал, поэтому каждую
разбирают отдельно. Каждая из них объяснена.

- Когда дата есть у всех актов, спрашивать не о чем: без раннего выхода меняется только время.
  - `provero/audit.py`, `_PackageAudit._ask_for_dates`: `if all((work.act.act_date is not None for work in works)): → if False:`
  - `provero/audit.py`, `_PackageAudit._ask_for_dates`: `return → pass`

- Двух позиций с одним номером достаточно, чтобы номер никого не называл: меняется только время.
  - `provero/linking.py`, `EstimateIndex._numbered`: `if len(same) < 2: → if True:`
  - `provero/linking.py`, `EstimateIndex._numbered`: `if len(same) < 2: → if len(same) < 3:`
  - `provero/linking.py`, `EstimateIndex._numbered`: `if len(same) < 2: → if len(same) <= 2:`

- Двух позиций с одним названием достаточно, чтобы строка назвала номер: меняется только их перечень.
  - `provero/linking.py`, `EstimateIndex._named`: `if len(same) < 2: → if True:`
  - `provero/linking.py`, `EstimateIndex._named`: `if len(same) < 2: → if len(same) < 3:`
  - `provero/linking.py`, `EstimateIndex._named`: `if len(same) < 2: → if len(same) <= 2:`

- Если такое название у одной позиции, номер укажет на неё же.
  - `provero/linking.py`, `EstimateIndex._by_name`: `return numbered if len(alike) > 1 and number and numbered else alike → return numbered if len(alike) >= 1 and number and numbered else alike`

- Когда шифр есть у всех позиций, по названию ничего не ищут: меняется только время.
  - `provero/linking.py`, `EstimateIndex._without_a_code`: `words, foreign = (name_key(name) if self.without_code else '', is_rate_code(code)) → words, foreign = (name_key(name) if True else '', is_rate_code(code))`

- У каждой позиции без шифра в названии есть слова, поэтому пустое название с ней не совпадёт.
  - `provero/linking.py`, `EstimateIndex._without_a_code`: `found = self._by_name(section, number, words) if words else [] → found = self._by_name(section, number, words) if True else []`

- Объясняют строку, которая не нашла одну позицию: подходящих у неё ноль или больше одной.
  - `provero/linking.py`, `EstimateIndex._why_without_a_code`: `if len(found) > 1: → if len(found) >= 1:`

- Это память о посчитанном: без неё ответ считается заново и получается тот же.
  - `provero/linking.py`, `EstimateIndex._told_apart`: `if place not in self._apart: → if True:`

- Пока шанс нулевой, держать его некому: первая же позиция с деньгами займёт это место.
  - `provero/lot.py`, `tournament`: `holder, held = (0, 0) → holder, held = (1, 0)`

- Когда два шанса дают ровно единицу, обе ветки бросают одну монету и выбирают одну позицию.
  - `provero/lot.py`, `tournament`: `if both <= WHOLE: → if both < WHOLE:`

- Искомый предел меньше верхней границы, поэтому граница может быть и выше: меняется только время.
  - `provero/lot.py`, `limit_for`: `low, high = (1, sum(kopecks) // 100 + 1) → low, high = (1, sum(kopecks) // 100 + 2)`
