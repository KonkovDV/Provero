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
# A value of a protocol as the notary shows it: a text in quotes, a number, true or a word for the rest.
_WRITTEN = rf"(?:{_Q}|nothing|true|false|a list or an object|-?[\d.eE+-]+)"
_NOT_A_TEXT = {"nothing": "ничего", "a list or an object": "список или объект"}

# What the answer of the notary comes to, for whoever ran verify-protocol or verify-lot.
NOTARY_RU = {
    "NOTARY_VERIFIED": "Протокол подписан этим ключом, после подписи его не меняли",
    "NOTARY_SEAL_VERIFIED": (
        "Файл цел, суммы в нём сходятся. Кто его составил, без ключа не видно: оплату по нему не проводите"
    ),
    "NOTARY_MISSING_KEY": "Протокол не проверен: нужен ключ подписи",
    "NOTARY_INVALID_KEY": "Протокол не проверен: ключ подписи пустой",
    "NOTARY_REJECTED": "Файлу верить нельзя",
    "NOTARY_REJECTED_STRICT_JSON": "Файл записан с ошибкой, верить ему нельзя",
    "NOTARY_REJECTED_SCHEMA": "Это другой документ",
    "NOTARY_LIST_VERIFIED": "Список позиций цел, жребий бросят по курсам Банка России",
    "NOTARY_DRAW_VERIFIED": "Жребий верен: тот же список и те же курсы дают те же позиции",
}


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
    "partial character": "документ оборван посреди знака",
    "reference to invalid character number": "ссылка на знак, которого нет",
    "unclosed CDATA section": "незакрытый раздел CDATA",
    "unbound prefix": "префикс без своего пространства имён",
    "XML declaration not well-formed": "первая строка с версией и кодировкой записана неверно",
    "XML or text declaration not at start of entity": "строка с версией и кодировкой стоит не первой",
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
    "Invalid \\escape": "после обратной черты стоит не тот знак",
    "Invalid \\uXXXX escape": "после \\u нужны четыре шестнадцатеричные цифры",
    # Python 3.13 names a trailing comma itself; older versions report the missing value.
    "Illegal trailing comma before end of object": "лишняя запятая перед концом объекта",
    "Illegal trailing comma before end of array": "лишняя запятая перед концом списка",
}


