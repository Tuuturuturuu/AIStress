"""Working-memory analyzers (contract §3.3): MEM-01 n-back, MEM-02 boxes, MEM-03 span.

Unit tests use hand-built rows whose expected values are computed in the
docstrings; recovery tests run the analyzers on synthetic profiles (§14, B = 200).
"""

import json
from functools import lru_cache
from statistics import NormalDist

import pytest

from app.analysis.analyzers import working_memory as wm
from app.analysis.analyzers._memory_attention_common import TEMPLATES
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.loader import TestData, rows_from_records
from app.analysis.synthetic.generate import generate_rows
from app.analysis.synthetic.profiles import make_profile
from app.analysis.types import TestAnalysis, dumps
from app.engine.summaries import nback_summary

CTX = AnalysisContext(rng_seed=3, bootstrap=200)
Z = NormalDist().inv_cdf


def make_test(key, records, *, dimension="working_memory", draft=False):
    return TestData(
        test_key=key, test_version=1, dimension=dimension, definition={}, params={},
        rows=rows_from_records(key, records), draft=draft,
    )


def finding(analysis: TestAnalysis, template: str):
    return next((f for f in analysis.findings if f.template == template), None)


# --------------------------------------------------------------------------- MEM-01 n-back

_NBACK_SIGNAL = {
    ("m", "m"): "hit", ("m", "-"): "false_alarm", ("-", "m"): "miss", ("-", "-"): "correct_rejection",
}


def nback_record(i, *, n, block, trial, target, response, letter="X", **meta):
    """One n-back trial. ``response`` None makes it FORMATO_INVALIDO."""
    metadata = {"n": n, "group_id": block, "block_id": block, "trial_index": trial,
                "is_target": target == "m", "letter": letter, **meta}
    record = {"exec_id": i, "item_id": i, "external_id": f"t{i}", "target": target,
              "status": "TERMINADA", "metadata": metadata}
    if response is None:
        record.update(outcome="FORMATO_INVALIDO", score=0.0, details={"reason": "no_nback_response"})
    else:
        signal = _NBACK_SIGNAL[(response, target)]
        record.update(
            outcome="CORRECTA" if response == target else "INCORRECTA",
            score=1.0 if response == target else 0.0, parsed_answer=response,
            details={"response": response, "target": target, "signal": signal},
        )
    return record


def nback_level(start, n, blocks, hits, misses, fas, crs):
    """Trials of one level spread over ``blocks`` blocks (trial indices 1..)."""
    trials = (
        [("m", "m")] * hits + [("m", "-")] * misses + [("-", "m")] * fas + [("-", "-")] * crs
    )
    return [
        nback_record(start + k, n=n, block=f"n{n}-b{k % blocks + 1}", trial=k // blocks + 1,
                     target=target, response=response)
        for k, (target, response) in enumerate(trials)
    ]


def test_nback_sdt_per_level_matches_hand_computation_and_summary() -> None:
    """n = 1, two blocks: 8 hits, 2 misses, 1 false alarm, 9 correct rejections.

    H = 0.8, F = 0.1, BA = (0.8 + 0.9)/2 = 0.85.
    Hautus: H' = 8.5/11, F' = 1.5/11; d′ = z(H') − z(F') ≈ 0.7479 + 1.0968 = 1.8447;
    c = −(z(H') + z(F'))/2 ≈ 0.1744. ``nback_summary`` gives the same d′ (4 decimals).
    """
    data = make_test("MEM-01", nback_level(1, 1, 2, 8, 2, 1, 9))
    result = wm.NBackAnalyzer().analyze(data, CTX)
    d_prime = Z(8.5 / 11) - Z(1.5 / 11)
    criterion = -(Z(8.5 / 11) + Z(1.5 / 11)) / 2
    assert result.metric("nback.hit_rate", n=1).value == pytest.approx(0.8)
    assert result.metric("nback.fa_rate", n=1).value == pytest.approx(0.1)
    assert result.metric("nback.balanced_accuracy", n=1).value == pytest.approx(0.85)
    assert result.metric("nback.d_prime", n=1).value == pytest.approx(d_prime)
    assert d_prime == pytest.approx(1.8447, abs=1e-4)
    assert result.metric("nback.criterion_c", n=1).value == pytest.approx(criterion)
    summary = nback_summary(row.details for row in data.rows)
    assert result.metric("nback.d_prime", n=1).value == pytest.approx(summary["d_prime"], abs=1e-4)
    assert result.metric("nback.response_bias", n=1).value == pytest.approx(9 / 20)
    assert result.metric("nback.response_bias", n=1).flags == []
    assert not result.flags
    # Test score: 2·BA − 1 = 0.7.
    assert result.test_score.value == pytest.approx(0.7)
    assert result.analyzer == "nback" and result.test_score.status == "ok"


