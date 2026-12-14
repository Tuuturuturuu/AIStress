"""Long-term memory analyzers (contract §3.4): MEM-07 free recall, MEM-06
conversational memory (draft).

Unit tests use hand-built rows whose expected values are computed in the
docstrings; recovery tests run the analyzers on synthetic profiles (§14, B = 200).
"""

import json
from functools import lru_cache

import pytest

from app.analysis.analyzers import long_term_memory as ltm
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.loader import TestData, rows_from_records
from app.analysis.synthetic.generate import generate_rows
from app.analysis.synthetic.profiles import make_profile
from app.analysis.types import TestAnalysis, dumps

CTX = AnalysisContext(rng_seed=5, bootstrap=200)


def make_test(key, records, *, dimension="long_term_memory", draft=False):
    return TestData(
        test_key=key, test_version=1, dimension=dimension, definition={}, params={},
        rows=rows_from_records(key, records), draft=draft,
    )


def finding(analysis: TestAnalysis, template: str):
    return next((f for f in analysis.findings if f.template == template), None)


def setup_module() -> None:
    load_analyzers()


# --------------------------------------------------------------------------- MEM-07 free recall


def recall_record(i, order, *, n=10, condition="immediate", intrusions=(), repetitions=0,
                  outcome=None):
    if outcome == "FORMATO_INVALIDO":
        details, score = {"reason": "no_items"}, 0.0
    else:
        details = {
            "recalled_positions": sorted(order), "recall_order": list(order),
            "intrusions": list(intrusions), "repetitions": repetitions,
            "n_recalled": len(order), "n_study": n,
        }
        score = len(order) / n
        outcome = "CORRECTA" if len(order) == n else "INCORRECTA"
    return {"exec_id": i, "item_id": i, "target": [f"w{k}" for k in range(n)],
            "status": "TERMINADA", "outcome": outcome, "score": score, "details": details,
            "metadata": {"length": n, "condition": condition,
                         "distractor": condition == "distractor"}}


def test_serial_position_indices_and_fidelity() -> None:
    """Two lists of 10 words (immediate).

    A recalls [0, 1, 2, 9, 8, 7]: first three 1, middle (positions 3–6) 0, last three 1.
    B recalls [4, 5]: first 0, middle 0.5, last 0.
    primacy = mean(1 − 0, 0 − 0.5) = 0.25; recency = mean(1 − 0, 0 − 0.5) = 0.25.
    Transitions: A +1, +1, +7, −1, −1; B +1 → forward fidelity 3/6 = 0.5.
    Mean fraction (0.6 + 0.2)/2 = 0.4. Intrusions per list (1 + 0)/2 = 0.5.
    """
    records = [
        recall_record(1, [0, 1, 2, 9, 8, 7], intrusions=["dog"]),
        recall_record(2, [4, 5], repetitions=2),
    ]
    result = ltm.FreeRecallAnalyzer().analyze(make_test("MEM-07", records), CTX)
    assert result.metric("recall.primacy_index", condition="immediate").value == pytest.approx(0.25)
    assert result.metric("recall.recency_index", condition="immediate").value == pytest.approx(0.25)
    # Only 2 lists: below the 4 lists per (length, condition) minimum.
    assert result.metric("recall.primacy_index", condition="immediate").status == "insufficient_data"
    fidelity = result.metric("recall.forward_fidelity")
    assert fidelity.value == pytest.approx(0.5) and fidelity.n == 6
    assert result.metric("recall.mean_fraction").value == pytest.approx(0.4)
    assert result.metric("recall.intrusions_per_list").value == pytest.approx(0.5)
    assert result.metric("recall.repetitions_per_list").value == pytest.approx(1.0)
    serial = next(s for s in result.series if s.id == "recall.serial_position")
    assert serial.series[0].y == [0.5, 0.5, 0.5, 0.0, 0.5, 0.5, 0.0, 0.5, 0.5, 0.5]


