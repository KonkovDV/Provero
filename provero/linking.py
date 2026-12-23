"""Which estimate position a line of an act bills: by its rate code, section, position number and name."""

from __future__ import annotations

import functools
from collections.abc import Iterable, Mapping

from provero.act import KS2Line
from provero.estimate import EstimateItem
from provero.keys import (
    code_key,
    has_no_rate_code,
    is_rate_code,
    name_key,
    names_agree,
    position_key,
    rate_number,
)

MAX_NAME_SHOWN = 120


class EstimateIndex:
    """The estimate as an act line finds its position in it.

    The rate code decides, within the section the line names; a section the estimate does not have
    says nothing. One document may write the code without the letters of its base («06-01-001-01»), and
    then the number of the rate decides. The position number the line cites tells apart positions of one
    rate, and links a line without a rate code. A position without a code, as every one of a contract
    estimate is, has a name beside its number, and the two must not speak of different works. Each
    lookup reads dicts: a scan of the estimate would cost O(lines x positions), minutes for a crafted
    act of 50 000 lines.
    """

    def __init__(self, items: Mapping[str, EstimateItem]) -> None:
        self.items = items
        self._apart: dict[tuple[str, str | None], tuple[str, str]] = {}
        self.by_code: dict[str, list[EstimateItem]] = {}
        self.in_section: dict[tuple[str, str], list[EstimateItem]] = {}
        for item in items.values():
            if key := code_key(item.code):
                self._file(key, item)
        # A rate number written without its base names the rate of the estimate that has it. When there
        # are several («ГЭСН06-01-001-01» and «ГЭСНр06-01-001-01»), it names the positions of them all.
        self._known: dict[str, str] = {}
        self._several: dict[str, str] = {}
        rates: dict[str, list[str]] = {}
        for key in self.by_code:
            if (number := rate_number(key)) and number not in self.by_code:
                rates.setdefault(number, []).append(key)
        self._without_base = frozenset(key for key in self.by_code if rate_number(key) == key)
        for number, keys in rates.items():
            if len(keys) == 1:
                self._known[number] = keys[0]
                continue
            for key in keys:
                self._several[key] = number
                for item in self.by_code[key]:
                    self._file(number, item)

    def _file(self, key: str, item: EstimateItem) -> None:
        self.by_code.setdefault(key, []).append(item)
        self.in_section.setdefault((key, item.section), []).append(item)

    def known(self, code: str) -> str:
        """The key of `by_code` for a code of an act or a journal; its own key when the estimate does
        not have it."""
        key = code_key(code)
        if key in self.by_code:
            return key
        number = rate_number(key)
        return number if number in self._without_base else self._known.get(key, key)

    @functools.cached_property
    def _sections(self) -> frozenset[str]:
        return frozenset(item.section for item in self.items.values())

    @functools.cached_property
    def _numbered(self) -> dict[tuple[str | None, str | None, str], list[EstimateItem]]:
        """Positions by (code, section, number); None stands for any code or any section, and "" for no
        code. Two of each are enough to know that a number does not name one position."""
        found: dict[tuple[str | None, str | None, str], list[EstimateItem]] = {}
        for item in self.items.values():
            for number in item.numbers:
                key = code_key(item.code)
                for code in dict.fromkeys((key, self._several.get(key), None)):
                    for section in (item.section, None):
                        same = found.setdefault((code, section, number), [])
                        if len(same) < 2:
                            same.append(item)
        return found

    @functools.cached_property
    def _named(self) -> dict[tuple[str | None, str, str], list[EstimateItem]]:
        """The positions without a code by (section, number, words of the name); None stands for any
        section and "" for any number. Two of each, as above."""
        found: dict[tuple[str | None, str, str], list[EstimateItem]] = {}
        for item in self.items.values():
            for number in ("", *item.numbers) if not item.code else ():
                for section in (item.section, None):
                    same = found.setdefault((section, number, item.words), [])
                    if len(same) < 2:
                        same.append(item)
        return found

    def _places(self, section: str) -> tuple[str | None, ...]:
        """Where a line that names this section looks for a number or a name: in the section and outside
        any section, or, when the estimate has no such section, everywhere."""
        return (section, "") if section and section in self._sections else (None,)

    def _by_number(self, section: str, number: str, code: str | None = None) -> list[EstimateItem]:
        """The positions with this number; none has the number ""."""
        return [
            item for place in self._places(section) for item in self._numbered.get((code, place, number), ())
        ]

    def _by_name(self, section: str, number: str, words: str) -> list[EstimateItem]:
        """The positions without a code that have this very name; of several, those with this number."""
        alike, numbered = (
            [item for place in self._places(section) for item in self._named.get((place, given, words), ())]
            for given in ("", number)
        )
        return numbered if len(alike) > 1 and number and numbered else alike

    def find(self, code: str, section: str = "", position: str = "", name: str = "") -> EstimateItem | None:
        """The one position that this code, section, position number and name mean together, or None."""
        number, key = position_key(position), self.known(code)
        in_section = self.in_section.get((key, section))
        here = in_section or self.by_code.get(key, [])
        if not here:
            found, _ = self._without_a_code(code, section, number, name)
            return _only(found)
        if len(here) == 1 and (is_rate_code(code) or not number):
            return here[0]
        cited = _only(self._numbered.get((key, section if in_section else None, number), []))
        if cited is not None or is_rate_code(code):
            return cited
        # «дог. цена» in the code column: the number is the better witness, but never against the code.
        return here[0] if len(here) == 1 and not self._by_number(section, number) else None

    def _without_a_code(
        self, code: str, section: str, number: str, name: str
    ) -> tuple[list[EstimateItem], EstimateItem | None]:
        """The positions that a line may mean by its number and its name, when it has no code of this
        estimate, and the one of its number that has another name.

        The number points at the only position that has it, unless that one has no code and another name.
        The name points at the positions without a code that have it word for word. A rate the estimate
        does not have is no position with a code, and for one without it takes a name: the number may
        belong to the estimate the rate is from.
        """
        words, foreign = name_key(name) if self.without_code else "", is_rate_code(code)
        if foreign and not words:
            return [], None
        cited = _only(self._by_number(section, number, "" if foreign else None))
        found = self._by_name(section, number, words) if words else []
        if cited is None or any(item is cited for item in found):
            return found, None
        if not cited.code and not names_agree(cited.words, words):
            return found, cited
        return [cited, *found], None

    @functools.cached_property
    def without_code(self) -> bool:
        """Whether any position has no rate code."""
        return any(not item.code for item in self.items.values())

    def find_line(self, line: KS2Line) -> EstimateItem | None:
        """The estimate position an act line links to by what it says of its work."""
        return self.find(line.code, line.section, line.estimate_position, line.name)

    def why_not_found(self, line: KS2Line) -> tuple[str, str]:
        """The finding type and its detail for a line `find_line` gives no position for."""
        code, key = line.code, self.known(line.code)
        if key not in self.by_code:
            return self._why_without_a_code(line)
        apart_by, names = self._told_apart(
            (key, line.section if (key, line.section) in self.in_section else None)
        )
        if apart_by == "section" and line.section:
            why = (
                f"is not in estimate section {line.section!r} but in sections {names}; "
                f"KS-2 line must name one of them"
            )
        elif apart_by == "section":
            why = "exists in multiple estimate sections; KS-2 line must specify explicit section attribute"
        elif apart_by == "number":
            why = (
                f"is in one estimate section at several prices, units or grades (positions {names}); "
                f"KS-2 line must cite the estimate position number"
            )
        elif apart_by == "nothing":
            why = (
                "is in one estimate section more than once, and not every position of it has a number "
                "of its own"
            )
        else:
            why = f"and position number {line.estimate_position!r} name two different estimate positions"
        return "AMBIGUOUS_SECTION_CODE", f"Work code {code!r} {why}"

    def _why_without_a_code(self, line: KS2Line) -> tuple[str, str]:
        """The same for a line that has no code of this estimate."""
        code, number = line.code, position_key(line.estimate_position)
        found, other = self._without_a_code(code, line.section, number, line.name)
        name = shortened(line.name)
        if len(found) > 1:
            # There may be more of them: `_named` keeps two of a name.
            at = listed(f"{item.key} «{shortened(item.name)}»" for item in found)
            return "AMBIGUOUS_SECTION_CODE", (
                f"KS-2 line {name!r} fits several estimate positions, {at} among them; "
                f"it must cite the number of one"
            )
        # An act drawn up by rates numbers its works by another estimate: the number says nothing here.
        if other is not None and not is_rate_code(code):
            return "UNKNOWN_CODE", (
                f"Estimate position {other.key!r} is {shortened(other.name)!r}, "
                f"and KS-2 line cites it for {name!r}"
            )
        if not has_no_rate_code(code):
            whole = "" if self.by_code else ", which has no rate codes"
            return "UNKNOWN_CODE", f"Work code {code!r} is absent from approved estimate{whole}"
        if self.without_code and (number or name):
            return "UNKNOWN_CODE", (
                f"Work {name!r} of estimate position {number!r} is absent from approved estimate"
            )
        # A hand-made act writes «--» where the rate code should be: nothing to match by.
        return "UNKNOWN_CODE", f"KS-2 line has no rate code ({code!r}) to match the approved estimate"

    def _told_apart(self, place: tuple[str, str | None]) -> tuple[str, str]:
        """What tells apart the positions of a code, in one section or in all of them, and its values
        for a message: the «section», the position «number», «nothing», or "" for a single position.
        Found once, not for every line of an act that repeats one ambiguous code."""
        if place not in self._apart:
            code, section = place
            here = self.by_code[code] if section is None else self.in_section[(code, section)]
            sections = list(dict.fromkeys(item.section or "(no section)" for item in here))
            numbers = {position_key(item.position) for item in here} - {""}
            if len(here) == 1:
                self._apart[place] = ("", "")
            elif len(sections) > 1:
                self._apart[place] = ("section", listed(sections))
            elif len(numbers) < len(here):
                self._apart[place] = ("nothing", "")
            else:
                self._apart[place] = ("number", listed(item.position for item in here))
        return self._apart[place]


def _only(found: list[EstimateItem]) -> EstimateItem | None:
    return found[0] if len(found) == 1 else None


def shortened(name: str) -> str:
    """A work's name for a message: an estimate of ten megabytes may hold one name, and an act may
    cite it on every line."""
    words = " ".join(name[: 4 * MAX_NAME_SHOWN].split())
    return words if len(words) <= MAX_NAME_SHOWN else f"{words[:MAX_NAME_SHOWN].rstrip()}…"


def listed(names: Iterable[str], limit: int = 8) -> str:
    """Names for a detail text, «1, 2, 5», the rest of a long list as a count."""
    shown = list(names)
    text = ", ".join(shown[:limit])
    return f"{text} and {len(shown) - limit} more" if len(shown) > limit else text
