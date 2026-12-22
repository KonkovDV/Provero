"""Russian wording of finding and policy details for people: the CFO report and the 1C protocol.

The kernel writes every detail in English: tests, the evidence ledger and machine consumers rely
on those exact strings. A finance director reading the Shadow Audit report and an accountant
reading the 1C protocol need the same fact in Russian. Each rule below rewrites one English
template. Its figures are written as a Russian reader writes them; what a document says (a code, an
act number, a grade) is carried over letter for letter. A string that matches no rule is returned as
it is, so a new template never loses information in the report.

Part of every message is text a contractor has written, so what comes out of here is `printable`.
"""

from __future__ import annotations

import re
from typing import NamedTuple

# A text of a document as Python writes it: in quotes, a quote or an odd character inside as an escape.
_Q = r"(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
_NUM = r"-?\d+(?:\.\d+)?"


# Messages of the expat XML parser (xml.etree), as Python reports them.
_EXPAT = {
    "unclosed token": "незакрытый тег",
    "not well-formed (invalid token)": "нарушена структура XML",
    "syntax error": "синтаксическая ошибка",
    "mismatched tag": "непарный закрывающий тег",
    "no element found": "документ пуст или оборван",
    "junk after document element": "лишние данные после корневого элемента",
    "undefined entity": "неизвестная сущность",
    "duplicate attribute": "повторяющийся атрибут",
}

_MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

# Messages of the json module that a damaged KS-6a file produces most often.
_JSON = {
    "Expecting value": "ожидалось значение",
    "Expecting property name enclosed in double quotes": "имя поля должно быть в двойных кавычках",
    "Expecting ',' delimiter": "пропущена запятая",
    "Expecting ':' delimiter": "пропущено двоеточие",
    "Unterminated string starting at": "незакрытая строка",
    "Extra data": "лишние данные после конца документа",
    "Invalid control character at": "недопустимый управляющий символ",
    # Python 3.13 names a trailing comma itself; older versions report the missing value.
    "Illegal trailing comma before end of object": "лишняя запятая перед концом объекта",
    "Illegal trailing comma before end of array": "лишняя запятая перед концом списка",
}


_AND_MORE = re.compile(r" and (\d+) more$")


_ESCAPED = re.compile(r"\\(['\"\\])")