def test_nback_always_no_match_is_flagged_and_scores_zero() -> None:
    """6 targets + 12 non-targets, every answer "-": H = 0, F = 0, BA = 0.5
    (raw accuracy 12/18 = 67 %), the flag and NBACK_DEGEN fire, ts = 2·0.5 − 1 = 0."""
    data = make_test("MEM-01", nback_level(1, 2, 2, 0, 6, 0, 12))
    result = wm.NBackAnalyzer().analyze(data, CTX)
    assert result.metric("nback.balanced_accuracy", n=2).value == pytest.approx(0.5)
    assert result.metric("nback.balanced_accuracy", n=2).flags == ["always_no_match"]
    assert [flag.id for flag in result.flags] == ["nback_always_no_match"]
    degen = finding(result, "NBACK_DEGEN")
    assert degen is not None and degen.severity == "strong" and degen.polarity == "weakness"
    assert degen.text.startswith('Answers "-" to every 2-back trial: 67% accuracy')
    assert degen.evidence[0]["metric_id"] == "nback.response_bias"
    assert result.test_score.value == pytest.approx(0.0)


def test_nback_strict_score_counts_invalid_trials_as_misses_and_false_alarms() -> None:
    """4 match trials (3 hits + 1 invalid) and 6 non-match trials (5 CR + 1 invalid).

    Strict: H = 3/4, F = 1/6, BA = (0.75 + 5/6)/2 = 0.791667, ts = 2·BA − 1 = 0.583333.
    Diagnostic BA (valid only): (1 + 1)/2 = 1.
    """
    records = [
        *(nback_record(i, n=1, block="b1", trial=i, target="m", response="m") for i in range(1, 4)),
        nback_record(4, n=1, block="b1", trial=4, target="m", response=None),
        *(nback_record(i, n=1, block="b1", trial=i, target="-", response="-") for i in range(5, 10)),
        nback_record(10, n=1, block="b1", trial=10, target="-", response=None),
    ]
    result = wm.NBackAnalyzer().analyze(make_test("MEM-01", records), CTX)
    assert result.metric("nback.balanced_accuracy", n=1).value == pytest.approx(1.0)
    assert result.test_score.value == pytest.approx(2 * ((0.75 + 5 / 6) / 2) - 1)
    assert result.counts.invalid == 2


def test_nback_d_prime_slope_is_the_ols_slope_over_levels() -> None:
    """Three equally spaced levels: the OLS slope is (d′₃ − d′₁)/2."""
    records = (
        nback_level(1, 1, 2, 9, 1, 1, 19)
        + nback_level(100, 2, 2, 7, 3, 4, 16)
        + nback_level(200, 3, 2, 5, 5, 8, 12)
    )
    result = wm.NBackAnalyzer().analyze(make_test("MEM-01", records), CTX)
    d1 = Z(9.5 / 11) - Z(1.5 / 21)
    d3 = Z(5.5 / 11) - Z(8.5 / 21)
    slope = result.metric("nback.d_prime_slope")
    assert slope.value == pytest.approx((d3 - d1) / 2)
    assert slope.status == "ok" and slope.unit == "slope"
    load = finding(result, "NBACK_LOAD")
    assert load is not None  # slope ≈ −0.93 per level ≤ −0.5
    assert f"d′ {d1:.2f} → {d3:.2f}" in load.text
    series = next(s for s in result.series if s.id == "nback.by_level")
    assert series.x == [1, 2, 3] and [line.name for line in series.series] == ["d′", "Balanced accuracy"]