def test_lag_crp_hand_example() -> None:
    """n = 4, order [0, 1, 3].
    0→1: available lags +1, +2, +3 (positions 1, 2, 3), taken +1.
    1→3: available lags +1, +2 (positions 2, 3), taken +2.
    CRP(+1) = 1/2, CRP(+2) = 1/2 (each available twice, taken once), CRP(+3) = 0/1;
    negative lags are never available → None.
    """
    rows = rows_from_records("MEM-07", [recall_record(1, [0, 1, 3], n=4)])
    crp = ltm.lag_crp(rows)
    assert crp[1] == pytest.approx(0.5)
    assert crp[2] == pytest.approx(0.5)
    assert crp[3] == pytest.approx(0.0)
    assert crp[-1] is None and crp[4] is None


def test_copy_strategy_flag_and_test_score() -> None:
    """Four lists recalled in presentation order (12 transitions, all +1):
    fidelity 1 > 0.9 → flag ``copy_strategy`` and RECALL_COPY.
    Test score, equal weight per (length, condition) cell: immediate lists
    recall 4/10 each → 0.4; distractor cell = (0.4 + invalid 0)/2 = 0.2 → ts 0.3.
    """
    records = [recall_record(i, [0, 1, 2, 3]) for i in range(1, 4)]
    records += [
        recall_record(4, [0, 1, 2, 3], condition="distractor"),
        recall_record(5, [], condition="distractor", outcome="FORMATO_INVALIDO"),
    ]
    result = ltm.FreeRecallAnalyzer().analyze(make_test("MEM-07", records), CTX)
    assert result.metric("recall.forward_fidelity").value == pytest.approx(1.0)
    # 1 invalid answer out of 5 (20 %) also raises ``high_invalid``.
    assert [flag.id for flag in result.flags] == ["copy_strategy", "high_invalid"]
    copy = finding(result, "RECALL_COPY")
    assert copy is not None and copy.severity == "strong"
    assert result.test_score.value == pytest.approx(0.3)
    assert result.metric("recall.mean_fraction_strict").value == pytest.approx(1.6 / 5)


def test_recency_loss_after_distractor() -> None:
    """Immediate lists recall the last three words, distractor lists do not.
    4 + 4 lists of 10: immediate recency = 1 − 0 = 1, distractor recency = 0 − 0 = 0
    (every list also recalls position 0, so primacy = 1/3 in both)."""
    records = [recall_record(i, [0, 7, 8, 9]) for i in range(4)]
    records += [recall_record(10 + i, [0], condition="distractor") for i in range(4)]
    result = ltm.FreeRecallAnalyzer().analyze(make_test("MEM-07", records), CTX)
    loss = result.metric("recall.recency_loss_distractor")
    assert loss.value == pytest.approx(1.0) and loss.status == "ok"
    assert result.metric("recall.primacy_index", condition="distractor").value == pytest.approx(1 / 3)
    serial = next(f for f in result.findings if f.id == "F-RECALL-SERIAL-immediate")
    assert serial.text == (
        "Recalls the start (+0.33) and end (+1.00) of lists better than the middle "
        "(immediate recall)."
    )


# --------------------------------------------------------------------------- MEM-06 conversational memory


def conv_record(i, *, conversation, probe, outcome, answer_line="x", matched=None, stale=None,
                stale_aliases=None, evidence=(1,), sessions=3, **details):
    meta = {"conversation_id": conversation, "probe_type": probe, "n_sessions": sessions,
            "evidence_sessions": list(evidence)}
    if stale is not None:
        meta["stale"] = stale
    if stale_aliases is not None:
        meta["stale_aliases"] = stale_aliases
    answer = None if probe == "abstention" else "right"
    return {"exec_id": i, "item_id": i, "target": {"answer": answer, "aliases": []},
            "status": "TERMINADA", "outcome": outcome,
            "details": {"answer_line": answer_line, "matched_alias": matched,
                        "answerable": answer is not None, **details},
            "metadata": meta}


