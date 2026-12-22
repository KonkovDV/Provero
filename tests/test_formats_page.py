"""docs/FORMATS.md is what the program reads: its names are those of the code, its examples pass the check."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from provero import act, estimate, figures, spreadsheet, strict_json, strict_xml
from provero.audit import audit_construction_package
from provero.journal import ROW_FIELDS, JournalRow, journal_of_json
from provero.tabular_io import read_estimate_text

PAGE = (Path(__file__).resolve().parents[1] / "docs" / "FORMATS.md").read_text(encoding="utf-8")


def _rows(first_caption: str) -> list[list[str]]:
    """The rows of the table whose first column has this caption, as lists of cells."""
    table = PAGE.split(f"| {first_caption} |", 1)[1].split("\n\n", 1)[0]
    return [line.strip("| ").split(" | ") for line in table.splitlines()[2:]]


def _names(cell: str) -> list[str]:
    return [name.lower() for name in re.findall(r"`([^`]+)`", cell)]


def _examples(language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", PAGE, re.DOTALL)


@pytest.mark.parametrize(
    ("caption", "fields"),
    [("Поле позиции", estimate.ITEM_FIELDS), ("Поле строки акта", act.LINE_FIELDS)],
)
def test_the_page_lists_every_name_of_a_field(caption: str, fields: dict[str, str]) -> None:
    listed = [_names(names) for _, names in _rows(caption)]
    assert {name for row in listed for name in row} == set(fields)
    for names in listed:  # and the names of one row are the names of one field
        assert len({fields[name] for name in names}) == 1, names


def test_the_page_lists_every_name_an_act_has_for_itself() -> None:
    by_field = {
        tuple(name.lower() for name in names)
        for names in (
            *(act.ACT_NUMBER_FIELDS, act.ACT_DATE_FIELDS, act.ACT_TYPE_FIELDS, act.ACT_REF_FIELDS),
            *(act.ACT_SUM_FIELDS, act.ACT_VAT_FIELDS, act.ACT_GROSS_FIELDS),
        )
    }
    rows = _rows("Поле акта")
    assert {tuple(_names(names)) for _, names in rows} == by_field
    kinds = {name.upper() for what, _ in rows for name in _names(what)}
    assert kinds and kinds <= act.STORNO_ACT_TYPES


def test_the_examples_of_the_page_are_read_and_agree() -> None:
    estimate_xml, act_xml = _examples("xml")
    by_code, by_rows = (json.loads(text) for text in _examples("json"))
    assert set(by_rows[0]) == set(ROW_FIELDS)
    journal = journal_of_json(by_rows)
    assert isinstance(journal, list) and isinstance(journal[0], JournalRow)
    answer = audit_construction_package(estimate_xml, [act_xml], prior_ks6a_cumulative=journal)
    assert (answer.verdict, answer.estimate_format) == ("VERIFIED", "xml")
    assert not {gap.kind for gap in answer.not_checked} & {"FIGURE_NOT_READ", "NO_VAT_ROW", "NO_ACT_TOTAL"}
    assert len(journal_of_json(by_code)) == 2


def test_the_estimate_of_the_page_is_read_as_a_table(tmp_path: Path) -> None:
    (table,) = _examples("csv")
    file = tmp_path / "смета.csv"
    file.write_text(table, encoding="utf-8")
    read = estimate.parse_estimate_full(read_estimate_text(file))
    assert (read.object_id, read.source_format, read.vat_rate_pct) == ("Школа № 5", "table", 22)
    assert (list(read.items), read.total_apart, read.unread) == (["#1", "#2"], False, ())


def test_the_page_states_the_limits_of_the_code() -> None:
    def mib(size: int) -> int:
        return size // (1024 * 1024)

    def grouped(count: int) -> str:
        return f"{count:,}".replace(",", " ")

    assert f"не больше {figures.MAX_DIGITS} знаков" in PAGE
    assert figures.MAX_FIGURE == 10**13 and "меньше десяти триллионов" in PAGE
    assert (
        f"XML — до {mib(strict_xml.MAX_XML_BYTES)} МБ и {grouped(strict_xml.MAX_XML_ELEMENTS)} элементов; "
        f"таблица — до {mib(spreadsheet.MAX_TABULAR_BYTES)} МБ, {grouped(spreadsheet.MAX_ROWS)} строк "
        f"и {spreadsheet.MAX_COLS} столбцов; JSON — до {mib(strict_json.MAX_JSON_BYTES)} МБ"
    ) in PAGE
