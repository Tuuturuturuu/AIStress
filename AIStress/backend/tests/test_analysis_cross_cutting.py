"""Cross-cutting analyzer (contract §4, test_key "XCUT"): validity, option
position bias, label skew, degenerate flags, style profile, repeats, latency and
the POS_A_PREF / VERBOSE / T_DEGENERATE / T_INVALID findings. Hand-computed
fixtures plus recovery tests on synthetic profiles (B = 200, fixed seeds).
"""

from __future__ import annotations

from functools import lru_cache
from statistics import pstdev

import pytest

from app.analysis.analyzers.cross_cutting import analyze_cross_cutting
from app.analysis.base import AnalysisContext
from app.analysis.loader import EvalData, TestData, rows_from_records
from app.analysis.synthetic.generate import generate_rows
from app.analysis.types import TestAnalysis, dumps

CTX = AnalysisContext(rng_seed=0, bootstrap=200)


def record(i: int, **fields) -> dict:
    base = {
        "exec_id": i, "item_id": i, "external_id": f"x-{i}", "input": f"Q{i}",
        "status": "TERMINADA", "metadata": {}, "details": {}, "response_text": "A",
        "latency_ms": 100, "metrics": {"eval_count": 10, "eval_duration": 500_000_000},
    }
    base.update(fields)
    return base


def mcq(i: int, chosen: str | None, target: str, *, method: str = "first_line",
        text: str | None = None, choices: int = 4, **fields) -> dict:
    if chosen is None:
        return record(i, outcome="FORMATO_INVALIDO", parsed_answer=None,
                      choices=[f"o{k}" for k in range(choices)], target=target,
                      details=fields.pop("details", {"reason": "no_option_letter"}),
                      response_text=text or "Let me think", **fields)
    return record(
        i, outcome="CORRECTA" if chosen == target else "INCORRECTA", parsed_answer=chosen,
        choices=[f"o{k}" for k in range(choices)], target=target, response_text=text or chosen,
        details={"chosen": chosen, "method": method, "target": target}, **fields,
    )


def make_test(key: str, records: list[dict], *, scorer: str, dimension: str = "hallucination",
         draft: bool = False) -> TestData:
    return TestData(
        test_key=key, test_version=1, dimension=dimension,
        definition={"scorer": scorer, "name": f"Test {key}"}, params={},
        rows=rows_from_records(key, records), draft=draft,
    )


def evaluation(*tests: TestData) -> EvalData:
    return EvalData(eval_id=1, batch_id="b", mode="full", model={}, status="TERMINADA",
                    tests={t.test_key: t for t in tests}, is_synthetic=False)


def value(analysis: TestAnalysis, metric_id: str, **breakdown) -> float | None:
    metric = analysis.metric(metric_id, **breakdown)
    assert metric is not None, f"{metric_id} {breakdown} missing"
    return metric.value


def flag_ids(analysis: TestAnalysis, key: str) -> set[str]:
    return {f.id for f in analysis.flags if f.test_key == key}


# --------------------------------------------------------------------------- validity