# What a file turned out to be (tabular_io).
_FILE_KINDS = {
    "a PDF": "файл PDF",
    "an old Office file (.xls, .doc)": "файл старого Office (.xls или .doc)",
    "an Office file of another kind or an archive (.xlsm, .docx, .ods, .zip)": (
        "файл Office другого вида или архив (.xlsm, .docx, .ods, .zip)"
    ),
    "an RTF document": "документ RTF",
    "a picture": "картинка",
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
            rf"^Work code (?P<code>{_Q}) is absent from approved estimate, which has no rate codes$",
            "Кода работ {code} нет в смете: у её позиций нет шифров, а наименование строки ни с одной из них "
            "не совпало. Если акт составлен по локальной смете, проверяйте его по ней",
        ),
        (
            rf"^Work (?P<name>{_Q}) of estimate position '' is absent from approved estimate$",
            "Работы {name} в смете нет, а номера позиции по смете в строке акта нет",
        ),
        (
            rf"^Work '' of estimate position (?P<number>{_Q}) is absent from approved estimate$",
            "Позиции с номером {number} в смете нет или таких позиций несколько, а наименования работы в "
            "строке акта нет",
        ),
        (
            rf"^Work (?P<name>{_Q}) of estimate position (?P<number>{_Q}) is absent from approved estimate$",
            "Работы {name} в смете нет ни под номером {number}, ни под другим",
        ),
        (
            rf"^Estimate position (?P<key>{_Q}) is (?P<approved>{_Q}), and KS-2 line cites it for "
            rf"(?P<billed>{_Q})$",
            "Позиция сметы {key} — это {approved}, а в строке акта с её номером стоит {billed}. Если работа "
            "одна, наименование в акте должно быть таким же, как в смете",
        ),
        (
            rf"^KS-2 line (?P<billed>{_Q}) fits several estimate positions, (?P<names>.+) among them; "
            r"it must cite the number of one$",
            "Строке акта {billed} подходит несколько позиций сметы, например {names}: в ней нужны раздел и "
            "номер позиции из сметы",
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
            rf"^Act (?P<act>{_Q}) is in the package more than once, word for word$",
            "Акт {act} лежит в пакете больше одного раза, слово в слово. Лишнюю копию уберите: к сумме она "
            "ничего не добавляет",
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
            rf"^Storno adjustment (?P<qty>{_NUM}) (?P<unit>.*?) \(ref (?P<ref>.+?)\) has nothing to be held "
            r"against: no KS-6a journal was given$",
            "Сторно {qty} {uq} к акту {ref}: передайте журнал КС-6а, по нему видно, сколько было принято",
        ),
        (
            rf"^KS-6a volume (?P<volumes>.+) of work code (?P<code>{_Q}) matches no estimate position "
            r"of that code \((?P<names>.+)\)$",
            "В журнале КС-6а объём {volumes} по шифру {code} не относится ни к одной позиции сметы с этим "
            "шифром ({names}): прошлый объём не учесть, повторное предъявление не проверить. Нужен журнал "
            "по разделам и номерам позиций сметы",
        ),
        (
            r"^KS-6a volume (?P<volumes>.+) of rows without a rate code of the estimate matches no "
            r"estimate position$",
            "В журнале КС-6а объём {volumes} записан строками без шифра из сметы, и по номеру позиции и "
            "наименованию они в смете не найдены: прошлый объём не учесть, повторное предъявление не "
            "проверить",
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
            "Не передано ни одного акта КС-2",
        ),
        (r"^Invalid KS-6a ledger value: (?P<volume>.+)$", "Некорректное значение в журнале КС-6а: {volume}"),
        (r"^Invalid estimate XML: (?P<error>.+)$", "Некорректный XML сметы: {error}"),
        (r"^Invalid date of KS-2 act (?P<act>.+?): (?P<raw>.+)$", "неверная дата акта КС-2 {act}: {raw}"),
        (
            r"^Invalid date of (?P<name>\S+): (?P<raw>.+)$",
            "{name}: дата {raw} не читается, нужен вид 31.01.2026 или 2026-01-31",
        ),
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
            rf"^Duplicate JSON object key rejected \(RFC 7493\): (?P<name>{_Q})$",
            "в файле JSON поле {name} записано дважды: какое значение верное, неизвестно",
        ),
        (
            r"^Non-finite (?:JSON constant|float) rejected \(RFC 7493\): (?P<raw>.+)$",
            "в файле JSON недопустимое число: {raw}",
        ),
        (
            rf"^Integer (?P<raw>{_NUM}) outside RFC 7493 safe range .+$",
            "в файле JSON слишком большое целое число {raw}: запишите его в кавычках",
        ),
        (r"^(?:Raw lone|Lone) UTF-16 surrogate in .+$", "в файле JSON есть испорченный знак"),
        (r"^Invalid UTF-8 in JSON payload: .+$", "файл JSON должен быть в кодировке UTF-8"),
        (r"^Non-string JSON object key: .+$", "имя поля в JSON должно быть строкой"),
        (r"^JSON nesting depth exceeds limit (?P<n>\d+)$", "вложенность JSON глубже допустимых {n} уровней"),
        (rf"^JSON payload exceeds (?P<n>{_NUM}) byte limit$", "файл JSON больше допустимых {n} байт"),
        (
            # The words of the json module alone: a message around them has a rule of its own.
            r"^(?P<jsonwhat>(?:[^:]|':')+): line (?P<line>\d+) column (?P<col>\d+) \(char \d+\)$",
            "{jsonwhat}, строка {line}, позиция {col}",
        ),
        (
            r"^Malformed CSV file: field larger than field limit \((?P<n>\d+)\)$",
            "в одной ячейке CSV больше {n} знаков: похоже, в файле не закрыта кавычка",
        ),
        (
            r"^Malformed CSV file: .+$",
            "файл CSV повреждён и не читается: откройте его в Excel и сохраните заново",
        ),
        (
            rf"^CSV file names (?P<raw>{_Q}) as its separator$",
            "в первой строке CSV разделителем назван знак {raw}: он не подходит, нужна точка с запятой",
        ),
        (
            r"^Unable to decode CSV/TSV file as UTF-8 or Windows-1251$",
            "таблица не читается ни в кодировке UTF-8, ни в Windows-1251: сохраните её в Excel как .xlsx",
        ),
        (rf"^CSV file exceeds row limit \((?P<n>{_NUM})\)$", "в таблице больше допустимых {n} строк"),
        (
            rf"^XLSX file exceeds size limit \((?P<n>{_NUM}) bytes\)$",
            "книга Excel больше допустимых {n} байт",
        ),
        (
            rf"^XLSX decompressed stream exceeded zip-bomb limit \((?P<n>{_NUM}) bytes\)$",
            "книга Excel после распаковки больше допустимых {n} байт",
        ),
        (
            rf"^XLSX archive exceeds entry count limit \((?P<n>{_NUM})\)$",
            "в книге Excel больше {n} вложенных частей: сохраните нужный лист отдельной книгой",
        ),
        (
            rf"^XLSX worksheet exceeds row limit \((?P<n>{_NUM})\)$",
            "на листе Excel больше допустимых {n} строк",
        ),
        (
            rf"^XLSX (?:cell reference {_Q}|column index \d+) exceeds (?:column )?safety limit "
            rf"\((?P<n>{_NUM})\)$",
            "на листе Excel данные стоят правее допустимых {n} столбцов",
        ),
        (r"^XLSX workbook has no visible worksheet$", "в книге Excel нет ни одного видимого листа"),
        (r"^XLSX workbook contains no worksheet XML$", "в книге Excel нет ни одного листа с таблицей"),
        (
            r"^Disallowed DOCTYPE/ENTITY inside XLSX XML part$",
            "внутри книги Excel есть объявления DOCTYPE или ENTITY: сам Excel их не пишет, а программа не "
            "читает",
        ),
        (
            r"^Malformed XML inside XLSX: .+$",
            "книга Excel повреждена: откройте её в Excel и сохраните заново",
        ),
        (
            rf"^Malformed XLSX [^:]+: (?P<raw>{_Q})$",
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
            r"^(?P<file>.+) has (?P<n>\d+) sheets with a KS-6a table \((?P<sheets>.+)\): save the whole "
            r"journal as one sheet$",
            "{file}: журнал КС-6а разложен по нескольким листам: {sheets}. Соберите его на одном листе",
        ),
        (
            r"^KS-2 table (?P<file>.+?) does not state the (?:quantity of the work|unit price|cost of the work): "
            r"(?P<column>.+)$",
            "{file}: в акте нет нужной графы. Программе нужны количество, цена и стоимость работ по договору: "
            "в рублях, без НДС, не в базисных ценах и не нарастающим итогом ({column})",
        ),
        (
            r"^(?:KS-2 table |KS-6a journal |Estimate table )?(?P<file>.+?) has several columns for the .+?: "
            r"(?P<columns>.+)$",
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
            r"^KS-2 table (?P<file>.+?), row (?P<row>\d+) begins another act or table: save each act as its "
            r"own file$",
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
        # An estimate laid out as a table (provero/estimate_table.py)
        (
            r"^Could not locate the columns of an estimate \(work, volume, cost\) in (?P<file>.+)$",
            "{file}: не найдена таблица сметы. Нужны графы с наименованием или шифром работ, объёмом и "
            "стоимостью. Локальную смету выгрузите из сметной программы в файл .gge",
        ),
        (
            r"^(?P<file>.+) has (?P<n>\d+) sheets with an estimate: save the one in force on its own$",
            "{file}: смета есть на нескольких листах ({n}). Сохраните отдельным файлом ту, которая действует",
        ),
        (
            r"^Estimate table (?P<file>.+?) does not state the (?:volume|cost): (?P<columns>.+)$",
            "{file}: в смете нет нужной графы. Программе нужны объём и стоимость каждой позиции: в рублях, без "
            "НДС, не в базисных ценах и не по выполненным работам. В файле есть только {columns}",
        ),
        (
            r"^(?P<file>.+) is a draft of a contract estimate: its prices are those before the purchase$",
            "{file}: это проект сметы контракта, цены в нём до снижения на закупке. Нужна смета, "
            "подписанная с контрактом",
        ),
        (
            r"^(?P<file>.+) is a printed local estimate: the check reads one from its \.gge file$",
            "{file}: это печатная форма локальной сметы. Выгрузите смету из сметной программы в файл .gge "
            "или передайте смету контракта",
        ),
        (
            r"^(?P<file>.+) is not an estimate: it calls itself (?P<what>.+)$",
            "{file}: это не смета. Судя по заголовку, это другой документ: акт, справка КС-3 или журнал КС-6а",
        ),
        (
            rf"^Estimate table (?P<file>.+?), row (?P<row>\d+): (?P<text>{_Q}) is no figure$",
            "{file}, строка {row}: {text} не читается как число",
        ),
        (
            r"^Estimate table (?P<file>.+?), row (?P<row>\d+) has a volume, a price or a cost below zero$",
            "{file}, строка {row}: объём, цена или стоимость меньше нуля. Нужна смета, где исключённые работы "
            "уже вычтены из объёмов",
        ),
        (
            r"^Estimate table (?P<file>.+?), row (?P<row>\d+): (?P<qty>.+) by (?P<price>.+) is not (?P<cost>.+)$",
            "{file}, строка {row}: объём {qty} на цену {price} не даёт стоимость {cost}",
        ),
        (
            r"^Estimate table (?P<file>.+?), row (?P<row>\d+) has a cost of no named work$",
            "{file}, строка {row}: стоимость есть, а работа не названа",
        ),
        (
            r"^Estimate table (?P<file>.+?), row (?P<row>\d+) is not filled in: volume=.*$",
            "{file}, строка {row}: заполнена не полностью. У позиции сметы нужны объём и стоимость",
        ),
        (
            r"^Estimate table (?P<file>.+) has no position with a volume and a cost$",
            "{file}: в смете нет ни одной позиции с объёмом и стоимостью",
        ),
        (
            r"^Estimate table (?P<file>.+) states no total without VAT under its positions$",
            "{file}: под позициями нет итога сметы без НДС. По нему программа проверяет, что прочитала каждую "
            "строку один раз: добавьте строку «Итого»",
        ),
        (
            rf"^Estimate table (?P<file>.+): the prices hold VAT, for the costs come to (?P<sum>{_NUM})$",
            "{file}: цены в смете с НДС, стоимости позиций в сумме дают {sum} ₽ вместе с налогом. В актах "
            "КС-2 цены без НДС: нужны графы цены и стоимости без НДС",
        ),
        (
            rf"^Estimate table (?P<file>.+): the costs of the positions come to (?P<sum>{_NUM}), above its own "
            rf"total (?P<total>{_NUM})$",
            "{file}: стоимости позиций в сумме дают {sum} ₽, больше итога сметы {total} ₽. Либо строка стоит "
            "дважды (например, заголовок с суммой и работы под ним), либо итог уменьшен коэффициентом, а цены "
            "позиций нет",
        ),
        (
            r"^Estimate cells (?P<cells>.+) in (?P<file>.+) show other digits than they hold \(a number "
            r"format\): save the sheet as values and load it again$",
            "{file}: в ячейках {cells} видно не то число, которое в них записано: так настроен формат. "
            "Сохраните лист как значения и загрузите снова",
        ),
        (
            r"^(?P<file>.+) is (?P<kind>.+), not a table \(\.xlsx, \.csv\) or (?P<format>XML|JSON)$",
            "{file}: это {kind}. Программа читает таблицы .xlsx и .csv и файлы {format}: сохраните документ в одном "
            "из этих форматов",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) states only the volume of one period: (?P<columns>.+)$",
            "{file}: в журнале есть объём только за один период ({columns}). Нужен объём с начала "
            "строительства",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) states only the quantity of the estimate, not the quantity done$",
            "{file}: в журнале есть объём только по смете. Нужен выполненный объём с начала строительства",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) has no column of the volume done: (?P<columns>.+)$",
            "{file}: в журнале нет графы с выполненным объёмом, есть только {columns}",
        ),
        (
            r"^Could not locate KS-6a columns \(Код, Накопленный объём\) in (?P<file>.+)$",
            "{file}: не найдена таблица журнала КС-6а. Нужны графа с шифром, номером позиции по смете или "
            "наименованием работ и графа с выполненным объёмом",
        ),
        (
            r"^Negative or non-finite KS-6a quantity for (?P<code>.+): (?P<value>.+)$",
            "в журнале КС-6а объём для {code} меньше нуля или не число: {value}",
        ),
        (
            r"^Value out of range for KS-6a quantity of (?P<code>.+): (?P<raw>.+)$",
            "в журнале КС-6а объём для {code} больше десяти триллионов: {raw}",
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
            rf"^KS-6a journal (?P<file>.+?), row (?P<row>\d+): (?P<reason>(?:the captions )?{_Q} .+)$",
            "{file}, строка {row}: {reason}",
        ),
        (
            rf"^(?P<column>{_Q}) names no year, and it takes one to tell what was done before (?P<day>\S+)$",
            "заголовок {column} не называет год, и не видно, сделано ли это до {day}. Допишите год в заголовки "
            "месяцев",
        ),
        (
            r"^KS-6a journal (?P<file>.+?): the caption (?P<column>.+) names no year, and the works of act "
            rf"(?P<act>{_Q}) begin on (?P<day>\S+): write the year into the captions of the months$",
            "в журнале КС-6а {file} заголовок {column} не называет год, а работы акта {act} начались {day}. "
            "Допишите год в заголовки месяцев: иначе не видно, вошли ли в журнал сами проверяемые акты",
        ),
        (
            rf"^KS-6a journal (?P<file>.+?) has the volumes of act (?P<act>{_Q}), which is under check, in the "
            rf"column (?P<column>{_Q}): leave out the columns of the acts under check$",
            "в журнале КС-6а {file} уже есть объёмы проверяемого акта {act}: графа {column}. Передайте журнал "
            "без граф проверяемых актов, иначе их объёмы посчитаются дважды",
        ),
        (
            rf"^(?P<column>{_Q}) is (?P<own>{_NUM}), and no column tells how much of it was done before "
            r"(?P<day>\S+)$",
            "в графе {column} стоит {own}, и по графам не видно, сколько из этого сделано до {day}. Разделите "
            "объём по месяцам или дайте журнал на этот день",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) goes on into the time of the acts under check: (?P<columns>.+), and "
            rf"the works of act (?P<act>{_Q}) begin on (?P<day>\S+)\. Add --ks6a-before (?P<before>\S+) to count "
            r"only what was done earlier, or --ks6a-before (?P<after>\S+) when these acts are not in the journal "
            r"yet$",
            "в журнале КС-6а {file} есть объёмы за время проверяемых актов: {columns}. Работы акта {act} "
            "начались {day}. Если эти объёмы и есть работы проверяемых актов, добавьте ключ --ks6a-before "
            "{before}: программа возьмёт сделанное раньше. Если проверяемых актов в журнале нет, добавьте "
            "--ks6a-before {after}",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) has volumes later than --ks6a-before (?P<before>\S+) and earlier than "
            rf"the acts under check: (?P<columns>.+), and the works of act (?P<act>{_Q}) begin on (?P<day>\S+)\. "
            r"Give --ks6a-before (?P<after>\S+), or add the acts of that time$",
            "в журнале КС-6а {file} есть объёмы позже ключа --ks6a-before {before} и раньше проверяемых актов: "
            "{columns}. Работы акта {act} начались {day}, и эти объёмы не попали бы ни в прошлые, ни в "
            "проверяемые. Укажите --ks6a-before {after} или добавьте акты за это время",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) states one volume a work and no months: --ks6a-before is for a table$",
            "в журнале КС-6а {file} у каждой работы один объём, месяцев в нём нет. Ключ --ks6a-before нужен "
            "журналу в таблице, с графами по месяцам",
        ),
        (
            rf"^--ks6a-before takes a month or a day, not (?P<raw>{_Q})$",
            "ключу --ks6a-before нужен месяц (2026-01) или день (2026-01-15), а стоит {raw}",
        ),
        (
            r"^--ks6a-before needs the journal: --ks6a$",
            "ключ --ks6a-before делит журнал КС-6а по дню: добавьте сам журнал ключом --ks6a",
        ),
        (
            rf"^the captions (?P<column>{_Q}) and (?P<columns>{_Q}) do not tell whether one volume is inside "
            r"the other$",
            "из заголовков {column} и {columns} не видно, входит ли один объём в другой. Допишите в них сроки "
            "или добавьте графу «Выполнено с начала строительства»",
        ),
        (
            rf"^(?P<column>{_Q}) is (?P<own>{_NUM}) and the other columns come to (?P<total>{_NUM}): name its "
            r"time$",
            "в графе {column} объём {own}, а остальные графы дают {total}. Напишите в заголовке, за какое "
            "время этот объём: «Выполнено с начала строительства» или, например, «Выполнено за март 2026»",
        ),
        (
            rf"^(?P<column>{_Q}) is (?P<own>{_NUM}) and the other columns come to (?P<total>{_NUM}): name what "
            r"it is of$",
            "в графе {column} объём {own}, а остальные графы дают {total}. Напишите в заголовке, что это за "
            "объём, например «Количество по смете»",
        ),
        (
            rf"^(?P<column>{_Q}) is (?P<own>{_NUM}) and the columns before it come to (?P<total>{_NUM}): name "
            r"their year$",
            "в графе {column} объём {own}, а графы перед ней дают {total}. Допишите год в их заголовках, "
            "например «Декабрь 2025»",
        ),
        (
            r"^KS-6a journal (?P<file>.+), row (?P<row>\d+) begins another table: save the whole journal as "
            r"one table$",
            "{file}: со строки {row} начинается другая таблица с объёмами. Соберите журнал в одну таблицу с "
            "общей шапкой",
        ),
        (
            r"^KS-6a journal (?P<file>.+): column (?P<letter>\w+) \((?P<column>.+)\) holds figures and its "
            r"caption does not say what they are$",
            "{file}: в графе {letter} ({column}) стоят числа, а заголовок не говорит, какие. Подпишите графу, "
            "например «Выполнено за март 2026», или удалите её",
        ),
        (
            r"^KS-6a journal (?P<file>.+): column (?P<letter>\w+) holds figures and has no caption$",
            "{file}: в графе {letter} стоят числа, а заголовка у неё нет. Подпишите графу, например "
            "«Выполнено за март 2026», или удалите её",
        ),
        (
            rf"^KS-6a journal (?P<file>.+?), row (?P<row>\d+) counts in (?P<one>{_Q}) and the caption of the "
            rf"volume in (?P<other>{_Q})$",
            "{file}, строка {row}: единица измерения {one}, а в заголовке графы с объёмом указано {other}. "
            "Приведите их к одной",
        ),
        (
            r"^KS-6a journal (?P<file>.+?) counts the volumes in several units: (?P<columns>.+)$",
            "{file}: в графах с объёмом разные единицы измерения: {columns}. Приведите их к одной",
        ),
        (
            r"^(?:--price-scale must be a positive Decimal|price_scale must be a finite Decimal > 0)$",
            "--price-scale: укажите число больше нуля",
        ),
        (
            r"^price_scale must have at most (?P<n>\d+) decimal places$",
            "--price-scale: не больше {n} знаков после запятой",
        ),
        (
            r"^price_spread must be from 0 to (?P<n>\d+) percent$",
            "--price-spread: укажите процент от 0 до {n}",
        ),
        (
            r"^The copy of the estimate would not keep its positions as the original has them$",
            "с этим --price-scale позиции сметы с близкими ценами в копии слились бы. Файлы не записаны, "
            "возьмите другой множитель",
        ),
        (
            r"^The copy would not get the answer of the original: (?P<places>.+)$",
            "копия получила бы не тот ответ, что оригинал ({places}). Файлы не записаны. Повторите без --salt "
            "или с другим --price-scale",
        ),
        (
            r"^The folder (?P<dir>.+) already holds files: (?P<files>.+)$",
            "в папке {dir} уже лежат файлы: {files}. Возьмите новую или пустую папку, чтобы вместе с копией не "
            "отдать лишнее",
        ),
        (r"^The check cannot read the act (?P<file>.+?): (?P<reason>.+)$", "акт {file}: {reason}"),
        (
            r"^shift_days must be at most (?P<n>\d+) either way$",
            "--shift-days: не больше {n} дней в любую сторону",
        ),
        (
            r"^(?P<option>--[a-z0-9-]+) names the file of (?P<other>--[a-z0-9-]+): (?P<path>.+)$",
            "{option} указывает на файл, который уже занят ключом {other}: {path}. Он остался бы без своего "
            "содержимого, выберите другое имя",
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
        (
            r"^\[Errno \d+\] (?:No such file or directory|Not a directory): (?P<path>.+)$",
            "файл не найден: {path}",
        ),
        (r"^\[Errno \d+\] Is a directory: (?P<path>.+)$", "это папка, а нужен файл: {path}"),
        (
            r"^\[Errno \d+\] Permission denied: (?P<path>.+)$",
            "нет доступа к файлу {path}: возможно, он открыт в другой программе",
        ),
        (r"^'utf-8' codec can't decode .+$", "файл должен быть в кодировке UTF-8"),
        (rf"^Missing field (?P<name>{_Q})$", "в файле нет поля {name}"),
        (
            rf"^Field (?P<name>{_Q}) must be a strict JSON boolean, got .+$",
            "поле {name}: нужно true или false",
        ),
        (r"^--package JSON must be an object$", "--package: в файле JSON нужен объект с полями"),
        (
            r"^--proof-json must contain a JSON array of hex hash strings$",
            "--proof-json: в файле JSON нужен список хешей строками",
        ),
        (r"^Signing key file (?P<path>.+) is empty$", "файл ключа подписи {path} пуст"),
        (
            r"^Signing key file (?P<path>.+) is not a text; make one with: (?P<cmd>.+)$",
            "в файле ключа подписи {path} не текст; создайте ключ командой {cmd}",
        ),
        (
            r"^PROVERO_SIGNING_KEY environment variable is set but empty$",
            "переменная окружения PROVERO_SIGNING_KEY задана, но пуста",
        ),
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
            rf"^Negative value disallowed for (?P<field>.+): (?P<value>{_NUM})$",
            "{field} меньше нуля ({value})",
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
            r"^KS-2 act has no number: attribute actId is missing or empty$",
            "в акте нет номера (actId). По номеру программа узнаёт повторный акт, а 1С находит документ, "
            "который оплачивают: впишите его",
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
            rf"^Price index must be strictly positive for (?P<field>.+), got (?P<value>{_NUM})$",
            "{field} не больше нуля ({value})",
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
            rf"^(?:Invalid|Non-finite) decimal value for (?P<field>.+?): (?P<raw>{_Q})$",
            "{field}: вместо числа стоит {raw}",
        ),
        (
            r"^Value out of range for (?P<field>.+?): (?P<raw>.+)$",
            "{field} больше десяти триллионов ({raw})",
        ),
        (
            r"^More than (?P<n>\d+) digits in (?P<field>.+)$",
            "{field} длиннее {n} цифр",
        ),
        (r"^Missing decimal value for (?P<field>.+)$", "{field}: число не указано"),
        (r"^Invalid decimal for (?P<field>.+?): (?P<raw>.+)$", "{field}: вместо числа стоит {raw}"),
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
        (
            rf"^Estimate item number (?P<number>{_Q}) missing required <Code>$",
            "у позиции сметы с номером {number} нет шифра (элемента <Code>)",
        ),
        (
            r"^Estimate <(?P<tag>[^>]+)> has neither a rate code nor a name$",
            "у позиции сметы <{tag}> нет ни шифра, ни наименования",
        ),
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
            r"^(?P<expat>[A-Za-z][A-Za-z ()-]+): line (?P<line>\d+), column (?P<col>\d+)$",
            "ошибка синтаксиса XML ({expat}): строка {line}, позиция {col}",
        ),
        # Policy decisions (provero/camel_guard.py)
        (
            r"^OWASP ASI01 blocked: privileged action 'approve_payment' refused untrusted argument 'iban' "
            r"from source 'contractor_pdf'\.$",
            "расчётный счёт получателя взят из документа подрядчика. Платить можно только на счёт из "
            "справочника 1С: сверьте реквизиты с договором",
        ),
        (
            r"^OWASP ASI01 blocked: privileged action 'approve_payment' refused untrusted argument 'iban' "
            rf"from source (?P<src>{_Q})\.$",
            "расчётный счёт получателя взят из источника {src}, которому платёж не доверяет. Платить можно "
            "только на счёт из справочника 1С: сверьте реквизиты с договором",
        ),
        (
            rf"^OWASP ASI01 blocked: privileged action (?P<action>{_Q}) refused untrusted argument "
            rf"(?P<arg>{_Q}) from source (?P<src>{_Q})\.$",
            "действие {action} отклонено: значение {arg} пришло из недоверенного источника {src}",
        ),
        (
            rf"^OWASP ASI01 blocked: adversarial directive (?P<directive>{_Q}) detected in untrusted "
            r"document payload\.$",
            "в тексте подрядчика есть команда для программы: {directive}. Текст документа не может "
            "распоряжаться оплатой: выясните, кто и зачем её вписал",
        ),
        (
            rf"^Privileged action (?P<action>{_Q}) is never permitted autonomously under level "
            r"(?P<level>\S+); human approval required\.$",
            "действие {action} на уровне {level} программа сама не выполняет: решает человек",
        ),
        (
            rf"^Amount (?P<amount>{_NUM}) RUB exceeds hard ruin boundary (?P<limit>{_NUM}) RUB; "
            r"mandatory human sign-off required\.$",
            "сумма {amount} ₽ выше лимита {limit} ₽: платёж подписывает ответственное лицо",
        ),
        (
            rf"^Amount (?P<amount>{_NUM}) RUB exceeds autonomy level (?P<level>\S+) ceiling "
            rf"\((?P<ceiling>{_NUM}) RUB\); escalated to Evidence-Diff HITL\.$",
            "сумма {amount} ₽ выше {ceiling} ₽, которые программа пропускает без подписи на уровне {level}: "
            "решает человек",
        ),
        (
            r"^Action 'approve_payment' authorized under (?P<level>\S+)\.$",
            "данные платежа из доверенных источников, известных команд в тексте подрядчика нет, сумма в "
            "пределах уровня {level}",
        ),
        (
            rf"^Action (?P<action>{_Q}) authorized under (?P<level>\S+)\.$",
            "действие {action} разрешено на уровне {level}",
        ),
        (
            rf"^Action (?P<action>{_Q}) is not registered in policy allowlist\.$",
            "действия {action} нет в списке разрешённых",
        ),
        (
            rf"^Role (?P<role>{_Q}) is not in allowed_roles for privileged action (?P<action>{_Q})\.$",
            "роли {role} не разрешено действие {action}",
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
        (r"^Unreadable row (?P<row>\d+)$", "строка {row} не читается"),
        (r"^Index mismatch at position (?P<row>\d+)$", "запись {row} стоит не на своём месте"),
        (r"^Broken hash chain at index (?P<row>\d+)$", "запись {row} не продолжает предыдущую"),
        (r"^Payload tampered at index (?P<row>\d+) \(hash mismatch\)$", "запись {row} изменена"),
        (
            r"^Entries truncated below anchored size (?P<size>\d+)$",
            "записей меньше, чем было заверено: {size}",
        ),
        (
            r"^Anchored Merkle root mismatch at size (?P<size>\d+)$",
            "записи не те, что были заверены ({size})",
        ),
        (
            r"^Anchored root HMAC verification failed at size (?P<size>\d+)$",
            "подпись под заверенными записями ({size}) не сходится",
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
        # The lot of what to measure (provero/lot.py) and its check (provero/notary.py)
        (
            r"^A lot needs the KS-6a journal: --ks6a, or --no-prior-acts when nothing was billed$",
            "для жребия нужен журнал КС-6а (--ks6a) или отметка, что прошлых актов не было (--no-prior-acts)",
        ),
        (
            r"^--after and --prior-accepted exclude each other$",
            "укажите либо прошлый жребий (--after), либо что прошлые объёмы приняты без жребия "
            "(--prior-accepted)",
        ),
        (
            r"^The check found (?P<n>\d+) discrepancies: a lot is for acts fine to pay$",
            "в жребий идут акты, которые можно оплатить, а проверка нашла расхождения ({n}). Сначала "
            "разберите отчёт команды audit",
        ),
        (
            r"^The acts leave no new money on the contractor's word: there is nothing to draw$",
            "новых денег на слове подрядчика в этих актах нет: их объёмы уже прошли жребий или приняты без "
            "него",
        ),
        (
            r"^More than 100 trillion roubles on the contractor's word: check the estimate$",
            "на слове подрядчика больше ста триллионов рублей: проверьте цены и объёмы сметы",
        ),
        (
            r"^KS-6a journal has volumes the lot cannot place in the estimate: (?P<names>.+)$",
            "в журнале КС-6а есть объёмы, которые не относятся ни к одной позиции сметы: {names}. Их деньги "
            "прошли бы мимо жребия. Уточните журнал или примите прошлые объёмы без жребия (--prior-accepted)",
        ),
        (
            r"^The earlier lot has not been drawn yet$",
            "прошлый жребий ещё не брошен: сначала выполните для него команду draw",
        ),
        (
            rf"^The earlier lot is of object (?P<earlier>{_Q}), not (?P<object>{_Q})$",
            "прошлый жребий составлен по объекту {earlier}, а смета — по объекту {object}",
        ),
        (
            r"^State one of the two: --loss-limit or --measurements$",
            "укажите одно из двух: предел потерь в рублях (--loss-limit) или сколько обмеров в среднем вы "
            "готовы сделать (--measurements)",
        ),
        (r"^--measurements must be a whole number from 1$", "--measurements: укажите целое число от 1"),
        (
            r"^--loss-limit must be a positive amount of roubles in whole kopecks$",
            "--loss-limit: укажите сумму в рублях больше нуля, не мельче копейки",
        ),
        (
            r"^The list of the lot is larger than the (?P<n>\d+) MiB the program reads back$",
            "в списке слишком много позиций: файл вышел бы больше {n} МиБ, которые программа прочитает обратно",
        ),
        (r"^The file is not a lot \((?P<format>.+)\)$", "это не файл жребия (формат {format})"),
        (
            r"^The lot does not pass its own check: (?P<reason>.+)$",
            "файл жребия не проходит проверку: {reason}",
        ),
        (
            r"^The lot has been drawn already: verify-lot checks it$",
            "жребий уже брошен: проверить его можно командой verify-lot",
        ),
        (
            r"^The rates in force from (?P<rates_day>\S+) may have been known on (?P<list_day>\S+), the day of the "
            r"list: the lot takes the first ones in force from (?P<first_day>\S+) or later$",
            "курсы, действующие с {rates_day}, могли быть известны {list_day}, в день списка. Жребий бросают по "
            "первым курсам, действующим с {first_day} или позже",
        ),
        (
            r"^The rates in force from (?P<rates_day>\S+) may have been known on (?P<list_day>\S+), the day of the "
            r"list$",
            "курсы, действующие с {rates_day}, могли быть известны {list_day}, в день списка",
        ),
        (
            r"^The rates in force from (?P<rates_day>\S+) are too late for the list of (?P<list_day>\S+): the lot "
            r"takes the first ones in force from (?P<first_day>\S+) or later$",
            "курсы, действующие с {rates_day}, для списка от {list_day} слишком поздние. Жребий бросают по первым "
            "курсам, действующим с {first_day} или позже",
        ),
        (
            r"^The file is not the official rates of the Bank of Russia for a day \(XML_daily\.asp\)$",
            "это не файл курсов Банка России на день (XML_daily.asp)",
        ),
        (r"^The rate of (?P<name>\S+) must be above zero$", "курс {name} должен быть больше нуля"),
        (
            r"^The rate of (?P<name>\S+) is not an official rate$",
            "курс {name} не похож на официальный курс Банка России",
        ),
        (r"^The file of rates has no (?P<names>.+)$", "в файле курсов нет: {names}"),
        (
            r"^The file of rates names (?P<name>\S+) more than once$",
            "в файле курсов валюта {name} указана больше одного раза",
        ),
        (
            r"^The file has a field missing, extra or of another type$",
            "в файле не хватает поля, есть лишнее или поле другого вида",
        ),
        (
            r"^The list has a field missing, extra or of another type$",
            "в списке не хватает поля, есть лишнее или поле другого вида",
        ),
        (
            r"^The draw has a field missing, extra or of another type$",
            "в жребии не хватает поля, есть лишнее или поле другого вида",
        ),
        (
            rf"^(?P<name>\S+) is no date: (?P<raw>{_Q})$",
            "{name}: вместо даты вида 2026-12-22 стоит {raw}",
        ),
        (r"^(?P<name>\S+) is not a SHA-256$", "{name}: это не SHA-256"),
        (r"^(?P<name>\S+) must be texts$", "{name}: нужен список текстов"),
        (
            r"^Every act of the list needs its НомерАкта, ДатаАкта and КонтрольнаяСуммаАктаSHA256$",
            "у каждого акта списка нужны НомерАкта, ДатаАкта и КонтрольнаяСуммаАктаSHA256",
        ),
        (
            rf"^ПределПотерьРуб must be a sum above zero: (?P<raw>{_Q})$",
            "ПределПотерьРуб: нужна сумма больше нуля вида 1000000.00, а стоит {raw}",
        ),
        (r"^Position (?P<n>\d+) of the list is damaged$", "позиция {n} списка записана неверно"),
        (
            rf"^ИтогоНаСловеРуб (?P<raw>{_Q}) is not the sum of the positions, (?P<sum>{_NUM})$",
            "ИтогоНаСловеРуб {raw} не равно сумме позиций, {sum} ₽",
        ),
        (r"^КурсыРуб must name the rates of USD, EUR and CNY$", "КурсыРуб: нужны курсы USD, EUR и CNY"),
        (
            r"^Rates in force from (?P<rates_day>\S+) cannot decide a list of (?P<list_day>\S+): the first ones set "
            r"after that day do$",
            "курсы, действующие с {rates_day}, не подходят списку от {list_day}: жребий бросают по первым курсам, "
            "установленным после этого дня",
        ),
        (
            r"^БудниБезКурсов must name the weekdays without rates: (?P<days>.+)$",
            "БудниБезКурсов: здесь должны стоять будни без курсов ({days})",
        ),
        (
            r"^ПозицииКОбмеру do not follow from the list and the rates: they are \[(?P<drawn>.*)\]$",
            "ПозицииКОбмеру не следуют из списка и курсов: по расчёту это [{drawn}]",
        ),
        (
            r"^The rates of the draw are not those of the file, in force from (?P<rates_day>\S+)$",
            "курсы в жребии не те, что в файле Банка России: он действует с {rates_day}",
        ),
        (
            r"^The lot has not been drawn yet: there are no rates to compare$",
            "жребий ещё не брошен: сверять курсы не с чем",
        ),
        (
            r"^The list does not match its SHA-256: it was changed after it was sealed$",
            "список не сходится со своим отпечатком SHA-256: его изменили после составления",
        ),
        (r"^Strict I-JSON check failed: (?P<error>.+)$", "{error}"),
        # A protocol for 1C read by the notary (provero/notary.py)
        (
            r"^No signing key was given: the seal alone does not tell who made the protocol$",
            "нужен ключ подписи: --signing-key-file или PROVERO_SIGNING_KEY. Контрольную сумму может пересчитать "
            "любой, поэтому без ключа не видно, кто составил протокол. Проверить только целость файла: --without-key",
        ),
        (r"^The signing key is empty$", "ключ подписи пустой"),
        (
            r"^--without-key leaves the signature out: give it without --signing-key-file$",
            "ключ --without-key проверяет файл без подписи. С --signing-key-file и --require-hmac он не сочетается: "
            "оставьте что-то одно",
        ),
        (r"^Protocol root must be a JSON object$", "это не протокол: в файле нет объекта JSON"),
        (
            rf"^ФорматОбмена must be (?P<format>\S+), got (?P<raw>{_WRITTEN})$",
            "ФорматОбмена: нужен {format}, а стоит {raw}",
        ),
        (
            r"^ИдентификаторПротокола is missing or shorter than 8 characters$",
            "ИдентификаторПротокола: номера нет, или он короче 8 знаков",
        ),
        (r"^(?P<name>ДатаФормированияUTC|РегистрДоказательств) is missing$", "{name}: в протоколе этого нет"),
        (
            rf"^ДатаФормированияUTC is no moment of time: (?P<raw>{_WRITTEN})$",
            "ДатаФормированияUTC: вместо времени стоит {raw}",
        ),
        (
            r"^The protocol is (?P<age>\d+) s old, and no more than (?P<most>\d+) s are allowed$",
            "протоколу {age} с, а разрешено не больше {most} с",
        ),
        (
            r"^The protocol is dated (?P<ahead>\d+) s from now, in the future$",
            "протокол датирован будущим: до этого времени ещё {ahead} с",
        ),
        (
            r"^The text does not match its SHA-256: the protocol was changed after it was made$",
            "текст не сходится с контрольной суммой SHA-256: протокол изменили",
        ),
        (r"^The protocol is not signed$", "протокол не подписан"),
        (
            rf"^The signature is not of this key: the protocol names key (?P<named>{_Q}), this key is (?P<this>{_Q})$",
            "подпись сделана не этим ключом: протокол называет ключ {named}, а проверяли ключом {this}",
        ),
        (
            r"^The signature is not of this key, or the protocol was changed$",
            "подпись сделана не этим ключом, или протокол изменили",
        ),
        (
            rf"^(?P<name>\S+) must be a non-negative kopeck amount \(0\.01\), got (?P<raw>{_WRITTEN})$",
            "{name}: нужна сумма с копейками, как 0.01, а стоит {raw}",
        ),
        (
            rf"^The overpayment (?P<proven>{_NUM}) and the reserve (?P<reserve>{_NUM}) do not make the total "
            rf"(?P<total>{_NUM})$",
            "переплата {proven} ₽ и резерв {reserve} ₽ вместе не дают итога {total} ₽",
        ),
        (
            rf"^(?P<name>\S+) is (?P<sum>{_NUM}), and its rows come to (?P<rows>{_NUM})$",
            "{name}: {sum} ₽, а строки складываются в {rows} ₽",
        ),
        (r"^СтрокиРасхождений must be a list$", "СтрокиРасхождений: нужен список"),
        (
            r"^ПроверенныеАкты must be a list and КонтрольнаяСуммаСметыSHA256 a SHA-256$",
            "протокол не называет документы: нужны список ПроверенныеАкты и КонтрольнаяСуммаСметыSHA256",
        ),
        (
            r"^(?P<name>\S+) must be empty or a SHA-256$",
            "{name}: должна быть пустая строка или контрольная сумма SHA-256",
        ),
        (
            r"^ПараметрыПроверки must be an object$",
            "ПараметрыПроверки: нужен объект JSON",
        ),
        (
            r"^Every checked act needs its НомерАкта and КонтрольнаяСуммаАктаSHA256$",
            "у каждого проверенного акта нужны НомерАкта и КонтрольнаяСуммаАктаSHA256",
        ),
        (
            rf"^The sums of act (?P<act>{_Q}) do not add up: (?P<net>{_WRITTEN}), (?P<vat>{_WRITTEN}), "
            rf"(?P<gross>{_WRITTEN})$",
            "суммы акта {act} не сходятся: без НДС {net}, НДС {vat}, с НДС {gross}",
        ),
        (
            rf"^ВнутреннийВердикт is unknown: (?P<raw>{_WRITTEN})$",
            "ВнутреннийВердикт: такого вердикта нет ({raw})",
        ),
        (
            rf"^The verdict (?P<verdict>\w+) has the status (?P<status>\w+), and the protocol says "
            rf"(?P<raw>{_WRITTEN})$",
            "вердикту {verdict} соответствует статус {status}, а в протоколе стоит {raw}",
        ),
        (
            rf"^(?P<name>ЗапретОплаты) must be true or false, got (?P<raw>{_WRITTEN})$",
            "{name}: нужно true или false, а стоит {raw}",
        ),
        (
            r"^The verdict VERIFIED allows payment, and ЗапретОплаты stops it$",
            "вердикт VERIFIED разрешает оплату, а ЗапретОплаты её останавливает",
        ),
        (
            rf"^The verdict (?P<verdict>{_WRITTEN}) stops payment, and ЗапретОплаты allows it$",
            "вердикт {verdict} останавливает оплату, а ЗапретОплаты её разрешает",
        ),
        (
            r"^A protocol that allows payment has an overpayment or rows of findings$",
            "протокол разрешает оплату, а в нём есть переплата или строки расхождений",
        ),
        (
            r"^A protocol that allows payment states reasons to stop it$",
            "протокол разрешает оплату, а в нём стоят причины запрета",
        ),
        (
            r"^A protocol that allows payment was made without the KS-6a journal$",
            "протокол разрешает оплату, а журнал КС-6а не передан",
        ),
        (
            r"^A protocol that allows payment names no checked act$",
            "протокол разрешает оплату, а проверенных актов в нём нет",
        ),
        (
            r"^A protocol that allows payment counts an act that is not in order$",
            "протокол разрешает оплату, а не все его акты без нарушений",
        ),
        (
            rf"^ВызововLLMНаСмете must be 0, got (?P<raw>{_WRITTEN})$",
            "ВызововLLMНаСмете: смету проверяют правила, здесь всегда ноль, а стоит {raw}",
        ),
        (
            rf"^СтрокПоПозициямМодели must be a count, got (?P<raw>{_WRITTEN})$",
            "СтрокПоПозициямМодели: нужно целое число от нуля, а стоит {raw}",
        ),
        (
            r"^Lines checked by model matches, and no SHA-256 of the file that confirms them$",
            "есть строки по позициям модели, а контрольной суммы файла подтверждений нет",
        ),
        (
            r"^РегистрДоказательств is damaged: the place in the ledger, the SHA-256 or the root$",
            "РегистрДоказательств: место записи, её SHA-256 или корень записаны неверно",
        ),
        (
            r"^КореньМерклаRFC6962 is not the root that was kept$",
            "КореньМерклаRFC6962 не совпадает с сохранённым корнем журнала",
        ),
        (
            r"^The proof does not place the record of the protocol in the ledger$",
            "доказательство не подтверждает, что запись протокола есть в журнале",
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
            r"^Model matches file: confirmed position (?P<key>.+) is not in the estimate$",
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
            r"^Model matches file: larger than the (?P<n>\d+) MiB the program reads$",
            "Файл сопоставлений модели больше {n} МиБ",
        ),
        (
            r"^Model matches file: too many rows or a row that is not an object$",
            "Файл сопоставлений модели: строк больше, чем читает программа, или строка записана неверно",
        ),
        (
            r"^Model matches file: (?P<field>\S+) must be .+$",
            "Файл сопоставлений модели: поле {field} заполнено неверно",
        ),
    )
)


