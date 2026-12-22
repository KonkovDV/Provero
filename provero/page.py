"""A page of a report, and the two formats it is written in: Markdown and standalone offline HTML.

What a page tells is put together from the blocks below, once; a renderer says how its format writes
each of them. Part of every text on a page comes from a contractor's file, so nothing gets there except
through a renderer's `text` or `code`, which leave no character that the format would act on: no tag,
no link, no edge of a table's cell, nothing that hides or turns the text around.
"""

from __future__ import annotations

import abc
import html
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from provero.figures import to_kopeck
from provero.messages_ru import printable


def rub(value: object) -> str:
    """1234.5 -> 1 234,50 ₽"""
    whole, kopecks = f"{to_kopeck(Decimal(str(value))):,}".split(".")
    return f"{whole.replace(',', ' ')},{kopecks} ₽"


def ru_day(iso: object) -> str:
    """2026-01-31 -> 31.01.2026"""
    try:
        return date.fromisoformat(str(iso)).strftime("%d.%m.%Y")
    except ValueError:
        return str(iso) or "—"


class Code(str):
    """A value as a document spells it: an act number, a rate code, a hash."""


class Strong(str):
    """A figure the reader looks for first."""


Text = str | tuple[str, ...]  # a piece of text, or several in a row


@dataclass(frozen=True)
class Paragraph:
    text: Text


@dataclass(frozen=True)
class Note:
    """A paragraph set apart: a warning, or («ok») the news that nothing is wrong."""

    text: Text
    tone: str = "doubt"


@dataclass(frozen=True)
class Items:
    rows: list[Text]


@dataclass(frozen=True)
class Column:
    title: str
    align: str = "left"  # left, center, right
    tone: str = ""


@dataclass(frozen=True)
class Table:
    title: str  # what a screen reader calls it
    columns: tuple[Column, ...]
    rows: list[tuple[Text, ...]]


@dataclass(frozen=True)
class Figure:
    """A figure of the summary; the main ones stand large on the page."""

    label: str
    value: str
    tone: str = ""  # stop, doubt
    main: bool = False


@dataclass(frozen=True)
class Summary:
    figures: list[Figure]


Block = Paragraph | Note | Items | Table | Summary


@dataclass(frozen=True)
class Section:
    title: str
    blocks: list[Block]


@dataclass(frozen=True)
class Page:
    title: str
    object_id: str  # empty when the estimate was not read
    label: str  # the verdict in words
    tone: str
    verdict: str  # and as the protocol for 1C has it
    about: Text
    sections: list[Section]
    closing: list[str]
    tab: str = "проверка КС-2"  # what a browser's tab says after the name of the program


class Renderer(abc.ABC):
    """One format. `text` and `code` get printable characters only and make them harmless in it."""

    @abc.abstractmethod
    def text(self, text: str) -> str: ...

    @abc.abstractmethod
    def code(self, text: str) -> str: ...

    @abc.abstractmethod
    def strong(self, text: str) -> str: ...

    @abc.abstractmethod
    def block(self, block: Block) -> str: ...

    @abc.abstractmethod
    def page(self, page: Page) -> str: ...

    def line(self, text: Text) -> str:
        return "".join(self._piece(piece) for piece in ((text,) if isinstance(text, str) else text))

    def _piece(self, piece: str) -> str:
        shown = printable(piece)
        if isinstance(piece, Code):
            return self.code(shown) if shown.strip() else "—"
        return self.strong(shown) if isinstance(piece, Strong) else self.text(shown)


# A character that begins a construct of Markdown or HTML, or a link that a reader would only have to
# click: www. and a scheme with //. In front of any of them a backslash is not shown.
_MARKDOWN = re.compile(r"[\\`*_\[\]<>~&|]|(?<=www)\.|:(?=//)", re.IGNORECASE)
# GitHub looks for e-mail addresses after it has taken the backslashes away; a code span it leaves alone.
_AT = re.compile(r"@+")


