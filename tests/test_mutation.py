"""The lab's slips in the core (reliability_lab/mutation.py): made as described, and the explained ones exist."""

from __future__ import annotations

import ast
import os

import pytest

from reliability_lab import mutation
from reliability_lab.mutation import EQUIVALENT, mutants, render_markdown


def test_every_explained_survivor_is_still_a_slip_the_tool_makes() -> None:
    # A line that has left the core takes its explanation with it.
    made = {(m.module, m.where, m.slip) for module in {key[0] for key in EQUIVALENT} for m in mutants(module)}
    assert {key for key in EQUIVALENT if key not in made} == set()


def test_a_slip_changes_one_line_and_leaves_a_module_that_reads() -> None:
    made = mutants("journal")
    assert len(made) > 50 and len({m.source for m in made}) == len(made)
    for mutant in made:
        ast.parse(mutant.source)
        right, wrong = mutant.slip.split(" → ")
        assert right != wrong and mutant.where and mutant.line > 0


@pytest.mark.skipif(not hasattr(os, "fork"), reason="the tool forks a process for every slip")
def test_a_check_that_fails_without_a_slip_judges_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mutation, "_tests_fail", lambda _: True)
    with pytest.raises(RuntimeError, match="The tests find a slip in provero/order.py as it is"):
        mutation.run(count=2, processes=1, modules=("order",))


def test_the_report_counts_the_slips_and_names_what_is_left() -> None:
    judged = {"packages": 5, "tests": 2, "nobody": 2}
    slip = {"module": "provero/audit.py", "line": 7, "function": "f", "slip": "a < b → a <= b"}
    report = {
        "core_sha256": "0" * 64,
        "packages": 3000,
        "seed": 1,
        "mutants": 9,
        "caught_by": judged,
        "by_module": {"audit": judged},
        "equivalent": [{**slip, "reason": "меняется только время"}],
        "unexplained": [slip],
    }
    text = render_markdown(report)
    assert "| Всего | 9 | 5 | 2 | 2 |" in text and "Случайных пакетов 3\u00a0000" in text
    assert "- Меняется только время.\n  - `provero/audit.py`, `f`: `a < b → a <= b`" in text
    assert "Без объяснения — 1" in text and "`provero/audit.py:7`" in text
    assert (
        "Испорченных версий 9. Случайные пакеты заметили 5, тесты — ещё 2. Оставшиеся 2 разобраны ниже."
        in text
    )
    text = render_markdown({**report, "unexplained": []})
    assert "Оставшиеся 2 ни одного ответа не меняют." in text and "Каждая из них объяснена" in text
