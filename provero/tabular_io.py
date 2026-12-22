"""The files of a package as the check reads them, whichever format they come in.

An estimate and an act become the XML the core parses, a journal becomes rows. The command line and the
optional module `provero_ai` both read files through here, so the SHA-256 that binds a model matches
file to its act is taken over the same text.

- `provero.spreadsheet`: an Excel or CSV file as the rows a person sees;
- `provero.table_layout`: what the header and the rows of a table mean;
- `provero.estimate_table`, `provero.act_table`, `provero.journal_table`: an estimate, a KS-2 act and a
  KS-6a journal laid out as a table.

They are imported where a table is read: an act in XML and a journal in JSON, the usual case from 1C,
do not load them.
"""

from __future__ import annotations

from pathlib import Path

from provero.journal import Journal, JournalRow, journal_of_json
from provero.strict_json import loads_strict
from provero.strict_xml import decode_xml_bytes

TABLE_SUFFIXES = frozenset({".xlsx", ".csv", ".tsv"})


def read_estimate_text(path: Path) -> str:
    """An estimate as the core checks it: an XML file as it is, a table as the plain XML of its
    positions."""
    if path.suffix.lower() in TABLE_SUFFIXES:
        return tabular_estimate_to_xml(path)
    return _xml_text(path)


def read_ks2_text(path: Path) -> str:
    """An act as the core checks it: an XML file as it is, a CSV, TSV or XLSX table as act XML."""
    if path.suffix.lower() in TABLE_SUFFIXES:
        return tabular_ks2_to_xml(path)
    return _xml_text(path)


# What a file begins with, whatever it is called.
_OTHER_FORMATS = (
    (b"%PDF", "a PDF"),
    (b"\xd0\xcf\x11\xe0", "an old Office file (.xls, .doc)"),
    (b"PK\x03\x04", "an Office file of another kind or an archive (.xlsm, .docx, .ods, .zip)"),
    (b"{\\rtf", "an RTF document"),
    (b"\xff\xd8\xff", "a picture"),
    (b"\x89PNG", "a picture"),
)


def _xml_text(path: Path) -> str:
    raw = path.read_bytes()
    if what := next((what for start, what in _OTHER_FORMATS if raw.startswith(start)), None):
        raise ValueError(f"{path.name} is {what}, not a table (.xlsx, .csv) or XML")
    return decode_xml_bytes(raw, path.name)


def tabular_estimate_to_xml(path: Path) -> str:
    """An estimate laid out as a table, in the plain XML of `provero.estimate`."""
    from provero.estimate_table import estimate_xml, find_estimate_table
    from provero.spreadsheet import read_sheets

    return estimate_xml(find_estimate_table(read_sheets(path), path.name))


def tabular_ks2_to_xml(path: Path, act_id: str | None = None) -> str:
    """A KS-2 act laid out as a table, in the canonical XML of an act. Its number is `act_id` when
    given, else the one the act states above its table, else the name of the file."""
    from provero.act_table import act_xml, find_act_table
    from provero.spreadsheet import read_sheets

    return act_xml(find_act_table(read_sheets(path), path.name), path.name, act_id or "")


def load_tabular_ks6a(path: Path) -> list[JournalRow]:
    """The rows of a KS-6a journal laid out as a table. Hidden rows are looked at too: a volume left
    out would let the same work be paid for twice."""
    from provero.journal_table import find_journal_table, journal_rows
    from provero.spreadsheet import read_sheets

    return journal_rows(find_journal_table(read_sheets(path, hidden=True), path.name), path.name)


def read_ks6a_file(path: Path) -> Journal:
    """A KS-6a journal from a file: a table, or JSON with volumes by work or with rows."""
    if path.suffix.lower() in TABLE_SUFFIXES:
        return load_tabular_ks6a(path)
    return journal_of_json(loads_strict(path.read_text(encoding="utf-8"), exact_fractions=True))