class Markdown(Renderer):
    """GitHub-flavoured Markdown."""

    def text(self, text: str) -> str:
        text = _MARKDOWN.sub(lambda m: "\\" + m.group(0), text)
        return _AT.sub(lambda m: f"`{m.group(0)}`", text)

    def code(self, text: str) -> str:
        # Inside backticks nothing can be escaped, so a value with a backtick, a cell's edge or a
        # backslash is written as plain text.
        return self.text(text) if re.search(r"[`|\\]", text) else f"`{text}`"

    def strong(self, text: str) -> str:
        return f"**{self.text(text)}**"

    def block(self, block: Block) -> str:
        match block:
            case Paragraph(text):
                return self.line(text)
            case Note(text):
                return f"> {self.line(text)}"
            case Items(rows):
                return "\n".join(f"* {self.line(row)}" for row in rows)
            case Summary(figures):
                figure_rows = [(f.label, Strong(f.value) if f.tone else f.value) for f in figures]
                return self._table(("Показатель", "Значение"), (":---", "---:"), figure_rows)
            case Table(_, columns, table_rows):
                marks = {"left": ":---", "center": ":---:", "right": "---:"}
                return self._table(
                    [column.title for column in columns],
                    [marks[column.align] for column in columns],
                    table_rows,
                )

    def _table(self, titles: Sequence[str], marks: Sequence[str], rows: Iterable[Sequence[Text]]) -> str:
        cells = [[self.line(cell) for cell in row] for row in (titles, *rows)]
        head, *body = (f"| {' | '.join(row)} |" for row in cells)
        return "\n".join([head, f"| {' | '.join(marks)} |", *body])

    def page(self, page: Page) -> str:
        of = f", объект {self.line(Code(page.object_id))}" if page.object_id else ""
        parts = [
            f"# {self.text(page.title)}{of}",
            f"> Вывод проверки для 1С: {self.strong(page.label)} ({self.line(Code(page.verdict))})  \n"
            f"> {self.line(page.about)}",
        ]
        for number, section in enumerate(page.sections, start=1):
            parts.append(f"## {number}. {self.text(section.title)}")
            parts += [self.block(block) for block in section.blocks]
        parts += ["---", *(self.text(text) for text in page.closing)]
        return "\n\n".join(parts) + "\n"


class Html(Renderer):
    """A page of its own that loads nothing: it opens without a network and prints as it looks."""

    def text(self, text: str) -> str:
        return html.escape(text, quote=True)

    def code(self, text: str) -> str:
        return f'<span class="mono">{self.text(text)}</span>'

    def strong(self, text: str) -> str:
        return f"<strong>{self.text(text)}</strong>"

    def block(self, block: Block) -> str:
        match block:
            case Paragraph(text):
                return f"<p>{self.line(text)}</p>"
            case Note(text, tone):
                return f'<p class="note {tone}">{self.line(text)}</p>'
            case Items(rows):
                return f"<ul>{''.join(f'<li>{self.line(row)}</li>' for row in rows)}</ul>"
            case Summary(figures):
                tiles = "".join(
                    f'<div class="kpi"><div class="kpi-v {f.tone}">{self.text(f.value)}</div>'
                    f'<div class="kpi-l">{self.text(f.label)}</div></div>'
                    for f in figures
                    if f.main
                )
                rest = " · ".join(
                    f"{self.text(f.label)}: {self.text(f.value)}" for f in figures if not f.main
                )
                return f'<div class="kpis">{tiles}</div>\n    <p class="meta">{rest}</p>'
            case Table(title, columns, table_rows):
                return self._table(title, columns, table_rows)

    def _table(self, title: str, columns: Sequence[Column], rows: Iterable[Sequence[Text]]) -> str:
        styles = [f' class="{column.align} {column.tone}"'.replace(' "', '"') for column in columns]
        head = "".join(
            f'<th scope="col" class="{column.align}">{self.text(column.title)}</th>' for column in columns
        )
        body = "".join(
            "<tr>"
            + "".join(f"<td{style}>{self.line(cell)}</td>" for style, cell in zip(styles, row, strict=True))
            + "</tr>\n"
            for row in rows
        )
        # On a phone the table scrolls inside its frame instead of widening the page.
        wide = " wide" if len(columns) > 4 else ""
        return (
            f'<div class="table-wrap{wide}" role="region" aria-label="{self.text(title)}" tabindex="0">'
            f"<table><thead><tr>{head}</tr></thead><tbody>\n{body}</tbody></table></div>"
        )

    def about(self, page: Page) -> str:
        """The line under the title: what was checked, and when."""
        of = f"Объект <strong>{self.line(Code(page.object_id))}</strong> · " if page.object_id else ""
        return of + self.line(page.about)

    def page(self, page: Page) -> str:
        of = f", объект {self.text(printable(page.object_id))}" if page.object_id else ""
        sections = "\n".join(
            f"    <h2>{self.text(section.title)}</h2>\n"
            + "\n".join(f"    {self.block(block)}" for block in section.blocks)
            for section in page.sections
        )
        closing = "<br>\n      ".join(self.text(text) for text in page.closing)
        return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';">
  <title>Проверо.Строй: {self.text(page.tab)}{of}</title>
  <style>{_STYLE}  </style>
