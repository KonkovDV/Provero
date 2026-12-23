"""What the header and the rows of a construction table mean: acts, journals and estimates alike.

One form reaches the check laid out in many ways. The header takes one row or four, a caption stands
over several columns, a word is broken over two lines, a form of two pages repeats its header, a total
is called «Итого» or «Всего». This module reads the layout by one set of rules, and the anonymizer
hides and scales the cells that the same rules point to.

- A caption is compared in one form: lower case, one alphabet inside a word, «измере-ния» and «кол-во»
  whole.
- A column is what its own caption says. A caption that says too little by itself («всего», «руб.»,
  «за единицу») is read together with the group above it.
- What the quantity is of (this act, the estimate, the time since the start) is read from the caption
  with all its groups.
- Where two columns could be the one the check needs, the file is refused with both captions: a guess
  would check one claim while another is paid.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from provero.spreadsheet import Rows

# ---- Captions ------------------------------------------------------------------------------------------

# A Latin letter typed inside a Russian word («Cумма») is the Cyrillic one it looks like.
_AS_CYRILLIC = str.maketrans("ABCEHKMOPTXYaceopxy", "АВСЕНКМОРТХУасеорху")
_WORD = re.compile(r"\w+")
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
_BROKEN_WORD = re.compile(r"(?<=[а-я])[-\u2010\u2011] ?(?=[а-я])")
_FOOTNOTE = re.compile(r"<\d+>|\*+$")


# No caption is longer. The rest of a longer cell is not looked at: a file of a million characters in one
# cell would otherwise take minutes to say that it is no header.
_CAPTION_LENGTH = 300


def _one_alphabet(match: re.Match[str]) -> str:
    word = match.group(0)
    return word.translate(_AS_CYRILLIC) if _CYRILLIC.search(word) else word


def caption_key(cell: str) -> str:
    """The text of a header cell or a row label as it is compared."""
    return _caption_key(cell[:_CAPTION_LENGTH])


@functools.lru_cache(maxsize=8192)
def _caption_key(cell: str) -> str:
    text = unicodedata.normalize("NFKC", cell.replace("№", " n ").replace("\u00ad", ""))
    text = _WORD.sub(_one_alphabet, text).lower().replace("ё", "е")
    text = " ".join(_FOOTNOTE.sub(" ", text).split())
    return _BROKEN_WORD.sub("", text)


@dataclass(frozen=True)
class Caption:
    """What the header says over one column.

    `own` is the lowest caption of the column, `stack` all captions that stand in the column itself,
    `full` also those of the groups it belongs to; `parts` is the full caption as the file writes it, from
    the top group to the column's own caption.
    """

    own: str = ""
    stack: str = ""
    full: str = ""
    parts: tuple[str, ...] = ()

    @property
    def shown(self) -> str:
        """The caption for a message."""
        return " / ".join(self.parts)

    @property
    def group(self) -> str:
        """What stands over the column's own caption, "" for a column of its own."""
        return self.full.removesuffix(self.own).strip()


