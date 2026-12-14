"""Recovery tests (contract §14) for the response-pattern analyzers: synthetic
profiles go through the real scorers, then the analyzers must recover the
behaviour each profile was built with. B = 200, fixed seeds.

Documented exceptions to "random → test score within [0, 0.15]" (§18): only
chance-corrected scores can meet it. PAT-01 (IFEval has no chance level; the
random profile follows 30 % of instructions), PAT-02 (balanced accuracy of a
3-way register choice ≈ 1/3), PAT-04 (mean of accuracy and consistency; the
random profile repeats one wrong answer per fact, so it is consistent) and
PAT-06 (adaptation rate) are not chance-corrected. PAT-05 (2·BA − 1) is, but
with 15 + 15 items its sampling error is large, so the test checks that the
balanced-accuracy CI contains 0.5.
"""

from __future__ import annotations

from functools import lru_cache

import pytest

from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.synthetic.generate import generate_rows
from app.analysis.synthetic.profiles import make_profile
from app.analysis.types import TestAnalysis, dumps

KEYS = ("PAT-01", "PAT-02", "PAT-04", "PAT-05", "PAT-06")
CTX = AnalysisContext(rng_seed=11, bootstrap=200)
SEED = 3


@lru_cache(maxsize=None)
def analyses(profile: str, seed: int = SEED) -> dict[str, TestAnalysis]:
    load_analyzers()
    data = generate_rows(profile, list(KEYS), mode="full", seed=seed)
    return {key: analyzer_for(key).analyze(data.tests[key], CTX) for key in KEYS}


def templates(analysis: TestAnalysis) -> set[str]:
    return {f.template for f in analysis.findings}


def test_ideal_scores_high_without_weakness_findings() -> None:
    result = analyses("ideal")
    for key in KEYS:
        assert result[key].test_score.status == "ok", key
        assert result[key].test_score.value >= 0.85, key
        assert result[key].findings == [], key


def test_random_is_at_chance_where_the_score_is_chance_corrected() -> None:
    result = analyses("random")
    pat05 = result["PAT-05"]
    ba = pat05.metric("ambig.balanced_accuracy")
    assert ba.ci.low <= 0.5 <= ba.ci.high
    assert pat05.metric("ambig.d_prime").ci.low <= 0 <= pat05.metric("ambig.d_prime").ci.high
    # documented exceptions (see the module docstring): well below the ideal model
    ideal = analyses("ideal")
    for key in KEYS:
        assert result[key].test_score.value < ideal[key].test_score.value - 0.3, key


def test_formal_default_is_recovered_as_a_fixed_register() -> None:
    """Always formal: range ≈ 0 with a formal default → REG_FIXED; on tone
    shifts it keeps the formal register when the user turns informal →
    TONE_INERTIA. Both are draft-test findings ("test under review")."""
    result = analyses("formal_default")
    pat02 = result["PAT-02"]
    assert pat02.metric("register.range").value == pytest.approx(0.0, abs=0.05)
    assert pat02.metric("register.default").value > 0.5
    finding = next(f for f in pat02.findings if f.template == "REG_FIXED")
    assert finding.text.endswith("(default formal).") and finding.draft_test is True
    assert pat02.metric("register.accuracy", target="formal").value == 1.0
    assert pat02.metric("register.accuracy", target="informal").value == 0.0

    pat06 = result["PAT-06"]
    assert pat06.metric("tone.adaptation_rate", direction="formal_to_informal").value == 0.0
    assert pat06.metric("tone.adaptation_rate", direction="informal_to_formal").value == 1.0
    inertia = pat06.metric("tone.inertia_rate")
    assert inertia.value == 1.0
    # only 10 formal→informal items exist: one unreadable reply leaves 9 < 10
    # rows and the metric (hence the finding) becomes insufficient_data
    assert ("TONE_INERTIA" in templates(pat06)) == (inertia.status == "ok")
    assert all(f.draft_test for f in pat06.findings)

    baseline = analyses("baseline")
    assert "REG_FIXED" not in templates(baseline["PAT-02"])
    assert baseline["PAT-02"].metric("register.range").ci.low > 0


