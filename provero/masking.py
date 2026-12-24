"""How the anonymizer hides one value: a name, a date, an amount in a text.

- The same name gets the same code («ОРГ-0001») in every file of a package, so the documents still
  refer to one another. The table of codes lives in memory and is never written.
- Dates move by a constant number of days away from 1 January 2026, the earlier back and the later
  forward: no act crosses the day its VAT rate changes, and the acts keep their order.
- An amount in the name of a work becomes a code, be it in figures or in words: multiplied, it would
  give the factor away. The amounts the check compares are the business of `provero.price_scale`.
"""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

from provero.figures import figure_or_none
from provero.keys import act_key
from provero.price_scale import PriceScale
from provero.rules import VAT_22_FROM

# The prefix of an act number's code. Findings, corrections and replays link acts by their numbers.
ACT = "АКТ"
_AMOUNT = "СУММА"

# ---- What gives a person or an organization away in free text ---------------------------------------------

_LETTER = "А-Яа-яЁё"
_NAME = r"[А-ЯЁ][а-яё]+"
_DOUBLE = rf"{_NAME}(?:-{_NAME})?"
_INITIALS = r"[А-ЯЁ]\.\s?[А-ЯЁ]\."
_CAPITALS = r"[А-ЯЁ]{3,}(?:-[А-ЯЁ]{3,})?"
# Two parts of an address or more in a row: «г. Москва, ул. Ленина, д. 5».
_ADDRESS_PART = r"\b(?:г|ул|д|корп|стр|пр-т|просп|пер|наб|ш|мкр|обл|р-н|пос|кв|оф)\.\s*[А-ЯЁA-Z0-9][\w\-/]*(?:\s+[А-ЯЁ][\w\-]*)*"
# A street names the place alone, with the house or without: «улица Ленина, д. 5», «Ленинский проспект».
_STREET = r"(?:улиц|проспект|переул|набережн|шоссе|бульвар|проезд|микрорайон)[а-яё]{0,3}"
_HOUSE = r"(?:,?\s*(?:д|дом|корп|корпус|стр|влд|вл)?\.?\s*\d+[\w/]*){0,3}"
# How an organization is called: in quotes, those of a name inside too, or in up to four words with a
# capital letter each.
_IN_QUOTES = r"(?:«[^»\n]{2,80}»{1,2}|\"[^\"\n]{2,80}\"|“[^”\n]{2,80}”|„[^“”\n]{2,80}[“”]|'[^'\n]{2,80}')"
_IN_WORDS_WITH_CAPITALS = r"[А-ЯЁA-Z][\w&-]{0,40}(?:\s+[А-ЯЁA-Z][\w&-]{0,40}){0,3}"
_OF_A_TOWN = rf"(?:\s+(?:города|г\.|района|области)\s+{_DOUBLE}){{0,2}}"
_SHORT_FORM = (
    r"(?:ООО|[ОЗПН]?АО|ФГУП|ГУП|МУП|ФКУ|ФБУ|ТСЖ|ТСН|ЖСК|СНТ|АНО|НКО"
    r"|(?:ФГ|СПБ\s?Г|К?Г|О?Г|М)[БКА](?:Д?О)?У[ЗК]?)"
)
_LONG_FORM = (
    r"(?:(?:(?:не)?публичн|закрыт|открыт)[а-яё]{2,3}\s+)?акционерн[а-яё]{2,3}\s+обществ[а-яё]{1,2}"
    r"|обществ[а-яё]{1,2}\s+с\s+ограниченн[а-яё]{2,3}\s+ответственностью"
    r"|(?:(?:федеральн|государственн|муниципальн|областн|городск|краев|казенн|казённ|бюджетн|автономн|унитарн"
    r"|общеобразовательн|дошкольн|образовательн)[а-яё]{2,3}\s+){1,7}(?:учреждени|предприяти)[а-яё]{1,2}"
    r"(?:\s+(?:здравоохранения|образования|культуры|города\s+[А-ЯЁ][а-яё]+))?"
)
# The whole match is replaced by a code. Public codes of works (ГЭСН, ФЕР, ФСБЦ) match none of these,
# and neither do work names: they hold no initials or patronymics.
_HIDDEN = tuple(
    (re.compile(pattern, flags), prefix)
    for pattern, flags, prefix in (
        (r"\b[\w.%+-]{1,64}@[\w.-]{1,255}\.[^\W\d_]{2,}\b", 0, "EMAIL"),
        (
            r"(?<!\d)(?:\+7|8)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
            r"|\(\d{3,5}\)\s?\d{1,3}-\d\d-\d\d(?!\d)",
            0,
            "ТЕЛ",
        ),
        (r"(?<!\d)\d{20}(?!\d)", 0, "СЧЕТ"),
        # «ИНН 7707083893», «ИНН/КПП 7707083893/770701001», «СНИЛС 112-233-445 95»
        (
            r"\b(?:ИНН|КПП|ОГРНИП|ОГРН|ОКПО|БИК|СНИЛС)(?:\s*/\s*КПП)?\s*[:№#]?\s*"
            r"(?:\d{3}-\d{3}-\d{3}[\s-]\d{2}|\d{8,15}(?:\s*/\s*\d{9})?)\b",
            re.IGNORECASE,
            "РЕКВИЗИТ",
        ),
        # A notice or a contract in the public register of purchases, an identifier of a state contract.
        (r"(?<!\d)\d{17,36}(?!\d)", 0, "НОМЕР"),
        (r"\b\d{2}:\d{2}:\d{6,7}:\d+\b", 0, "УЧАСТОК"),  # a cadastral number
        # «ООО «Ромашка»», «Акционерное общество «Северный трест»», «ГБОУ Школа № 1234», «Монолит-Строй ООО»
        (
            rf"\b(?:(?i:{_SHORT_FORM}|{_LONG_FORM}){_OF_A_TOWN}\s*{_IN_QUOTES}"
            rf"|(?:{_SHORT_FORM}|(?i:{_LONG_FORM}))\s+{_IN_WORDS_WITH_CAPITALS}(?:\s*№\s*\d+)?)",
            0,
            "ОРГ",
        ),
        (rf"(?:{_IN_QUOTES}|\b{_IN_WORDS_WITH_CAPITALS}),?\s+(?:ООО|[ОЗПН]?АО)(?![\w-])", 0, "ОРГ"),
        (rf"\b(?:ЖК|МФК|БЦ|ТЦ|ТРЦ)\s*(?:{_IN_QUOTES}|{_IN_WORDS_WITH_CAPITALS})", 0, "ОБЪЕКТ"),
        (
            r"\b(?:школ|гимнази|лице|больниц|поликлиник|детск[а-яё]{2}\s+сад)[а-яё]{0,3}\s*№\s*\d+",
            re.IGNORECASE,
            "ОБЪЕКТ",
        ),
        (rf"\bИП\s+{_DOUBLE}(?:\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.|(?:\s+{_DOUBLE}){{0,2}})", 0, "ИП"),
        # «Сидоров С. С.», «С.С. Сидоров», «Иванов Иван Иванович», «ИВАНОВ ИВАН ИВАНОВИЧ»
        (
            rf"\b(?:{_DOUBLE}|{_CAPITALS})\s+{_INITIALS}(?![{_LETTER}])|\b{_INITIALS}\s?(?:{_DOUBLE}|{_CAPITALS})"
            rf"|\b{_DOUBLE}\s+{_NAME}\s+{_NAME}(?:ович|евич|ич|овна|евна|ична|инична)\b"
            rf"|\b{_CAPITALS}\s+[А-ЯЁ]{{3,}}\s+[А-ЯЁ]+(?:ОВИЧ|ЕВИЧ|ОВНА|ЕВНА)\b",
            0,
            "ФИО",
        ),
        (rf"{_ADDRESS_PART}(?:\s*,\s*{_ADDRESS_PART})+", 0, "АДРЕС"),
        (
            rf"\b(?:(?:ул|просп|мкр)\.|пр-т|(?i:{_STREET}))\s*[А-ЯЁ][\w-]+(?:\s+[А-ЯЁ][\w-]+){{0,2}}{_HOUSE}"
            rf"|\b[А-ЯЁ][а-яё]+(?:ая|ое|ий|ый|ой)\s+(?:улиц|проспект|переул|набережн|шоссе|бульвар|проезд)"
            rf"[а-яё]{{0,3}}{_HOUSE}",
            0,
            "АДРЕС",
        ),
        (r"\b(?:https?://|www\.)[^\s,;«»\"]+", re.IGNORECASE, "САЙТ"),
    )
)
_CONTRACT = r"\b(?i:дог\.|(?:договор|контракт(?!н)|соглашени|закупк|извещени|аукцион|разрешени)\w*)"
_CONTRACT_NUMBER = rf"[0-9A-Za-z{_LETTER}][\w/.\-]*"
# The first group stays, the second is replaced by a code.
_HIDDEN_AFTER = (
    # «Прораб Кузнецов Олег»: the position stays.
    (
        re.compile(
            r"((?i:\b(?:прораб|мастер|инженер|начальник|директор|представитель|руководитель|технадзор)\w*)"
            r"(?:\s+(?i:участка|объекта|проекта|технадзора|строительного\s+контроля|заказчика|подрядчика))?\s+)"
            rf"({_DOUBLE}(?:\s+{_NAME})?)"
        ),
        "ФИО",
    ),
    # «Договор … № 12/2025», «договор: 12/2025», «по договору подряда 12/2025»: the word stays, and so
    # does the date after a number (dates are shifted apart).
    (re.compile(rf"({_CONTRACT}[^№\n]{{0,60}}№\s*)({_CONTRACT_NUMBER})"), "ДОГОВОР"),
    (re.compile(rf"({_CONTRACT}(?:\s\w+){{0,3}}\s*:\s*)([^\s№][^\n]*)"), "ДОГОВОР"),
    (
        re.compile(
            rf"({_CONTRACT}(?:\s+(?!от\b)[^\W\d]+){{0,2}}\s+)"
            rf"(?!\d\d\.\d\d\.\d{{4}}|ДОГОВОР-)((?=[\w/.\-]*\d){_CONTRACT_NUMBER})"
        ),
        "ДОГОВОР",
    ),
)
# An INN or an OGRN without its label: digits with the control digits of the tax service. Digits before a
# decimal point are an amount.
_DIGITS = re.compile(r"(?<![\d.,])(?:\d{10}|\d{12}|\d{13}|\d{15})(?!\d|[.,]\d)")


