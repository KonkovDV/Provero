"""How the anonymizer hides one value: a name, a date, an amount.

- The same name gets the same code («ОРГ-0001») in every file of a package, so the documents still
  refer to one another. The table of codes lives in memory and is never written.
- Dates move by a constant number of days away from 1 January 2026, the earlier back and the later
  forward: no act crosses the day its VAT rate changes, and the acts keep their order.
- An amount in a sentence or in words would give the factor away, so it is multiplied or hidden too.
  The amounts the check compares are the business of `provero.price_scale`.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from provero.figures import MAX_FIGURE
from provero.keys import act_key
from provero.price_scale import PriceScale
from provero.rules import VAT_22_FROM

# The prefix of an act number's code. Findings, corrections and replays link acts by their numbers.
ACT = "АКТ"

# ---- What gives a person or an organization away in free text ---------------------------------------------

_LETTER = "А-Яа-яЁё"
_NAME = r"[А-ЯЁ][а-яё]+"
_DOUBLE = rf"{_NAME}(?:-{_NAME})?"
_INITIALS = r"[А-ЯЁ]\.\s?[А-ЯЁ]\."
# Two parts of an address or more in a row: «г. Москва, ул. Ленина, д. 5».
_ADDRESS_PART = r"\b(?:г|ул|д|корп|стр|пр-т|просп|пер|наб|ш|мкр|обл|р-н|пос|кв|оф)\.\s*[А-ЯЁA-Z0-9][\w\-/]*(?:\s+[А-ЯЁ][\w\-]*)*"
# The whole match is replaced by a code. Public codes of works (ГЭСН, ФЕР, ФСБЦ) match none of these,
# and neither do work names: they hold no initials or patronymics.
_HIDDEN = tuple(
    (re.compile(pattern, flags), prefix)
    for pattern, flags, prefix in (
        (r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,}\b", 0, "EMAIL"),
        (r"(?<!\d)(?:\+7|8)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)", 0, "ТЕЛ"),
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
        (
            r"\b(?:ООО|ОАО|ЗАО|ПАО|АО|ФГУП|МУП|ГБУ|ГКУ)\s*[«\"'][^«\"'\n]{2,80}[»\"']",
            re.IGNORECASE,
            "ОРГ",
        ),
        (r"\b(?:ЖК|МФК|БЦ|ТЦ|ТРЦ)\s*[«\"'][^«\"'\n]{2,80}[»\"']", re.IGNORECASE, "ОБЪЕКТ"),
        (rf"\bИП\s+{_DOUBLE}(?:\s+{_DOUBLE}|\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.)", 0, "ИП"),
        # «Сидоров С. С.», «С.С. Сидоров», «Иванов Иван Иванович»
        (
            rf"\b{_DOUBLE}\s+{_INITIALS}(?![{_LETTER}])|\b{_INITIALS}\s?{_DOUBLE}"
            rf"|\b{_DOUBLE}\s+{_NAME}\s+{_NAME}(?:ович|евич|ич|овна|евна|ична|инична)\b",
            0,
            "ФИО",
        ),
        (rf"{_ADDRESS_PART}(?:\s*,\s*{_ADDRESS_PART})+", 0, "АДРЕС"),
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
# An INN without its label: ten or twelve digits with the control digits of the tax service. Digits
# before a decimal point are an amount.
_DIGITS_10_12 = re.compile(r"(?<![\d.,])(?:\d{12}|\d{10})(?!\d|[.,]\d)")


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


# ---- Dates and amounts in free text ----------------------------------------------------------------------

_MONTHS = (
    *("января", "февраля", "марта", "апреля", "мая", "июня"),
    *("июля", "августа", "сентября", "октября", "ноября", "декабря"),
)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_RU_DATE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b")
_LONG_DATE = re.compile(rf"(?<!\d)(\d{{1,2}})([»\"]?\s+)({'|'.join(_MONTHS)})(\s+)(\d{{4}})\b", re.IGNORECASE)
_EXCEL_DAY = re.compile(r"(\d{5})(?:\.0+)?")
_EXCEL_EPOCH = date(1899, 12, 30)

# The length of an amount is bounded in both: over a long run of digits or numerals the search for
# «руб.» would take the square of its length.
_ROUBLES = re.compile(
    r"(?<![\d.,])(\d[\d \u00a0]{0,30}(?:[.,]\d{1,2})?)(?=\s{0,3}(?:руб|₽|р\.))", re.IGNORECASE
)
_NUMERAL = (
    r"(?:один\w*|одн\w+|дв[ае]\w*|три\w*|четыр\w*|пят\w*|шест\w*|сем\w*|восем\w*|девя\w*|десят\w*|сорок"
    r"|сто|тысяч\w*|миллион\w*|миллиард\w*)"
)
_IN_WORDS = re.compile(rf"\b{_NUMERAL}(?:\s+{_NUMERAL}){{0,20}}\s+руб\w*", re.IGNORECASE)


def number(raw: str | None) -> Decimal | None:
    """'3 250,00' -> Decimal('3250.00'); None for text that is not a number the check would read."""
    try:
        value = Decimal((raw or "").strip().replace("\u00a0", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    # A figure the check refuses (MAX_FIGURE) is no amount to scale, and scaling it could overflow.
    return value if value.is_finite() and value.copy_abs() < MAX_FIGURE else None


class Masker:
    """Hides values one by one and counts what it has hidden."""

    def __init__(self, *, shift_days: int = 0, price_scale: Decimal = Decimal("1"), salt: str = "") -> None:
        self.money = PriceScale(price_scale)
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
        out = self.shift_dates(text)
        for pattern, prefix in _HIDDEN:
            out = pattern.sub(self._replacing(prefix), out)
        for pattern, prefix in _HIDDEN_AFTER:
            out = pattern.sub(self._replacing(prefix, after_first_group=True), out)
        out = _DIGITS_10_12.sub(self._inn, out)
        if self.money.changes:
            out = _IN_WORDS.sub("(сумма прописью скрыта)", out)
            out = _ROUBLES.sub(lambda m: self.scale(m.group(1)), out)
        return out

    def _replacing(self, prefix: str, after_first_group: bool = False) -> Callable[[re.Match[str]], str]:
        def replace(match: re.Match[str]) -> str:
            self.pii_patterns_scrubbed += 1
            if after_first_group:
                return match.group(1) + self.code_for(prefix, match.group(2))
            return self.code_for(prefix, match.group(0))

        return replace

    def _inn(self, match: re.Match[str]) -> str:
        if not is_inn(match.group(0)):
            return match.group(0)
        self.pii_patterns_scrubbed += 1
        return self.code_for("РЕКВИЗИТ", match.group(0))

    # ---- Dates ----

    def _shifted(self, year: str, month: str | int, day: str) -> date | None:
        try:
            original = date(int(year), int(month), int(day))
            moved = original + self._shift if original >= VAT_22_FROM else original - self._shift
        except (ValueError, OverflowError):
            return None
        self.dates_shifted += 1
        return moved

    def shift_dates(self, text: str) -> str:
        """The dates of a text moved: 2026-01-31, 31.01.2026 and «31» января 2026."""
        if not self._shift or not text:
            return text

        def iso(m: re.Match[str]) -> str:
            moved = self._shifted(m.group(1), m.group(2), m.group(3))
            return moved.isoformat() if moved else m.group(0)

        def russian(m: re.Match[str]) -> str:
            moved = self._shifted(m.group(3), m.group(2), m.group(1))
            return moved.strftime("%d.%m.%Y") if moved else m.group(0)

        def in_words(m: re.Match[str]) -> str:
            moved = self._shifted(m.group(5), _MONTHS.index(m.group(3).lower()) + 1, m.group(1))
            if moved is None:
                return m.group(0)
            return f"{moved.day}{m.group(2)}{_MONTHS[moved.month - 1]}{m.group(4)}{moved.year}"

        return _LONG_DATE.sub(in_words, _RU_DATE.sub(russian, _ISO_DATE.sub(iso, text)))

    def shift_date_cell(self, cell: str) -> str:
        """A cell known to hold a date: Excel may keep it as a day number (46053 is 31.01.2026)."""
        match = _EXCEL_DAY.fullmatch(cell.strip())
        if match is None or not self._shift:
            return self.scrub_free_text(cell)
        day = _EXCEL_EPOCH + timedelta(days=int(match.group(1)))
        moved = self._shifted(str(day.year), day.month, str(day.day))
        return str((moved - _EXCEL_EPOCH).days) if moved else cell

    # ---- Amounts ----

    def scale(self, raw: str, scaled: Callable[[Decimal], Decimal] | None = None) -> str:
        """An amount multiplied by the factor, to the kopeck or as `scaled` says; a text that is no
        number stays as it is."""
        value = number(raw) if self.money.changes else None
        if value is None:
            return raw
        self.prices_scaled += 1
        return format((scaled or self.money.rounded)(value), "f")