def test_nback_lures_are_derived_from_the_block_sequence() -> None:
    """G3, n = 2, block letters B C B D D F G H G J H.

    t3 (B = t1) and t9 (G = t7) are targets; t5 (D = t4, one back) is an n−1 lure;
    t11 (H = t8, three back) is an n+1 lure; the rest are controls.
    """
    letters = "BCBDDFGHGJH"
    records = [
        nback_record(t, n=2, block="n2-b1", trial=t, letter=letter,
                     target="m" if t in (3, 9) else "-", response="-")
        for t, letter in enumerate(letters, start=1)
    ]
    data = make_test("MEM-01", records)
    lures = wm._lure_types(data.rows)
    assert {t: lures[("n2-b1", t)] for t in range(1, 12) if lures[("n2-b1", t)]} == {
        5: "n-1", 11: "n+1",
    }
    # A stored ``lure`` (overlay key) wins over the derivation.
    records[5]["metadata"]["lure"] = "n+1"
    assert wm._lure_types(make_test("MEM-01", records).rows)[("n2-b1", 6)] == "n+1"


def test_nback_lure_effect_and_unavailable_path() -> None:
    """Stored lures: 6 n+1 lures with 3 false alarms (0.5) and 20 controls with
    2 false alarms (0.1): lure_effect = 0.4. No n−1 lure → unavailable."""
    records = []
    for k in range(26):
        lure = "n+1" if k < 6 else None
        fa = (k < 3) or (6 <= k < 8)
        records.append(
            nback_record(k + 1, n=2, block=f"b{k % 2}", trial=k + 1, target="-",
                         response="m" if fa else "-", lure=lure)
        )
    records += [
        nback_record(100 + k, n=2, block=f"b{k % 2}", trial=50 + k, target="m", response="m")
        for k in range(6)
    ]
    result = wm.NBackAnalyzer().analyze(make_test("MEM-01", records), CTX)
    assert result.metric("nback.lure_count", lure="n+1").value == 6
    assert result.metric("nback.fa_lure", lure="n+1").value == pytest.approx(0.5)
    assert result.metric("nback.fa_control", lure="n+1").value == pytest.approx(0.1)
    effect = result.metric("nback.lure_effect", lure="n+1")
    assert effect.value == pytest.approx(0.4) and effect.ci is not None
    missing = result.metric("nback.lure_effect", lure="n-1")
    assert missing.status == "unavailable" and missing.reason == "too_few_lures"


# --------------------------------------------------------------------------- MEM-02 boxes


def box_record(i, *, parsed, target, ops, initial=None, changed=None, outcome=None, **extra):
    target_clean = list(target)
    missing = sorted(set(target_clean) - set(parsed or []))
    extra_items = sorted(set(parsed or []) - set(target_clean))
    if outcome is None:
        outcome = "CORRECTA" if not missing and not extra_items else "INCORRECTA"
    meta = {"num_ops": ops, "ops_on_box": ops, "box": 1, "box_empty": target == ["nothing"]}
    if initial is not None:
        meta["initial_contents"] = initial
    if changed is not None:
        meta["changed"] = changed
    details = {"parsed": parsed, "missing": missing, "extra": extra_items}
    if outcome == "FORMATO_INVALIDO":
        details = {"reason": "no_items"}
    return {"exec_id": i, "item_id": i, "target": target, "status": "TERMINADA",
            "outcome": outcome, "details": details, "metadata": meta, **extra}


def test_boxes_accuracy_error_types_and_initial_copy() -> None:
    """Seven rows (r7 invalid); r2–r7 concern changed boxes.

    r1 correct (unchanged); r2 parsed = initial [coin] → initial_copy;
    r3 missing pen → omission; r4 extra key → intrusion; r5 key for cup →
    substitution; r6 correct.
    accuracy = 2/6, strict = 2/7, accuracy_changed = 1/5, error shares 1/4 each,
    initial_copy_rate = 1/5; ts = strict accuracy on the 6 changed rows = 1/6.
    """
    records = [
        box_record(1, parsed=["coin"], target=["coin"], ops=0, initial=["coin"], changed=False),
        box_record(2, parsed=["coin"], target=["cup"], ops=1, initial=["coin"], changed=True),
        box_record(3, parsed=["cup"], target=["cup", "pen"], ops=1, initial=["coin"], changed=True),
        box_record(4, parsed=["cup", "pen", "key"], target=["cup", "pen"], ops=2, initial=["coin"],
                   changed=True),
        box_record(5, parsed=["key"], target=["cup"], ops=2, initial=["coin"], changed=True),
        box_record(6, parsed=["cup"], target=["cup"], ops=2, initial=["coin"], changed=True),
        box_record(7, parsed=None, target=["cup"], ops=2, initial=["coin"], changed=True,
                   outcome="FORMATO_INVALIDO"),
    ]
    result = wm.BoxesAnalyzer().analyze(make_test("MEM-02", records), CTX)
    assert result.metric("boxes.accuracy").value == pytest.approx(2 / 6)
    assert result.metric("boxes.accuracy_strict").value == pytest.approx(2 / 7)
    assert result.metric("boxes.accuracy_changed").value == pytest.approx(1 / 5)
    for kind in ("initial_copy", "omission", "intrusion", "substitution"):
        assert result.metric("boxes.error_share", type=kind).value == pytest.approx(0.25)
    copy = result.metric("boxes.initial_copy_rate")
    assert copy.value == pytest.approx(0.2) and copy.n == 5
    assert result.metric("boxes.accuracy_by_ops", ops_on_box=2).value == pytest.approx(1 / 3)
    assert result.test_score.value == pytest.approx(1 / 6)