_QUOTED = re.compile(_Q)

# How the core names a figure of a document, «KS2-07:3.qty», and what a person calls it.
_FIGURES = {
    "qty": "объём",
    "unitPrice": "цена",
    "total": "сумма",
    "vatTotal": "НДС",
    "actTotal": "итог",
    "actTotalWithVat": "всего с НДС",
    "basePrice": "базисная цена",
    "Cost": "стоимость",
    "Totals.Current": "стоимость",
    "PerUnit.Current": "цена",
    "index": "индекс",
    "Value": "курс",
    "Nominal": "номинал",
}
_OF_ESTIMATE = {"vatRate": "ставка НДС в смете", "EstimatePrice.Total": "итог сметы"}
_PLACES = tuple(
    (re.compile(pattern, re.DOTALL), words)
    for pattern, words in (
        (r"^ks6a:(?P<line>\d+)\.(?P<name>qty)$", "журнал КС-6а, строка {line}, {name}"),
        (r"^ks6a\.(?P<work>.+)$", "журнал КС-6а, {work}, объём"),
        (r"^(?P<act>.+):(?P<line>\d+)\.(?P<name>qty|unitPrice|total)$", "акт {act}, строка {line}, {name}"),
        (r"^(?P<act>.+)\.(?P<name>vatTotal|actTotal|actTotalWithVat)$", "акт {act}, {name}"),
        (r"^(?P<of>USD|EUR|CNY) (?P<name>Value|Nominal)$", "{name} {of}"),
        (
            r"^(?P<work>.+)\.(?P<name>qty|unitPrice|basePrice|Cost|Totals\.Current|PerUnit\.Current|index)$",
            "позиция сметы {work}, {name}",
        ),
        (r"^(?P<index>\w*[Ii]nde[xk]\w*)$", "индекс сметы {index}"),
    )
)
_IN_ACT = re.compile(r"^\w+ in act (\d+|None), line (.*)$")
# Why a column of an act will not do (act_table._unfit).
_UNFIT = {
    "with VAT": "с НДС",
    "not in roubles": "не в рублях",
    "in base prices": "в базисных ценах",
    "not of this act": "не за этот акт",
}


