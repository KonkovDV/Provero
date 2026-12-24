"""The optional module provero_ai: number check, decision rule, proposals file, and its way to the core.

These tests use the standard library only: the model is replaced by the trigram scorer or a fixed
table of scores. The model itself is checked in test_ai_model_vectors when it is installed.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from provero.gge_parser import text_sha256
from provero.kernel import ProveroKernel
from provero.model_matches import load_model_matches
from provero.wdl import VerificationLevel, WDLContract
from provero_ai import evaluate
from provero_ai.__main__ import main as ai_main
from provero_ai.matcher import (
    Candidate,
    LineQuery,
    Policy,
    bm25_scorer,
    choose,
    decide,
    fused_scorer,
    load_policy,
    numbers_agree,
    parameters,
    rank,
    trigram_scorer,
    unit_compatible,
)
from provero_ai.proposals import build, confirm, review_table

ROOT = Path(__file__).resolve().parent.parent

ESTIMATE = (
    '<GgeEstimate objectId="OBJ-2">'
    '<Item code="ГЭСН 01-01-009-08" name="Разработка грунта в траншеях экскаватором с ковшом вместимостью '
    '0,65 м3, группа грунтов: 2" unit="1000 м3" qty="2" unitPrice="90000.00"/>'
    '<Item code="ГЭСН 01-01-009-09" name="Разработка грунта в траншеях экскаватором с ковшом вместимостью '
    '0,65 м3, группа грунтов: 3" unit="1000 м3" qty="2" unitPrice="110000.00"/>'
    '<Item code="ГЭСН 12-01-002-09" name="Устройство кровель плоских из наплавляемых материалов в один слой" '
    'unit="100 м2" qty="5" unitPrice="40000.00"/>'
    "</GgeEstimate>"
)
ACT = (
    '<KS2Act actId="KS2-3">'
    '<Line lineNo="1" code="--" name="Копка траншей экскаватором, ковш 0,65 м3, грунт гр. 3" unit="м3" '
    'qty="100" unitPrice="110.00" total="11000.00"/>'
    '<Line lineNo="2" code="--" name="Кровля наплавляемая, 1 слой" unit="м2" qty="200" unitPrice="400.00" '
    'total="80000.00"/>'
    '<Line lineNo="3" code="ГЭСН 12-01-002-09" name="Устройство кровель" unit="м2" qty="10" unitPrice="400.00" '
    'total="4000.00"/>'
    "</KS2Act>"
)


def _cand(key: str, name: str, unit: str = "м3") -> Candidate:
    return Candidate(key=key, code=key, name=name, unit=unit)


# --- numbers ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, numbers",
    [
        ("ковш 0,65 (0,5-1) м3, группа грунтов: 2", {"0.65", "0.5", "1", "2"}),
        ("в один слой", {"1"}),
        ("на два отделения, третья категория", {"2", "3"}),
        ("плитка 40х40 см", {"40"}),
        ("труба д. 100 мм в осях 1-5 на отм. +3,000 корпус 14 этаж 3", {"100"}),
        ("бетон М300 В25, 100 м3", {"100"}),
        ("грунт гр.2", {"2"}),
        ("труба ф110 мм, толщ.5 мм", {"110", "5"}),
        ("грунт II группы", {"2"}),
        ("группа грунтов III", {"3"}),
        ("дата 12.03.2026", {"12.03"}),
    ],
)
def test_parameters_are_the_numbers_that_set_the_work(text: str, numbers: set[str]) -> None:
    assert parameters(text) == frozenset(numbers)


def test_grades_conflict_only_when_both_sides_state_them() -> None:
    from provero_ai.matcher import grades

    assert grades("Бетон B25 W8 F200") == (("B", "25"), ("F", "200"), ("W", "8"))
    assert grades("Арматура А500С") == (("A", "500"),)
    assert numbers_agree("бетон В25", "Устройство фундаментов")
    assert numbers_agree("бетон В25", "Бетон B25")
    assert not numbers_agree("бетон B25", "Бетон B30")
    assert not numbers_agree("грунт гр.2", "группа грунтов: 3")


def test_numbers_agree_only_when_the_line_states_nothing_new() -> None:
    name = "Разработка грунта с ковшом вместимостью 0,65 м3, группа грунтов: 2"
    assert numbers_agree("Копка грунта, ковш 0,65 м3, гр. 2", name)
    assert not numbers_agree("Копка грунта, ковш 0,65 м3, гр. 3", name)
    assert numbers_agree("Копка грунта экскаватором", name)


def test_units_filter_only_what_cannot_convert() -> None:
    assert unit_compatible("м3", "1000 м3")
    assert unit_compatible("куб.м", "100 м3")
    assert not unit_compatible("т", "100 м2")
    assert unit_compatible("непонятно", "100 м2")  # an unreadable unit filters nothing
    assert unit_compatible("0 м3", "100 м2")  # nor does a multiplier the core refuses
    assert unit_compatible("10000000 м3", "100 м2")


def test_a_number_of_any_length_in_a_name_is_read() -> None:
    from provero_ai.matcher import grades

    huge = "1" * 1_000_001  # past the exponent the default decimal context allows
    assert len(parameters(f"Труба {huge} мм")) == 1
    assert grades(f"Бетон B{huge}")[0][0] == "B"
    assert parameters("Труба 25,0 мм") == parameters("Труба 25 мм") == frozenset({"25"})


# --- the decision ----------------------------------------------------------------------------------


def test_rank_puts_positions_with_the_same_numbers_first() -> None:
    query = LineQuery("A", 1, "--", "грунт гр. 3", "м3")
    scored = [(_cand("g2", "грунт группа 2"), 0.99), (_cand("g3", "грунт группа 3"), 0.95)]
    ranked = rank(query, scored)
    assert [c.key for c, _, _ in ranked] == ["g3", "g2"]
    assert [a for _, _, a in ranked] == [True, False]


def test_each_reason_to_hold_back() -> None:
    policy = Policy(min_score=0.8, min_margin=0.05)
    query = LineQuery("A", 1, "--", "грунт гр. 3", "м3")
    assert choose([], policy) == (None, "нет совместимой единицы")
    assert choose([(_cand("x", "a"), 0.9, True)], None) == (None, "предложение выключено")
    assert choose([(_cand("x", "a"), 0.9, False)], policy) == (None, "числа не совпадают")
    assert choose([(_cand("x", "a"), 0.7, True)], policy) == (None, "низкое сходство")
    close = [(_cand("x", "a"), 0.90, True), (_cand("y", "b"), 0.88, True)]
    assert choose(close, policy) == (None, "близкий второй")
    clear = [(_cand("x", "a"), 0.90, True), (_cand("y", "b"), 0.70, True)]
    assert choose(clear, policy)[1] == "предложена"
    other_unit = [(_cand("t", "грунт гр. 3", unit="т"), 0.99)]
    assert decide(query, other_unit, policy).reason == "нет совместимой единицы"


def test_the_baselines_rank_the_same_text_first() -> None:
    names = ["Устройство кровель плоских", "Кладка стен из кирпича", "Разработка грунта"]
    for scorer in (trigram_scorer, bm25_scorer, fused_scorer(trigram_scorer, bm25_scorer)):
        row = scorer(["Кладка стен из кирпича"], names)[0]
        assert max(range(3), key=lambda j: row[j]) == 1


# --- the proposals file and the core ------------------------------------------------------------------


LOOSE = Policy(min_score=0.1, min_margin=0.0)


def _proposals(policy: Policy | None = LOOSE) -> dict[str, Any]:
    return build(ESTIMATE, [ACT], trigram_scorer, policy, {"scorer": "trigram"})


def test_build_asks_only_about_lines_the_code_cannot_place() -> None:
    data = _proposals()
    rows = data["acts"][0]["lines"]
    assert [r["line_no"] for r in rows] == [1, 2]
    assert rows[0]["top"][0]["estimate_key"] == "ГЭСН 01-01-009-09"  # the soil group decides
    assert rows[0]["top"][0]["numbers_agree"] is True
    assert rows[1]["top"][0]["estimate_key"] == "ГЭСН 12-01-002-09"
    assert all(r["confirmed"] is None for r in rows)
    assert data["estimate_sha256"] == text_sha256(ESTIMATE)


def test_with_the_proposal_off_the_module_only_shows_three_positions() -> None:
    rows = _proposals(policy=None)["acts"][0]["lines"]
    assert all(r["proposal"] is None and r["reason"] == "предложение выключено" for r in rows)
    assert all(r["top"] for r in rows)


def test_confirm_records_the_choice_and_signs_it() -> None:
    data = confirm(_proposals(), {("KS2-3", 1): 0, ("KS2-3", 2): 1}, by="сметчик", signing_key=b"k")
    rows = data["acts"][0]["lines"]
    assert [r["confirmed"] for r in rows] == ["ГЭСН 01-01-009-09", "ГЭСН 12-01-002-09"]
    assert rows[0]["confirmed_by"] == "сметчик" and rows[0]["confirmed_at"]
    assert "signature" in data
    loaded = load_model_matches(json.dumps(data), ESTIMATE, [ACT], signing_key=b"k")
    assert sum(len(v) for v in loaded.confirmed.values()) == 2
    cleared = confirm(data, {}, clear=[("KS2-3", 1)])
    assert cleared["acts"][0]["lines"][0]["confirmed"] is None
    assert "signature" not in cleared  # no key now: the old signature would not fit


def test_confirm_refuses_what_is_not_there() -> None:
    with pytest.raises(ValueError, match="guess number 4"):
        confirm(_proposals(), {("KS2-3", 1): 4})
    with pytest.raises(ValueError, match="No such lines"):
        confirm(_proposals(), {("KS2-3", 9): 1})
    with pytest.raises(ValueError, match="proposed nothing"):
        confirm(_proposals(policy=None), {("KS2-3", 1): 0})


def test_review_table_shows_every_line_and_its_state() -> None:
    table = review_table(confirm(_proposals(), {("KS2-3", 1): 0}))
    assert table.count("\n") == 4  # header, rule, two lines
    assert "ГЭСН 01-01-009-09" in table and "| нет |" in table
    # Untrusted act text cannot break out of a Markdown table cell or inject links/headings.
    hostile = {
        "acts": [
            {
                "act_id": "ACT-1` | **HACK**\n## INJECTED",
                "lines": [
                    {
                        "line_no": 1,
                        "code": "C1` | [evil](https://evil.example)",
                        "name": "Бетон\n| fake | col |",
                        "proposal": None,
                        "reason": "низкое сходство",
                        "top": [{"estimate_key": "K1", "name": "Плита", "score": "0.9000"}],
                        "confirmed": None,
                    }
                ],
            }
        ]
    }
    escaped = review_table(hostile)
    assert escaped.count("\n") == 3
    assert "\n## INJECTED" not in escaped
    assert "https://evil.example" not in escaped
    assert "[evil](" not in escaped


def test_from_proposal_to_verdict() -> None:
    contract = WDLContract(
        contract_id="urn:provero:test:ai",
        intent="test",
        executor_id="e",
        verifier_id="v",
        min_val=VerificationLevel.VAL_2_SOURCE_REGISTRY,
        autonomy_level="A3",
        hard_ruin_limit_rub=Decimal("5000000"),
    )

    def run(data: dict[str, Any]) -> dict[str, Any]:
        return ProveroKernel().run_construction_audit(
            contract=contract,
            gge_xml=ESTIMATE,
            ks2_acts_xml=[ACT],
            prior_ks6a_cumulative={},
            model_matches=load_model_matches(json.dumps(data), ESTIMATE, [ACT]),
        )

    pending = run(_proposals())
    assert pending["final_verdict"] == "BLOCKED_OVERPAYMENT"  # two lines without a position
    confirmed = run(confirm(_proposals(), {("KS2-3", 1): 0, ("KS2-3", 2): 0}))
    assert confirmed["final_verdict"] == "VERIFIED"
    assert len(confirmed["audit"]["model_matches"]) == 2


def test_cli_match_confirm_review(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "e.xml").write_text(ESTIMATE, encoding="utf-8")
    (tmp_path / "a.xml").write_text(ACT, encoding="utf-8")
    out = tmp_path / "nested" / "m.json"
    args = ["match", "--gge", str(tmp_path / "e.xml"), "--ks2", str(tmp_path / "a.xml"), "--out", str(out)]
    assert ai_main([*args, "--scorer", "trigram", "--review", str(tmp_path / "nested" / "m.md")]) == 0
    assert (tmp_path / "nested" / "m.md").read_text(encoding="utf-8").startswith("| Акт |")
    assert ai_main(["confirm", str(out), "--line", "KS2-3:1=1", "--by", "сметчик"]) == 0
    assert (
        json.loads(out.read_text(encoding="utf-8"))["acts"][0]["lines"][0]["confirmed"] == "ГЭСН 01-01-009-09"
    )
    assert ai_main(["confirm", str(out), "--line", "плохо"]) == 1
    dup = tmp_path / "dup.json"
    dup.write_text('{"acts": [], "acts": []}', encoding="utf-8")
    assert ai_main(["review", str(dup)]) == 1
    bad_root = tmp_path / "list.json"
    bad_root.write_text("[]", encoding="utf-8")
    assert ai_main(["confirm", str(bad_root), "--line", "KS2-3:1=1"]) == 1
    capsys.readouterr()
    assert ai_main(["review", str(out)]) == 0
    assert "сметчик" not in capsys.readouterr().out  # the table shows positions, not people


# --- the measurement and the rules it set --------------------------------------------------------------


def test_policy_file_is_what_the_committed_report_chose() -> None:
    report = json.loads((evaluate.REPORTS / "ai_matching.json").read_text(encoding="utf-8"))
    assert evaluate.decisions(report) == report["decisions"]
    stored = (ROOT / "provero_ai" / "policy.json").read_text(encoding="utf-8")
    assert stored == evaluate.policy_file(report)
    model_rule = report["methods"]["model"]["rule"]["policy"]
    expected = Policy(**model_rule) if model_rule and report["decisions"]["proposal_on"] else None
    assert load_policy("model") == expected


def test_report_was_made_from_the_committed_data() -> None:
    records = evaluate.read_records(evaluate.REPORTS / evaluate.LINES_FILE)
    assert records["set"]["data_sha256"] == evaluate.data_digest()
    report = json.loads((evaluate.REPORTS / "ai_matching.json").read_text(encoding="utf-8"))
    assert report["set"]["data_sha256"] == evaluate.data_digest()
    assert (evaluate.REPORTS / "AI_MATCHING_REPORT.md").read_text(
        encoding="utf-8"
    ) == evaluate.render_markdown(report)


def test_halves_never_share_a_table() -> None:
    rates = evaluate.load_rates()
    _, lines = evaluate.build_sets(rates, evaluate.load_llm_lines())
    tune = {x.table for x in lines if x.half == "tune"}
    test = {x.table for x in lines if x.half == "test"}
    assert tune and test and not tune & test


def test_statistics() -> None:
    assert evaluate.binom_cdf(0, 10, 0.5) == pytest.approx(1 / 1024)
    low, high = evaluate.wilson(0, 100)
    assert low == 0 and 0.03 < high < 0.04
    assert evaluate.upper_bound(0, 59, confidence=0.95) == pytest.approx(0.0495, abs=0.001)
    assert evaluate.mcnemar(15, 2) == pytest.approx(0.0023, abs=0.0002)


# --- the model itself, when it is installed ---------------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("PROVERO_AI_MODEL_DIR"), reason="the model is not installed here")
def test_model_gives_the_measured_vectors() -> None:
    from provero_ai.model import OnnxEmbedder

    embedder = OnnxEmbedder()  # checks SHA-256 of the files and the golden vectors
    vectors = embedder.embed(["Кладка стен из кирпича"], "query")
    assert abs(sum(x * x for x in vectors[0]) - 1.0) < 1e-5


def test_embed_puts_each_vector_back_in_its_text_s_place() -> None:
    # Texts are sent shortest first in batches cut to their longest text; the answer must come back in
    # the order given and equal what each text gets alone. A fake model whose token states depend on
    # the token only makes any batch give the same vectors, so a misplaced one shows.
    np = pytest.importorskip("numpy")
    from provero_ai.model import OnnxEmbedder

    class Encoding:
        def __init__(self, ids: list[int], width: int) -> None:
            self.ids = ids + [0] * (width - len(ids))
            self.attention_mask = [1] * len(ids) + [0] * (width - len(ids))

    calls: list[int] = []

    class Tokenizer:
        def encode_batch(self, texts: list[str]) -> list[Encoding]:
            calls.append(len(texts))
            ids = [[ord(c) % 97 + 2 for c in text] for text in texts]
            width = max(len(i) for i in ids)
            return [Encoding(i, width) for i in ids]

    class Session:
        def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
            ids = feeds["input_ids"]
            return [np.stack([np.sin(ids * (k + 1)) for k in range(4)], axis=-1).astype(np.float32)]

    embedder = OnnxEmbedder.__new__(OnnxEmbedder)
    embedder._np = np
    embedder.prefixes = {"query": "query: "}
    embedder._tokenizer = Tokenizer()
    embedder._session = Session()
    embedder._inputs = {"input_ids", "attention_mask"}
    texts = ["Бетон", "Кладка стен из кирпича", "А", "Монтаж", "Кладка стен из кирпича", "Гидроизоляция"]
    together = embedder.embed(texts, "query", batch=2)
    alone = [embedder.embed([text], "query")[0] for text in texts]
    assert together == alone
    assert together[1] == together[4] and together[0] != together[1]
    assert embedder.embed([], "query") == []
    # Memory does not grow with the number of texts: no call tokenizes more than a block at once.
    from provero_ai.model import LENGTH_BLOCK

    calls.clear()
    many = embedder.embed([f"Позиция {n}" for n in range(3 * LENGTH_BLOCK + 5)], "query", batch=16)
    assert len(many) == 3 * LENGTH_BLOCK + 5
    assert max(calls) <= LENGTH_BLOCK


def test_model_threads_come_from_the_environment_or_the_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    from provero_ai.model import default_threads

    monkeypatch.setenv("PROVERO_AI_THREADS", "2")
    assert default_threads() == 2
    monkeypatch.setenv("PROVERO_AI_THREADS", "0")
    with pytest.raises(ValueError):
        default_threads()
    monkeypatch.delenv("PROVERO_AI_THREADS")
    assert 1 <= default_threads() <= 4