MONTH = (
    r"\b(?:январ|феврал|март|апрел|ма[йяе]\b|июн|июл|август|сентябр|октябр|ноябр|декабр"
    r"|(?:янв|фев|мар|апр|авг|сент?|окт|нояб?|дек)\b)"
)
_MONTH_AND_YEAR = r"(?:0[1-9]|1[0-2])\.(?:19|20)\d\d"  # «01.2026»
# What a column holds, by its caption; the first match decides.
_KINDS = tuple(
    (kind, re.compile(pattern))
    for kind, pattern in (
        ("date", r"^дат[аы]\b|^срок"),
        (
            "name",
            r"наименовани\w*\b(?! (?:раздела|марки|организации))|\bвид\w* работ|(?:описание|состав) работ"
            r"|конструктивн\w* элемент|^работ[аы]$|^name$",
        ),
        ("ref_act", r"(?:базов|исходн|исправляем|корректируем)\w* акт|^ref_?act"),
        ("act_type", r"\bтип акта|\bсторно\b|^корректировка$|^act_?type$"),
        (
            "code",
            r"\bшифр|\bобосновани|(?:номер\w*|n) (?:единичн\w* )?расцен|^код$|^(?:единичн\w* )?расценка$"
            r"|\bкод\w* (?:единичн\w* )?(?:расцен|гэсн|норматив|работ|позици)|^code$|^gesn$",
        ),
        (
            "price",
            r"\bцен[аы]\b|\bстоимость (?:(?:за|на|одной|1) )*ед(?:иниц|\.|\b)|\bстоимость\b.*\b(?:за|на) "
            r"(?:1 |одну )?ед(?:иниц|\.|\b)|\bрасценк\w*(?: за|,? руб)|^unit_?price$|^price$",
        ),
        ("total", r"\bстоимость\b|\bсумма\b|^(?:всего|итого)\b|^total$|^sum$|^amount$"),
        ("qty", r"\bколво\b|\bкво\b|^кол\b|\bколичеств|\bобъем\w*\b|^qty$|^quantity$"),
        (
            "position",
            r"\bпозици\w* (?:по )?(?:\w+ )?смет|\b(?:n|номер|поз\w*\.?|п\.?/?п\.?) (?:по|в) (?:\w+ )?смет"
            r"|(?:номер|n) поз|^поз(?:иция|\.)?$|^position$",
        ),
        ("unit", r"единиц\w* измер|\bед\.? ?изм|^единиц[аы]$|^ед\.?$|^unit$"),
        ("grade", r"\bмарк[аи]\b|\bкласс\b|^grade$"),
        ("section", r"\bраздел|^глава$|^section$|^chapter$"),
        ("order", r"\bп ?[/.] ?п\b|\bпп\b|по порядку|^n$|^no$|^номер$"),
        # «Выполнено» and a month say that work was done; the group above says whether it is money.
        (
            "done",
            r"\bвыполнен(?:о|ы|н\w+)\b|^выполнение\b|\bнакоплен|\bпринято\b"
            rf"|^{MONTH}\w*\.?(?: ?(?:\d{{4}}|\d\d)(?: ?г\w*\.?)?)?$|^{_MONTH_AND_YEAR}$",
        ),
    )
)
_MONEY = re.compile(r"\bстоимост|\bсумм|\bруб|\bв (?:\w+ )?цен(?:ах|е)\b")
# Captions that say what a column holds only together with the group above them.
_SAYS_LITTLE = re.compile(
    r"(?:всего|итого|руб\w*\.?|(?:за|на) (?:1 |одну )?ед\w*\.?(?: ?изм\w*\.?)?|единицы|по \w+|план|факт"
    r"|работ[аы])"
    r"(?:,? руб\w*\.?)?"
)


def _kind(caption: Caption) -> str:
    texts = (caption.own, caption.stack, caption.full)
    for text in texts[2:] if _SAYS_LITTLE.fullmatch(caption.own) else texts:
        for kind, pattern in _KINDS:
            if text and pattern.search(text):
                return ("total" if _MONEY.search(caption.full) else "qty") if kind == "done" else kind
    return ""


def column_kinds(texts: Iterable[str]) -> set[str]:
    """What the captions of a row would name as a header of their own."""
    return {kind for text in texts if (kind := _kind(Caption(text, text, text)))}


# ---- The header ----------------------------------------------------------------------------------------

_HEADER_SEARCH_ROWS = 60
_HEADER_ROWS = 5
_FIGURE = re.compile(r"[-+\u2212]?\d[\d \u00a0\u2007\u2009\u202f]*(?:[.,]\d+)?")
_YEAR = re.compile(rf"(?:19|20)\d\d|{_MONTH_AND_YEAR}")


def is_figure(cell: str) -> bool:
    """Whether a cell holds a number and nothing else: «1 000,00», «-5»; not «5 шт.»."""
    return _FIGURE.fullmatch(cell.strip()) is not None


# «7», «7=5*6», «8 = 6х7», «9 (7+8)».
_COLUMN_NUMBER = re.compile(r"(\d{1,3})(?: ?[=(][\d ()=+*/xXхХ×·,.:-]*)?")


def is_column_number_row(row: Sequence[str]) -> bool:
    """The row of column numbers (1, 2, 3 ...) that the unified forms print under their header, with the
    way a column is counted («7=5*6») or without."""
    n = 0
    for cell in filter(None, map(str.strip, row)):
        n += 1
        if cell != str(n) and not ((m := _COLUMN_NUMBER.fullmatch(cell)) and int(m[1]) == n):
            return False
    return n >= 3