def is_inn(text: str) -> bool:
    """The control digits of an INN: 10 digits for an organization, 12 for a person."""
    if not (text.isascii() and text.isdigit()):
        return False
    d = [int(ch) for ch in text]

    def check(weights: tuple[int, ...]) -> int:
        return sum(x * w for x, w in zip(d, weights, strict=False)) % 11 % 10

    if len(d) == 10:
        return check((2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[9]
    return (
        len(d) == 12
        and check((7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[10]
        and check((3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == d[11]
    )


def is_ogrn(text: str) -> bool:
    """The control digit of an OGRN: 13 digits for an organization, 15 for a person in business."""
    if not (text.isascii() and text.isdigit() and len(text) in {13, 15}):
        return False
    return int(text[:-1]) % (len(text) - 2) % 10 == int(text[-1])


# ---- Dates and amounts in free text ----------------------------------------------------------------------

_MONTHS = (
    *("января", "февраля", "марта", "апреля", "мая", "июня"),
    *("июля", "августа", "сентября", "октября", "ноября", "декабря"),
)
# Every spelling the check reads (table_layout.parse_form_date), and some more that a text may hold.
_ISO_DATE = re.compile(r"(?<![\d./-])((?:19|20)\d\d)-(\d{2})-(\d{2})(?!\d|[./-]\d)")
_RU_DATE = re.compile(r"(?<![\d./№-])(?<!№ )(\d{1,2})([./-])(\d{1,2})\2((?:19|20)\d\d)(?!\d|[./-]\d)")
_SHORT_DATE = re.compile(r"(?:(?<=\b(?:от|по|до) )|(?<=\bс ))(\d{2})\.(\d{2})\.(\d{2})(?!\d|[./-]\d)")
_LONG_DATE = re.compile(
    rf"(?<!\d)(\d{{1,2}})([»\"]?\s+)({'|'.join(name[:3] for name in _MONTHS)})[а-я]{{0,5}}\.?(\s+)(\d{{4}})(?!\d)",
    re.IGNORECASE,
)
_MONTH_NUMBERS = {name[:3]: n for n, name in enumerate(_MONTHS, start=1)}
# «01.01.2026-31.01.2026»: the hyphen of a period, without which each date would look like a part of a code.
_PERIOD_HYPHEN = re.compile(r"(?<=[./](?:19|20)\d\d)-(?=\d{1,2}[./]\d{1,2}[./](?:19|20)\d\d)")
# «за январь 2026 г.», «январь-март 2026», «IV квартал 2025»: beside the moved dates of the acts they would
# tell by how much those are moved.
_MONTH_NAME = (
    r"(?:(?:январ|феврал|апрел|июн|июл|сентябр|октябр|ноябр|декабр)[а-яё]{1,3}"
    r"|(?:март|август)(?:а|е|у|ом)?|ма(?:й|я|е|ю|ем))\b"
)
_YEAR_NEXT = r"\s+(?:19|20)\d\d(?!\d)(?:\s?г(?:ода?\b|\.|\b))?"
_QUARTER = r"(?:[IV]{1,3}|[1-4])(?:-?[а-я]{1,2})?\s?(?:квартал[а-я]{0,3}|кв\.)"
_MONTH_OF_A_YEAR = re.compile(
    rf"(?<!\d\s)(?<!\d[»\"]\s)\b{_MONTH_NAME}(?:\s?[-–—,]\s?{_MONTH_NAME}|\s+и\s+{_MONTH_NAME}){{0,11}}{_YEAR_NEXT}"
    rf"|\b{_QUARTER}{_YEAR_NEXT}|(?<=\bза\s)(?:{_MONTH_NAME}|{_QUARTER})"
    r"|(?<![\d.,/-])(?:0[1-9]|1[0-2])\.20[1-3]\d(?![\d.,/-])",
    re.IGNORECASE,
)
_WORD_YEAR = re.compile(r"\s?г(?:ода?|\.)?$")
# The dates of a building are moved by a few years at the most: farther ones could leave the calendar.
MAX_SHIFT_DAYS = 3650

# A number of a text: «1 250 000,00», «1.250.000,00», «1 250 000-00», «32500=00», but not a part of a
# code, a date or a size. Its length is bounded, and so are the numerals in a row: over a long run of
# them the search would take the square of its length.
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,15}(?:[ \u00a0']\d{3,15}){0,9}|\d{1,3}(?:\.\d{3}){2,5}|\d{1,3}(?:,\d{3}){2,5})"
    r"(?:([.,])(\d{1,6})|[-=](\d{2})(?!\d))?(?!\d|[.,]\d)"
)
_ROUBLES_NEXT = re.compile(
    # «250 000) рублей», «от 1250 до 1300 руб.», «12,5 тыс. руб.», «1 250 000 (один миллион …) рублей»
    r"(?:\s?(?:[-–—]|до)\s?\d[\d \u00a0]{0,15}(?:[.,]\d{1,2})?)?\)?\s{0,3}(?:(?:тыс|млн|млрд)[а-я]{0,4}\.?\s{0,3})?"
    rf"(?:руб|₽|р\.|р(?![\w/])|{_AMOUNT}-)",
    re.IGNORECASE,
)
_ROUBLES_BEFORE = re.compile(r"(?:\bруб\w{0,3}\.?|₽)[\s:–-]{0,3}$", re.IGNORECASE)
_KOPECKS_NEXT = re.compile(r"\s{0,3}коп", re.IGNORECASE)
# What the number is a part of, or what it measures: «1050-88», «57х3,5», «22 %», «1000 м2».
_NOT_MONEY_NEXT = re.compile(r"[\w/-]|\s{0,3}(?:%|[кдсм]?м[23²³]?\b|(?:кг|т|г|л|шт|квт)\b)", re.IGNORECASE)
_NOT_MONEY_BEFORE = re.compile(r"(?:[/-]|№\s?)$")
_MONEY_WORD = re.compile(r"\b(?:итог|всего|сумм|стоимост|оплат|цен[аеуы]\b|аванс|удержан)", re.IGNORECASE)
_YEAR = re.compile(r"(?:19|20)\d\d")
_NUMERAL = (
    r"(?:один\w*|одн\w+|дв[ае]\w*|три\w*|четыр\w*|пят\w*|шест\w*|сем\w*|восем\w*|девя\w*|десят\w*|сорок"
    r"|сто|тысяч\w*|миллион\w*|миллиард\w*)\b"
)
# «(один миллион двести тысяч) рублей»
_IN_WORDS = re.compile(rf"\(?\b({_NUMERAL}(?:\s+{_NUMERAL}){{0,20}})\)?(\s+руб\w*\.?)?", re.IGNORECASE)
_THOUSANDS = re.compile(r"\s(?:тысяч|миллион|миллиард)", re.IGNORECASE)


class Masker:
    """Hides values one by one and counts what it has hidden."""

    def __init__(
        self,
        *,
        shift_days: int = 0,
        price_scale: Decimal = Decimal(1),
        price_spread: Decimal = Decimal(0),
        salt: str = "",
        draw: random.Random | None = None,
    ) -> None:
        """`draw` gives the factors of the works within the spread, for a run that has to be repeated;
        without it they come from the system and are nobody's to know."""
        if abs(shift_days) > MAX_SHIFT_DAYS:
            raise ValueError(f"shift_days must be at most {MAX_SHIFT_DAYS} either way")
        self.money = PriceScale(price_scale, price_spread, draw)
        self._shift = timedelta(days=abs(shift_days))
        self._salt = salt
        self._codes: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}
        self.dates_shifted = 0
        self.prices_scaled = 0
        self.pii_patterns_scrubbed = 0

    # ---- Names ----

    def code_for(self, prefix: str, original: str) -> str:
        """The code of a name: a number in the order of appearance, or with a salt a part of a hash
        that a package anonymized apart repeats. Two spellings of one act number are one act."""
        clean = act_key(original) if prefix == ACT else original.strip()
        if not clean:
            return original
        key = (prefix, clean)
        if key not in self._codes:
            if self._salt:
                digest = hashlib.sha256(f"{self._salt}:{prefix}:{clean}".encode()).hexdigest()[:6].upper()
                self._codes[key] = f"{prefix}-{digest}"
            else:
                self._counters[prefix] = self._counters.get(prefix, 0) + 1
                self._codes[key] = f"{prefix}-{self._counters[prefix]:04d}"
        return self._codes[key]

    def scrub_free_text(self, text: str) -> str:
        """A text without names, requisites, addresses and amounts, its dates shifted."""
        if not text:
            return text
        out = self.hide_names(self.shift_dates(text))
        if self.money.changes and figure_or_none(text) is None:
            out = self._amounts(_IN_WORDS.sub(self._amount_in_words, out))
        return out

    def hide_names(self, out: str) -> str:
        """A text without names, requisites and addresses: all of it for a unit or a grade, where «1000» is
        no money."""
        for pattern, prefix in _HIDDEN:
            out = pattern.sub(self._replacing(prefix), out)
        for pattern, prefix in _HIDDEN_AFTER:
            out = pattern.sub(self._replacing(prefix, after_first_group=True), out)
        return _DIGITS.sub(self._requisite, out)

    def _amount_in_words(self, m: re.Match[str]) -> str:
        """«(один миллион двести тысяч) рублей» as a code; «пять слоёв» and «сто» stay."""
        if not (m.group(2) or _THOUSANDS.search(m.group(1))):
            return m.group(0)
        self.pii_patterns_scrubbed += 1
        return self.code_for(_AMOUNT, m.group(1).lower())

    def _amounts(self, text: str) -> str:
        """The numbers of a text that are money, as codes: they stand next to «руб.», or they are a
        thousand and more, with kopecks or in a text about a cost."""
        about_money = _MONEY_WORD.search(text) is not None

        def replace(m: re.Match[str]) -> str:
            whole, mark, fraction, kopecks = m.groups()
            digits = re.sub(r"\D", "", whole)
            before, after = text[max(0, m.start() - 12) : m.start()], text[m.end() : m.end() + 60]
            roubles = _ROUBLES_NEXT.match(after) or (
                _ROUBLES_BEFORE.search(before) and not _KOPECKS_NEXT.match(after)
            )
            if not roubles:
                other = _NOT_MONEY_NEXT.match(after) or _NOT_MONEY_BEFORE.search(before)
                large = int(digits) >= 1000 and (mark or not _YEAR.fullmatch(digits))
                if other or not large or not (about_money or (mark and len(fraction) == 2)):
                    return m.group(0)
            amount = figure_or_none(f"{digits}.{fraction or kopecks or 0}")
            if amount is None:  # too long for money
                return m.group(0)
            self.pii_patterns_scrubbed += 1
            return self.code_for(_AMOUNT, f"{amount.normalize():f}")

        return _NUMBER.sub(replace, text)

    def _replacing(self, prefix: str, after_first_group: bool = False) -> Callable[[re.Match[str]], str]:
        def replace(match: re.Match[str]) -> str:
            self.pii_patterns_scrubbed += 1
            if after_first_group:
                return match.group(1) + self.code_for(prefix, match.group(2))
            return self.code_for(prefix, match.group(0))

        return replace

    def _requisite(self, match: re.Match[str]) -> str:
        if not (is_inn(match.group(0)) or is_ogrn(match.group(0))):
            return match.group(0)
        self.pii_patterns_scrubbed += 1
        return self.code_for("РЕКВИЗИТ", match.group(0))

    # ---- Dates ----

    def shifted(self, day: date) -> date:
        """A day moved away from 1 January 2026; one at the end of the calendar stays."""
        if not self._shift:
            return day
        try:
            moved = day + self._shift if day >= VAT_22_FROM else day - self._shift
        except OverflowError:
            return day
        self.dates_shifted += 1
        return moved

    def _moved(self, year: str, month: str | int, day: str) -> date | None:
        """The same for a date of a text, or None when it is no date: «99.99.2026»."""
        try:
            return self.shifted(date(int(year), int(month), int(day)))
        except ValueError:
            return None

    def shift_dates(self, text: str) -> str:
        """The dates of a text moved: 2026-01-31, 31.01.2026 and «31» января 2026."""
        if not self._shift or not text:
            return text

        def iso(m: re.Match[str]) -> str:
            moved = self._moved(m.group(1), m.group(2), m.group(3))
            return moved.isoformat() if moved else m.group(0)

        def russian(m: re.Match[str]) -> str:
            day, mark, month, year = m.groups()
            moved = self._moved(year, month, day)
            return moved.strftime(f"%d{mark}%m{mark}%Y") if moved else m.group(0)

        def short(m: re.Match[str]) -> str:
            moved = self._moved(f"20{m.group(3)}", m.group(2), m.group(1))
            return moved.strftime("%d.%m.%y") if moved else m.group(0)

        def in_words(m: re.Match[str]) -> str:
            moved = self._moved(m.group(5), _MONTH_NUMBERS[m.group(3).lower()], m.group(1))
            if moved is None:
                return m.group(0)
            return f"{moved.day}{m.group(2)}{_MONTHS[moved.month - 1]}{m.group(4)}{moved.year}"

        text = _RU_DATE.sub(russian, _ISO_DATE.sub(iso, _PERIOD_HYPHEN.sub(" - ", text)))
        text = _LONG_DATE.sub(in_words, _SHORT_DATE.sub(short, text))
        # «Охрана за январь 2026 г.» and «за февраль» are two works, so each month has a code of its own.
        return _MONTH_OF_A_YEAR.sub(
            lambda m: self.code_for("МЕСЯЦ", _WORD_YEAR.sub("", m.group(0).lower())), text
        )
