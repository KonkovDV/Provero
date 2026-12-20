# Правила проверки

Каждое правило имеет постоянный номер. Номер и тип находки не меняются между версиями, поэтому на них можно ссылаться в мотивированном отказе, в договоре и в 1С. Так устроены каталоги правил для электронных счетов-фактур в Европе: у каждого правила свой номер и свой тест.

Тип находки — значение поля `ТипНарушения` в протоколе для 1С. Тест в последнем столбце воспроизводит находку; `tests/test_rules_catalogue.py` проверяет, что каждое правило ядра есть в этом списке, имеет русское название в отчёте и свой тест.

| Номер | Тип находки | Что проверяет | Допуск | Тест |
| --- | --- | --- | --- | --- |
| R-01 | `DOUBLE_BILLING` | Объём с учётом прошлых актов по журналу КС-6а больше количества по смете | без допуска | `tests/test_provero_mvk.py::test_moscow_example_reproduces_exact_1_85m_overpayment` |
| R-02 | `PRICE_OVERCHARGE` | Цена строки в единицах сметы выше сметной | копейка округления сметы и копейка акта, пересчитанная в единицы сметы | `tests/test_red_team.py::test_a_price_a_share_of_a_percent_above_the_estimate_is_stopped` |
| R-03 | `UNIT_MISMATCH` | Единицы акта и сметы нельзя пересчитать друг в друга: тонны против кубометров, комплект против штук, «0 м3» | без допуска | `tests/test_provero_mvk.py::test_n02_unit_normalizer_rejects_zero_and_negative_scale_no_crash` |
| R-04 | `MATERIAL_SUBSTITUTION` | Марка материала в графе «Марка» или в наименовании работы ниже сметной, другого вида или хуже хоть по одному показателю сметы. Резерв — 15 % стоимости строки, это оценка до проверки на объекте | без допуска | `tests/test_red_team.py::test_a_grade_column_cannot_hide_the_grade_the_name_gives` |
| R-05 | `ARITHMETIC_MISMATCH` | Сумма строки не равна количеству, умноженному на цену | 2 копейки | `tests/test_rules_catalogue.py::test_a_line_that_does_not_add_up_is_a_finding` |
| R-06 | `ACT_ARITHMETIC_DRIFT` | Каждая строка в допуске, а вместе строки расходятся с расчётом | 1 рубль на акт | `tests/test_provero_mvk.py::test_f10_f15_f16_dedup_duplicate_code_empty_package_and_salami` |
| R-07 | `ACT_TOTAL_MISMATCH` | «Итого» не равно сумме строк, «Всего по акту» не равно «Итого» с НДС | полкопейки на строку, не меньше 2 копеек; для «Всего по акту» — 2 копейки | `tests/test_red_team.py::test_a_total_with_vat_that_does_not_add_up_is_stopped` |
| R-08 | `VAT_MISMATCH` | Сумма НДС в акте не равна итогу, умноженному на ставку на дату акта | 1 рубль | `tests/test_provero_mvk.py::test_vat_mismatch_detected_on_ks2_act` |
| R-09 | `UNKNOWN_CODE` | Шифр расценки отсутствует в смете, или вместо шифра стоит «--» без номера позиции | без допуска | `tests/test_official_formats.py::test_a_line_without_a_rate_code_is_matched_by_the_estimate_position_it_cites` |
| R-10 | `AMBIGUOUS_SECTION_CODE` | Шифр есть в нескольких разделах сметы, а строка акта раздел не называет | без допуска | `tests/test_provero_mvk.py::test_multisection_duplicate_code_disambiguation_and_ambiguous_block` |
| R-11 | `DUPLICATE_ACT_ID` | Номер акта уже встречался в пакете или среди принятых актов | без допуска | `tests/test_provero_mvk.py::test_n01_storno_blocks_fake_ref_price_arbitrage_positive_row_and_replay` |
| R-12 | `UNVERIFIED_STORNO_REF` | Сторно ссылается на акт вне списка принятых | без допуска | `tests/test_provero_mvk.py::test_n01_storno_blocks_fake_ref_price_arbitrage_positive_row_and_replay` |
| R-13 | `EXCESSIVE_STORNO` | Сторно снимает больше, чем было принято | без допуска | `tests/test_provero_mvk.py::test_storno_act_legitimate_vs_excessive_and_unreferenced` |
| R-14 | `STORNO_PRICE_MISMATCH` | Сторно по цене, отличной от сметной | как в R-02 | `tests/test_provero_mvk.py::test_n01_storno_blocks_fake_ref_price_arbitrage_positive_row_and_replay` |
| R-15 | `STORNO_MATERIAL_MISMATCH` | Сторно с маркой, отличной от сметной, даже более высокой: сторно возвращает именно сметную марку | без допуска | `tests/test_provero_mvk.py::test_n01_storno_blocks_fake_ref_price_arbitrage_positive_row_and_replay` |
| R-16 | `MALFORMED_XML` | Файл не прочитан: повреждён, содержит внешние сущности, слишком велик или содержит число вне допустимого диапазона | без допуска | `tests/test_provero_mvk.py::test_xxe_doctype_payload_is_blocked` |
| R-17 | `MALFORMED_KS6A` | Журнал КС-6а не прочитан: объём отрицательный, не число или вне допустимого диапазона | без допуска | `tests/test_rules_catalogue.py::test_a_broken_journal_is_a_finding` |
| R-18 | `EMPTY_PACKAGE` | Пакет пуст: в нём ни одного акта | без допуска | `tests/test_rules_catalogue.py::test_an_empty_package_is_a_finding` |
| R-19 | `GRADE_ABOVE_ESTIMATE` | Марка того же вида выше сметной по каждому показателю сметы: B30 вместо B25, А500С вместо А400, B30 W8 F200 вместо B25 W8 F200. Переплаты здесь ноль, но марка отличается от проектной: замену согласует проектировщик. Если хуже хоть один показатель (B30 W4 вместо B25 W8) или пропало свойство (А500 вместо свариваемой А400С), это не повышение, а замена (R-04) | без допуска | `tests/test_rules_catalogue.py::test_a_better_grade_is_no_overpayment` |
| R-20 | `STORNO_EXCEEDS_REF_ACT` | Сторно снимает позицию, которой не было в исправляемом акте того же пакета, или больше, чем этот акт предъявил, с учётом прежних сторно к нему. Ставка НДС сторно берётся по дате исправляемого акта, поэтому чужой объём нельзя снять по чужой ставке. Сторно к акту из прошлого пакета ограничено журналом КС-6а (R-13) | без допуска | `tests/test_rules_catalogue.py::test_a_correction_reverses_only_what_its_act_billed` |