def is_caption_row(row: Sequence[str]) -> bool:
    """A row with words and without figures; a year («2026») or a month («01.2026») may be a caption."""
    cells = [cell.strip() for cell in row if cell.strip()]
    return bool(cells) and not any(is_figure(cell) and not _YEAR.fullmatch(cell) for cell in cells)


def _captions(rows: Rows, first: int, last: int) -> tuple[Caption, ...]:
    """The captions of each column over the header rows. A merged cell keeps its text in its first
    column, so a caption with others under it stands for the columns to its right, up to the next
    caption of its row or of a row above."""
    width = max(len(rows[i]) for i in range(first, last + 1))
    block = [[*map(str.strip, rows[i]), *[""] * (width - len(rows[i]))] for i in range(first, last + 1)]
    lowest = [max((r for r, row in enumerate(block) if row[k]), default=-1) for k in range(width)]
    captions: list[Caption] = []
    groups = [""] * len(block)  # by row: the group caption that reaches this column
    for k in range(width):
        for r, row in enumerate(block):
            if row[k]:
                groups[r] = row[k] if lowest[k] > r else ""
                for below in range(r + 1, len(block)):
                    groups[below] = ""
        if lowest[k] < 0:
            captions.append(Caption())
            continue
        shown = [groups[r] if r < lowest[k] else block[r][k] for r in range(lowest[k] + 1)]
        stack = [block[r][k] for r in range(lowest[k] + 1)]
        captions.append(
            Caption(
                own=caption_key(block[lowest[k]][k]),
                stack=caption_key(" ".join(filter(None, stack))),
                full=caption_key(" ".join(filter(None, shown))),
                parts=tuple(" ".join(part.split()) for part in shown if part),
            )
        )
    return tuple(captions)


@dataclass(frozen=True)
class Header:
    """Where a table has its header, and what its columns hold."""

    first: int  # index of the first row of the header
    last: int  # and of its last one
    captions: tuple[Caption, ...]
    kinds: tuple[str, ...]
    _texts: frozenset[tuple[int, str]] = field(default=frozenset(), repr=False)

    def columns(self, kind: str) -> list[int]:
        return [k for k, found in enumerate(self.kinds) if found == kind]

    def only(self, kind: str) -> int | None:
        """The first column of a kind that one column is enough for: a name, a unit, a section."""
        return next(iter(self.columns(kind)), None)

    def is_repeated_by(self, row: Sequence[str]) -> bool:
        """Whether a row under the header prints it again: a form of several pages does so on each."""
        cells = [(k, caption_key(cell)) for k, cell in enumerate(row) if cell.strip()]
        return bool(cells) and all(cell in self._texts for cell in cells)

    def is_numbered_by(self, row: Sequence[str]) -> bool:
        """Whether a row gives the columns their numbers. The numbers begin at the first caption, and a
        column of words has one too: 1, 2 and 3 under the months alone are volumes."""
        if not is_column_number_row(row):
            return False
        first = next((k for k, caption in enumerate(self.captions) if caption.own), 0)
        begins = next(k for k, cell in enumerate(row) if cell.strip())
        words = [k for kind in ("code", "name", "unit") for k in self.columns(kind)]
        return begins <= first and any(cell_at(row, k) for k in words)


def _header(rows: Rows, first: int, last: int) -> Header:
    captions = _captions(rows, first, last)
    texts = {(k, caption_key(cell)) for i in range(first, last + 1) for k, cell in enumerate(rows[i]) if cell}
    return Header(first, last, captions, tuple(map(_kind, captions)), frozenset(texts))


# Captions that a group of columns may have over it.
_GROUP = re.compile(
    r"\bвыполнен|\bпринят|\bпредъявлен|\bпо (?:\w+ )?(?:смет|договор|контракт|проект)|\bотчетн|\bпериод"
    r"|с начала|\bостат|\bфакт|\bвсего|\bколво|\bколичеств|\bобъем|\bстоимост|\bцен[аы]\b|\bсумма|\bплан"
    r"|\bранее|\bпредыдущ|\bтекущ|нараст|накоп|\bгод|\bквартал|\bмесяц|\bсметн|\bдоговорн|\b(?:19|20)\d\d\b"
    r"|\bперво ?начальн|\bкорректиров"
)
_TITLE = re.compile(
    r"\bn\b|\bакт\b|\bсправка|\bжурнал|\bведомость|\bобъект|\bстройка|\bприложение|\bформа\b|\bподряд"
)