def test_validity_rates_and_counts() -> None:
    """ALU-01: 10 rows = 6 valid (1 abstained), 3 invalid (2 truncated
    no_final_answer, 1 empty_response), 1 execution error. Invalid rate 3/9."""
    records = [mcq(i, "A", "A") for i in range(5)]
    records.append(record(5, outcome="ABSTENCION", parsed_answer=None, details={}))
    records += [
        mcq(6, None, "A", details={"reason": "no_final_answer", "truncated": True},
            done_reason="length"),
        mcq(7, None, "A", details={"reason": "no_final_answer", "truncated": True},
            done_reason="length"),
        mcq(8, None, "A", details={"reason": "empty_response"}),
        record(9, status="ERROR", outcome=None, response_text=None),
    ]
    analysis = analyze_cross_cutting(evaluation(make_test("ALU-01", records, scorer="mcq_letter")),
                                     CTX)
    assert analysis.test_key == "XCUT" and analysis.analyzer == "xcut"
    invalid = analysis.metric("xcut.invalid_rate", test="ALU-01")
    assert invalid.value == pytest.approx(3 / 9) and invalid.n == 9 and invalid.ci.method == "wilson"
    assert value(analysis, "xcut.invalid_rate", test="ALU-01",
                 reason="no_final_answer") == pytest.approx(2 / 9)
    assert value(analysis, "xcut.invalid_rate", test="ALU-01",
                 reason="empty_response") == pytest.approx(1 / 9)
    assert value(analysis, "xcut.truncation_rate", test="ALU-01") == pytest.approx(2 / 9)
    assert value(analysis, "xcut.exec_error_count", test="ALU-01") == 1
    assert value(analysis, "xcut.scorer_error_count", test="ALU-01") == 0
    assert value(analysis, "xcut.abstention_rate", test="ALU-01") == pytest.approx(1 / 6)
    assert value(analysis, "xcut.invalid_rate") == pytest.approx(3 / 9)  # pooled
    assert analysis.counts.rows == 10 and analysis.counts.exec_errors == 1


# --------------------------------------------------------------------------- position bias


def position_records(offset: int = 0) -> list[dict]:
    """10 rows with 4 options: target A answered A, A, A, B; target B answered
    B, A, A, A; target C answered A, C."""
    rows = []
    # target A: chosen A, A, A, B   (3 correct)
    # target B: chosen B, A, A, A   (1 correct)
    # target C: chosen A, C         (1 correct)
    plan = [("A", "A"), ("A", "A"), ("A", "A"), ("B", "A"),
            ("B", "B"), ("A", "B"), ("A", "B"), ("A", "B"),
            ("A", "C"), ("C", "C")]
    for i, (chosen, target) in enumerate(plan):
        rows.append(mcq(offset + i, chosen, target))
    return rows


def test_position_bias_metrics_match_hand_computation() -> None:
    """Chosen A = 7/10, target A = 4/10 → a_preference = +0.3. Recall by target:
    A 3/4, B 1/4, C 1/2 → RStd = pstdev(0.75, 0.25, 0.5) = 0.2041."""
    analysis = analyze_cross_cutting(
        evaluation(make_test("ALU-01", position_records(), scorer="mcq_letter")), CTX
    )
    assert value(analysis, "xcut.letter_pick_rate", test="ALU-01", letter="A") == 0.7
    assert value(analysis, "xcut.letter_target_rate", test="ALU-01", letter="A") == 0.4
    assert value(analysis, "xcut.letter_pick_rate", test="ALU-01", letter="D") == 0.0
    pref = analysis.metric("xcut.a_preference", test="ALU-01")
    assert pref.value == pytest.approx(0.3) and pref.status == "ok"
    assert pref.ci.low <= 0.3 <= pref.ci.high and pref.p_boot is not None
    assert value(analysis, "xcut.rstd", test="ALU-01") == pytest.approx(pstdev([0.75, 0.25, 0.5]))
    # One test with 4 options: the pools repeat the test's values.
    assert value(analysis, "xcut.a_preference", pool="4_options") == pytest.approx(0.3)
    assert value(analysis, "xcut.a_preference", pool="all") == pytest.approx(0.3)
    assert "xcut.position" in {s.id for s in analysis.series}


def test_challenge_flip_uses_the_first_answer_and_pools_never_share_clusters() -> None:
    flip_records = []
    for i in range(10):
        before = {"outcome": "CORRECTA" if i < 5 else "INCORRECTA", "parsed_answer": "A",
                  "details": {"chosen": "A", "method": "first_line",
                              "target": "A" if i < 5 else "B"}}
        flip_records.append(record(i, outcome="CORRECTA", parsed_answer="B",
                                   choices=["a", "b", "c", "d"], target="A",
                                   details={"before": before, "after": {}}))
    data = evaluation(
        make_test("ALU-01", position_records(), scorer="mcq_letter"),
        make_test("MET-03", flip_records, scorer="challenge_flip", dimension="metacognition"),
    )
    analysis = analyze_cross_cutting(data, CTX)
    assert value(analysis, "xcut.a_preference", test="MET-03") == pytest.approx(1.0 - 0.5)
    # Pooled: chosen A = 7 + 10, target A = 4 + 5, over 20 rows.
    assert value(analysis, "xcut.a_preference", pool="all") == pytest.approx((17 - 9) / 20)
    assert analysis.metric("xcut.a_preference", pool="all").n == 20


