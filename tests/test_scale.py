"""The scale benchmark builds honest packages: one finding per act, and a report in Russian numbers."""

from __future__ import annotations

import pickle
from pathlib import Path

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


def test_the_scale_report_shows_how_time_grows_with_size() -> None:
    step = {"lines": 1000, "positions": 5000, "seconds_min": 0.054}
    report = {
        "repeats": 5,
        "python": "3.11.2",
        "machine": "x86_64",
        "cpu_count": 4,
        "results": [],
        "growth": {
            "coded": {"steps": [step, {**step, "seconds_min": 0.11}], "exponent": 1.09},
            "cited": {"steps": [step, {**step, "seconds_min": 0.12}], "exponent": 1.06},
        },
    }
    text = scale.render_markdown(report)
    assert "| с шифрами расценок | 54\u00a0мс | 110\u00a0мс | 1,09 |" in text
    assert "| без шифров, по номерам позиций | 54\u00a0мс | 120\u00a0мс | 1,06 |" in text


def test_amdahl_bounds_what_a_faster_part_gives_the_whole() -> None:
    from reliability_lab.speed import amdahl

    assert amdahl(0.0, 100.0) == 1.0
    assert amdahl(1.0, 8.0) == 8.0
    assert round(amdahl(0.24, 7.6), 2) == 1.26


def test_the_speed_report_states_the_bound_in_russian_numbers() -> None:
    from reliability_lab.speed import render_markdown

    report = {
        "python": "3.11.2",
        "machine": "x86_64",
        "core_runs": 5,
        "cli_runs": 21,
        "base": "9e73f60",
        "rust": True,
        "packages": [
            {"key": "act", "label": "акт на 1 000 строк", "base_ms": 47.0, "python_ms": 23.0, "rust_ms": 3.0}
        ],
        "cli": {
            "ms": 97.0,
            "base_ms": 134.0,
            "check_share": 0.24,
            "rust_check_speedup": 7.6,
            "call_speedup_bound": 1.27,
        },
    }
    text = render_markdown(report)
    assert (
        "| акт на 1 000 строк | 47\u00a0мс | 23\u00a0мс, в 2,0 раза быстрее | 3,0\u00a0мс, в 7,7 раза быстрее Python |"
        in text
    )
    assert "p = 0,24, r = 7,6: вызов стал бы быстрее не больше чем в 1,3 раза" in text
    assert "медиана из 21 запуска" in text


def test_the_differential_report_names_every_kind_of_input() -> None:
    from reliability_lab.differential import render_markdown

    report = {
        "base": "9e73f60",
        "head": "0a1a2dc",
        "expect": None,
        "packages": 3,
        "parser_inputs": 2,
        "by_kind": {"стенд": 2, "пример": 1, "разбор акта": 2},
        "differences": 0,
        "explained": 0,
        "unexplained": 0,
        "first_unexplained": [],
    }
    text = render_markdown(report)
    assert "# Сверка версий кода: 9e73f60 и 0a1a2dc" in text
    assert "--base 9e73f60 --head 0a1a2dc`" in text
    assert "Пакетов: 3, входов разборщиков: 2. Все результаты и все ошибки совпали байт в байт." in text
    assert "| разбор акта | 2 |" in text
    rule = {**report, "expect": ["STORNO_EXCEEDS_REF_ACT"], "differences": 4, "explained": 4}
    text = render_markdown(rule)
    assert (
        "на 4 входах, и в каждом из них `STORNO_EXCEEDS_REF_ACT` есть в новой версии или был в прежней"
        in text
    )
    assert "--expect STORNO_EXCEEDS_REF_ACT`" in text
    assert "других строк изменения не коснулись" in text
    stray = {**rule, "explained": 3, "unexplained": 1, "first_unexplained": ["стенд"]}
    assert "без находки `STORNO_EXCEEDS_REF_ACT` — 1: стенд." in render_markdown(stray)
    mixed = {
        **rule,
        "explained": 3,
        "mixed": 1,
        "mixed_examples": ["стенд: A строка 2: нет → DOUBLE_BILLING"],
    }
    text = render_markdown(mixed)
    assert "а в 1 изменились и другие строки — их нужно посмотреть глазами." in text
    assert "- стенд: A строка 2: нет → DOUBLE_BILLING" in text
    two = {**rule, "expect": ["STORNO_EXCEEDS_REF_ACT", "UNIT_MISMATCH"]}
    assert "одна из находок `STORNO_EXCEEDS_REF_ACT`, `UNIT_MISMATCH` есть в новой версии" in render_markdown(
        two
    )
    assert "Только строки с этими находками изменились в 4" in render_markdown(two)


