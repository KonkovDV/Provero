"""The lab's small worlds (reliability_lab/small.py): every package is in them, and a slip of the core shows."""

from __future__ import annotations

import dataclasses
import itertools
from typing import Any

import pytest

from provero.audit import ConstructionAuditResult
from reliability_lab import small


def test_every_package_of_one_act_has_the_right_answer() -> None:
    suite = small.run_small_worlds(most=1, processes=1)
    assert suite["wrong_answers"] == 0, suite["examples"]
    assert suite["packages"] == 528 and set(suite["packages_by_verdict"]) == {
        "BLOCKED_OVERPAYMENT",
        "VERIFIED",
    }


@pytest.mark.parametrize("world", small.WORLDS, ids=lambda world: world.name)
def test_a_share_of_the_largest_packages_has_the_right_answer(world: small.World) -> None:
    # All of them are the work of `python -m reliability_lab.small`: here one in a few hundred.
    most = max(world.acts)
    some = list(itertools.islice(small.packages(world, most), 0, None, 151 if most < 3 else 997))
    assert len(some) > 50
    for files, journal in some:
        _, found = small.problems(world, files, journal)
        assert found == [], (files, journal)


@pytest.mark.parametrize("world", small.WORLDS, ids=lambda world: world.name)
def test_no_package_is_left_out_or_met_twice(world: small.World) -> None:
    for count in world.acts:
        of_an_act = [tuple(small._acts(world, place, count)) for place in range(1, count + 1)]
        # An act bills or takes back from the accepted act, any other of the package or an unseen one.
        ways = len(world.numbers or ("",)) * len(world.dates) * len(world.lines) * (count + 2)
        assert [len(set(acts)) for acts in of_an_act] == [len(acts) for acts in of_an_act] == [ways] * count
        if count == 1:
            assert sum(1 for _ in small.packages(world, 1)) == ways * len(world.journals)


def test_the_worlds_shared_out_are_the_same_worlds() -> None:
    alone, together = (small.run_small_worlds(most=1, processes=count) for count in (1, 3))
    assert alone == together


def test_an_answer_without_a_finding_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    right = small.audit_construction_package

    def lets_volume_through(*args: Any, **kwargs: Any) -> ConstructionAuditResult:
        res = right(*args, **kwargs)
        kept = [f for f in res.findings if f.finding_type != "DOUBLE_BILLING"]
        return dataclasses.replace(res, findings=kept)

    monkeypatch.setattr(small, "audit_construction_package", lets_volume_through)
    suite = small.run_small_worlds(most=1, processes=1)
    assert suite["wrong_answers"] > 0 and suite["examples"][0].startswith("volume and dates: ")


def test_acts_taken_as_the_files_lie_are_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("provero.audit.in_order_of_events", lambda entries: entries)
    world = small.WORLDS[0]
    found = [
        problem
        for files, journal in itertools.islice(small.packages(world, 2), 0, None, 97)
        for problem in small.problems(world, files, journal)[1]
    ]
    assert "the files in another order give another answer" in found
