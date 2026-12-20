"""The scale benchmark builds honest packages: one finding per act, and a report in Russian numbers."""

from __future__ import annotations

from reliability_lab import scale


def test_the_scale_packages_hold_exactly_one_overrun_per_act() -> None:
    # 100 positions and 3 acts of 25 lines: the acts bill different positions, so only the first
    # line of each act goes over the estimate.
    estimate = scale.make_estimate(100)
    acts = [scale.make_act(n, 25, 100) for n in range(3)]
    _, protocol = scale.run_once(estimate, acts)
    assert protocol["ЗапретОплаты"] is True
    assert len(protocol["СтрокиРасхождений"]) == 3
    assert {row["НомерСтроки"] for row in protocol["СтрокиРасхождений"]} == {1}


def test_the_scale_report_writes_numbers_as_russian_texts_do() -> None:
    report = {
        "repeats": 5,
        "python": "3.11.2",
        "machine": "x86_64",
        "cpu_count": 4,
        "results": [
            {
                "label": "архив объекта за год: 12 актов по 1 000 строк",
                "estimate_positions": 5000,
                "lines_total": 12000,
                "findings": 12,
                "seconds_median": 0.534,
                "seconds_max": 0.559,
            }
        ],
    }
    text = scale.render_markdown(report)
    assert "| 5\u00a0000 | 12\u00a0000 | 12 | 0,53 с | 0,56 с |" in text
