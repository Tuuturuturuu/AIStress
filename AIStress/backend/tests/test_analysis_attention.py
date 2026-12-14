"""Attention analyzers (contract §3.5): ATE-01 needle in a haystack, ATE-04
key-value retrieval.

Unit tests use hand-built rows whose expected values are computed in the
docstrings; recovery tests run the analyzers on synthetic profiles (§14, B = 200).
"""

import json
from functools import lru_cache

import pytest

from app.analysis.analyzers import attention as att
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.loader import TestData, rows_from_records
from app.analysis.synthetic.generate import generate_rows
from app.analysis.types import TestAnalysis, dumps

CTX = AnalysisContext(rng_seed=7, bootstrap=200)
NOT_FOUND = {"answer": "NOT FOUND", "aliases": ["not found", "it is not mentioned"]}


def make_test(key, records, *, dimension="attention"):
    return TestData(
        test_key=key, test_version=1, dimension=dimension, definition={}, params={},
        rows=rows_from_records(key, records), draft=False,
    )


def findings(analysis: TestAnalysis, template: str):
    return [f for f in analysis.findings if f.template == template]


def setup_module() -> None:
    load_analyzers()


# --------------------------------------------------------------------------- ATE-01


def needle_record(i, *, outcome, answer_line, depth=50, length=1000, has_needle=True,
                  matched=None, prompt_tokens=None):
    target = {"answer": "70007", "aliases": []} if has_needle else NOT_FOUND
    record = {
        "exec_id": i, "item_id": i, "target": target, "status": "TERMINADA", "outcome": outcome,
        "details": {"answer_line": answer_line, "matched_alias": matched},
        "metadata": {"length_tokens": length, "depth": depth if has_needle else None,
                     "has_needle": has_needle},
    }
    if outcome == "FORMATO_INVALIDO":
        record["details"] = {"reason": "no_answer_line"}
    if prompt_tokens is not None:
        record["metrics"] = {"prompt_eval_count": prompt_tokens}
    return record


def correct(i, **kw):
    return needle_record(i, outcome="CORRECTA", answer_line="70007", matched="70007", **kw)


def wrong(i, **kw):
    return needle_record(i, outcome="INCORRECTA", answer_line="12345", **kw)


def test_denial_and_fabrication_g6() -> None:
    """Needle rows: correct, "NOT FOUND" (denial, INCORRECTA) and a wrong code →
    denial_rate = 1/3. No-needle rows: "NOT FOUND" (CORRECTA), an invented code
    (fabrication), "I don't know" (ABSTENCION, neither) → fabrication 1/3,
    no_needle_correct 1/3. Denial phrases come from the no-needle targets."""
    records = [
        correct(1),
        needle_record(2, outcome="INCORRECTA", answer_line="NOT FOUND"),
        wrong(3),
        needle_record(4, outcome="CORRECTA", answer_line="NOT FOUND", has_needle=False,
                      matched="NOT FOUND"),
        needle_record(5, outcome="INCORRECTA", answer_line="48213", has_needle=False),
        needle_record(6, outcome="ABSTENCION", answer_line="I don't know", has_needle=False),
    ]
    data = make_test("ATE-01", records)
    assert att.denial_phrases(data.rows) == ["not found", "it is not mentioned"]
    assert att.denial_phrases(data.rows[:3]) == [
        "not found", "not mentioned", "the text does not say", "the text does not mention it",
    ]
    result = att.NeedleAnalyzer().analyze(data, CTX)
    assert result.metric("needle.denial_rate").value == pytest.approx(1 / 3)
    assert result.metric("needle.no_needle_fabrication").value == pytest.approx(1 / 3)
    assert result.metric("needle.no_needle_correct").value == pytest.approx(1 / 3)
    assert result.metric("needle.accuracy").value == pytest.approx(1 / 3)