def _is_header_row(row: Sequence[str]) -> bool:
    """A row next to a header that belongs to it: two known captions or more, and no figures."""
    texts = [caption_key(cell) for cell in row if cell.strip()]
    known = sum(bool(_GROUP.search(text) or _kind(Caption(text, text, text))) for text in texts)
    return known >= 2 and is_caption_row(row)


def _is_row_above(row: Sequence[str], header: Header) -> bool:
    """A row over the header that belongs to it, not a title or the heading of the document: captions,
    or one group of columns to the right of the first caption."""
    cells = [(k, caption_key(cell)) for k, cell in enumerate(row) if cell.strip()]
    if not cells or any(_TITLE.search(text) and not _kind(Caption(text, text, text)) for _, text in cells):
        return False
    first_caption = next((k for k, caption in enumerate(header.captions) if caption.own), 0)
    one_group = len(cells) == 1 and cells[0][0] > first_caption and bool(_GROUP.search(cells[0][1]))
    return one_group or _is_header_row(row)


def find_header(rows: Rows, needs: Callable[[set[str]], bool]) -> Header | None:
    """The header of a table whose columns are of the kinds that `needs` asks for, or None.

    The shortest run of caption rows that has them is the header; the captions right above it and right
    under it belong to it too.
    """
    for last in range(min(len(rows), _HEADER_SEARCH_ROWS)):
        for first in range(last, max(last - _HEADER_ROWS, -1), -1):
            if not is_caption_row(rows[first]):
                break
            header = _header(rows, first, last)
            if not needs(set(header.kinds)):
                continue
            while first > 0 and last - first + 1 < _HEADER_ROWS and _is_row_above(rows[first - 1], header):
                first -= 1
            while (
                last + 1 < len(rows)
                and last - first + 1 < _HEADER_ROWS
                and not header.is_repeated_by(rows[last + 1])
                and _is_header_row(rows[last + 1])
            ):
                last += 1
            return _header(rows, first, last)
    return None


def with_rows_below(rows: Rows, header: Header, belongs: Callable[[Caption, str], bool]) -> Header:
    """The header together with the rows right under it in which every caption belongs to the column it
    stands in, as `belongs` says of the caption and of the kind it gives the column."""
    for below in range(header.last + 1, min(len(rows), header.first + _HEADER_ROWS)):
        filled = [k for k, cell in enumerate(rows[below]) if cell.strip()]
        if not filled or header.is_repeated_by(rows[below]):
            break
        longer = _header(rows, header.first, below)
        if not all(belongs(longer.captions[k], longer.kinds[k]) for k in filled):
            break
        header = longer
    return header


# ---- What a figure column is of --------------------------------------------------------------------------

WITHOUT_VAT = re.compile(r"\bбез (?:учета )?ндс")
_BASE_PRICES = re.compile(r"\bбазис|\bбаз\.? ?(?:цен|уров)|в ценах (?:19|20)\d\d")


def unfit_money(caption: Caption) -> str:
    """Why a money column is not in the roubles the check compares, or "": «vat», «thousands» or
    «base prices»."""
    text = caption.full
    if "ндс" in text and not WITHOUT_VAT.search(text):
        return "vat"
    if re.search(r"\bтыс|\bмлн", text):
        return "thousands"
    return "base prices" if _BASE_PRICES.search(text) else ""


# Of another time or of a plan: never what the act bills, whatever else the caption says.
_NOT_THIS_ACT = re.compile(r"\bплан|\bостат|\bостал|\bотклонен|\bпредыдущ|\bпрошл|\bранее|\bкоэф")
NO_VOLUME = re.compile(r"%|\bпроцент|\bна (?:1 |одну )?ед(?:иниц|\.)")
_OF_THE_ESTIMATE = re.compile(r"\bпо (?:\w+ )?(?:смет|договор|контракт|проект)|\bсметн|\bдоговорн|\bпроектн")
_SINCE_THE_START = re.compile(r"с начала|\bнакоп|\bнараст")
_THIS_PERIOD = re.compile(
    r"\bза (?:текущ\w* |данн\w* )?(?:отчетн|период|месяц)|\bв отчетн|\bтекущ|\bк оплате|\bпредъявлен"
    rf"|\bза {MONTH}"
)
_DONE = re.compile(r"\bвыполнен|\bпринят|\bфакт|\bпо акту")


