"""Material grades: what an act line states, when two grades are one, and when one is better."""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from typing import TYPE_CHECKING

from provero.keys import LOOKALIKES
from provero.unit_normalizer import short_text_cache

if TYPE_CHECKING:
    from provero.act import KS2Line

# A grade named in a work's name: concrete class B25 or B7,5, rebar A500C, density D500, mark M300.
GRADE_IN_NAME = re.compile(r"(?<![\wА-Яа-яЁё])[ABDMFWАВДМ] ?\d{1,4}(?:[,.]\d)?(?: ?[CС])?(?![\wА-Яа-яЁё])")


@short_text_cache(maxsize=4096)
def grade_key(grade: str) -> str:
    """A grade as the checker compares it: upper case, no spaces, Cyrillic look-alikes as Latin."""
    return (
        "".join(unicodedata.normalize("NFKC", grade).upper().split()).translate(LOOKALIKES).replace(",", ".")
    )


def billed_grade(line: KS2Line, approved: str) -> str | None:
    """The grade an act line states, or None if the act does not say.

    The unified KS-2 form has no grade column, so the work name is read for a grade of the approved
    kind: B25, A500C, D500. A grade column, even an empty one, is a claim too: a contractor cannot
    escape the check by blanking it. When the column gives the approved grade but the name gives
    only another one («Бетон В15» with B25 in the column), the line is not B25 and the name wins.
    """
    kind = grade_key(approved)[:1]
    named = [m.group(0) for m in GRADE_IN_NAME.finditer(line.name) if grade_key(m.group(0))[:1] == kind]
    from_name = (
        next((g for g in named if grade_key(g) == grade_key(approved)), named[0]) if kind and named else None
    )
    if line.material_grade or line.grade_stated:
        if grade_key(line.material_grade) == grade_key(approved) and from_name is not None:
            return from_name
        return line.material_grade
    return from_name


# Kinds of grade where a larger number is a better material: concrete class B, rebar class A, mark M,
# frost F and water W resistance. Density D (D500, D600) has no better direction.
_ORDERED_GRADE_KINDS = frozenset("BAMFW")
# A letter, its number and suffix letters that start no part of their own: «A400C», «B30» of «B30W8».
_GRADE_PART = re.compile(r"([A-Z])(\d+(?:\.\d+)?)((?:[A-Z](?![0-9]))*)")


def _grade_parts(grade: str) -> list[tuple[str, Decimal, str]] | None:
    """«B30W8F200» -> [(B, 30, ""), (W, 8, ""), (F, 200, "")]; «A500C» -> [(A, 500, "C")]; None when
    the grade has any part this reading does not know."""
    key = grade_key(grade)
    parts = list(_GRADE_PART.finditer(key))
    if not parts or "".join(m.group(0) for m in parts) != key:
        return None
    return [(m.group(1), Decimal(m.group(2)), m.group(3)) for m in parts]


def grade_above(billed: str, approved: str) -> bool:
    """True when the billed grade is better than the approved one in every respect the estimate names:
    B30 for B25, A500C for A400, B30W8F200 for B25W6F150. Its first part is the same ordered kind with
    a larger number; every other part of the approved grade (W, F...) is there and not lower; no letter
    the approved grade carries is lost (A400C is weldable, A500 is not). Anything else is no upgrade."""
    b, a = _grade_parts(billed), _grade_parts(approved)
    if not b or not a or b[0][0] != a[0][0] or a[0][0] not in _ORDERED_GRADE_KINDS or b[0][1] <= a[0][1]:
        return False
    billed_by_letter = {letter: (number, suffix) for letter, number, suffix in b}
    for letter, number, suffix in a:
        if letter not in billed_by_letter:
            return False
        got, got_suffix = billed_by_letter[letter]
        if got < number or not set(suffix) <= set(got_suffix):
            return False
    return True
