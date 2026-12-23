"""The comparison of two versions sorts every changed answer: by the model, by a rule, or unexplained."""

from __future__ import annotations

import pickle
from decimal import Decimal
from pathlib import Path

from reliability_lab.differential import (
    _MODEL_CHILD,
    ROOT,
    Outcome,
    _ask,
    classify,
    edge_inputs,
    outcomes,
    render_markdown,
)

LABELS = ["стенд", "пример", "разбор акта"]
Lines = dict[str, tuple[str, list[str], bool]]


def _said(digest: str, decision: str = "", lines: Lines | None = None, error: str = "") -> Outcome:
    """An answer; it holds an expected finding when one of its lines does."""
    found = {place: list(line) for place, line in (lines or {}).items()}
    return Outcome(digest, decision or digest, any(line[2] for line in found.values()), found, error)


def test_equal_answers_leave_nothing_to_explain() -> None:
    same = [_said("a"), _said("b"), _said("c")]
    report = classify(same, list(same), LABELS)
    assert (report["differences"], report["unexplained"]) == (0, 0)


def test_a_changed_answer_needs_the_model_or_an_expected_finding() -> None:
    before = [_said("a", "pay"), _said("b"), _said("c")]
    after = [_said("a2", "pay"), _said("b2"), _said("c2")]
    # Nobody vouches for the changes: all three fail the run.
    assert classify(before, after, LABELS)["first_unexplained"] == LABELS
    # The model gives the first answer and not the second; a parser it knows nothing about.
    report = classify(before, after, LABELS, {0: [], 1: ["the core missed DOUBLE_BILLING"]})
    assert (report["model_asked"], report["model_agrees"], report["words_only"]) == (2, 1, 1)
    assert report["first_unexplained"] == ["пример", "разбор акта"]
    # An expected finding in the earlier version explains a line that lost it.
    before[1] = _said("b", lines={"A|1": ("x", ["DOUBLE_BILLING"], True)})
    report = classify(before, after, LABELS, {0: []})
    assert (report["explained"], report["first_unexplained"]) == (1, ["разбор акта"])


def test_changes_are_sorted_by_the_lines_they_touch() -> None:
    storno = ("x", ["STORNO_EXCEEDS_REF_ACT"], True)
    rule = _said("h1", lines={"ST|1": storno})
    same = _said("h0")
    # R-20 instead of R-13 on the same line is the new rule; a new finding on another line is not.
    before = [
        same,
        _said("h2", lines={"ST|1": ("y", ["EXCESSIVE_STORNO"], False)}),
        _said("h3", error="InvalidOperation"),
        same,
        same,
    ]
    after = [
        same,
        rule,
        _said("h4", lines={"ST|1": storno, "A|2": ("z", ["DOUBLE_BILLING"], False)}),
        _said("h5", lines={"A|1": ("w", ["PRICE_OVERCHARGE"], False)}),
        rule,
    ]
    report = classify(before, after, ["a", "b", "c", "d", "e"])
    counts = [report[name] for name in ("differences", "explained", "mixed", "unexplained")]
    assert counts == [4, 2, 1, 1]
    assert report["mixed_examples"] == ["c: A строка 2: InvalidOperation → DOUBLE_BILLING"]
    assert report["first_unexplained"] == ["d"] and report["base_errors_fixed"] == 1
    # An act refused as a whole is not read, so the findings on its lines go with it.
    lines: Lines = {"R|1": ("p", ["PRICE_OVERCHARGE"], False), "R|2": ("q", ["UNIT_MISMATCH"], False)}
    refused = _said("h9", lines={"R|0": ("r", ["DUPLICATE_ACT_ID"], True)})
    whole = classify([_said("h6", lines=lines)], [refused], ["g"])
    assert (whole["explained"], whole["mixed"]) == (1, 0)


def _report(**fields: object) -> dict[str, object]:
    return {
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
        **fields,
    }