## Сколько можно переплатить, не получив находки

Допуски правил складываются. Акт из L строк проходит без находки, если превышает сметную стоимость предъявленного объёма не больше чем на

Σ q × (0,01 + 0,01 / k) + 1 ₽ + max(0,02 ₽; 0,005 ₽ × L),

где q — объём строки в единицах сметы, k — во сколько раз единица акта больше единицы сметы. Первое слагаемое — цена выше сметной в пределах копеек округления (R-02), второе — арифметика строк в пределах рубля на акт (R-05, R-06), третье — «Итого» в пределах полкопейки на строку (R-07). НДС добавляет не больше рубля допуска R-08.

Граница точная. Тест собирает акт, который выбирает каждый допуск до копейки: программа его пропускает, а на копейку больше в цене или в «Итого» — останавливает. Пример: 200 строк по 10 м³ при сметной цене 100 ₽ — не больше 42 ₽ на 200 000 ₽. Больше всего даёт цена: 2 копейки на единицу объёма. Для дешёвой единицы это заметная доля: при цене 1 ₽ за штуку — 2 %. Тест: `tests/test_rules_catalogue.py::test_the_tolerances_add_up_to_the_stated_bound_and_no_more`.

Кроме находок, есть правило без находки: **вывод «можно платить» требует журнала КС-6а**. Если журнал не передан и заказчик не указал, что прошлых актов по договору не было (`--no-prior-acts`), чистый пакет получает статус «нужна подпись контролёра», а отчёт пишет, что повторное предъявление оплаченных работ не проверено. Тест: `tests/test_official_formats.py::test_without_the_journal_the_program_does_not_say_fine_to_pay`.

Границы проверки — в [LIMITS.md](../LIMITS.md). Как вывод правила использовать в мотивированном отказе — в [правовых вопросах пилота](pilot_legal.md).
