"""Which estimate position a line of an act bills: by its rate code, section and position number."""

from __future__ import annotations

import functools
from collections.abc import Iterable, Mapping

from provero.act import KS2Line
from provero.estimate import EstimateItem
from provero.keys import code_key, has_no_rate_code, is_rate_code, position_key


class EstimateIndex:
    """The estimate as an act line finds its position in it.

    The rate code decides, within the section the line names; a section the estimate does not have
    says nothing. The position number the line cites tells apart positions of one rate, and is the only
    link of a line without a rate code. Each lookup reads dicts: a scan of the estimate would cost
    O(lines x positions), minutes for a crafted act of 50 000 lines.
    """

    def __init__(self, items: Mapping[str, EstimateItem]) -> None:
        self.items = items
        self._apart: dict[tuple[str, str | None], tuple[str, str]] = {}
        self.by_code: dict[str, list[EstimateItem]] = {}
        self.in_section: dict[tuple[str, str], list[EstimateItem]] = {}
        for item in items.values():
            key = code_key(item.code)
            self.by_code.setdefault(key, []).append(item)
            self.in_section.setdefault((key, item.section), []).append(item)

    @functools.cached_property
    def _sections(self) -> frozenset[str]:
        return frozenset(item.section for item in self.items.values())

    @functools.cached_property
    def _numbered(self) -> dict[tuple[str | None, str | None, str], list[EstimateItem]]:
        """Positions by (code, section, number); None stands for any code or any section. Two of
        each are enough to know that a number does not name one position."""
        found: dict[tuple[str | None, str | None, str], list[EstimateItem]] = {}
        for item in self.items.values():
            for number in item.numbers:
                for code in (code_key(item.code), None):
                    for section in (item.section, None):
                        same = found.setdefault((code, section, number), [])
                        if len(same) < 2:
                            same.append(item)
        return found

    def _by_number(self, section: str, number: str) -> list[EstimateItem]:
        """The positions with this number in the section and outside any section."""
        if section in self._sections and section:
            return self._numbered.get((None, section, number), []) + self._numbered.get(
                (None, "", number), []
            )
        return self._numbered.get((None, None, number), [])

    def find(self, code: str, section: str = "", position: str = "") -> EstimateItem | None:
        """The one position that this code, section and position number name together, or None."""
        number = position_key(position)
        if has_no_rate_code(code):
            return _only(self._by_number(section, number)) if number else None
        key = code_key(code)
        in_section = self.in_section.get((key, section))
        here = in_section or self.by_code.get(key, [])
        if len(here) == 1 and (is_rate_code(code) or not number):
            return here[0]
        if not number:
            return None
        cited = _only(self._numbered.get((key, section if in_section else None, number), []))
        if cited is not None or is_rate_code(code):
            return cited
        # «дог. цена» in the code column: the number is the better witness, but never against the code.
        others = self._by_number(section, number)
        if not here:
            return _only(others)
        return here[0] if len(here) == 1 and not others else None

    def find_line(self, line: KS2Line) -> EstimateItem | None:
        """The estimate position an act line links to by its own code, section or cited position."""
        return self.find(line.code, line.section, line.estimate_position)

    def why_not_found(self, line: KS2Line) -> tuple[str, str]:
        """The finding type and its detail for a line `find_line` gives no position for."""
        code = line.code
        if has_no_rate_code(code):
            # A hand-made act writes «--» where the rate code should be: nothing to match by.
            return "UNKNOWN_CODE", f"KS-2 line has no rate code ({code!r}) to match the approved estimate"
        key = code_key(code)
        if key not in self.by_code:
            return "UNKNOWN_CODE", f"Work code {code!r} is absent from approved estimate"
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


def listed(names: Iterable[str], limit: int = 8) -> str:
    """Names for a detail text, «1, 2, 5», the rest of a long list as a count."""
    shown = list(names)
    text = ", ".join(shown[:limit])
    return f"{text} and {len(shown) - limit} more" if len(shown) > limit else text