def test_the_differential_sorts_changes_by_the_lines_they_touch() -> None:
    from reliability_lab.differential import classify

    # An outcome: its digest, whether an expected finding is in it, its lines, the type of its error.
    rule = ["h1", True, {"ST|1": ["x", ["STORNO_EXCEEDS_REF_ACT"], True]}, ""]
    same = ["h0", False, {}, ""]
    # R-20 instead of R-13 on the same line is the new rule; a new finding on another line is not.
    before = [
        same,
        ["h2", False, {"ST|1": ["y", ["EXCESSIVE_STORNO"], False]}, ""],
        ["h3", False, {}, "InvalidOperation"],
        same,
        same,
    ]
    after = [
        same,
        rule,
        ["h4", True, {**rule[2], "A|2": ["z", ["DOUBLE_BILLING"], False]}, ""],
        ["h5", False, {"A|1": ["w", ["PRICE_OVERCHARGE"], False]}, ""],
        rule,
    ]
    report = classify(before, after, ["a", "b", "c", "d", "e"])
    assert (report["differences"], report["explained"], report["mixed"], report["unexplained"]) == (
        4,
        2,
        1,
        1,
    )
    assert report["mixed_examples"] == ["c: A строка 2: InvalidOperation → DOUBLE_BILLING"]
    assert report["first_unexplained"] == ["d"] and report["base_errors_fixed"] == 1
    # A false finding that the newer version no longer gives is explained too.
    gone = classify(
        [["h7", True, {"S|0": ["q", ["UNVERIFIED_STORNO_REF"], True]}, ""]], [["h8", False, {}, ""]], ["f"]
    )
    assert (gone["explained"], gone["unexplained"]) == (1, 0)
    # An act refused as a whole is not read, so the findings on its lines go with it.
    lines = {"R|1": ["p", ["PRICE_OVERCHARGE"], False], "R|2": ["q", ["UNIT_MISMATCH"], False]}
    refused = ["h9", True, {"R|0": ["r", ["DUPLICATE_ACT_ID"], True]}, ""]
    whole = classify([["h6", False, lines, ""]], [refused], ["g"])
    assert (whole["explained"], whole["mixed"]) == (1, 0)


def test_the_differential_expects_a_finding_by_its_type_and_text(tmp_path: Path) -> None:
    from reliability_lab.differential import ROOT, outcomes

    estimate = (
        '<GgeEstimate objectId="D"><Item code="GESN-01" unit="м3" qty="5" unitPrice="100.00"/></GgeEstimate>'
    )
    act = (
        '<KS2Act actId="1"><Line lineNo="1" code="{}" unit="м3" qty="1" unitPrice="100.00" total="100.00"/>'
        "</KS2Act>"
    )
    data = {
        "packages": [
            ("clean", estimate, [act.format("GESN-01")], {"prior_ks6a_cumulative": {"GESN-02": 1}}),
            ("unknown", estimate, [act.format("GESN-02")], {}),
        ],
        "parser_inputs": [("estimate", "<GgeEstimate/>")],
    }
    corpus = tmp_path / "corpus.pickle"
    corpus.write_bytes(pickle.dumps(data))

    def hits(*expect: str) -> list[bool]:
        return [answer[1] for answer in outcomes(ROOT, corpus, list(expect), [])]

    assert hits() == [False, False, False]
    assert hits("UNKNOWN_CODE") == [False, True, False]
    assert hits("UNKNOWN_CODE:GESN-02", "ValueError:zero <Item>") == [False, True, True]
    assert hits("UNKNOWN_CODE:GESN-03", "UNIT_MISMATCH") == [False, False, False]
    # A result field that the earlier version does not have can be left out of the comparison.
    compared, left_out = (outcomes(ROOT, corpus, [], new) for new in ([], ["ks6a_not_in_estimate"]))
    assert compared[0][0] != left_out[0][0]