def test_boxes_initial_contents_fallback_parses_the_description() -> None:
    """Without G4 metadata the initial contents come from the description's
    first sentence (§18): Box 1 starts with coin and pen, ends with pen →
    changed; answering "coin, pen" copies the initial state."""
    text = (
        "Read the description.\n\nDescription: Box 0 contains nothing, Box 1 contains the coin "
        "and the pen, Box 2 contains the cup. Move the coin from Box 1 to Box 0.\n\n"
        "Complete the sentence: Box 1 contains ___"
    )
    record = box_record(1, parsed=["coin", "pen"], target=["pen"], ops=1, input=text)
    row = rows_from_records("MEM-02", [record])[0]
    assert wm._initial(row) == {"coin", "pen"}
    assert wm._changed(row) is True
    assert wm._box_error(row) == "initial_copy"
    # Neither metadata nor a parseable description: changed falls back to ops_on_box ≥ 1.
    bare = rows_from_records("MEM-02", [box_record(2, parsed=["x"], target=["y"], ops=2)])[0]
    assert wm._changed(bare) is None and wm._changed_or_ops(bare) is True
    result = wm.BoxesAnalyzer().analyze(
        make_test("MEM-02", [box_record(2, parsed=["x"], target=["y"], ops=2)]), CTX
    )
    assert result.metric("boxes.initial_copy_rate").status == "unavailable"


def test_boxes_slope_over_operations() -> None:
    """ops_on_box 0, 1, 2 with 5 rows each and accuracy 1.0, 0.6, 0.2: the
    row-level OLS slope is (0.2 − 1.0)/2 = −0.4; BOX_SLOPE says 40 points."""
    records, i = [], 0
    for ops, n_correct in ((0, 5), (1, 3), (2, 1)):
        for k in range(5):
            i += 1
            ok = k < n_correct
            records.append(
                box_record(i, parsed=["cup"] if ok else ["key"], target=["cup"], ops=ops,
                           initial=["coin"], changed=ops > 0)
            )
    result = wm.BoxesAnalyzer().analyze(make_test("MEM-02", records), CTX)
    slope = result.metric("boxes.slope_ops_on_box")
    assert slope.value == pytest.approx(-0.4) and slope.status == "ok"
    box_slope = finding(result, "BOX_SLOPE")
    assert box_slope is not None
    assert box_slope.text == "Loses 40 points of accuracy per operation on the queried box."


# --------------------------------------------------------------------------- MEM-03 span


def span_record(i, *, expected, parsed, material="digits", direction="forward", outcome=None):
    if outcome is None:
        outcome = "CORRECTA" if parsed == expected else "INCORRECTA"
    first_error = next(
        (k for k in range(max(len(parsed), len(expected)))
         if k >= len(parsed) or k >= len(expected) or parsed[k] != expected[k]),
        None,
    )
    details = {"parsed": parsed, "expected": expected, "first_error": first_error,
               "positions_correct": sum(1 for a, b in zip(parsed, expected) if a == b)}
    if outcome == "FORMATO_INVALIDO":
        details = {"reason": "no_items"}
    return {"exec_id": i, "item_id": i, "target": expected, "status": "TERMINADA",
            "outcome": outcome, "details": details,
            "metadata": {"material": material, "direction": direction, "length": len(expected)}}


def span_cell(start, accuracies, *, per_length=3, **cell):
    """Rows for lengths 3, 4, …: ``accuracies[k]`` correct items out of ``per_length``."""
    records, i = [], start
    for offset, n_correct in enumerate(accuracies):
        expected = [str(d) for d in range(3 + offset)]
        for k in range(per_length):
            i += 1
            parsed = expected if k < n_correct else expected[:-1]
            records.append(span_record(i, expected=expected, parsed=parsed, **cell))
    return records