</head>
<body>
  <div class="page">
    <div class="top">
      <div>
        <h1>{self.text(page.title)}</h1>
        <div class="meta">{self.about(page)}</div>
      </div>
      <div class="badge {page.tone}">{self.text(printable(page.label))}</div>
    </div>
{sections}
    <div class="foot">
      {closing}
    </div>
  </div>
</body>
</html>
"""


_STYLE = """
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 28px; line-height: 1.45; }
    .page { max-width: 980px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 32px 36px; }
    .top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 16px; border-bottom: 2px solid #0f172a; padding-bottom: 16px; }
    h1 { margin: 0 0 6px; font-size: 22px; }
    h2 { margin: 28px 0 12px; font-size: 16px; text-transform: uppercase; letter-spacing: 0.04em; color: #334155; }
    p, li { font-size: 14px; }
    ul { margin: 0; padding-left: 20px; }
    li { margin-bottom: 6px; overflow-wrap: anywhere; }
    .meta { color: #64748b; font-size: 13px; }
    .badge { padding: 8px 14px; border-radius: 999px; font-size: 13px; font-weight: 800; }
    .badge.ok { background: #dcfce7; color: #166534; }
    .badge.stop { background: #fee2e2; color: #991b1b; }
    .badge.doubt { background: #fef3c7; color: #92400e; }
    .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(168px, 100%), 1fr)); gap: 12px; }
    .kpi { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; }
    .kpi-v { font-size: 19px; font-weight: 800; margin-bottom: 4px; white-space: nowrap; }
    .kpi-l { font-size: 12px; color: #475569; }
    .kpi-v.stop { color: #b91c1c; }
    .kpi-v.doubt { color: #b45309; }
    .note { padding: 12px 14px; border-radius: 10px; }
    .note.ok { background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; font-weight: 600; }
    .note.doubt { background: #fffbeb; border: 1px solid #fde68a; color: #78350f; }
    .table-wrap { overflow-x: auto; margin-bottom: 14px; }
    table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
    th, td { border-bottom: 1px solid #e2e8f0; padding: 10px 8px; text-align: left; vertical-align: top; }
    th { background: #0f172a; color: #fff; font-size: 12px; }
    .center { text-align: center; }
    .right { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
    td.stop { color: #b91c1c; font-weight: 700; }
    .mono { font-family: Consolas, 'Courier New', monospace; font-size: 12px; overflow-wrap: anywhere; }
    .foot { margin-top: 26px; padding-top: 12px; border-top: 1px solid #e2e8f0; font-size: 11.5px; color: #64748b; }
    @media screen and (max-width: 760px) { .wide table { min-width: 700px; } }
    @media (max-width: 640px) { body { padding: 8px; } .page { padding: 18px 14px; border-radius: 10px; } h1 { font-size: 19px; } }
    @media print { @page { margin: 14mm; } body { background: #fff; padding: 0; } .page { border: none; padding: 0; } .table-wrap { overflow: visible; } thead { display: table-header-group; } tr, .kpi { break-inside: avoid; } h2 { break-after: avoid; } }
"""
