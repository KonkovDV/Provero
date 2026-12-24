"""The deposit for Rospatent is made only from text that matches the commit on its title page."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("rospatent_listing", ROOT / "scripts" / "rospatent_listing.py")
assert _spec is not None and _spec.loader is not None
listing = importlib.util.module_from_spec(_spec)
sys.modules["rospatent_listing"] = listing
_spec.loader.exec_module(listing)


def test_the_check_covers_every_file_the_volume_counts() -> None:
    counted = {p.relative_to(ROOT).as_posix() for p in listing.volume_files(python_only=False)}
    assert {"provero_ai/policy.json", "provero/gge_parser.py", "provero/lot.py"} <= counted
    assert {"integrations/1c/provero_client.bsl", "integrations/1c/provero_lot.bsl"} <= counted
    kilobytes = -(-sum(p.stat().st_size for p in listing.volume_files(python_only=False)) // 1024)
    referat = listing.REFERAT.format(
        title=listing.TITLE,
        languages="Python 3.11, встроенный язык «1С:Предприятие 8»",
        kilobytes=kilobytes,
    )
    assert len(referat) <= 900


def test_without_an_answer_from_git_the_deposit_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_git(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args[0], 128, stdout="", stderr="fatal: not a git repository")

    monkeypatch.setattr(listing.subprocess, "run", no_git)
    assert listing.uncommitted(listing.volume_files(python_only=False)) is None
    assert listing.main([]) == 1
    assert "git не ответил" in capsys.readouterr().err


def test_a_changed_data_file_stops_the_deposit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def changed(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args[0], 0, stdout=" M provero_ai/policy.json\n", stderr="")

    monkeypatch.setattr(listing.subprocess, "run", changed)
    assert listing.main([]) == 1
    assert "provero_ai/policy.json" in capsys.readouterr().err