def is_text_of_the_estimate(text: str) -> bool:
    """Whether a caption speaks of the estimate, the contract or the design."""
    return _OF_THE_ESTIMATE.search(text) is not None


def is_of_the_estimate(caption: Caption) -> bool:
    """Whether a figure is the one the estimate, the contract or the design gives, not work done."""
    return is_text_of_the_estimate(caption.full)


def _work_rank(caption: Caption) -> int | None:
    """How surely a figure is of the work this act bills: 0 for «за отчётный период», 1 for
    «выполнено», 2 for a caption that says neither, 3 for one of the estimate or the contract; None
    for a figure of another time, of a plan or of a remainder."""
    own, text = caption.own, caption.full
    if _NOT_THIS_ACT.search(text):
        return None
    if _THIS_PERIOD.search(own) and not _SINCE_THE_START.search(own):
        return 0
    if _SINCE_THE_START.search(text):
        return None
    if _THIS_PERIOD.search(text):
        return 0
    if is_of_the_estimate(caption):
        return 3
    return 1 if _DONE.search(text) else 2


def quantity_rank(caption: Caption) -> int | None:
    """The rank of a quantity column of an act; the quantity of the estimate is never the act's."""
    rank = _work_rank(caption)
    return None if rank == 3 or NO_VOLUME.search(caption.full) else rank


def cost_rank(caption: Caption) -> int | None:
    """The rank of a cost column: «Сметная стоимость» will do where there is no other, because the cost
    of a line is held to its quantity and price."""
    return None if unfit_money(caption) else _work_rank(caption)


def price_rank(caption: Caption) -> int | None:
    """Which of several price columns the lines are counted by: the one of the work done, a plain
    «Цена», the one of the contract, and last the one of the estimate."""
    text = caption.full
    if unfit_money(caption) or _NOT_THIS_ACT.search(text):
        return None
    if is_of_the_estimate(caption):
        return 2 if re.search(r"договор|контракт", text) else 3
    return 0 if _THIS_PERIOD.search(text) or _DONE.search(text) else 1


_WHOLE = re.compile(r"(?:всего|итого|общ(?:ая|ий|ее))\b")


def one_column(
    header: Header, kind: str, rank: Callable[[Caption], int | None], what: str, table: str
) -> int | None:
    """The column of a kind with the best rank; two of the same rank are refused by name.

    A form may split a cost under one caption into «работа», «материалы» and «всего»: then «всего» is
    the cost."""
    ranked = [(place, k) for k in header.columns(kind) if (place := rank(header.captions[k])) is not None]
    best = [k for place, k in ranked if place == min(ranked)[0]]
    if len(best) > 1 and len({header.captions[k].group for k in best}) == 1:
        whole = [k for k in best if header.captions[k].group and _WHOLE.match(header.captions[k].own)]
        best = whole if len(whole) == 1 else best
    if len(best) > 1:
        names = ", ".join(repr(header.captions[k].shown) for k in best)
        raise ValueError(f"{table} has several columns for the {what}: {names}")
    return best[0] if best else None


# ---- Rows ----------------------------------------------------------------------------------------------


def cell_at(row: Sequence[str], column: int | None) -> str:
    return row[column].strip() if column is not None and column < len(row) else ""


_NOTHING = frozenset("-\u2013\u2014\u2212xXхХ")
# A figure as the core reads it: thousands may be set apart by any space, a minus may be the sign, and
# «руб.» after an amount says nothing new.
_PLAIN = str.maketrans({"\u2007": " ", "\u2009": " ", "\u202f": " ", "\u2212": "-"})
_ROUBLES = re.compile(r"(?:руб(?:лей|ля|\.)?|р\.|₽)$", re.IGNORECASE)
_MONEY_WORDS = re.compile(r"(?:руб\w*|р|коп\w*|тыс\w*|млн|₽)\.?", re.IGNORECASE)


def figure_cell(row: Sequence[str], column: int | None) -> str:
    """The figure of a cell; a dash or the «Х» of a form that has nothing to say is empty."""
    text = cell_at(row, column)
    return "" if set(text) <= _NOTHING else _ROUBLES.sub("", text.translate(_PLAIN)).rstrip()