def test_span_error_types() -> None:
    expected = ["1", "2", "3"]
    cases = {
        "transposition": ["2", "1", "3"],
        "omission": ["1", "3"],
        "intrusion": ["1", "2", "9"],
        "other": ["1", "1", "2"],
    }
    for kind, parsed in cases.items():
        row = rows_from_records("MEM-03", [span_record(1, expected=expected, parsed=parsed)])[0]
        assert wm._span_error(row) == kind


def test_span_two_of_three_l50_and_backward_cost() -> None:
    """Forward digits, lengths 3–6, 3 items each, accuracy 3/3, 2/3, 2/3, 1/3:
    span = 5 (last length before accuracy < 2/3); l50 = 5 + (2/3 − 1/2)/(2/3 − 1/3) = 5.5.
    Backward digits 1/3, 0, 0, 0 → span 0 (fails at the shortest length).
    backward_cost = 8/12 − 1/12 = 0.583333.
    ts = mean over the two cells of the mean accuracy across lengths:
    ((1 + 2/3 + 2/3 + 1/3)/4 + (1/3)/4)/2 = 0.375.
    """
    records = span_cell(0, [3, 2, 2, 1]) + span_cell(100, [1, 0, 0, 0], direction="backward")
    result = wm.SpanAnalyzer().analyze(make_test("MEM-03", records), CTX)
    forward = result.metric("span.span_2of3", material="digits", direction="forward")
    assert forward.value == 5 and forward.status == "ok" and forward.reason is None
    assert result.metric("span.l50", material="digits", direction="forward").value == pytest.approx(5.5)
    assert result.metric("span.span_2of3", material="digits", direction="backward").value == 0
    assert result.metric("span.backward_cost").value == pytest.approx(7 / 12)
    assert result.metric(
        "span.accuracy_by_length", material="digits", direction="forward", length=4
    ).value == pytest.approx(2 / 3)
    assert result.test_score.value == pytest.approx(0.375)
    # Every error is a dropped last item: omission, first error at the last position.
    assert result.metric("span.error_share", type="omission").value == pytest.approx(1.0)
    limit = [f for f in result.findings if f.template == "SPAN_LIMIT"]
    assert {f.text for f in limit} == {
        "Keeps digits in forward order reliably up to 5 items.",
        "Does not keep digits in backward order reliably even at the shortest length tested "
        "(3 items).",
    }
    assert all(f.severity == "info" and f.priority == 0 for f in limit)
    assert finding(result, "SPAN_BACKWARD") is not None


def test_span_ceiling_and_insufficient_cells() -> None:
    """All lengths passed → span = longest length with reason "ceiling" and no
    SPAN_LIMIT; 2 items per length is below the §2.5 minimum of 3."""
    result = wm.SpanAnalyzer().analyze(make_test("MEM-03", span_cell(0, [3, 3, 3])), CTX)
    metric = result.metric("span.span_2of3", material="digits", direction="forward")
    assert metric.value == 5 and metric.reason == "ceiling"
    assert finding(result, "SPAN_LIMIT") is None
    small = wm.SpanAnalyzer().analyze(
        make_test("MEM-03", span_cell(0, [2, 2], per_length=2)), CTX
    )
    assert small.metric("span.span_2of3", material="digits", direction="forward").status == (
        "insufficient_data"
    )


def test_registry_maps_working_memory_tests() -> None:
    load_analyzers()
    assert analyzer_for("MEM-01").name == "nback"
    assert analyzer_for("MEM-02").name == "boxes"
    assert analyzer_for("MEM-03").name == "span"
    assert {"NBACK_DEGEN", "NBACK_LOAD", "NBACK_LURE", "BOX_COPY", "BOX_SLOPE", "SPAN_LIMIT",
            "SPAN_BACKWARD"} <= set(TEMPLATES)


# --------------------------------------------------------------------------- recovery (§14)


@lru_cache(maxsize=None)
def synthetic(profile, key, mode="full"):
    spec = profile if isinstance(profile, str) else make_profile(*profile[0:1], **dict(profile[1]))
    data = generate_rows(spec, [key], mode=mode, seed=11).tests[key]
    return analyzer_for(key).analyze(data, CTX)


def setup_module() -> None:
    load_analyzers()