def test_the_report_names_every_kind_of_input() -> None:
    text = render_markdown(_report())
    assert "# Сверка версий кода: 9e73f60 и 0a1a2dc" in text
    assert "\npython -m reliability_lab.differential --base 9e73f60 --head 0a1a2dc\n```" in text
    assert "Пакетов: 3, входов разборщиков: 2. Все результаты и все ошибки совпали байт в байт." in text
    assert "| разбор акта | 2 |" in text


def test_the_report_says_what_an_added_rule_changed() -> None:
    rule: dict[str, object] = {"expect": ["STORNO_EXCEEDS_REF_ACT"], "differences": 4, "explained": 4}
    text = render_markdown(_report(**rule))
    every = "на 4 входах, и в каждом из них `STORNO_EXCEEDS_REF_ACT` есть в новой версии или был в прежней"
    assert every in text and "других строк изменения не коснулись" in text
    assert "--head 0a1a2dc --expect STORNO_EXCEEDS_REF_ACT\n" in text
    stray = {**rule, "explained": 3, "unexplained": 1, "first_unexplained": ["стенд"]}
    assert "без находки `STORNO_EXCEEDS_REF_ACT` — 1: стенд." in render_markdown(_report(**stray))
    example = "стенд: A строка 2: нет → DOUBLE_BILLING"
    text = render_markdown(_report(**{**rule, "explained": 3, "mixed": 1, "mixed_examples": [example]}))
    assert "а в 1 изменились и другие строки: они показаны под таблицей." in text
    assert f"Как изменились другие строки:\n\n- {example}\n" in text
    text = render_markdown(_report(**{**rule, "expect": ["STORNO_EXCEEDS_REF_ACT", "UNIT_MISMATCH"]}))
    assert "одна из находок `STORNO_EXCEEDS_REF_ACT`, `UNIT_MISMATCH` есть в новой версии" in text
    assert "Только строки с этими находками изменились в 4" in text


def test_the_report_names_what_no_one_explains() -> None:
    def text(model: dict[int, list[str] | None] | None) -> str:
        return render_markdown(_report(**classify([_said("a")], [_said("a2")], LABELS[:1], model)))

    assert "совпали 1." in text({0: []}) and "Без объяснения" not in text({0: []})
    assert "--reference-model\n" in text({0: []})
    assert "Без объяснения — 1: стенд." in text({0: ["the core missed UNKNOWN_CODE"]})
    assert "Расхождений: 1. Первые: стенд." in text(None)


def test_a_finding_is_expected_by_its_type_and_text(tmp_path: Path) -> None:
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
        return [answer.expected for answer in outcomes(ROOT, corpus, list(expect), [])]

    assert hits() == [False, False, False]
    assert hits("UNKNOWN_CODE") == [False, True, False]
    assert hits("UNKNOWN_CODE:GESN-02", "ValueError:zero <Item>") == [False, True, True]
    assert hits("UNKNOWN_CODE:GESN-03", "UNIT_MISMATCH") == [False, False, False]
    # A result field that the earlier version does not have can be left out of the comparison.
    compared, left_out = (outcomes(ROOT, corpus, [], new) for new in ([], ["ks6a_not_in_estimate"]))
    assert compared[0].digest != left_out[0].digest and compared[0].decision == left_out[0].decision


def test_the_model_answers_for_every_package_it_is_asked_about(tmp_path: Path) -> None:
    packages = edge_inputs(4)
    packages.append(("отказ", packages[0][1], packages[0][2], {"vat_rate_pct": Decimal(-1)}))
    corpus = tmp_path / "corpus.pickle"
    corpus.write_bytes(pickle.dumps({"packages": packages, "parser_inputs": []}))
    said = _ask(_MODEL_CHILD, ROOT, corpus, list(range(len(packages))))
    # The call with a negative rate is an error, and an error has no answer to work out.
    assert said == {str(i): [] for i in range(len(packages) - 1)} | {str(len(packages) - 1): None}