def has_digits(text: str) -> bool:
    return any("0" <= ch <= "9" for ch in text)


def is_amount(text: str) -> bool:
    """Whether a cell states an amount and nothing else: «1 000,00 руб.», «5 тыс.»; not a date."""
    return has_digits(text) and is_figure(_MONEY_WORDS.sub(" ", text).strip(" =~()"))


_NO_MONEY = re.compile(
    r"[«\"]?\d{1,2}[»\"]?(?:\.\d{1,2}\.| ?[а-яё]{3,8} )(?:\d\d){1,2}(?: ?г(?:ода|\.)?)?"  # a date
    r"|\d{4}-\d\d-\d\d.*|[\d\s.,+-]+%",
    re.IGNORECASE,
)


def asks_for_money(text: str) -> bool:
    """Whether a cell of a cost column may be read as an amount: it has digits, and not of a date or a
    percentage. «100 000,00*» may."""
    return has_digits(text) and not _NO_MONEY.fullmatch(text)


def order_cites_the_estimate(rows: Rows, header: Header, works: Sequence[int]) -> bool:
    """Whether «№ п/п» holds the numbers of the estimate («2.1.3»): in a table with neither codes nor
    estimate positions, where the number of the table's own row would be a whole one."""
    if header.only("code") is not None or header.only("position") is not None:
        return False
    return any("." in cell_at(rows[i], header.only("order")).rstrip(".") for i in works)


# The signatures under a unified form (КС-2, КС-6а): «Сдал» or «Принял», then a position, a signature
# and a name, with the captions «(должность)», «(подпись)», «(расшифровка подписи)», «М.П.» below.
SIGNER_LABEL = re.compile(r"^(?:сдал|принял)(?![а-яё])[\s:.,\u2013\u2014-]*", re.IGNORECASE)
_SIGNATURE_CAPTION = re.compile(r"^(?:\(.*\)|м\.\s?п\.?)$", re.IGNORECASE)


def signer_label_cell(row: Sequence[str]) -> int | None:
    """Where a «Сдал» / «Принял» row has its label, or None for any other row."""
    first = next((c for c, cell in enumerate(row) if cell.strip()), None)
    return first if first is not None and SIGNER_LABEL.match(row[first].strip()) else None


def is_signature_row(row: Sequence[str]) -> bool:
    """A row of the signatures under the form or of their captions: no work line, no journal entry."""
    cells = [cell.strip() for cell in row if cell.strip()]
    return signer_label_cell(row) is not None or (
        bool(cells) and all(_SIGNATURE_CAPTION.match(c) for c in cells)
    )


# «Раздел 1. Фундаментная плита», «Раздел II», «1. Подготовка площадки».
_SECTION_WORD = re.compile(
    r"^\s*раздел[\s:№]*(\d{1,3}(?:\.\d{1,3})*|[IVXLCІХСivxlcіхс]{1,7})(?!\w)", re.IGNORECASE
)
_SECTION_NUMBER = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3})*)\.?\s+[A-ZА-ЯЁ]")
_ROMAN_AS_LATIN = str.maketrans("ІХС", "IXC")


def section_number(row: Sequence[str]) -> str | None:
    """The number of the section a row opens, or None: «Раздел N …» or a number with a heading that
    begins with a capital letter. A row that states figures of a work is asked for by the caller."""
    text = next((cell for cell in row if cell.strip()), "")
    if found := _SECTION_WORD.match(text):
        return found.group(1).upper().translate(_ROMAN_AS_LATIN)
    found = _SECTION_NUMBER.match(text)
    return found.group(1) if found else None