def _unquote(value: str) -> str:
    """'A400' -> «A400»: a Python repr of a str in Russian quotes. An escaped quote or backslash is
    itself again; any other escape stays, for it stands for a character that would not be seen."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return f"«{_ESCAPED.sub(lambda m: m.group(1), value[1:-1])}»"
    return value


def printable(text: str) -> str:
    """A text as a person may safely see it. A character that shows nothing or turns the text around
    (a control or a zero-width one, U+202E) is written as its code; a line break or an odd space is a
    space; a soft hyphen, which Word leaves in copied text, is dropped."""
    if text.isprintable():
        return text
    out = []
    for char in text:
        if char.isprintable():
            out.append(char)
        elif char.isspace():
            out.append(" ")
        elif char != "\u00ad":
            code = ord(char)
            out.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
    return "".join(out)


class _Wording(NamedTuple):
    english: re.Pattern[str]
    russian: str
    figures: tuple[str, ...]  # the fields that hold a number and nothing else


# «(?P<name>_NUM)» in a pattern: a figure. A line number (\d+) stays as it is.
_FIGURE_FIELD = re.compile(r"\(\?P<(\w+)>" + re.escape(_NUM) + r"\)")

_RULES: tuple[_Wording, ...] = tuple(
    _Wording(re.compile(pattern, re.DOTALL), template, tuple(_FIGURE_FIELD.findall(pattern)))
    for pattern, template in (
        # Construction audit (provero/gge_parser.py)
        (
            rf"^Cumulative billed (?P<new>{_NUM}) (?P<unit>.*?) exceeds approved estimate limit "
            rf"(?P<lim>{_NUM}) (?P=unit) by \+(?P<excess>{_NUM})$",
            "Накопленный объём {new} {uq} превышает лимит сметы {lim} {uq} на {excess} {uq}",
        ),
        (
            rf"^Material grade substituted: billed (?P<billed>{_Q}) vs approved \.gge (?P<approved>{_Q}) "
            rf"\(estimated (?P<pct>{_NUM})% risk reserve\)$",
            "Марка материала не совпадает со сметой: в акте {billed}, в смете {approved} (резерв риска — {pct} % стоимости строки, оценка)",
        ),
        (
            rf"^Material grade above the estimate: billed (?P<billed>{_Q}) vs approved \.gge (?P<approved>{_Q}) "
            r"\(no overpayment; the designer approves the change\)$",
            "Марка материала выше сметной: в акте {billed}, в смете {approved}. Переплаты нет, замену согласует проектировщик",
        ),
        (
            rf"^Scaled unit price (?P<price>{_NUM}) / (?P<unit>.*?) exceeds approved estimate "
            rf"(?P<ref>{_NUM}) / (?P=unit)$",
            "Цена за единицу после пересчёта единиц {price} ₽ за {unit} выше сметной {ref} ₽ за {unit}",
        ),
        (
            rf"^Claimed total (?P<claimed>{_NUM}) != qty\*price (?P<expected>{_NUM})$",
            "Сумма строки {claimed} ₽ не равна произведению объёма на цену {expected} ₽",
        ),
        (
            rf"^Incompatible or invalid units: billed (?P<billed>{_Q}) vs approved (?P<approved>{_Q})$",
            "Несовместимые единицы измерения: в акте {billed}, в смете {approved}",
        ),
        (
            rf"^Work code (?P<code>{_Q}) is absent from approved estimate$",
            "Кода работ {code} нет в утверждённой смете",
        ),
        (
            rf"^KS-2 line has no rate code \((?P<code>{_Q})\) to match the approved estimate$",
            "В строке акта нет шифра расценки (стоит {code}): сопоставить её со сметой нельзя",
        ),
        (
            rf"^Work code (?P<code>{_Q}) exists in multiple estimate sections; "
            r"KS-2 line must specify explicit section attribute$",
            "Код работ {code} есть в нескольких разделах сметы: в строке КС-2 нужно указать раздел",
        ),
        (
            rf"^Work code (?P<code>{_Q}) is not in estimate section (?P<section>{_Q}) but in sections "
            r"(?P<names>.+); KS-2 line must name one of them$",
            "Кода работ {code} нет в разделе сметы {section}, он есть в других разделах: {names}. "
            "В строке КС-2 нужен раздел из сметы",
        ),
        (
            rf"^Work code (?P<code>{_Q}) is in one estimate section at several prices, units or grades "
            r"\(positions (?P<names>.+)\); KS-2 line must cite the estimate position number$",
            "Код работ {code} стоит в одном разделе сметы с разной ценой, единицей или маркой "
            "(позиции {names}): в строке КС-2 нужен «Номер позиции по смете»",
        ),
        (
            rf"^Work code (?P<code>{_Q}) is in one estimate section more than once, and not every position "
            r"of it has a number of its own$",
            "Код работ {code} стоит в одном разделе сметы несколько раз, и не у каждой позиции есть свой "
            "номер: это могут быть разные работы или одна, выгруженная дважды. Выгрузите смету с номерами "
            "позиций",
        ),
        (
            rf"^Work code (?P<code>{_Q}) and position number (?P<number>{_Q}) name two different "
            r"estimate positions$",
            "Код работ {code} и номер позиции {number} в строке акта указывают на разные позиции сметы",
        ),
        (
            rf"^Act total (?P<printed>{_NUM}) RUB != sum of its lines (?P<lines>{_NUM}) RUB$",
            "«Итого» в акте {printed} ₽, а сумма его строк {lines} ₽",
        ),
        (
            rf"^Act total with VAT (?P<printed>{_NUM}) RUB != (?P<plain>{_NUM}) or (?P<vat>{_NUM}) RUB$",
            "«Всего по акту» {printed} ₽, а должно быть {plain} ₽ без НДС или {vat} ₽ с НДС",
        ),
        (
            rf"^Act total with VAT (?P<printed>{_NUM}) RUB != (?P<expected>{_NUM}) RUB$",
            "«Всего по акту» {printed} ₽, а итог с НДС должен быть {expected} ₽",
        ),
        (
            rf"^Cumulative act arithmetic drift (?P<drift>{_NUM}) RUB exceeds 1\.00 RUB "
            rf"\(claimed (?P<claimed>{_NUM}) vs expected (?P<expected>{_NUM})\)$",
            "Арифметика акта расходится на {drift} ₽, допуск 1,00 ₽ (заявлено {claimed} ₽, расчёт {expected} ₽)",
        ),
        (
            rf"^Declared VAT (?P<declared>{_NUM}) RUB != expected (?P<expected>{_NUM}) RUB "
            rf"at (?P<rate>{_NUM})% for works of (?P<day>\d{{4}}-\d{{2}}-\d{{2}})$",
            "НДС в акте {declared} ₽ не равен расчётному {expected} ₽ по ставке {rate} % для работ от {day}",
        ),
        (
            rf"^Declared VAT (?P<declared>{_NUM}) RUB != expected (?P<expected>{_NUM}) RUB "
            rf"at (?P<rate>{_NUM})%$",
            "НДС в акте {declared} ₽ не равен расчётному {expected} ₽ по ставке {rate} %",
        ),
        (
            rf"^Duplicate actId (?P<act>{_Q}) detected in package \(replay blocked\)$",
            "Акт {act} повторяется в пакете: повторная подача заблокирована",
        ),
        (
            rf"^Act (?P<act>{_Q}) is already among the accepted acts \(replay blocked\)$",
            "Акт {act} уже есть среди принятых: повторная подача остановлена. Если акт подан впервые, "
            "проверьте список принятых актов и номер этого акта",
        ),
        (
            rf"^Storno act (?P<act>{_Q}) references unknown base act (?P<ref>{_Q}) "
            r"\(neither among the accepted acts nor an ordinary act of this package\)$",
            "Сторно-акт {act} исправляет акт {ref}, а его нет ни среди принятых актов, ни среди обычных "
            "актов этого пакета",
        ),
        (
            rf"^Storno price (?P<price>{_NUM}) / (?P<unit>.*?) does not match approved estimate price "
            rf"(?P<ref>{_NUM}) / (?P=unit) \(price arbitrage blocked\)$",
            "Цена в сторно {price} ₽ за {unit} не совпадает с ценой сметы {ref} ₽ за {unit}: "
            "сторно по другой цене заблокировано",
        ),
        (
            rf"^Storno price (?P<price>{_NUM}) / (?P<unit>.*?) does not match price (?P<paid>{_NUM}) / "
            rf"(?P=unit) of act (?P<ref>{_Q}) \(price arbitrage blocked\)$",
            "Цена в сторно {price} ₽ за {unit} не совпадает с ценой {paid} ₽ за {unit}, по которой работы "
            "предъявлены в акте {ref}: сторно по другой цене заблокировано",
        ),
        (
            rf"^Storno price (?P<price>{_NUM}) / (?P<unit>.*?) does not match price (?P<paid>{_NUM}) / "
            rf"(?P=unit) of act (?P<ref>{_Q}), which has (?P<left>{_NUM}) (?P=unit) left at the storno price "
            r"\(price arbitrage blocked\)$",
            "Сторно возвращает работы по {price} ₽ за {unit}, а предъявлены они в акте {ref} и по "
            "{paid} ₽: по цене сторно в этом акте остаётся {left} {uq}, остальное возвращают по {paid} ₽",
        ),
        (
            rf"^Storno material grade (?P<billed>{_Q}) does not match approved (?P<approved>{_Q})$",
            "Марка материала в сторно {billed} не совпадает с утверждённой {approved}",
        ),
        (
            rf"^Storno reverses (?P<qty>{_NUM}) (?P<unit>.*?) of position (?P<key>{_Q}), act (?P<ref>{_Q}) "
            rf"billed (?P<billed>{_NUM}) (?P=unit)$",
            "Сторно снимает {qty} {uq} позиции {key}, а акт {ref} предъявил {billed} {uq}",
        ),
        (
            rf"^Storno adjustment (?P<qty>{_NUM}) (?P<unit>.*?) \(ref (?P<ref>.+?)\) exceeds previously "
            rf"billed cumulative (?P<prev>{_NUM}) (?P=unit)$",
            "Сторно {qty} {uq} к акту {ref} больше ранее предъявленного объёма {prev} {uq}",
        ),
        (
            rf"^KS-6a volume (?P<volumes>.+) of work code (?P<code>{_Q}) matches no estimate position "
            r"of that code \((?P<names>.+)\)$",
            "В журнале КС-6а объём {volumes} по шифру {code} не относится ни к одной позиции сметы с этим "
            "шифром ({names}): прошлый объём не учесть, повторное предъявление не проверить. Нужен журнал "
            "по разделам и номерам позиций сметы",
        ),
        (
            r"^KS-6a volume (?P<volumes>.+) of rows without a rate code matches no estimate position$",
            "В журнале КС-6а объём {volumes} записан строками без шифра, и номер позиции по смете у них не "
            "указан или не найден: прошлый объём не учесть, повторное предъявление не проверить",
        ),
        (
            rf"^KS-6a volume (?P<volumes>.+) of estimate position (?P<key>{_Q}) does not convert to "
            rf"(?P<approved>{_Q})$",
            "В журнале КС-6а объём {volumes} позиции {key} записан в единице, которая не переводится "
            "в сметную {approved}: прошлый объём не учесть, повторное предъявление не проверить",
        ),
        (
            r"^KS-6a row (?P<row>\d+) must be an object with the fields (?P<fields>.+)$",
            "строка {row} журнала КС-6а должна быть объектом с полями {fields}",
        ),
        (
            r"^KS-6a row (?P<row>\d+) names no work: it needs a code, a position or a name$",
            "в строке {row} журнала КС-6а не указано, какая это работа: нужен шифр, номер позиции или "
            "наименование",
        ),
        (
            r"^KS-6a row (?P<row>\d+) has no volume in the field qty$",
            "в строке {row} журнала КС-6а нет объёма в поле qty",
        ),
        (
            r"^No KS-2 acts supplied; empty package cannot be marked VERIFIED$",
            "Не передано ни одного акта КС-2: пустой пакет не может получить статус VERIFIED",
        ),
        (r"^Invalid KS-6a ledger value: (?P<error>.+)$", "Некорректное значение в журнале КС-6а: {error}"),
        (r"^Invalid estimate XML: (?P<error>.+)$", "Некорректный XML сметы: {error}"),
        (r"^Invalid date of KS-2 act (?P<act>.+?): (?P<raw>.+)$", "неверная дата акта КС-2 {act}: {raw}"),
        (r"^Unreadable date (?P<raw>.+) in (?P<name>.+)$", "в файле {name} не читается дата {raw}"),
        (r"^Invalid KS-2 XML: (?P<error>.+)$", "Некорректный XML акта КС-2: {error}"),
        # Input errors the command line reports before any check runs
        (
            r"^(?P<name>.+?) is not a readable \.xlsx workbook \(damaged or password-protected\): .+$",
            "{name} не открывается как книга Excel: файл повреждён или защищён паролем",
        ),
        (
            r"^Could not locate KS-2 header row \(Код/Шифр, Кол-во, Цена\) in (?P<name>.+)$",
            "в файле {name} не найдена строка заголовков акта КС-2: нужны столбцы «Код» или «Шифр», "
            "«Кол-во» и «Цена»",
        ),
        (
            r"^KS-2 table (?P<name>.+) is missing mandatory 'Сумма' / 'Total' column "
            r"\(refusing to fabricate totals silently\)$",
            "в таблице акта {name} нет столбца «Сумма», а досчитывать суммы за подрядчика программа не будет",
        ),
        (
            r"^Incomplete KS-2 work row (?P<row>\d+) \((?P<code>.+?)\) in (?P<name>.+?): qty=.*$",
            "в файле {name} строка {row} ({code}) заполнена не полностью: нужны объём, цена и сумма",
        ),
        (
            r"^Tabular KS-2 file (?P<name>.+) contained zero valid work lines$",
            "в файле {name} нет ни одной строки работ",
        ),
        (
            r"^KS-2 file (?P<name>.+) mixes STORNO/negative and regular lines in a single act$",
            "в файле {name} в одном акте смешаны сторно и обычные строки",
        ),
        (r"^Malformed JSON input: (?P<error>.+)$", "файл JSON повреждён: {error}"),
        (
            r"^(?P<jsonwhat>.+?): line (?P<line>\d+) column (?P<col>\d+) \(char \d+\)$",
            "{jsonwhat}, строка {line}, позиция {col}",
        ),
        (
            r"^Malformed CSV file: (?P<why>.+)$",
            "файл CSV повреждён и не читается: {why}",
        ),
        (
            rf"^Malformed XLSX (?P<what>column range|row number|merged range|cell reference)[^:]*: (?P<raw>{_Q})$",
            "книга Excel повреждена: неверный адрес {raw}. Откройте её в Excel и сохраните заново",
        ),
        (
            r"^XLSX worksheet has (?:row \d+ twice or out of order|merged cells one over another in row \d+|"
            r"cell .+ twice or out of its row \d+)$",
            "в книге Excel ячейки одной строки записаны дважды или не по порядку: программа не знает, что "
            "видит человек. Откройте книгу в Excel и сохраните заново",
        ),
        (
            r"^(?P<file>.+) is not a KS-2 act: it calls itself (?P<what>.+)$",
            "{file}: это не акт КС-2. Судя по заголовку, это другой документ: справка КС-3, журнал КС-6а или "
            "смета",
        ),
        (
            r"^(?P<file>.+) is not a KS-6a journal: it calls itself (?P<what>.+)$",
            "{file}: это не журнал КС-6а. Судя по заголовку, это другой документ: акт, справка или смета",
        ),
        (
            r"^(?P<file>.+) has (?P<n>\d+) sheets with a KS-2 table: save each act as its own file$",
            "{file}: таблица акта КС-2 есть на нескольких листах ({n}). Сохраните каждый акт отдельным файлом",
        ),
        (
            r"^(?P<file>.+) has (?P<n>\d+) sheets with a KS-6a table: save the whole journal as one sheet$",
            "{file}: журнал КС-6а разложен по нескольким листам ({n}). Соберите его на одном листе",
        ),
        (
            r"^KS-2 table (?P<file>.+?) does not state the (?:quantity of the work|unit price|cost of the work): "
            r"(?P<column>.+)$",
            "{file}: в акте нет нужной графы. Программе нужны количество, цена и стоимость работ по договору: "
            "в рублях, без НДС, не в базисных ценах и не нарастающим итогом ({column})",
        ),
        (
            r"^(?:KS-2 table )?(?P<file>.+?) has several columns for the (?P<what>.+?): (?P<columns>.+)$",
            "{file}: подходят сразу несколько граф ({columns}). Оставьте одну",
        ),
        (
            r"^KS-2 table (?P<file>.+?), row (?P<row>\d+) calls itself a total and has a quantity and a price of "
            r"its own$",
            "{file}, строка {row}: названа итогом, но у неё есть своё количество и цена. Это работа или итог?",
        ),
        (
            r"^KS-2 table (?P<file>.+?), row (?P<row>\d+) brings the total down by a coefficient: lines must "
            r"hold contract prices$",
            "{file}, строка {row}: итог уменьшен понижающим коэффициентом. Чтобы сверить цены, в строках акта "
            "должны стоять цены договора, уже с коэффициентом",
        ),
        (
            r"^KS-2 table (?P<file>.+?), row (?P<row>\d+) begins another (?:act|table): save each act as its own "
            r"file$",
            "{file}: со строки {row} начинается другой акт или другая таблица. Сохраните каждый акт отдельным "
            "файлом",
        ),
        (
            r"^KS-2 table (?P<file>.+?), row (?P<row>\d+) asks for (?P<sum>.+?) outside the work lines and the "
            r"act's total$",
            "{file}, строка {row}: сумма {sum} стоит вне строк работ и вне итогов акта. Программа не знает, "
            "за что её просят заплатить",
        ),
        (
            r"^KS-2 cells (?P<cells>.+) in (?P<file>.+) show other digits than they hold \(a number format\): "
            r"save the sheet as values and load it again$",
            "{file}: в ячейках {cells} видно не то число, которое в них записано: так настроен формат. "
            "Сохраните лист как значения и загрузите снова",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) states only the volume of one period$",
            "{file}: в журнале есть объём только за один период. Нужен объём с начала строительства",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) has no column of the volume done$",
            "{file}: в журнале нет графы с выполненным объёмом",
        ),
        (
            r"^KS-6a journal (?P<file>.+) has hidden rows with volumes \((?P<rows>.+)\): show or delete them$",
            "{file}: в журнале скрыты строки с объёмами ({rows}). Покажите их или удалите: скрытый объём нельзя "
            "ни учесть, ни пропустить",
        ),
        (
            r"^KS-6a journal (?P<file>.+), row (?P<row>\d+): a volume of no named work$",
            "{file}, строка {row}: объём есть, а работа не названа",
        ),
        (
            r"^price_scale must have at most (?P<n>\d+) decimal places$",
            "--price-scale: не больше {n} знаков после запятой",
        ),
        (
            r"^The copy of the estimate would not keep its positions as the original has them$",
            "с этим --price-scale позиции сметы с близкими ценами в копии слились бы. Файлы не записаны, "
            "возьмите другой множитель",
        ),
        (
            r"^The copy would not get the answer of the original: (?P<what>.+)$",
            "копия получила бы не тот ответ, что оригинал ({what}). Файлы не записаны. Повторите без --salt "
            "или с другим --price-scale",
        ),
        (
            r"^The folder (?P<dir>.+) already holds other files: (?P<files>.+)$",
            "в папке {dir} уже лежат другие файлы: {files}. Возьмите пустую папку, чтобы вместе с копией не "
            "отдать лишнее",
        ),
        (
            rf"^Unsupported (?P<what>KS-2|KS-6a) anonymization format (?P<suffix>{_Q}) "
            r"\(supported: (?P<formats>.+)\)$",
            "формат {suffix} не поддерживается, подойдут {formats}",
        ),
        (
            r"^KS-6a JSON must be an object of volumes by work code or an array of rows$",
            "журнал КС-6а в JSON должен быть объектом вида «шифр: объём» или списком строк",
        ),
        (
            r"^Invalid KS-6a quantity for (?P<code>.+): (?P<value>.+)$",
            "в журнале КС-6а неверный объём для {code}: {value}",
        ),
        (r"^(?P<name>.+): unknown XML encoding (?P<enc>.+)$", "{name}: неизвестная кодировка XML {enc}"),
        (r"^(?P<name>.+): not readable as (?P<enc>.+)$", "{name}: файл не читается в кодировке {enc}"),
        (rf"^Tabular file exceeds size limit \((?P<n>{_NUM}) bytes\)$", "таблица больше допустимых {n} байт"),
        (
            rf"^XLSX workbook holds two parts named (?P<part>{_Q})$",
            "в книге Excel две части с одним именем {part}: Excel может показать одну, а программа "
            "прочитала бы другую. Сохраните книгу в Excel заново и загрузите снова",
        ),
        (
            r"^Uncached Excel formula cell (?P<ref>\S+) has no <v> value; "
            r"re-save workbook with calculated values before verification$",
            "в ячейке {ref} формула Excel без сохранённого значения: откройте файл в Excel, сохраните и загрузите снова",
        ),
        (
            r"^KS-2 cells (?P<refs>.+) in (?P<name>.+) hold Excel formulas: "
            r"save the sheet as values and load it again$",
            "в акте {name} в ячейках {refs} формулы Excel. Excel пересчитывает их при открытии, "
            "и человек увидит другие числа, чем проверила программа. Сохраните лист как значения и загрузите снова",
        ),
        (r"^\[Errno 2\] No such file or directory: (?P<path>.+)$", "файл не найден: {path}"),
        # Reasons a document could not be read (the text after "Invalid ... XML: ")
        (
            r"^Disallowed XML DOCTYPE/ENTITY declaration detected$",
            "в XML запрещены объявления DOCTYPE и ENTITY (защита от XXE)",
        ),
        (r"^Empty XML payload$", "пустой XML-документ"),
        (
            r"^Signing key is (?P<n>\d+) bytes, at least (?P<min>\d+) are needed; make one with: (?P<cmd>.+)$",
            "ключ подписи — {n} байт, нужно не меньше {min}; создайте ключ командой {cmd}",
        ),
        (rf"^XML payload exceeds safety limit \((?P<n>{_NUM}) bytes\)$", "XML больше допустимых {n} байт"),
        (
            rf"^XML element count exceeds safety limit \((?P<n>{_NUM})\)$",
            "в XML больше допустимых {n} элементов",
        ),
        (
            r"^XML nesting exceeds safety limit \((?P<n>\d+) levels\)$",
            "вложенность XML глубже допустимых {n} уровней",
        ),
        (
            rf"^Negative value disallowed for (?P<field>.+?): (?P<value>{_NUM})$",
            "отрицательное значение недопустимо: {field} = {value}",
        ),
        (
            r"^Duplicate lineNo (?P<line>\S+) detected in KS-2 act (?P<act>.+)$",
            "номер строки {line} повторяется в акте {act}",
        ),
        (
            rf"^Invalid lineNo (?P<line>{_Q}) in KS-2 act (?P<act>.+): a whole number from 1 is needed$",
            "неверный номер строки {line} в акте {act}: нужно целое число от 1",
        ),
        (
            rf"^KS-2 act number is longer than (?P<n>\d+) characters: (?P<act>{_Q})\.\.\.$",
            "номер акта длиннее {n} знаков, его начало: {act}",
        ),
        (
            r"^VatRate must be in \[0, 100\], got (?P<value>.+)$",
            "ставка НДС должна быть от 0 до 100 %, получено {value}",
        ),
        (
            r"^Price index must be strictly positive for (?P<field>.+?), got (?P<value>.+)$",
            "индекс пересчёта должен быть больше нуля: {field} = {value}",
        ),
        (
            r"^Estimate XML contains zero <Item>/<Position> records$",
            "в смете нет ни одной позиции <Item> или <Position>",
        ),
        (
            r"^KS-2 act (?P<act>.+) contains zero <Line> entries$",
            "в акте КС-2 {act} нет ни одной строки <Line>",
        ),
        (
            r"^Storno KS-2 act (?P<act>.+) requires non-empty refActId attribute$",
            "сторно-акт КС-2 {act} должен ссылаться на исходный акт (refActId)",
        ),
        (
            r"^Storno KS-2 act (?P<act>.+) line (?P<line>\S+) must have strictly negative qty and total$",
            "в сторно-акте КС-2 {act} строка {line} должна иметь отрицательные объём и сумму",
        ),
        (
            r"^Invalid decimal value for (?P<field>.+?): (?P<raw>.+)$",
            "некорректное число в поле {field}: {raw}",
        ),
        (
            r"^Non-finite decimal value for (?P<field>.+?): (?P<raw>.+)$",
            "недопустимое число в поле {field}: {raw}",
        ),
        (
            r"^Value out of range for (?P<field>.+?): (?P<raw>.+)$",
            "число в поле {field} больше десяти триллионов: {raw}",
        ),
        (
            r"^More than (?P<n>\d+) digits in (?P<field>.+)$",
            "в числе поля {field} больше {n} цифр",
        ),
        (
            r"^Value out of range for KS-6a quantity of (?P<code>.+): (?P<raw>.+)$",
            "в журнале КС-6а объём для {code} больше десяти триллионов: {raw}",
        ),
        (r"^Missing decimal value for (?P<field>.+)$", "не заполнено числовое поле {field}"),
        (r"^Invalid decimal for (?P<field>.+?): (?P<raw>.+)$", "некорректное число в {field}: {raw}"),
        (
            r"^--no-prior-acts and --ks6a exclude each other$",
            "укажите либо журнал КС-6а (--ks6a), либо что прошлых актов нет (--no-prior-acts)",
        ),
        (
            r"^--approval-limit must be a positive amount of roubles$",
            "--approval-limit: укажите сумму в рублях больше нуля",
        ),
        (
            rf"^Duplicate estimate item code (?P<code>{_Q}) in section (?P<section>{_Q})$",
            "код позиции {code} повторяется в разделе {section}",
        ),
        (r"^Estimate <(?P<tag>[^>]+)> missing required code / <Code>$", "у позиции сметы <{tag}> нет кода"),
        (
            r"^Missing price or Cost for estimate item (?P<code>.+)$",
            "у позиции сметы {code} нет цены и стоимости",
        ),
        (
            r"^No whole price in current prices for estimate item (?P<code>.+)$",
            "у позиции сметы {code} нет полной цены в текущем уровне цен, с которой можно сверить акт. Так "
            "бывает, когда индексы, накладные расходы или прибыль начислены только в итогах сметы. Выгрузите "
            "смету с текущей стоимостью по каждой позиции",
        ),
        (
            r"^The own format of an estimate program states no prices of positions$",
            "это внутренний XML сметной программы, а не смета по схеме Минстроя: полных цен позиций в нём нет. "
            "Сохраните смету в формате ГГЭ (.gge): в «ГРАНД-Смете» это кнопка «Экспорт в ГГЭ» на вкладке "
            "«Данные»",
        ),
        (
            r"^Cannot derive unitPrice when quantity <= 0 for (?P<code>.+)$",
            "нельзя рассчитать цену за единицу при объёме не больше нуля: {code}",
        ),
        (
            rf"^Unit scale multiplier must be strictly positive, got (?P<unit>{_Q})$",
            "множитель единицы должен быть больше нуля: {unit}",
        ),
        (
            rf"^Computed non-positive unit scale for (?P<unit>{_Q})$",
            "множитель единицы {unit} не больше нуля",
        ),
        (
            rf"^Unit scale multiplier out of range in (?P<unit>{_Q})$",
            "множитель единицы {unit} меньше миллионной, больше миллиона или длиннее двадцати цифр",
        ),
        (
            r"^(?P<what>[a-z][a-z ()-]+): line (?P<line>\d+), column (?P<col>\d+)$",
            "ошибка синтаксиса XML ({what}): строка {line}, позиция {col}",
        ),
        # Policy decisions (provero/camel_guard.py)
        (
            rf"^OWASP ASI01 blocked: privileged action (?P<action>{_Q}) refused untrusted argument "
            rf"(?P<arg>{_Q}) from source (?P<src>{_Q})\.$",
            "OWASP ASI01: привилегированное действие {action} отклонено, аргумент {arg} "
            "пришёл из недоверенного источника {src}",
        ),
        (
            rf"^OWASP ASI01 blocked: adversarial directive (?P<directive>{_Q}) detected in untrusted "
            r"document payload\.$",
            "OWASP ASI01: в недоверенном документе найдена инструкция-подмена {directive}, действие заблокировано",
        ),
        (
            rf"^Privileged action (?P<action>{_Q}) is never permitted autonomously under level "
            r"(?P<level>\S+); human approval required\.$",
            "Привилегированное действие {action} не выполняется автоматически на уровне {level}: "
            "нужно решение человека",
        ),
        (
            rf"^Amount (?P<amount>{_NUM}) RUB exceeds hard ruin boundary (?P<limit>{_NUM}) RUB; "
            r"mandatory human sign-off required\.$",
            "Сумма {amount} ₽ выше жёсткого лимита {limit} ₽: обязательна подпись ответственного лица",
        ),
        (
            rf"^Amount (?P<amount>{_NUM}) RUB exceeds autonomy level (?P<level>\S+) ceiling "
            rf"\((?P<ceiling>{_NUM}) RUB\); escalated to Evidence-Diff HITL\.$",
            "Сумма {amount} ₽ выше потолка уровня {level} ({ceiling} ₽): передано на проверку человеку",
        ),
        (
            rf"^Action (?P<action>{_Q}) authorized under (?P<level>\S+)\.$",
            "Действие {action} разрешено на уровне {level}",
        ),
        (
            rf"^Action (?P<action>{_Q}) is not registered in policy allowlist\.$",
            "Действия {action} нет в списке разрешённых",
        ),
        (
            rf"^Role (?P<role>{_Q}) is not in allowed_roles for privileged action (?P<action>{_Q})\.$",
            "Роли {role} не разрешено привилегированное действие {action}",
        ),
        (
            r"^Quarantined LLM has empty capability set and cannot invoke tools\.$",
            "Изолированная языковая модель не имеет прав и не может вызывать инструменты",
        ),
        (
            r"^Evidence ledger (?P<path>.+) fails its own check: (?P<reason>.+)$",
            "Журнал проверок {path} не проходит собственную проверку ({reason}). Новую запись программа в "
            "него не добавит: восстановите журнал из копии",
        ),
        (
            r"^Evidence ledger (?P<path>.+) changed on disk since it was opened$",
            "Журнал проверок {path} изменился, пока шла проверка: другая проверка записала в него. "
            "Запустите проверку снова",
        ),
        (
            r"^Evidence ledger is append-only; deletion is forbidden\.$",
            "Журнал доказательств только дополняется: удаление записей запрещено",
        ),
        # Positions a model proposed (provero/model_matches.py)
        (
            r"^Model matches file was made for another estimate$",
            "Файл сопоставлений модели составлен для другой сметы",
        ),
        (
            r"^Model matches file was made for another set of acts$",
            "Файл сопоставлений модели составлен для другого набора актов",
        ),
        (
            r"^Model matches file is not signed with the customer's key$",
            "Файл сопоставлений модели не подписан ключом заказчика или изменён после подписи",
        ),
        (
            r"^Model matches file: format must be (?P<format>.+)$",
            "Файл сопоставлений модели: формат должен быть {format}",
        ),
        (
            rf"^Model matches file: confirmed position (?P<key>{_Q}|None) is not in the estimate$",
            "Файл сопоставлений модели: подтверждённой позиции {key} нет в смете",
        ),
        (
            r"^Model matches file: act (?P<act>.+?) has no line (?P<line>\d+) at place (?P<place>\d+)$",
            "Файл сопоставлений модели: в акте {act} нет строки {line} на месте {place}",
        ),
        (
            r"^Model matches file: line (?P<line>\d+) of act (?P<act>.+?) finds its position by its own code$",
            "Файл сопоставлений модели: строка {line} акта {act} находит позицию сметы по своему шифру, "
            "подтверждение для неё не нужно",
        ),
        (
            r"^Model matches file: line (?P<line>\d+) of act (?P<act>.+?) appears twice$",
            "Файл сопоставлений модели: строка {line} акта {act} указана дважды",
        ),
        (
            r"^The model matches file does not fit this act and estimate$",
            "Файл сопоставлений модели не подходит к этому акту и смете",
        ),
        (
            r"^Model matches file: (?P<what>.+)$",
            "Файл сопоставлений модели: {what}",
        ),
    )
)


def _fields(groups: dict[str, str], figures: tuple[str, ...]) -> dict[str, str]:
    fields = {key: _figure(value) if key in figures else _unquote(value) for key, value in groups.items()}
    if "error" in fields:
        fields["error"] = detail_ru(groups["error"])
    if "what" in fields:
        fields["what"] = _EXPAT.get(groups["what"], groups["what"])
    if "day" in fields:
        # 2026-01-31 -> «31 января 2026 года»
        year, month, day = groups["day"].split("-")
        fields["day"] = f"{int(day)} {_MONTHS[int(month) - 1]} {year} года"
    if "names" in fields:
        # «1, 2, 5 and 3 more» as gge_parser.listed writes it.
        fields["names"] = _AND_MORE.sub(r" и ещё \1", groups["names"]).replace("(no section)", "вне разделов")
    if "jsonwhat" in fields:
        fields["jsonwhat"] = _JSON.get(groups["jsonwhat"], groups["jsonwhat"])
    if "unit" in fields:
        # "7 100 м3" in a scaled unit means 7 x 100 м3: the sign keeps it from reading as 7100 м3.
        unit = _measure(groups["unit"])
        fields["uq"] = f"× {unit}" if unit[:1].isdigit() else unit
        # A position without a unit: its price is «за единицу», and a quantity goes without one.
        fields["unit"] = unit or "единицу"
    if "volumes" in fields:
        # «120.5 м3, 3 × 100 м3»: the core's own list of figures with their units.
        fields["volumes"] = _VOLUME.sub(lambda m: _figure(m.group(0)), _measure(groups["volumes"]))
    return fields


# A figure of a list of volumes: not part of a word (м3) and not of another number.
_VOLUME = re.compile(rf"(?<![\w.,-]){_NUM}(?![\w-])(?!\.\d)")
_SQUARE_CUBE = re.compile(r"\bм([23])\b")


def _figure(number: str) -> str:
    """A number as a Russian reader writes it: a decimal comma, thousands apart from five digits on."""
    whole, _, fraction = number.lstrip("-").partition(".")
    if len(whole) >= 5:
        head = len(whole) % 3 or 3
        whole = " ".join([whole[:head], *(whole[at : at + 3] for at in range(head, len(whole), 3))])
    return ("-" if number.startswith("-") else "") + whole + (f",{fraction}" if fraction else "")


def _measure(unit: str) -> str:
    """м3 -> м³"""
    return _SQUARE_CUBE.sub(lambda m: "м²" if m.group(1) == "2" else "м³", unit)


def detail_ru(detail: object) -> str:
    """Russian wording of a kernel detail string; an unknown string keeps its words."""
    text = str(detail)
    for wording in _RULES:
        match = wording.english.match(text)
        if match is not None:
            fields, russian = _fields(match.groupdict(), wording.figures), wording.russian
            if fields.get("uq") == "":  # a quantity without a unit
                russian = russian.replace(" {uq}", "")
            text = russian.format(**fields)
            break
    return printable(text)