def _place(field: str) -> str:
    """The figure of a document in the words of a person; the name of an option stays as it is."""
    for pattern, words in _PLACES:
        found = pattern.match(field)
        if found is not None:
            said = found.groupdict()
            if "name" in said:
                said["name"] = _FIGURES[said["name"]]
            return words.format(**said)
    return _OF_ESTIMATE.get(field, field)


def _of_an_act(found: re.Match[str]) -> str:
    act, lines = found.groups()
    if act == "None":
        return "журнал и смета"
    # A finding about the whole act stands at line 0.
    return f"акт {act}" if lines in {"", "0"} else f"акт {act}, строка {lines}"


def _fields(groups: dict[str, str], figures: tuple[str, ...]) -> dict[str, str]:
    fields = {key: _figure(value) if key in figures else _unquote(value) for key, value in groups.items()}
    for of_another_message in ("error", "reason"):
        if of_another_message in fields:
            fields[of_another_message] = detail_ru(groups[of_another_message])
    if "volume" in fields:  # of the journal, which the message has named already
        fields["volume"] = detail_ru(groups["volume"]).removeprefix("журнал КС-6а, ")
    for captions in ("column", "columns", "sheets"):
        if captions in fields:
            fields[captions] = _QUOTED.sub(lambda m: _unquote(m.group(0)), groups[captions])
    if "sheets" in fields:
        fields["sheets"] = fields["sheets"].replace("» (hidden)", "» (скрыт)")
    for name in ("raw", "net", "vat", "gross", "verdict"):
        if fields.get(name) in _NOT_A_TEXT:
            fields[name] = _NOT_A_TEXT[fields[name]]
    if "column" in fields:
        for english, russian in _UNFIT.items():
            fields["column"] = fields["column"].replace(f"» is {english}", f"» {russian}")
    if "expat" in fields:
        fields["expat"] = _EXPAT.get(groups["expat"], "нарушена структура XML")
    if "field" in fields:
        fields["field"] = _place(groups["field"])
    if "places" in fields:
        # «DOUBLE_BILLING in act 1, line 2; …» as the anonymizer says it: a place may be told twice.
        found = (_IN_ACT.sub(_of_an_act, place) for place in groups["places"].split("; "))
        fields["places"] = "; ".join(dict.fromkeys(found))
    if "kind" in fields:
        fields["kind"] = _FILE_KINDS.get(groups["kind"], groups["kind"])
    for name in fields:
        if name.endswith("day"):  # 2026-01-31 -> «31 января 2026 года»
            year, month, day = groups[name].split("-")
            fields[name] = f"{int(day)} {_MONTHS[int(month) - 1]} {year} года"
    if "names" in fields:
        # «1, 2, 5 and 3 more» as gge_parser.listed writes it.
        fields["names"] = _AND_MORE.sub(r" и ещё \1", groups["names"]).replace("(no section)", "вне разделов")
    if "jsonwhat" in fields:
        fields["jsonwhat"] = _JSON.get(groups["jsonwhat"], groups["jsonwhat"])
    if "unit" in fields:
        # "7 100 м3" in a scaled unit means 7 x 100 м3: the sign keeps it from reading as 7100 м3.
        unit = measure(groups["unit"])
        fields["uq"] = f"× {unit}" if unit[:1].isdigit() else unit
        # A position without a unit: its price is «за единицу», and a quantity goes without one.
        fields["unit"] = unit or "единицу"
    if "volumes" in fields:
        # «120.5 м3, 3 × 100 м3»: the core's own list of figures with their units.
        fields["volumes"] = _VOLUME.sub(lambda m: _figure(m.group(0)), measure(groups["volumes"]))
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


def measure(unit: str) -> str:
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
