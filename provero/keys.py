"""Normal forms: when two spellings of a rate code, a position number, a work's name or an act number
are one.

Every comparison of names in the check goes through a key of this module, so the estimate, the act
and the KS-6a journal are read by the same rule.
"""

from __future__ import annotations

import re
import unicodedata

from provero.unit_normalizer import short_text_cache

# Cyrillic letters that look like Latin ones: «В25» and «B25», «А500С» and «A500C» are one grade.
LOOKALIKES = str.maketrans("АВСЕКМНОРТХУД", "ABCEKMHOPTXYD")
# What a copied text may carry unseen: soft hyphens and marks of no width.
_UNSEEN = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")
_WORD_OR_NUMBER = re.compile(r"\d+(?:\.\d+)*|[^\W\d_]+")


# The normalizers below are pure functions of a string, and an act repeats the same few codes, grades
# and units on every line: each is computed once and then looked up. The caches are bounded in the
# number of answers and keep only short strings (short_text_cache).
@short_text_cache(maxsize=65536)
def code_key(code: str) -> str:
    """A rate code as the checker matches it: «ГЭСН 06-01-001-01» and «гэсн06-01-001-01» are one code,
    and so are the full-width or composed forms of the same characters (NFKC)."""
    return "".join(unicodedata.normalize("NFKC", code).split()).upper().replace("Ё", "Е")


@short_text_cache(maxsize=65536)
def position_key(number: str) -> str:
    """«Номер позиции по смете» as the checker matches it: «1.», « 1» and «1» are one number."""
    return "".join(unicodedata.normalize("NFKC", number).split()).upper().rstrip(".")


@short_text_cache(maxsize=65536)
def name_key(name: str) -> str:
    """The words and the numbers of a work's name as the checker matches it. The case, the punctuation,
    a space between a number and its unit and letters that look alike do not make another work:
    «Бетон В25, 0,5 м» and «бетон  B 25 (0.5м)» are one name."""
    text = unicodedata.normalize("NFKC", _UNSEEN.sub("", name)).upper().replace("Ё", "Е").replace("×", "X")
    return " ".join(_WORD_OR_NUMBER.findall(_DECIMAL_COMMA.sub(".", text.translate(LOOKALIKES))))


def names_agree(one: str, other: str) -> bool:
    """Whether two names, given as their keys, may be of one work: they are the same, or one goes on
    where the other ends («Кровля» and «Кровля, этап 2»). An empty name says nothing against it."""
    short, long = sorted((one, other), key=len)
    # The second test looks at the character after the word, so «Окно» does not begin «Окномойка».
    return not short or (long.startswith(short) and long[len(short) : len(short) + 1] in ("", " "))


def act_key(act_id: str) -> str:
    """An act number as the checker compares it: a space, the case or a Cyrillic letter that looks
    like a Latin one does not make a repeated act a new one («КС-2» typed in either alphabet)."""
    return code_key(act_id.strip().removeprefix("№")).translate(LOOKALIKES)


def has_no_rate_code(code: str) -> bool:
    """«--», «—» or nothing where the rate code should be: a hand-made act."""
    return code.strip(" -\u2013\u2014") == ""


def is_rate_code(code: str) -> bool:
    """Whether the text names a rate: every code of a rate base has a digit («ГЭСН06-01-001-01»).
    «дог. цена», «КП», «по расчёту» stand in the code column of many works at once."""
    return any(ch.isdigit() for ch in code)