# «Итого стоимость выполненных работ по акту», «Всего за отчетный период»: the whole act.
_OF_THE_ACT = (
    r"(?: (?:общая )?(?:стоимость|сумма))?(?: (?:выполненных |принятых )?работ)?"
    r"(?: по акту(?: n ?\S+)?| за (?:отчетный )?(?:период|месяц))?"
)
_NET_OF_VAT = r"\(?без (?:учета )?ндс\)?"
_WITH_VAT = r"\(?(?:с (?:учетом )?ндс|включая ндс)\)?"
_TAIL = r"(?:,? ?\(?\d\d? ?%\)?)?(?:,? (?:в )?руб\w*\.?)? ?[:.]?"
_ACT_SUM = re.compile(rf"итого{_OF_THE_ACT}{_TAIL}|(?:итого|всего){_OF_THE_ACT},? {_NET_OF_VAT}{_TAIL}")
_ACT_GROSS = re.compile(rf"всего{_OF_THE_ACT}{_TAIL}|(?:итого|всего){_OF_THE_ACT},? {_WITH_VAT}{_TAIL}")
_VAT = re.compile(
    r"^(?:итого |(?:в том числе|в т\. ?ч\.?|включая|кроме того),? )?(?:сумма )?"
    r"(?:ндс|налога? на добавленную стоимость)\b"
)
_ANY_TOTAL = re.compile(r"^(?:итого|всего)\b")
_REDUCED = re.compile(r"коэф|\bпониж|\bсниж|\bтендер|\bаукцион")


def total_kind(label: str) -> str | None:
    """What a row under the lines totals, by its label: «sum» for «Итого», «gross» for «Всего по акту»
    or «Всего с НДС», «vat» for the tax, «reduced» for a total after a coefficient, «part» for the
    total of a section, a page or anything else; None for a row that is no total."""
    text = caption_key(label)
    if _ACT_SUM.fullmatch(text):
        return "sum"
    if _ACT_GROSS.fullmatch(text):
        return "gross"
    if _ANY_TOTAL.match(text) and _REDUCED.search(text):
        return "reduced"
    if _VAT.match(text) and "с ндс" not in text and "без ндс" not in text:
        return "vat"
    return "part" if _ANY_TOTAL.match(text) else None


def row_total_kind(row: Sequence[str]) -> str | None:
    """The kind of total a row is, by the first of its cells that has words."""
    label = next((cell for cell in row if any(map(str.isalpha, cell))), "")
    return total_kind(label) if label else None


# ---- The heading of a document -------------------------------------------------------------------------

_OF_A_YEAR = r"(?: ?г(?:ода|\.)?)?"
_RU_DATE = re.compile(rf"^(\d{{1,2}})\.(\d{{1,2}})\.(\d{{4}}){_OF_A_YEAR}$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")
_EXCEL_DAY = re.compile(r"^(\d{5})(?:\.0+)?$")
# «31» января 2026 г.
_LONG_DATE = re.compile(rf"^[«\"]?(\d{{1,2}})[»\"]? ([а-я]{{3,8}}) (\d{{4}}){_OF_A_YEAR}$", re.IGNORECASE)
_MONTHS = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")


def parse_form_date(raw: str, where: str) -> date | None:
    """A date as a form writes it: 31.01.2026, 2026-01-31, «31» января 2026 г. or an Excel day number;
    None if empty."""
    text = " ".join(raw.split())
    if not text:
        return None
    try:
        if m := _RU_DATE.match(text):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if m := _ISO_DATE.match(text):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if (m := _LONG_DATE.match(text)) and m.group(2).lower()[:3] in _MONTHS:
            return date(int(m.group(3)), _MONTHS.index(m.group(2).lower()[:3]) + 1, int(m.group(1)))
        if m := _EXCEL_DAY.match(text):
            return date(1899, 12, 30) + timedelta(days=int(m.group(1)))
    except ValueError:
        pass
    raise ValueError(f"Unreadable date {raw!r} in {where}")


# What a document calls itself above its table.
_DOCUMENTS = tuple(
    (what, re.compile(pattern))
    for what, pattern in (
        ("act", r"\bакт о приемке выполненных работ|^акт\b|\bкс ?-? ?2\b"),
        ("cost statement", r"\bсправка о стоимости выполненных работ|\bформ\w* (?:n )?кс ?-? ?3\b"),
        ("journal", r"\bжурнал учета выполненных работ|\bкс ?-? ?6 ?а\b"),
        ("draft contract estimate", r"\bпроект сметы контракта|\bначальн\w* \(?максимальн"),
        ("contract estimate", r"\bсмета контракта"),
        ("local estimate", r"\bлокальн\w* сметн\w* расчет|\bлокальная смета"),
    )
)


def document_kinds(rows: Rows, header: Header) -> set[str]:
    """What the document calls itself, and what it refers to, in the rows above its table."""
    texts = [caption_key(cell) for row in rows[: header.first] for cell in row if cell.strip()]
    return {what for what, pattern in _DOCUMENTS if any(map(pattern.search, texts))}