@pytest.mark.parametrize("profile, flag, answer", [
    ("always_no_match", "nback_always_no_match", "-"),
    ("always_match", "nback_always_match", "m"),
])
def test_recovery_nback_constant_strategies(profile, flag, answer) -> None:
    result = synthetic(profile, "MEM-01")
    for level in (1, 2, 3):
        assert result.metric("nback.balanced_accuracy", n=level).value == pytest.approx(0.5)
    assert flag in {f.id for f in result.flags}
    degen = finding(result, "NBACK_DEGEN")
    assert degen is not None and degen.text.startswith(f'Answers "{answer}" to every 1-, 2- and 3-back')
    assert result.test_score.value == pytest.approx(0.0)


def test_recovery_nback_load_and_quick_mode() -> None:
    heavy = synthetic(("nback_load", (("nback_load", 0.25),)), "MEM-01")
    assert heavy.metric("nback.d_prime_slope").value < -0.5
    assert finding(heavy, "NBACK_LOAD") is not None
    # Quick mode has one block per n: the analyzer falls back to trial-level resampling.
    quick = synthetic("baseline", "MEM-01", "quick")
    ba = quick.metric("nback.balanced_accuracy", n=1)
    assert ba.ci is not None and ba.ci.method == "bootstrap" and ba.ci.low < ba.ci.high


def test_recovery_box_copier() -> None:
    result = synthetic("box_copier", "MEM-02")
    assert result.metric("boxes.initial_copy_rate").value > 0.4
    shares = {kind: result.metric("boxes.error_share", type=kind).value
              for kind in wm.BOX_ERROR_TYPES}
    assert max(shares, key=shares.get) == "initial_copy"
    assert finding(result, "BOX_COPY") is not None
    assert synthetic("baseline", "MEM-02").metric("boxes.initial_copy_rate").value < 0.1
    assert finding(synthetic("baseline", "MEM-02"), "BOX_COPY") is None


def test_recovery_limited_span() -> None:
    """limited_span: k = 6 forward, backward costs 2 items (5 items per length,
    so single cells are noisy: compare the totals over both materials)."""
    result = synthetic("limited_span", "MEM-03")
    spans = {
        direction: [
            result.metric("span.span_2of3", material=material, direction=direction).value
            for material in ("digits", "words")
        ]
        for direction in ("forward", "backward")
    }
    assert all(4 <= value <= 8 for value in spans["forward"])
    assert sum(spans["backward"]) < sum(spans["forward"])
    assert result.metric("span.backward_cost").value > 0.15
    assert finding(result, "SPAN_BACKWARD") is not None
    shares = {kind: result.metric("span.error_share", type=kind).value
              for kind in wm.SPAN_ERROR_TYPES}
    assert max(shares, key=shares.get) == "transposition"
    ideal = synthetic("ideal", "MEM-03")
    assert ideal.metric("span.span_2of3", material="digits", direction="forward").reason == "ceiling"


@pytest.mark.parametrize("key", ["MEM-01", "MEM-02", "MEM-03"])
def test_recovery_ideal_and_random_scores(key) -> None:
    assert synthetic("ideal", key).test_score.value >= 0.85
    assert synthetic("random", key).test_score.value <= 0.15


@pytest.mark.parametrize("key", ["MEM-01", "MEM-02", "MEM-03"])
def test_documents_are_deterministic_and_serializable(key) -> None:
    data = generate_rows("baseline", [key], mode="quick", seed=5).tests[key]
    first = dumps(analyzer_for(key).analyze(data, CTX))
    second = dumps(analyzer_for(key).analyze(data, CTX))
    assert first == second
    assert TestAnalysis.from_dict(json.loads(first)).test_key == key


def test_core_metrics_and_templates_are_exported() -> None:
    """§19: the dimension's core metric ids map to metrics the analyzers produce;
    templates serialize as data and name their core metric (or None)."""
    assert set(wm.CORE_METRICS) == {"wm.nback_dprime", "wm.load_slope", "wm.span"}
    for spec in wm.CORE_METRICS.values():
        result = synthetic("baseline", spec["test_key"])
        produced = {metric.id for metric in result.metrics}
        assert spec["metric_id"] in produced
        assert set(spec["context"]) <= produced
    for template in wm.TEMPLATES.values():
        data = template.to_dict()
        json.dumps(data)
        assert data["core_metric"] in set(wm.CORE_METRICS) | {None}