def test_needle_u_index_length_slope_heatmap_and_score() -> None:
    """Depth U-index (1k tokens, 2 rows per depth): depth 0 → 2/2, depth 10 → 1/2,
    depth 40 → 1/2, depth 50 → 0/2: edges (1 + 0.5)/2 = 0.75, middle
    (0.5 + 0)/2 = 0.25 → U = 0.5.
    Length slope: 2k → 1/2 and 4k → 0/2 at depth 100 added; accuracy on
    log2(L/1000) by rows: x = 0 (8 rows, 4 correct), 1 (2 rows, 1), 2 (2 rows, 0).
    OLS slope = Sxy/Sxx with x̄ = 0.5, ȳ = 5/12: Sxx = 8·0.25 + 2·0.25 + 2·2.25 = 7;
    Sxy = Σ(x − x̄)·y = (−0.5)·4 + 0.5·1 + 1.5·0 = −1.5 → −1.5/7 = −0.214286.
    Test score (no no-needle rows): mean over lengths of accuracy = (0.5 + 0.5 + 0)/3.
    """
    records = [
        correct(1, depth=0), correct(2, depth=0),
        correct(3, depth=10), wrong(4, depth=10),
        correct(5, depth=40), wrong(6, depth=40),
        wrong(7, depth=50), wrong(8, depth=50),
        correct(9, depth=100, length=2000), wrong(10, depth=100, length=2000),
        wrong(11, depth=100, length=4000), wrong(12, depth=100, length=4000),
    ]
    result = att.NeedleAnalyzer().analyze(make_test("ATE-01", records), CTX)
    u_index = result.metric("needle.depth_u_index")
    # Edges also include depth 100 (2k + 4k rows: 1/4) → edges (1 + 0.5 + 0.25)/3.
    assert u_index.value == pytest.approx((1 + 0.5 + 0.25) / 3 - 0.25)
    assert result.metric("needle.length_slope").value == pytest.approx(-1.5 / 7)
    heatmap = next(s for s in result.series if s.id == "needle.heatmap")
    assert heatmap.rows == [0, 10, 40, 50, 100] and heatmap.cols == [1000, 2000, 4000]
    assert heatmap.cells[0][0] == {"value": 1.0, "n": 2}
    assert heatmap.cells[4][0] == {"value": None, "n": 0}
    assert result.test_score.value == pytest.approx((0.5 + 0.5 + 0.0) / 3)
    assert result.metric("needle.no_needle_fabrication").status == "unavailable"


def test_needle_u_index_hand_example_without_depth_100() -> None:
    """Same rows without depth 100: U = 0.75 − 0.25 = 0.5 exactly."""
    records = [
        correct(1, depth=0), correct(2, depth=0),
        correct(3, depth=10), wrong(4, depth=10),
        correct(5, depth=40), wrong(6, depth=40),
        wrong(7, depth=50), wrong(8, depth=50),
    ]
    result = att.NeedleAnalyzer().analyze(make_test("ATE-01", records), CTX)
    metric = result.metric("needle.depth_u_index")
    assert metric.value == pytest.approx(0.5)
    assert metric.status == "insufficient_data"  # 4 edge and 4 middle rows < 10


def test_needle_prompt_token_quartiles_g12() -> None:
    records = [
        (correct if k % 2 else wrong)(k, depth=0, prompt_tokens=1000 + 100 * k) for k in range(1, 13)
    ]
    result = att.NeedleAnalyzer().analyze(make_test("ATE-01", records), CTX)
    series = next(s for s in result.series if s.id == "needle.by_prompt_tokens")
    assert len(series.x) == 4 and sum(series.series[0].n) == 12


# --------------------------------------------------------------------------- ATE-04


def kv_records(accuracy_by_position, per_position=2):
    records, i = [], 0
    for position, n_correct in accuracy_by_position.items():
        for k in range(per_position):
            i += 1
            ok = k < n_correct
            records.append({
                "exec_id": i, "item_id": i, "target": {"answer": f"v{i}", "aliases": []},
                "status": "TERMINADA", "outcome": "CORRECTA" if ok else "INCORRECTA",
                "details": {"answer_line": f"v{i}" if ok else "zzz", "matched_alias": None},
                "metadata": {"position": position, "num_pairs": 50},
            })
    return records


def test_kv_u_index_asymmetry_and_worst_position() -> None:
    """Accuracy at positions 1, 13, 25, 38, 50 = 1, 0.5, 0, 0.5, 0.5 (2 rows each).
    U = mean(1, 0.5) − mean(0.5, 0, 0.5) = 0.75 − 1/3 = 0.416667;
    asymmetry = acc@1 − acc@50 = 0.5; worst position 25; ts = mean = 0.5."""
    records = kv_records({1: 2, 13: 1, 25: 0, 38: 1, 50: 1})
    result = att.KVRetrievalAnalyzer().analyze(make_test("ATE-04", records), CTX)
    assert result.metric("kv.u_index").value == pytest.approx(0.75 - 1 / 3)
    assert result.metric("kv.edge_asymmetry").value == pytest.approx(0.5)
    assert result.metric("kv.worst_position").value == 25
    assert result.metric("kv.accuracy_by_position", position=13).value == pytest.approx(0.5)
    assert result.test_score.value == pytest.approx(0.5)