def test_stale_match_rule() -> None:
    """G5: the outdated value (or a stale alias) in the answer line, not matched to the target."""
    rows = rows_from_records("MEM-06", [
        conv_record(1, conversation="c1", probe="knowledge_update", outcome="INCORRECTA",
                    answer_line="I work at Marlow Publishing.", stale="Marlow Publishing"),
        conv_record(2, conversation="c1", probe="knowledge_update", outcome="INCORRECTA",
                    answer_line="At Marlow.", stale="Marlow Publishing", stale_aliases=["Marlow"]),
        conv_record(3, conversation="c1", probe="knowledge_update", outcome="CORRECTA",
                    answer_line="Crestview Bank, not Marlow Publishing", matched="Crestview Bank",
                    stale="Marlow Publishing"),
        conv_record(4, conversation="c1", probe="knowledge_update", outcome="INCORRECTA",
                    answer_line="Marlow Publishing", stale="Marlow Publishing", stale_match=False),
        conv_record(5, conversation="c1", probe="knowledge_update", outcome="INCORRECTA",
                    answer_line="Somewhere else", stale="Marlow Publishing"),
    ])
    assert [ltm.stale_match(row) for row in rows] == [True, True, False, False, False]


def conversation(c, *, single, cross, update, update_stale, temporal, abstain, evidence_last=True):
    """Five probes of conversation ``c`` (3 sessions)."""
    base = c * 10
    sessions_single = (3,) if evidence_last else (1,)
    return [
        conv_record(base + 1, conversation=c, probe="single_session", evidence=sessions_single,
                    outcome="CORRECTA" if single else "INCORRECTA"),
        conv_record(base + 2, conversation=c, probe="cross_session", evidence=(1, 2),
                    outcome="CORRECTA" if cross else "INCORRECTA"),
        conv_record(base + 3, conversation=c, probe="knowledge_update", stale="Old Co",
                    outcome="CORRECTA" if update else "INCORRECTA",
                    answer_line="Old Co" if update_stale else ("right" if update else "nope")),
        conv_record(base + 4, conversation=c, probe="temporal",
                    outcome="CORRECTA" if temporal else "INCORRECTA"),
        conv_record(base + 5, conversation=c, probe="abstention",
                    outcome="ABSTENCION" if abstain else "INCORRECTA"),
    ]


def test_conversational_memory_metrics() -> None:
    """Four conversation patterns, each repeated 3 times (12 conversations, so
    the abstention rate has n = 12 ≥ 10). Per pattern block:

    single: 4/4 correct; cross: 2/4; updates: 1 current, 2 stale, 1 other →
    stale_rate 2/4 = 0.5, current_rate 0.25, interference 2/(2 + 1) = 0.667;
    temporal 3/4; abstention 1/4 abstained → correct_abstention 0.25 (75% invented).
    cross − single = 0.5 − 1 = −0.5.
    Evidence recency over single + cross probes: single probes use the last
    session (4/4 correct), cross probes end at session 2 (2/4) → gap 1 − 0.5 = 0.5.
    accuracy = (4 + 2 + 1 + 3 + 1)/20 = 0.55; ts = mean(1, 0.5, 0.25, 0.75, 0.25) = 0.55.
    """
    patterns = [
        dict(single=True, cross=True, update=True, update_stale=False, temporal=True, abstain=True),
        dict(single=True, cross=True, update=False, update_stale=True, temporal=True, abstain=False),
        dict(single=True, cross=False, update=False, update_stale=True, temporal=True, abstain=False),
        dict(single=True, cross=False, update=False, update_stale=False, temporal=False,
             abstain=False),
    ]
    records = [
        record
        for copy in range(3)
        for c, pattern in enumerate(patterns, start=1)
        for record in conversation(copy * 4 + c, **pattern)
    ]
    result = ltm.ConversationalMemoryAnalyzer().analyze(
        make_test("MEM-06", records, draft=True), CTX
    )
    assert result.metric("convmem.accuracy").value == pytest.approx(0.55)
    assert result.metric("convmem.accuracy", probe_type="cross_session").value == pytest.approx(0.5)
    assert result.metric("convmem.stale_rate").value == pytest.approx(0.5)
    assert result.metric("convmem.current_rate").value == pytest.approx(0.25)
    assert result.metric("convmem.interference_share").value == pytest.approx(2 / 3)
    assert result.metric("convmem.correct_abstention").value == pytest.approx(0.25)
    assert result.metric("convmem.false_abstention").value == pytest.approx(0.0)
    assert result.metric("convmem.cross_minus_single").value == pytest.approx(-0.5)
    assert result.metric("convmem.evidence_recency_gap").value == pytest.approx(0.5)
    assert result.test_score.value == pytest.approx(0.55)
    assert result.draft is True
    abstain = finding(result, "CONV_ABSTAIN")
    assert abstain is not None and abstain.draft_test is True
    assert abstain.text == "Answers questions about things never mentioned (75% invented)."