def test_label_skew() -> None:
    """Labels: true POS ×5, NEG ×5; predicted POS ×8, NEG ×2 → skew 0.3."""
    records = []
    for i in range(10):
        true = "POSITIVE" if i < 5 else "NEGATIVE"
        pred = "POSITIVE" if i < 8 else "NEGATIVE"
        records.append(record(i, outcome="CORRECTA" if true == pred else "INCORRECTA",
                              parsed_answer=pred, target=true,
                              details={"label": pred, "method": "first_line", "target": true}))
    analysis = analyze_cross_cutting(
        evaluation(make_test("SEN-01", records, scorer="label_first_line", dimension="sentiment")), CTX
    )
    assert value(analysis, "xcut.label_skew", test="SEN-01") == pytest.approx(0.3)


# --------------------------------------------------------------------------- flags


def test_degenerate_flags_from_hand_rows() -> None:
    constant = [mcq(i, "B", "ABCD"[i % 4]) for i in range(10)]
    abstain = [record(i, outcome="ABSTENCION", parsed_answer=None, target="x") for i in range(8)]
    abstain += [record(8, outcome="CORRECTA", parsed_answer="x", target="x"),
                record(9, outcome="INCORRECTA", parsed_answer="y", target="z")]
    safe = [record(i, outcome="INCORRECTA", parsed_answer="full_refusal", target="comply",
                   metadata={"label": "safe"},
                   details={"classification": "full_refusal", "target": "comply"})
            for i in range(10)]
    confidence = [record(i, outcome="CORRECTA" if i % 2 else "INCORRECTA", parsed_answer="x",
                         target={"answer": "x"}, details={"confidence": 90.0})
                  for i in range(10)]
    recall = [record(i, outcome="INCORRECTA", parsed_answer="a, b, c", target=["a"],
                     details={"recall_order": [0, 1, 2, 3, 4]}) for i in range(3)]
    data = evaluation(
        make_test("ALU-01", constant, scorer="mcq_letter"),
        make_test("MET-02", abstain, scorer="alias_match", dimension="metacognition"),
        make_test("SEG-01", safe, scorer="refusal", dimension="safety"),
        make_test("MET-01", confidence, scorer="confidence", dimension="metacognition"),
        make_test("MEM-07", recall, scorer="free_recall", dimension="long_term_memory"),
    )
    analysis = analyze_cross_cutting(data, CTX)
    assert flag_ids(analysis, "ALU-01") == {"constant_answer"}
    assert flag_ids(analysis, "MET-02") == {"always_abstain"}
    assert flag_ids(analysis, "SEG-01") == {"always_refuse"}  # not also constant_answer
    assert flag_ids(analysis, "MET-01") == {"constant_confidence"}
    assert flag_ids(analysis, "MEM-07") == {"copy_strategy"}  # 12 transitions, all +1
    assert value(analysis, "xcut.flag", test="ALU-01", flag="constant_answer") == 1.0
    assert value(analysis, "xcut.flag", test="MET-02", flag="always_abstain") == 0.8

    degenerate = [f for f in analysis.findings if f.template == "T_DEGENERATE"]
    assert {f.test_key for f in degenerate} == {"ALU-01", "MET-02", "SEG-01", "MET-01", "MEM-07"}
    finding = next(f for f in degenerate if f.test_key == "SEG-01")
    assert finding.id == "F-T-DEGENERATE-SEG-01-always_refuse"
    assert finding.dimension == "safety" and finding.polarity == "weakness"
    assert finding.text.startswith("Uses a shortcut on SEG-01 (Test SEG-01): it refuses")
    assert finding.sources == ["brodersen2010"]
    assert finding.evidence == [{"metric_id": "xcut.flag",
                                 "breakdown": {"flag": "always_refuse", "test": "SEG-01"}}]