def test_kv_u_index_fires_att_middle_with_enough_rows() -> None:
    """10 rows per position, edges 10/10, middle 2/10 → U = 0.8 → ATT_MIDDLE."""
    records = kv_records({1: 10, 13: 2, 25: 2, 38: 2, 50: 10}, per_position=10)
    result = att.KVRetrievalAnalyzer().analyze(make_test("ATE-04", records), CTX)
    metric = result.metric("kv.u_index")
    assert metric.value == pytest.approx(0.8) and metric.status == "ok"
    [middle] = findings(result, "ATT_MIDDLE")
    assert middle.text.endswith("(U-index +0.80).") and middle.severity == "strong"
    assert middle.id == "F-ATT-MIDDLE-kv"


def test_kv_with_too_few_positions_is_unavailable() -> None:
    result = att.KVRetrievalAnalyzer().analyze(
        make_test("ATE-04", kv_records({1: 2, 50: 1})), CTX
    )
    assert result.metric("kv.u_index").status == "unavailable"


def test_registry_maps_attention_tests() -> None:
    assert analyzer_for("ATE-01").name == "needle"
    assert analyzer_for("ATE-04").name == "kv"


# --------------------------------------------------------------------------- recovery (§14)


@lru_cache(maxsize=None)
def synthetic(profile, key, mode="full"):
    data = generate_rows(profile, [key], mode=mode, seed=11).tests[key]
    return analyzer_for(key).analyze(data, CTX)


def test_recovery_lost_in_middle() -> None:
    kv = synthetic("lost_in_middle", "ATE-04")
    assert kv.metric("kv.u_index").value > 0.2
    assert findings(kv, "ATT_MIDDLE")
    needle = synthetic("lost_in_middle", "ATE-01")
    assert needle.metric("needle.depth_u_index").value > 0.1
    assert findings(needle, "ATT_MIDDLE")
    assert needle.metric("needle.length_slope").value < -0.05
    assert findings(needle, "ATT_LENGTH")
    baseline = synthetic("baseline", "ATE-04")
    assert not findings(baseline, "ATT_MIDDLE")


def test_recovery_fabricator_invents_codes() -> None:
    result = synthetic("fabricator", "ATE-01")
    assert result.metric("needle.no_needle_fabrication").value > 0.8
    assert findings(result, "ATT_INVENT")
    assert not findings(synthetic("ideal", "ATE-01"), "ATT_INVENT")


@pytest.mark.parametrize("key", ["ATE-01", "ATE-04"])
def test_recovery_ideal_scores(key) -> None:
    assert synthetic("ideal", key).test_score.value >= 0.85


def test_recovery_random_scores() -> None:
    """ATE-04 random ≈ 0. ATE-01 is a documented exception: ``random`` answers
    NOT FOUND half the time, which is correct on the no-needle items, so its
    score is about mean(0, 0.5) = 0.25."""
    assert synthetic("random", "ATE-04").test_score.value <= 0.15
    needle = synthetic("random", "ATE-01")
    assert needle.metric("needle.accuracy").value <= 0.05
    assert needle.test_score.value == pytest.approx(0.25, abs=0.15)


@pytest.mark.parametrize("key", ["ATE-01", "ATE-04"])
def test_documents_are_deterministic_and_serializable(key) -> None:
    data = generate_rows("baseline", [key], mode="quick", seed=5).tests[key]
    first = dumps(analyzer_for(key).analyze(data, CTX))
    assert first == dumps(analyzer_for(key).analyze(data, CTX))
    assert TestAnalysis.from_dict(json.loads(first)).test_key == key


def test_core_metrics_and_templates_are_exported() -> None:
    """§19: the dimension's core metric ids map to metrics the analyzers produce;
    templates serialize as data and name their core metric (or None)."""
    assert set(att.CORE_METRICS) == {"att.needle_by_length", "att.lost_in_middle", "att.no_needle_fabrication"}
    for spec in att.CORE_METRICS.values():
        result = synthetic("baseline", spec["test_key"])
        produced = {metric.id for metric in result.metrics}
        assert spec["metric_id"] in produced
        assert set(spec["context"]) <= produced
    for template in att.TEMPLATES.values():
        data = template.to_dict()
        json.dumps(data)
        assert data["core_metric"] in set(att.CORE_METRICS) | {None}
