"""Where the answers of a command go: into a new file or over an old answer, never over what it reads.

A report written over the estimate destroys the document the customer pays by, and one written over the
ledger or the key destroys the proof of every check before it. A wrong key on the command line, a link or
another spelling of the same path is enough for that, so the program compares the files and not the names.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from provero.cli import main as cli_main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
KEY = "test-secret-key-for-output-files"


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """A folder with the files of a check: an estimate, an act, a journal, a key and a ledger."""
    for example, name in (
        ("demo_estimate.gge", "estimate.xml"),
        ("ks2_07_overpayment.xml", "act.xml"),
        ("ks6a_prior.json", "ks6a.json"),
    ):
        shutil.copy(EXAMPLES / example, tmp_path / name)
    (tmp_path / "provero.key").write_text(KEY, encoding="utf-8")
    assert _audit(tmp_path, "--ledger-file", "ledger.jsonl") == 2
    return tmp_path


def _audit(folder: Path, *options: str) -> int:
    """The exit code of a check of the folder's package; an option of a file names it inside the folder."""
    named = {"--gge": "estimate.xml", "--ks2": "act.xml", "--ks6a": "ks6a.json"}
    named |= {"--signing-key-file": "provero.key"} | dict(zip(options[::2], options[1::2], strict=True))
    return cli_main(["audit", *(part for key, file in named.items() for part in (key, str(folder / file)))])


def _files(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


@pytest.mark.parametrize("option", ["--out", "--report-md", "--report-html", "--ledger-file"])
@pytest.mark.parametrize(
    ("file", "of"),
    [
        ("estimate.xml", "--gge"),
        ("act.xml", "--ks2"),
        ("ks6a.json", "--ks6a"),
        ("provero.key", "--signing-key-file"),
        ("../{here}/estimate.xml", "--gge"),
    ],
)
def test_no_answer_is_written_over_what_was_read(
    package: Path, capsys: pytest.CaptureFixture[str], option: str, file: str, of: str
) -> None:
    before = _files(package)
    capsys.readouterr()
    assert _audit(package, option, file.format(here=package.name)) == 1
    said = json.loads(capsys.readouterr().out)["error"]
    assert said.startswith(f"{option} указывает на файл, который уже занят ключом {of}: ")
    assert _files(package) == before


@pytest.mark.parametrize("link", [os.symlink, os.link])
def test_a_link_to_an_original_is_the_original(package: Path, link: object) -> None:
    try:
        link(package / "estimate.xml", package / "report.json")  # type: ignore[operator]
    except OSError:  # Windows asks for a privilege
        pytest.skip("no links here")
    before = _files(package)
    assert _audit(package, "--out", "report.json") == 1
    assert _files(package) == before


def test_two_answers_do_not_share_a_file(package: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = _files(package)
    for options in (
        ("--out", "new.txt", "--report-md", "new.txt"),
        ("--report-md", "new.txt", "--report-html", "./new.txt"),
        ("--ledger-file", "ledger.jsonl", "--out", "ledger.jsonl"),
    ):
        capsys.readouterr()
        assert _audit(package, *options) == 1
        assert "уже занят ключом" in json.loads(capsys.readouterr().out)["error"]
    assert _files(package) == before


def test_the_folder_of_an_answer_may_be_a_new_one(package: Path) -> None:
    # A fresh copy of the repository has no folder «var», and the commands of the documents write there.
    options = ("--out", "var/a/report.json", "--report-md", "var/b/report.md", "--report-html", "var/r.html")
    assert _audit(package, *options, "--ledger-file", "var/c/ledger.jsonl") == 2
    assert len([path for path in (package / "var").rglob("*") if path.is_file()]) == 4
    # An old answer gives way to a new one, and the ledger grows.
    assert _audit(package, *options, "--ledger-file", "var/c/ledger.jsonl") == 2
    assert len((package / "var" / "c" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()) >= 2


def test_a_draw_is_not_written_over_the_registered_list(package: Path) -> None:
    # The fingerprint of the list was sent on the day it was made: the list has to stay as it was.
    lot = package / "lot.json"
    estimate, act = (
        str(EXAMPLES / name) for name in ("simple_estimate_sections.xml", "ks2_unified_form.csv")
    )
    options = ["--gge", estimate, "--ks2", act, "--no-prior-acts", "--loss-limit", "1000000"]
    assert cli_main(["lot", *options, "--registered", "18.12.2026", "--out", str(lot)]) == 0
    before = lot.read_bytes()
    rates = str(EXAMPLES / "cbr_rates_2026-12-22.xml")
    assert cli_main(["draw", "--lot", str(lot), "--rates", rates, "--out", str(lot)]) == 1
    assert lot.read_bytes() == before
    assert cli_main(["draw", "--lot", str(lot), "--rates", rates, "--out", str(package / "draw.json")]) == 0
