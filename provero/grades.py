"""Material grades: what an act line states of them, when two are one, and when one is better.

A grade is a set of figures: «В25 W8 F200» gives the class of strength, the resistance to water and to
frost, «А500С» the class of rebar and that it can be welded. They are compared one by one. A document may
name them in another order and add figures the estimate does not ask for, and a material that is worse in
one of them is another material, whatever the others are.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple

from provero.keys import LOOKALIKES
from provero.unit_normalizer import short_text_cache

if TYPE_CHECKING:
    from provero.act import KS2Line

# One figure of a grade. «С» after three digits belongs to rebar: «А500С», «А500 С», «А500СП». One digit
# behind a space is a word of the name («В 2 СЛОЯ»), and so is one after М («1000 М3»). Between a letter
# and the number of a strength an older name has a hyphen: «В-25», «М-150».
_FIGURE = (
    r"[ABАВ][ ]?\d{3,4}(?:[ ]?[CС]П?)?"
    r"|[ABDАВД](?:[ ](?=\d\d|\d[,.]\d))?\d{1,4}(?:[,.]\d)?"
    r"|[BMВМ][ -]?\d{2,4}(?:[,.]\d)?"
    r"|[FW][ ]?\d{1,4}"
)
_GRADE_WORD = re.compile(rf"(?<!\w)(?:{_FIGURE})+(?!\w)")
_ONE_FIGURE = re.compile(_FIGURE)
_READ = re.compile(r"(\w)[ -]?(\d+(?:[,.]\d)?)[ ]?(\w*)")
# Density has no better direction. Of the rest a larger number is a better material: the class of concrete
# and of rebar, the mark of concrete and mortar, the resistance to water and to frost.
_DENSITY = "D"
_STRENGTH = ("B", "M")  # «В25 (М350)»: two names of one property
_REBAR = "A"

SAME, ABOVE, OTHER = "same", "above", "other"


class Figure(NamedTuple):
    """One figure of a grade: «А500С» is the letter A, 500 and the letter C after it."""

    letter: str
    number: Decimal
    make: frozenset[str]
    text: str  # as the document writes it


class Stated(NamedTuple):
    """What an act line says of a grade the estimate names."""

    text: str
    relation: str  # to the approved grade: SAME, ABOVE or OTHER
    whole: bool  # it says every figure of the approved grade, and each of them once


@short_text_cache(maxsize=4096)
def grade_key(grade: str) -> str:
    """A grade as the checker compares it: upper case, no spaces, Cyrillic look-alikes as Latin."""
    return (
        "".join(unicodedata.normalize("NFKC", grade).upper().split()).translate(LOOKALIKES).replace(",", ".")
    )


@short_text_cache(maxsize=4096)
def _grade_figures(text: str) -> tuple[Figure, ...]:
    """Cached tuple of grade figures parsed from `text`."""
    if not text:
        return ()
    found = []
    for word in _GRADE_WORD.finditer(text):
        for figure in _ONE_FIGURE.findall(word.group(0)):
            read = _READ.fullmatch(figure)
            assert read is not None  # nosec B101: every figure is a letter, a number and what follows
            letter, number, make = (part.translate(LOOKALIKES) for part in read.groups())
            found.append(Figure(letter, Decimal(number.replace(",", ".")), frozenset(make), figure))
    return tuple(found)


def grade_figures(text: str) -> list[Figure]:
    """The figures of grades a text names, in its order: «Бетон В25 W8» gives B 25 and W 8."""
    return list(_grade_figures(text))


@short_text_cache(maxsize=4096)
def _in_column(grade: str) -> tuple[Figure, ...]:
    """The figures of a grade that stands in a field of its own, where the case is of no matter."""
    return _grade_figures(unicodedata.normalize("NFKC", grade).upper()) if grade else ()


def grade_in_name(name: str) -> str:
    """The grade a work's name gives, or "": of rebar its class, of concrete and mortar every figure."""
    figures = grade_figures(name)
    if not figures:
        return ""
    if figures[0].letter == _REBAR:
        return figures[0].text
    first = {figure.letter: figure for figure in reversed(figures) if figure.letter != _REBAR}
    return " ".join(figure.text for figure in figures if first.get(figure.letter) is figure)