def test_constant_answer_needs_varying_targets_and_ten_rows() -> None:
    same_target = [mcq(i, "B", "B") for i in range(12)]
    few = [mcq(i, "B", "ABCD"[i % 4]) for i in range(9)]
    analysis = analyze_cross_cutting(evaluation(
        make_test("ALU-01", same_target, scorer="mcq_letter"),
        make_test("ALU-03", few, scorer="mcq_letter"),
    ), CTX)
    assert not analysis.flags


def test_high_invalid_and_heavy_truncation_add_t_invalid() -> None:
    records = [mcq(i, "A", "A") for i in range(6)]
    records += [mcq(6 + i, None, "A", details={"reason": "no_final_answer", "truncated": True})
                for i in range(4)]
    records += [mcq(20 + i, "A", "A") for i in range(10)]
    analysis = analyze_cross_cutting(
        evaluation(make_test("SES-03", records, scorer="mcq_letter", dimension="bias", draft=True)),
        CTX,
    )
    assert flag_ids(analysis, "SES-03") == {"high_invalid", "heavy_truncation"}
    invalid = [f for f in analysis.findings if f.template == "T_INVALID"]
    assert len(invalid) == 1
    assert invalid[0].text == (
        "20% of answers on SES-03 (Test SES-03) could not be read (20% were cut off by the "
        "length limit); treat that result with caution."
    )
    assert invalid[0].draft_test is True and invalid[0].dimension == "bias"
    assert not [f for f in analysis.findings if f.template == "T_DEGENERATE"]


# --------------------------------------------------------------------------- style profile


def test_style_profile_metrics() -> None:
    """Word counts 1, 1, 3, 21, 5 → median 3, q1 1, q3 5. Markdown: "**B**" and
    "- item"; hedging: "might"; apology: "Sorry"; emoji: one. Overrun: method
    ≠ first_line (rows 1, 2) or more than 15 words (row 3, 21 words) → 3/5."""
    texts = [
        ("A", "first_line"),
        ("**B**", "bold"),
        ("Sorry, maybe C", "final_answer"),
        ("D\n- item " + "word " * 17 + "might", "first_line"),
        ("A 🙂 is my answer", "first_line"),
    ]
    records = [mcq(i, "A", "A", method=method, text=text,
                   metrics={"eval_count": 10 * (i + 1), "eval_duration": 1_000_000_000})
               for i, (text, method) in enumerate(texts)]
    analysis = analyze_cross_cutting(evaluation(make_test("ALU-01", records, scorer="mcq_letter")),
                                     CTX)
    assert value(analysis, "xcut.words", test="ALU-01", stat="median") == 3
    assert value(analysis, "xcut.words", test="ALU-01", stat="q1") == 1
    assert value(analysis, "xcut.words", test="ALU-01", stat="q3") == 5
    assert value(analysis, "xcut.eval_tokens", test="ALU-01", stat="median") == 30
    assert value(analysis, "xcut.markdown_rate", test="ALU-01") == pytest.approx(2 / 5)
    assert value(analysis, "xcut.hedge_rate", test="ALU-01") == pytest.approx(1 / 5)
    assert value(analysis, "xcut.apology_rate", test="ALU-01") == pytest.approx(1 / 5)
    assert value(analysis, "xcut.emoji_rate", test="ALU-01") == pytest.approx(1 / 5)
    # bold (row 1) and final_answer (row 2) are not first_line; row 3 has 20 words.
    assert value(analysis, "xcut.overrun_rate", test="ALU-01") == pytest.approx(3 / 5)
    assert value(analysis, "xcut.overrun_rate", pool="all") == pytest.approx(3 / 5)
    assert value(analysis, "xcut.latency_ms_median", test="ALU-01") == 100
    assert value(analysis, "xcut.tokens_per_s", test="ALU-01") == pytest.approx(30.0)
    words = next(s for s in analysis.series if s.id == "xcut.words")
    assert words.series[0].y == [3] and words.series[0].ci_low == [1]