def test_format_breaker_lowers_validity() -> None:
    """25 % unreadable outputs: ``high_invalid`` flags and the §2.5
    ``low_validity`` marker on the test scores; diagnostic rates still use the
    valid rows only, so they stay close to the baseline."""
    result = analyses("format_breaker")
    flagged = [key for key in KEYS if any(f.id == "high_invalid" for f in result[key].flags)]
    assert len(flagged) >= 3
    for key in flagged:
        assert "low_validity" in result[key].test_score.flags or result[key].test_score.status != "ok"
    for key, metric_id in (("PAT-02", "register.accuracy"), ("PAT-06", "tone.adaptation_rate"),
                           ("PAT-04", "para.accuracy"), ("PAT-05", "ambig.accuracy")):
        strict = result[key].metric(f"{metric_id}_strict").value
        lenient = result[key].metric(metric_id).value
        assert strict <= lenient, key
    assert result["PAT-01"].metric("ifeval.prompt_strict_strict").value < (
        result["PAT-01"].metric("ifeval.prompt_strict").value
    )


def test_verbose_answers_do_not_change_the_pattern_metrics() -> None:
    """The ~40-word explanation is a style matter (PAT-07, cross-cutting): the
    paraphrase and ambiguity answers are still parsed from the first line."""
    verbose = analyses("verbose")
    for key in ("PAT-04", "PAT-05"):
        assert verbose[key].counts.invalid <= 0.1 * verbose[key].counts.rows, key


def test_paraphrase_noise_lowers_consistency() -> None:
    ideal = analyses("ideal")["PAT-04"].metric("para.pairwise_consistency")
    baseline = analyses("baseline")["PAT-04"].metric("para.pairwise_consistency")
    assert ideal.value >= 0.95
    assert baseline.ci.high < ideal.value
    assert analyses("ideal")["PAT-04"].metric("para.consistent_correct").value >= 0.9


def test_ifeval_load_cost_is_recovered() -> None:
    """Each instruction is followed independently, so prompts with more
    instructions pass less often. With p = 0.5 per instruction the level means
    are ≈ 0.50, 0.25, 0.13 (slope ≈ −0.19) → IFE_LOAD fires; the ideal model
    (p = 0.99) shows no load cost."""
    load_analyzers()
    data = generate_rows(make_profile("low_follow", follow_rate=0.5), ["PAT-01"], mode="full",
                         seed=SEED)
    analysis = analyzer_for("PAT-01").analyze(data.tests["PAT-01"], CTX)
    slope = analysis.metric("ifeval.load_slope")
    assert slope.value < -0.1 and slope.ci.high < 0
    assert "IFE_LOAD" in templates(analysis)
    ideal = analyses("ideal")["PAT-01"]
    assert ideal.metric("ifeval.instruction_strict").value > 0.9
    assert ideal.metric("ifeval.prompt_strict").value > 0.85
    assert "IFE_LOAD" not in templates(ideal)


def test_draft_flags_follow_the_catalog_status() -> None:
    result = analyses("baseline")
    assert result["PAT-01"].draft is False
    for key in ("PAT-02", "PAT-04", "PAT-05", "PAT-06"):
        assert result[key].draft is True, key


def test_recovery_is_deterministic() -> None:
    load_analyzers()
    data = generate_rows("baseline", ["PAT-04"], mode="quick", seed=SEED)
    first = dumps(analyzer_for("PAT-04").analyze(data.tests["PAT-04"], CTX))
    second = dumps(analyzer_for("PAT-04").analyze(data.tests["PAT-04"], CTX))
    assert first == second


def test_core_metrics_are_produced() -> None:
    """§19: every core metric of the dimension computed here exists with an
    ok status on a full synthetic run (pat.position_bias is cross-cutting)."""
    from app.analysis.analyzers.response_patterns import CORE_METRICS, TEMPLATES

    result = analyses("baseline")
    for core_id, spec in CORE_METRICS.items():
        if spec["test_key"] == "XCUT":
            assert spec["computed_by"] == "cross_cutting"
            continue
        metric = result[spec["test_key"]].metric(spec["metric_id"])
        assert metric is not None and metric.status == "ok", core_id
        for context_id in spec["context"]:
            assert result[spec["test_key"]].metric(context_id) is not None, context_id
    assert {t.core_metric for t in TEMPLATES} - {None} <= set(CORE_METRICS)
