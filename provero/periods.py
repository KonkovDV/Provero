"""What time the caption of a volume column names, and how the times of two columns stand to each other.

A journal states the work done by months and years, by acts, «ранее» and «за отчётный период», up to a
day, since the start of the year or of the construction, and often in several of these ways side by side.
To add the volumes up, or to see one inside another, the check has to know both times. So a caption is
read into a `Period`, and of two periods `relation` says that one holds the other, that they are apart,
that they are the same, or that the captions do not tell.

- The column's own caption comes first, the groups over it add what it leaves out: «январь» under
  «2026 год» is January of 2026, «с начала года» under «март» is January to March.
- A month without a year stands in a year of its own (`_SOME_YEAR`), apart from every dated one, until
  the columns around it give it theirs (`journal_table`).
- A caption that ends on a day («на 01.02.2026») holds all that was done before it. A day inside a month
  settles nothing about that month, and the two are left unclear.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta

# ---- Kinds of time ---------------------------------------------------------------------------------------

WHOLE = "since the start"  # «с начала строительства», «накоплено», «всего», «на конец периода»
UNTIL = "up to a day"  # «на 01.02.2026»
SINCE = "since a day"  # «с начала года»
SPAN = "between two days"  # a month, a quarter, a year, the day of an act
BEFORE = "before the period"  # «ранее», «на начало периода»
PAST = "before this year"  # «прошлых лет», «на начало года»
PERIOD = "the period"  # «за отчётный период»
PART = "a numbered part"  # «акт № 3», «этап 2»
ODD = "unclear"  # «январь, март»
_ORDER = (WHOLE, ODD, UNTIL, SINCE, SPAN, BEFORE, PAST, PERIOD, PART)

# Two times: the first holds the second, lies inside it, is apart from it, is the same; or nobody can say.
HOLDS, INSIDE, APART, SAME, UNCLEAR = "holds", "inside", "apart", "same", "unclear"

# The year of a month that names none: a leap year, so that it has every day, and one no journal is of.
# The months after it that go on into the next year stand in the next ones, still far from a real year.
_SOME_YEAR = 4
_NO_YEAR_BEFORE = 1000
_NO_DAY = date.min


@dataclass(frozen=True)
class Period:
    """The time a caption names. `end` is the day after the last one."""

    kind: str
    start: date = _NO_DAY
    end: date = _NO_DAY
    number: str = ""  # of an act or a stage
    total: bool = False  # «всего» over the parts of the same time
    from_start: bool = False  # «с начала строительства на 01.02.2026»
    inside: bool = False  # «в том числе»: a part of the column on its left

    @property
    def dated(self) -> bool:
        """Whether the caption names the year."""
        return max(self.start, self.end).year > _NO_YEAR_BEFORE

    @property
    def year(self) -> int | None:
        """The one calendar year the time lies in; None when it lies in several, or in none that is known."""
        if self.kind == SINCE:
            return self.start.year
        last = self.end - timedelta(days=1) if self.end > _NO_DAY else _NO_DAY
        return self.start.year if self.kind in (SPAN, PERIOD) and self.start.year == last.year > 1 else None

    @property
    def days(self) -> int:
        return (self.end - self.start).days

    @property
    def is_of_years(self) -> bool:
        """Whether a span takes a whole year or more."""
        return self.kind == SPAN and self.days >= 365

    def followed_by(self, following: Period) -> Period:
        """The next span with its year: «декабрь 2025», then «январь» of 2026. A quarter after its months
        and the months after their quarter stay in the same year."""
        moved = following.in_year(self.start.year)
        if moved.start >= self.start or self.end <= moved.end:
            return moved
        return following.in_year(self.start.year + 1)

    def in_year(self, year: int) -> Period:
        """The same days of another year."""
        shift = year - self.start.year
        end = _NO_DAY if self.kind == SINCE else _moved(self.end, shift)
        return replace(self, start=_moved(self.start, shift), end=end)


def _moved(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February of a year that has none
        return day.replace(year=day.year + years, day=28)


# ---- Days, months, quarters and years in a text -----------------------------------------------------------

_MONTH_FORMS = (
    "янв(?:ар[ьяюе])?",
    "фев(?:рал[ьяюе])?",
    "мар(?:т[ауе]?)?",
    "апр(?:ел[ьяюе])?",
    "ма[йяюе]",
    "июн[ьяюе]?",
    "июл[ьяюе]?",
    "авг(?:уст[ауе]?)?",
    "сент?(?:ябр[ьяюе])?",
    "окт(?:ябр[ьяюе])?",
    "ноя(?:б(?:р[ьяюе])?)?",
    "дек(?:абр[ьяюе])?",
)
_MONTH = rf"\b(?:{'|'.join(_MONTH_FORMS)})(?![а-я])\.?"
_YEAR_WORD = r"(?: ?(?:гг?|год[ауе]?|году)\b\.?)?"
_YEAR = r"(?:19|20)\d\d(?!\d)"
# The year after a month: «январь 2026 г.», «янв.26», «январь (2026)».
_OF_YEAR = rf"(?:[ ,(]{{0,2}}({_YEAR}|\d\d(?= ?(?:г|$|\))))\)?{_YEAR_WORD})?"
_NTH = r"([1-4]|i{1,3}|iv)"
_NTHS = {"1": 1, "2": 2, "3": 3, "4": 4, "i": 1, "ii": 2, "iii": 3, "iv": 4}
_WORDS = {"перв": 1, "втор": 2, "трет": 3, "четв": 4}
_SUFFIX = r"(?:-?(?:й|ый|ий|ое|е|го|ом|м))?"
_QUARTER_WORD = r"кв(?:артал\w*|(?![а-я])(?!\.? ?м(?![а-я]))\.?)"


def _full_year(text: str | None) -> int:
    if not text:
        return _SOME_YEAR
    return int(text) if len(text) == 4 else 2000 + int(text)


def _months(year: str | None, first: int, count: int = 1) -> Period:
    """`count` months from the `first` of a year."""

    def opens(month: int) -> date:
        return date(_full_year(year) + (month - 1) // 12, (month - 1) % 12 + 1, 1)

    return Period(SPAN, opens(first), opens(first + count))


def _day(year: str | None, month: str, day: str) -> Period | None:
    try:
        start = date(_full_year(year), int(month), int(day))
    except ValueError:
        return None
    return Period(SPAN, start, start + timedelta(days=1))


def _month_number(name: str) -> int:
    return next(n for n, form in enumerate(_MONTH_FORMS, start=1) if re.match(form, name))


def _nth(text: str) -> int:
    return _NTHS.get(text) or _WORDS[text[:4]]


_Read = Callable[[re.Match[str]], "Period | None"]
_DATES: tuple[tuple[re.Pattern[str], _Read], ...] = tuple(
    (re.compile(pattern), read)
    for pattern, read in (
        (r"(\d{4})-(\d\d)-(\d\d)(?!\d)", lambda m: _day(m[1], m[2], m[3])),
        # «с 26.12 по 25.01.2026»
        (
            r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?=\.? ?(?:-|по|до) ?\d{1,2}\.\d{1,2}\.\d\d)",
            lambda m: _day(None, m[2], m[1]),
        ),
        (
            rf"(?<![\d.])(\d{{1,2}})\.(\d{{1,2}})\.({_YEAR}|\d\d(?!\d)){_YEAR_WORD}",
            lambda m: _day(m[3], m[2], m[1]),
        ),
        (
            rf"(?<!\d)(\d{{1,2}}) ({_MONTH})(?: ({_YEAR}){_YEAR_WORD})?",
            lambda m: _day(m[3], str(_month_number(m[2])), m[1]) if m[2][-1] in "яа" else None,
        ),
        (
            rf"\b{_NTH}{_SUFFIX} ?(?:-|и|,) ?{_NTH}{_SUFFIX} ?{_QUARTER_WORD}{_OF_YEAR}",
            lambda m: _quarters(m[3], _nth(m[1]), _nth(m[2])),
        ),
        (
            rf"\b(?:{_NTH}{_SUFFIX}|((?:перв|втор|трет|четв)\w*)) ?{_QUARTER_WORD}{_OF_YEAR}",
            lambda m: _quarters(m[3], _nth(m[1] or m[2]), _nth(m[1] or m[2])),
        ),
        (rf"\bквартал\w* ?(?:n ?)?{_NTH}\b{_OF_YEAR}", lambda m: _quarters(m[2], _nth(m[1]), _nth(m[1]))),
        (
            rf"\b(?:([12]|i{{1,2}}){_SUFFIX}|((?:перв|втор)\w*)) ?полугоди\w*{_OF_YEAR}",
            lambda m: _months(m[3], 6 * _nth(m[1] or m[2]) - 5, 6),
        ),
        (
            rf"(?<!\d)([2-9]|1[0-2]) ?мес(?:\.|яц(?:а|ев)\b){_OF_YEAR}",
            lambda m: _months(m[2], 1, int(m[1])),
        ),
        (rf"({_MONTH}){_OF_YEAR}", lambda m: _months(m[2], _month_number(m[1]))),
        (
            rf"(?<!\bn )(?<![\d.,])(0?[1-9]|1[0-2])[./]({_YEAR}){_YEAR_WORD}",
            lambda m: _months(m[2], int(m[1])),
        ),
        (rf"(?<!\bn )(?<!\d)({_YEAR})-(0[1-9]|1[0-2])(?!\d)", lambda m: _months(m[1], int(m[2]))),
        # «2025/2026», «2025–2026 гг.»
        (
            rf"(?<![\d.,/])({_YEAR}) ?[/-] ?({_YEAR}){_YEAR_WORD}",
            lambda m: _months(m[1], 1, 12 * (int(m[2]) - int(m[1]) + 1)) if m[1] <= m[2] else None,
        ),
        (
            rf"(?<![\d.,/])({_YEAR})(?![.,]\d| ?(?:м|т|шт|кг)\w{{0,1}}\b)(?:-?(?:й|м|ый))?{_YEAR_WORD}",
            lambda m: _months(m[1], 1, 12),
        ),
    )
)


def _quarters(year: str | None, first: int, last: int) -> Period | None:
    return _months(year, 3 * first - 2, 3 * (last - first + 1)) if first <= last else None


# A period found in the text leaves its number in these marks, so that what is said about it («на ‹0›»,
# «с ‹0› по ‹1›») is read in one way however the date is written.
_MARKS = str.maketrans("", "", "‹›")
_RANGE = re.compile(r"(?<!с начала )(?:\bс )?(?<!с начала )‹(\d+)›[ .]*(-|/|по|до|\.{2,})[ .]*‹(\d+)›")
_LIST = re.compile(r"‹(\d+)›[ .]*(,|;|\+|и)[ .]*‹(\d+)›")


def _dates(text: str) -> tuple[str, list[Period]]:
    """The text with every period in it replaced by its place in the list that comes with it."""
    found: list[Period] = []

    def mark(period: Period) -> str:
        found.append(period)
        return f"‹{len(found) - 1}›"

    for pattern, read in _DATES:
        text = pattern.sub(lambda m, read=read: mark(p) if (p := read(m)) else m[0], text)  # type: ignore[misc]

    for pattern, listed in ((_RANGE, False), (_LIST, True)):
        while m := pattern.search(text):
            both = _joined(found[int(m[1])], found[int(m[3])], listed)
            text = f"{text[: m.start()]}{mark(both)}{text[m.end() :]}"
    return text, found


def _joined(first: Period, last: Period, listed: bool) -> Period:
    """«январь – март 2026», «с 26.12 по 25.01.2026»: from the first day of one to the last of the other.
    A list must leave nothing out: «январь и февраль», not «январь, март»."""
    if first.dated and not last.dated and first.year and first.days > last.days:  # «2026, I квартал»
        return last.in_year(first.year)
    if last.dated and not first.dated:
        first = first.in_year(last.start.year)
        if first.start > last.start:
            first = first.in_year(last.start.year - 1)
    elif last.start < first.start and not last.dated:
        last = last.in_year(first.start.year)
        if last.start < first.start:
            last = last.in_year(first.start.year + 1)
    gap = last.end <= first.start or (listed and last.start > first.end)
    if gap or ODD in (first.kind, last.kind):
        return Period(ODD)
    return Period(SPAN, first.start, max(first.end, last.end))


# ---- What a caption says of them ---------------------------------------------------------------------------

_ONE_DAY = 1
_FROM_THE_YEAR = re.compile(r"с начала ‹(\d+)›(?:\D{0,3}?(?:по|на|до|-) ?‹(\d+)›)?")
_THIS_YEAR = re.compile(
    r"с начала (?:этого |текущего |отчетного |календарного )?г(?:ода)?(?![а-я])|\bза (?:\w+ )?год(?![а-я])|^год$"
)
_THIS_PERIOD = re.compile(r"с начала (?:этого |текущего |отчетного )?(?:периода|месяца|квартала)")
_CUMULATIVE = re.compile(r"\bс начала|\bнакоп|\bнараст")
_AS_OF = re.compile(r"\b(на конец|на начало|до начала|с начала|на|к|до|по|ранее|после|с|за|в) ‹(\d+)›")
_PAST = re.compile(r"\b(?:прошл|предыдущ|прежн)\w* (?:лет|год)|\b(?:на|до) начал\w* (?:\w+ )?года")
_BEFORE = re.compile(r"\bранее|\bпредыдущ|\bпрошл|\bна начало|\bдо начала")
_AT_THE_END = re.compile(r"\bна конец|\bна дату|\bпо состоянию на")
_OF_A_PERIOD = re.compile(r"\bпериод|\bмесяц|\bтекущ|\bотчетн|\bквартал|\bнедел|\bдекад")
_ALL = re.compile(r"\b(?:всего|итого|общ(?:ий|ее|ая|его|ему))\b")
_PART_OF = re.compile(r"^(?:в том числе\b|в т\. ?ч|из них\b)")

_NUMBERED = r"акт\w*|процентовк\w*|период\w*|этап\w*|недел\w*|декад\w*|месяц\w*|очеред\w*|парти\w*"
_PLACES = r"захватк\w*|корпус\w*|секци\w*|этаж\w*|участ\w*|дом\w*"
_NUMBER = r"(\d{1,4}(?:[/.-]\d{1,4})?[а-я]?)(?![\w%])"
_WITH_NUMBER = re.compile(
    rf"\bкс ?-? ?2(?: ?n ?| ?/ ?| ){_NUMBER}"
    rf"|\b(?:{_NUMBERED}|{_PLACES})(?: кс ?-? ?2)? ?(?:n ?)?{_NUMBER}"
    rf"|(?<!\d)(\d{{1,3}}){_SUFFIX}(?:-?[яа]я?)? (?:{_NUMBERED}|{_PLACES})(?!\w)"
)
_MONTH_BY_NUMBER = re.compile(r"\bпо месяцам ?(?:n ?)?(1[0-2]|0?[1-9])$")
_OF_A_PLACE = re.compile(_PLACES)

_AS_CYRILLIC = str.maketrans("ABCEHKMOPTXYaceopxy", "АВСЕНКМОРТХУасеорху")
_WORD = re.compile(r"\w+")
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
_DASHES = re.compile("[\u2010-\u2015\u2212]")
_LINE_BREAK = re.compile(r"(?<=[а-я])- (?=[а-я])")
_QUOTES = re.compile("[«»\"“”„'’`]")
_LONGEST = 300  # as long as a caption may be (`table_layout`)


def _plain(text: str) -> str:
    """A caption in the form it is read in: lower case, one alphabet in a word, one dash."""
    text = text[:_LONGEST].translate(_MARKS).replace("№", " n ").replace("\u00ad", "")
    text = _DASHES.sub("-", unicodedata.normalize("NFKC", text))
    text = _WORD.sub(lambda m: m[0].translate(_AS_CYRILLIC) if _CYRILLIC.search(m[0]) else m[0], text)
    text = " ".join(_QUOTES.sub("", text).lower().replace("ё", "е").replace("і", "i").split())
    return _LINE_BREAK.sub("", text)


def _named(text: str) -> Period | None:
    """The time that one caption names by itself, or None."""
    text, found = _dates(text)
    if m := _FROM_THE_YEAR.search(text):
        start = found[int(m[1])].start
        return Period(SPAN, start, found[int(m[2])].end) if m[2] else Period(SINCE, start)
    as_of = _day_after(text, found)
    if _THIS_YEAR.search(text):
        if as_of is None:
            return Period(SINCE, date(_SOME_YEAR, 1, 1))
        return Period(SPAN, date((as_of - timedelta(days=1)).year, 1, 1), as_of)
    if _THIS_PERIOD.search(text):
        return Period(PERIOD)
    if _CUMULATIVE.search(text):
        ends = as_of or max((p.end for p in found if p.kind == SPAN), default=None)
        return Period(WHOLE) if ends is None else Period(UNTIL, end=ends, from_start=True)
    if as_of is not None:
        return Period(UNTIL, end=as_of)
    if found:
        return _the_one_meant(text, found)
    return _without_a_date(text)


def _day_after(text: str, found: Sequence[Period]) -> date | None:
    """The day after the last one that a cumulative caption takes in: «на 01.02.2026», «на конец марта»."""
    for m in _AS_OF.finditer(text):
        word, period = m[1], found[int(m[2])]
        if period.kind == ODD or word in ("с начала", "после", "с", "за", "в"):
            continue
        if word in ("на начало", "до начала", "ранее"):
            return period.start
        if period.days == _ONE_DAY:
            # On the first of a month the month before it is over; on any other day the day itself is.
            return period.start if period.start.day == 1 and word != "по" else period.end
        if word in ("на конец", "по"):
            return period.end
        return period.start if word == "до" else period.start + timedelta(days=period.days // 2)
    return None


def _the_one_meant(text: str, found: Sequence[Period]) -> Period:
    """The period of a caption that names several: «за январь 2026» of «КС-2 № 5 от 31.01.2026 за январь
    2026», else the shortest, in the year another of them names."""
    left = [found[int(k)] for k in re.findall(r"‹(\d+)›", text)]
    if m := _MONTH_BY_NUMBER.search(text):  # «Выполнено в 2026 году по месяцам» over 1, 2, 3
        left.append(_months(None, int(m[1])))
    said = [(m[1], found[int(m[2])]) for m in _AS_OF.finditer(text)]
    if any(p.kind == ODD for p in left):
        return Period(ODD)
    if since := next((p for word, p in said if word in ("с", "после")), None):
        return Period(SINCE, since.start)
    period = next((p for word, p in said if word == "за"), None) or min(left, key=lambda p: p.days)
    if not period.dated and (year := next((p.year for p in left if p.dated and p.year), None)):
        period = period.in_year(year)
    number = None if m else _WITH_NUMBER.search(re.sub(r"‹\d+›", " ", text))
    return replace(period, number=_own_number(number), total=bool(_ALL.search(text)))


def _own_number(m: re.Match[str] | None) -> str:
    return next(filter(None, m.groups()), "") if m else ""


def _without_a_date(text: str) -> Period | None:
    if _AT_THE_END.search(text):
        return Period(WHOLE)
    if _PAST.search(text):
        return Period(PAST)
    if _BEFORE.search(text):
        return Period(BEFORE)
    if m := _MONTH_BY_NUMBER.search(text):
        return _months(None, int(m[1]))
    if m := _WITH_NUMBER.search(text):
        return Period(PART, number=_own_number(m))
    everything = _ALL.search(text) is not None
    if _OF_A_PERIOD.search(text):
        return Period(PERIOD, total=everything)
    return Period(WHOLE, total=True) if everything else None


# ---- A caption with the groups over it ---------------------------------------------------------------------

# «Выполнено на» over days, «По актам КС-2 №» over numbers: the lower caption ends the upper one.
_GOES_ON = re.compile(r"\b(?:на|к|до|по|за|с|на конец|на начало|по состоянию на|n|номер\w*|актам?|месяцам)$")
_BARE_NUMBER = re.compile(r"n ?\d|\d{1,4}[а-я]?$")


def period_of(captions: Sequence[str]) -> Period | None:
    """The time of a column out of its captions, from the group at the top to its own; None when they
    name none."""
    texts = [text for text in map(_plain, captions) if text]
    for k in range(len(texts) - 1, 0, -1):
        if _BARE_NUMBER.match(texts[k]) or _GOES_ON.search(texts[k - 1]):
            texts[k] = f"{texts[k - 1]} {texts[k]}"
    period: Period | None = None
    for text in reversed(texts):
        above = _named(text)
        period = _under(period, above) if period and above else period or above
    if period and any(map(_PART_OF.search, texts)):
        return replace(period, inside=True)
    return period


def names_a_place(captions: Sequence[str]) -> bool:
    """Whether the column is of a place («Корпус 1»): only a caption that speaks of volumes makes it one."""
    return any(map(_OF_A_PLACE.search, map(_plain, captions)))


def is_a_part_of_another(captions: Sequence[str]) -> bool:
    return any(map(_PART_OF.search, map(_plain, captions)))


def _under(own: Period, group: Period) -> Period:
    """The time of a caption under a group that names a time too."""
    if own.kind == WHOLE and own.total:  # «всего» under «2025 год»
        return replace(group, total=True)
    if group.kind == SINCE and own.kind == SPAN and not own.dated:
        return own.in_year(group.start.year)
    if group.kind != SPAN:
        return own
    of_a_year = group.year is not None and group.is_of_years
    if own.kind == WHOLE:  # «с начала строительства» under «январь 2026»
        return Period(UNTIL, end=group.end, from_start=True)
    if own.kind == SINCE and not own.dated:  # «с начала года» under «март»
        start = date((group.end - timedelta(days=1)).year, 1, 1)
        return Period(SINCE, start) if of_a_year else Period(SPAN, start, group.end)
    if own.kind == SPAN and not own.dated and group.dated and group.year:
        return own.in_year(group.year)
    if own.kind == PERIOD:  # «за отчётный период» under «январь 2026», or under «2026 год»
        return replace(own, start=group.start, end=group.end) if of_a_year else group
    return replace(group, number=own.number) if own.kind == PART else own


# ---- Two times ---------------------------------------------------------------------------------------------

_TURNED = {HOLDS: INSIDE, INSIDE: HOLDS}


def relation(one: Period, other: Period) -> str:
    """How the time of a column stands to the time of a column further to the right."""
    if _ORDER.index(one.kind) <= _ORDER.index(other.kind):
        return _RELATIONS[one.kind](one, other, True)
    found = _RELATIONS[other.kind](other, one, False)
    return _TURNED.get(found, found)


# Each function below takes the period of its own kind, one of the same kind or of a later one in `_ORDER`,
# and whether the first stands on the left.


def _whole(_one: Period, other: Period, _left: bool) -> str:
    return SAME if other.kind == WHOLE else HOLDS


def _odd(_one: Period, _other: Period, _left: bool) -> str:
    return UNCLEAR


def _until(one: Period, other: Period, left: bool) -> str:
    known = one.dated == other.dated
    if other.kind == UNTIL:
        if not known:
            return UNCLEAR
        return SAME if one.end == other.end else HOLDS if one.end > other.end else INSIDE
    if other.kind in (SINCE, SPAN) and known:
        if other.start >= one.end:
            return APART
        if other.kind == SPAN and other.end <= one.end:
            return HOLDS
        return UNCLEAR if left and not (one.from_start and other.kind == SINCE) else HOLDS
    if other.kind == SINCE:  # «с начала года» beside «на 01.01.2026»
        if left and not one.from_start:
            return APART if (one.end.month, one.end.day) == (1, 1) else UNCLEAR
        return HOLDS
    if not left:
        return HOLDS
    return UNCLEAR if one.from_start or other.kind in (BEFORE, PAST) else APART


def _since(one: Period, other: Period, _left: bool) -> str:
    known = one.dated == other.dated
    if other.kind == SINCE:
        if one.start == other.start or not known:
            return SAME
        return HOLDS if one.start < other.start else INSIDE
    if other.kind == SPAN:
        if not known:
            return APART if other.is_of_years else UNCLEAR
        if other.start >= one.start:
            return HOLDS
        return APART if other.end <= one.start else UNCLEAR
    if other.kind == PERIOD:
        return APART if other.dated and one.dated and other.end <= one.start else HOLDS
    return APART if other.kind == PAST else UNCLEAR


def _span(one: Period, other: Period, left: bool) -> str:
    if other.kind == SPAN:
        return _two_spans(one, other)
    if other.kind == PART:
        return APART if one.number and other.number else UNCLEAR
    if other.kind == PERIOD:
        if not (one.dated and other.dated):
            return UNCLEAR
        if other.end <= one.start or one.end <= other.start:
            return APART
        return HOLDS if one.start <= other.start and other.end <= one.end else UNCLEAR
    return UNCLEAR if left else APART  # what came earlier stands on the left


def _two_spans(one: Period, other: Period) -> str:
    if one.number and other.number:
        return APART
    if one.dated != other.dated:
        long, short = (one, other) if one.days > other.days else (other, one)
        if one.days == other.days or not _may_hold(long, short):
            return APART
        return UNCLEAR
    if (one.start, one.end) == (other.start, other.end):
        # Two acts of one month add up; «всего» over the month does not.
        return APART if one.total == other.total else HOLDS if one.total else INSIDE
    if other.end <= one.start or one.end <= other.start:
        return APART
    if one.start <= other.start and other.end <= one.end:
        return HOLDS
    return INSIDE if other.start <= one.start and one.end <= other.end else UNCLEAR


def _may_hold(long: Period, short: Period) -> bool:
    """Whether the longer of two spans holds the shorter in some year, one of them naming none."""
    years = range(long.start.year - 1, long.end.year + 1)
    return any(long.start <= moved.start and moved.end <= long.end for moved in map(short.in_year, years))


def _earlier(one: Period, other: Period, left: bool) -> str:
    if other.kind == PERIOD:
        return APART
    if other.kind == PART:
        return APART if left else UNCLEAR
    return SAME if one.kind == other.kind else HOLDS


def _period(one: Period, other: Period, _left: bool) -> str:
    if (
        other.kind == PERIOD
        and one.dated
        and other.dated
        and (one.start, one.end) != (other.start, other.end)
    ):
        return APART
    return UNCLEAR


def _part(_one: Period, _other: Period, _left: bool) -> str:
    return APART


_RELATIONS: dict[str, Callable[[Period, Period, bool], str]] = {
    WHOLE: _whole,
    ODD: _odd,
    UNTIL: _until,
    SINCE: _since,
    SPAN: _span,
    BEFORE: _earlier,
    PAST: _earlier,
    PERIOD: _period,
    PART: _part,
}