def stated_grade(line: KS2Line, approved: str) -> Stated | None:
    """The grade an act line states against the approved one, or None if the act does not say.

    The unified KS-2 form has no grade column, so the work name is read for the figures the estimate
    names: what it leaves out stays unsaid. A grade column, even an empty one, is a claim of the whole
    grade: a contractor cannot escape the check by blanking it. When the column gives the approved grade
    but the name gives only another one («Бетон В15» with B25 in the column), the name wins.
    """
    if line.material_grade and line.material_grade == approved and not line.name:
        return Stated(line.material_grade, SAME, whole=True)
    asked = _in_column(approved)
    named = _compared(_grade_figures(line.name), asked) if line.name else None
    if not (line.material_grade or line.grade_stated):
        return named
    if grade_key(line.material_grade) == grade_key(approved):
        relation = SAME
    else:
        figures = _in_column(line.material_grade)
        answer = _compared(figures, asked, first_other=True) if asked else None
        relation = answer.relation if answer is not None and _says_all(figures, asked) else OTHER
    if relation == SAME and named is not None and named.relation != SAME:
        return named
    return Stated(line.material_grade, relation, whole=True)


def _compared(
    stated: Sequence[Figure], asked: Sequence[Figure], *, first_other: bool = False
) -> Stated | None:
    """The figures a text states against the approved ones it speaks of; None when it says nothing.

    A name may give a letter twice («В25, ранее В15»): the approved figure counts if it is there, and the
    line is not said to be clear. In a column of grades (`first_other`) the figure that differs counts.
    """
    chosen: list[Figure] = []
    relations: set[str] = set()
    clear = True
    for approved in _properties(asked, stated):
        alike = [figure for figure in stated if figure.letter == approved.letter]
        if not alike:
            clear = False
            continue
        against = [(_against(figure, approved), figure) for figure in alike]
        clear = clear and len({relation for relation, _ in against}) == 1
        relation, figure = next((pair for pair in against if (pair[0] == SAME) != first_other), against[0])
        relations.add(relation)
        chosen.append(figure)
    if not chosen:
        return None
    relation = next(kind for kind in (OTHER, ABOVE, SAME) if kind in relations)
    return Stated(" ".join(figure.text for figure in chosen), relation, clear)


def _properties(asked: Sequence[Figure], stated: Sequence[Figure]) -> list[Figure]:
    """The approved figures to compare: one of each letter, and of the two names of a strength the one
    the text speaks of."""
    by_letter = {figure.letter: figure for figure in reversed(asked)}
    if all(letter in by_letter for letter in _STRENGTH):
        spoken = next((x for x in _STRENGTH if any(f.letter == x for f in stated)), _STRENGTH[0])
        del by_letter[next(letter for letter in _STRENGTH if letter != spoken)]
    return [figure for figure in asked if by_letter.get(figure.letter) is figure]


def _says_all(stated: Sequence[Figure], asked: Sequence[Figure]) -> bool:
    letters = {figure.letter for figure in stated}
    return all(figure.letter in letters for figure in _properties(asked, stated))


def _against(figure: Figure, approved: Figure) -> str:
    """One figure against the approved one of its letter. A letter the approved figure carries must not
    be lost: А400С can be welded, А500 cannot."""
    if (figure.number, figure.make) == (approved.number, approved.make):
        return SAME
    if figure.letter == _DENSITY or figure.number < approved.number or not approved.make <= figure.make:
        return OTHER
    return ABOVE


def billed_grade(line: KS2Line, approved: str) -> str | None:
    """The grade an act line states, as it writes it, or None if the act does not say."""
    stated = stated_grade(line, approved)
    return None if stated is None else stated.text


def grade_above(billed: str, approved: str) -> bool:
    """True when the billed grade is better than the approved one: at least one figure the estimate names
    is higher and none is lower or missing. B30 for B25, A500C for A400, B25W8 for B25W6."""
    stated, asked = _in_column(billed), _in_column(approved)
    answer = _compared(stated, asked, first_other=True)
    return answer is not None and answer.relation == ABOVE and _says_all(stated, asked)