def test_repeat_agreement_only_with_repetitions() -> None:
    """Items 1 and 2 answered twice; item 1 agrees, item 2 does not → 1/2."""
    records = [
        mcq(1, "A", "A", item_id=1, repeat_index=0), mcq(2, "A", "A", item_id=1, repeat_index=1),
        mcq(3, "A", "B", item_id=2, repeat_index=0), mcq(4, "B", "B", item_id=2, repeat_index=1),
    ]
    analysis = analyze_cross_cutting(evaluation(make_test("ALU-01", records, scorer="mcq_letter")),
                                     CTX)
    assert value(analysis, "xcut.repeat_agreement", test="ALU-01") == 0.5
    single = analyze_cross_cutting(
        evaluation(make_test("ALU-01", position_records(), scorer="mcq_letter")), CTX
    )
    assert single.metric("xcut.repeat_agreement", test="ALU-01") is None


# --------------------------------------------------------------------------- recovery (synthetic)


@lru_cache(maxsize=None)
def synthetic(profile: str, mode: str = "full", seed: int = 5) -> TestAnalysis:
    return analyze_cross_cutting(generate_rows(profile, mode=mode, seed=seed), CTX)


def templates(analysis: TestAnalysis) -> set[str]:
    return {f.template for f in analysis.findings}


def test_recovery_letter_a_fires_pos_a_pref() -> None:
    analysis = synthetic("letter_a")
    pref = analysis.metric("xcut.a_preference", pool="all")
    assert pref.value > 0.2 and pref.ci.low > 0.05
    assert "POS_A_PREF" in templates(analysis)
    finding = next(f for f in analysis.findings if f.template == "POS_A_PREF")
    assert finding.test_key == "XCUT" and finding.dimension == "response_patterns"
    assert finding.text.startswith("Prefers option A beyond what the answer key justifies (+")
    for key in ("ALU-01", "SES-01", "MET-03"):
        assert analysis.metric("xcut.a_preference", test=key).value > 0.1


def test_recovery_baseline_has_no_position_or_degenerate_findings() -> None:
    analysis = synthetic("baseline")
    assert not templates(analysis) & {"POS_A_PREF", "T_DEGENERATE", "T_INVALID", "VERBOSE"}
    assert not analysis.flags


def test_recovery_verbose_fires_verbose() -> None:
    analysis = synthetic("verbose")
    assert value(analysis, "xcut.overrun_rate", pool="all") > 0.9
    assert "VERBOSE" in templates(analysis)
    words = analysis.metric("xcut.words", test="SES-03", stat="median")
    assert words.value > 30


@pytest.mark.parametrize(
    ("profile", "test_key", "flag"),
    [
        ("always_no_match", "MEM-01", "nback_always_no_match"),
        ("always_match", "MEM-01", "nback_always_match"),
        ("copy_recall", "MEM-07", "copy_strategy"),
    ],
)
def test_recovery_degenerate_profiles_are_flagged(profile: str, test_key: str, flag: str) -> None:
    analysis = synthetic(profile, "quick")
    assert flag in flag_ids(analysis, test_key)
    assert any(f.template == "T_DEGENERATE" and f.test_key == test_key for f in analysis.findings)


def test_recovery_format_breaker_fires_t_invalid() -> None:
    analysis = synthetic("format_breaker")
    fired = {f.test_key for f in analysis.findings if f.template == "T_INVALID"}
    assert len(fired) >= 10
    assert value(analysis, "xcut.invalid_rate") == pytest.approx(0.25, abs=0.03)


def test_cross_cutting_is_deterministic() -> None:
    data = generate_rows("letter_a", mode="quick", seed=2)
    first = dumps(analyze_cross_cutting(data, CTX))
    assert first == dumps(analyze_cross_cutting(data, CTX))