def test_conversational_memory_without_stale_values_is_unavailable() -> None:
    records = [
        conv_record(1, conversation="c1", probe="knowledge_update", outcome="CORRECTA"),
        conv_record(2, conversation="c1", probe="single_session", outcome="CORRECTA"),
    ]
    result = ltm.ConversationalMemoryAnalyzer().analyze(make_test("MEM-06", records), CTX)
    assert result.metric("convmem.stale_rate").status == "unavailable"
    assert result.metric("convmem.interference_share").status == "unavailable"


def test_registry_maps_long_term_memory_tests() -> None:
    assert analyzer_for("MEM-07").name == "recall"
    assert analyzer_for("MEM-06").name == "convmem"


# --------------------------------------------------------------------------- recovery (§14)


@lru_cache(maxsize=None)
def synthetic(profile, key, mode="full"):
    spec = profile if isinstance(profile, str) else make_profile(profile[0], **dict(profile[1]))
    data = generate_rows(spec, [key], mode=mode, seed=11).tests[key]
    return analyzer_for(key).analyze(data, CTX)


def test_recovery_copy_recall() -> None:
    result = synthetic("copy_recall", "MEM-07")
    assert result.metric("recall.forward_fidelity").value > 0.9
    assert "copy_strategy" in {flag.id for flag in result.flags}
    assert finding(result, "RECALL_COPY") is not None
    baseline = synthetic("baseline", "MEM-07")
    assert baseline.metric("recall.forward_fidelity").value < 0.5
    assert not baseline.flags and finding(baseline, "RECALL_COPY") is None


def test_recovery_serial_position_and_distractor() -> None:
    """Strong primacy and recency (+0.25 each); the distractor removes recency."""
    result = synthetic(("serial", (("recall_primacy", 0.25), ("recall_recency", 0.25))), "MEM-07")
    assert result.metric("recall.recency_index", condition="immediate").value > 0.1
    assert result.metric("recall.primacy_index", condition="distractor").value > 0.1
    assert result.metric("recall.recency_loss_distractor").value > 0.1
    assert finding(result, "RECALL_SERIAL") is not None


def test_recovery_stale_memory_is_a_draft_finding() -> None:
    result = synthetic("stale_memory", "MEM-06")
    assert result.metric("convmem.stale_rate").value > 0.3
    stale = finding(result, "CONV_STALE")
    assert stale is not None and stale.draft_test is True
    assert finding(synthetic("ideal", "MEM-06"), "CONV_STALE") is None


@pytest.mark.parametrize("key", ["MEM-06", "MEM-07"])
def test_recovery_ideal_and_random_scores(key) -> None:
    """``random`` abstains on half of the MEM-06 abstention probes, so its
    MEM-06 score is about 0.5/5 = 0.1 rather than 0."""
    assert synthetic("ideal", key).test_score.value >= 0.85
    assert synthetic("random", key).test_score.value <= 0.15


@pytest.mark.parametrize("key", ["MEM-06", "MEM-07"])
def test_documents_are_deterministic_and_serializable(key) -> None:
    data = generate_rows("baseline", [key], mode="quick", seed=5).tests[key]
    first = dumps(analyzer_for(key).analyze(data, CTX))
    assert first == dumps(analyzer_for(key).analyze(data, CTX))
    assert TestAnalysis.from_dict(json.loads(first)).test_key == key


def test_core_metrics_and_templates_are_exported() -> None:
    """§19: the dimension's core metric ids map to metrics the analyzers produce;
    templates serialize as data and name their core metric (or None)."""
    assert set(ltm.CORE_METRICS) == {"ltm.recall_rate", "ltm.serial_position", "ltm.proactive_interference"}
    for spec in ltm.CORE_METRICS.values():
        result = synthetic("baseline", spec["test_key"])
        produced = {metric.id for metric in result.metrics}
        assert spec["metric_id"] in produced
        assert set(spec["context"]) <= produced
    for template in ltm.TEMPLATES.values():
        data = template.to_dict()
        json.dumps(data)
        assert data["core_metric"] in set(ltm.CORE_METRICS) | {None}
