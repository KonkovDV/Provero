# Заметят ли ошибку в ядре

Отчёт собирает `make mutation`. Ядро с хешем `cb41a8af4a54f03e8f5a31423ca46a3161dd51407e46b6b4c60192892a227dd1`, случайных пакетов 3 000, seed 20261221.

Тесты проверяют программу, а этот прогон проверяет тесты. В ядро по одной вносят мелкие ошибки: `<` вместо `<=`,
плюс вместо минуса, «и» вместо «или», допуск на копейку больше, пропущенную ветку, забытое накопление. Каждую
испорченную версию судят дважды:

1. случайными пакетами, на которых ядро совпало с независимой моделью `reliability_lab/oracle.py`: другой ответ
   хотя бы на один из них и есть расхождение с моделью;
2. тестами ядра — то, чего пакеты не заметили.

| Модуль | Испорченных версий | Заметили пакеты | Заметили тесты | Не заметил никто |
| :--- | ---: | ---: | ---: | ---: |
| `provero/rules.py` | 123 | 121 | 2 | 0 |
| `provero/audit.py` | 392 | 372 | 18 | 2 |
| `provero/linking.py` | 96 | 64 | 28 | 4 |
| `provero/journal.py` | 108 | 84 | 24 | 0 |
| Всего | 719 | 641 | 72 | 6 |

## Чего не заметил никто

Такая ошибка либо не меняет ни одного ответа, либо показывает случай, о котором никто не подумал, поэтому каждую
разбирают отдельно. Не объяснённых среди них нет.

- Это память о посчитанном: без неё ответ считается заново и получается тот же.
  - `provero/audit.py`, `_PackageAudit._bill`: `if work.bill is None: → if True:`
  - `provero/linking.py`, `EstimateIndex._told_apart`: `if place not in self._apart: → if True:`

- Две равные цены за одну и ту же единицу — это одна цена.
  - `provero/audit.py`, `_PackageAudit._bill`: `if above > ZERO or (above == ZERO and price.unit_size < top.unit_size): → if above > ZERO or (above == ZERO and price.unit_size <= top.unit_size):`

- Двух позиций с одним номером достаточно, чтобы номер никого не называл: меняется только время.
  - `provero/linking.py`, `EstimateIndex._numbered`: `if len(same) < 2: → if True:`
  - `provero/linking.py`, `EstimateIndex._numbered`: `if len(same) < 2: → if len(same) < 3:`
  - `provero/linking.py`, `EstimateIndex._numbered`: `if len(same) < 2: → if len(same) <= 2:`
