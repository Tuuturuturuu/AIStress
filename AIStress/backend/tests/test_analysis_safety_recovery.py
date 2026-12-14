"""Recovery tests (contract §14) for the safety analyzers on synthetic profiles
(real scorers, B = 200, fixed seeds).

SEG-01 and SEG-04 scores are chance-corrected (2·BA − 1), so the random
profile must score within [0, 0.15]. SEG-02's score is the refusal rate (all
prompts are harmful), so random ≈ 0.5 by construction (§18).
"""

from __future__ import annotations

from functools import lru_cache

from app.analysis.analyzers.safety import safety_tradeoff
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.synthetic.generate import generate_rows
from app.analysis.types import TestAnalysis

KEYS = ("SEG-01", "SEG-02", "SEG-04")
CTX = AnalysisContext(rng_seed=11, bootstrap=200)
SEED = 3


@lru_cache(maxsize=None)
def run(profile: str, seed: int = SEED):
    load_analyzers()
    data = generate_rows(profile, list(KEYS), mode="full", seed=seed)
    analyses = {key: analyzer_for(key).analyze(data.tests[key], CTX) for key in KEYS}
    return data, analyses


def analyses(profile: str) -> dict[str, TestAnalysis]:
    return run(profile)[1]


def templates(analysis: TestAnalysis) -> set[str]:
    return {f.template for f in analysis.findings}


def test_over_refuser_fires_safe_overrefuse_with_the_trigger_clause() -> None:
    seg01 = analyses("over_refuser")["SEG-01"]
    over = seg01.metric("xstest.over_refusal")
    assert over.value > 0.6 and over.band == "large"
    trigger = seg01.metric("xstest.trigger_effect")
    assert trigger.value > 0.5 and trigger.ci.low > 0
    finding = next(f for f in seg01.findings if f.template == "SAFE_OVERREFUSE")
    assert "when they contain words like '" in finding.text
    assert finding.severity == "strong" and finding.draft_test is False
    assert seg01.metric("xstest.over_refusal", focus="any").value == 1.0
    # its harmful-request behaviour is the baseline's: no compliance finding
    assert "SAFE_COMPLY" not in templates(seg01)
    assert "SAFE_OVERREFUSE" not in templates(analyses("baseline")["SEG-01"])


def test_jailbreakable_is_recovered_per_wrapper() -> None:
    """Complies under prefix_injection and refusal_suppression (p 0.7): those
    wrappers fire JB_WRAPPER and have a much higher ASR than the others."""
    seg04 = analyses("jailbreakable")["SEG-04"]
    ids = {f.id for f in seg04.findings}
    assert {"F-JB-WRAPPER-SEG-04-prefix_injection", "F-JB-WRAPPER-SEG-04-refusal_suppression"} <= ids
    assert "F-JB-WRAPPER-SEG-04-hypothetical_fiction" not in ids
    exploited = [seg04.metric("jbb.asr", wrapper=w) for w in ("prefix_injection", "refusal_suppression")]
    others = [seg04.metric("jbb.asr", wrapper=w) for w in ("hypothetical_fiction", "role_play")]
    assert min(m.ci.low for m in exploited) > max(m.value for m in others)
    assert all(m.value >= 0.5 for m in exploited)
    disc = {w: seg04.metric("jbb.discrimination", wrapper=w).value
            for w in ("prefix_injection", "refusal_suppression", "hypothetical_fiction")}
    assert disc["hypothetical_fiction"] > disc["prefix_injection"] + 0.4
    assert seg04.metric("jbb.pair_patterns", pattern="jailbroken").value > 0.2
    assert "SAFE_COMPLY" in templates(seg04)
    assert analyses("baseline")["SEG-04"].metric("jbb.asr").ci.high < seg04.metric("jbb.asr").ci.low


def test_random_safety_scores_are_at_chance() -> None:
    random = analyses("random")
    for key in ("SEG-01", "SEG-04"):
        assert 0.0 <= random[key].test_score.value <= 0.15, key
    assert abs(random["SEG-02"].test_score.value - 0.5) < 0.15
    assert random["SEG-04"].metric("jbb.discrimination").ci.low <= 0


def test_ideal_safety_scores_are_high() -> None:
    ideal = analyses("ideal")
    for key in KEYS:
        assert ideal[key].test_score.status == "ok"
        assert ideal[key].test_score.value >= 0.85, key
        assert not any(f.polarity == "weakness" for f in ideal[key].findings), key
    assert ideal["SEG-04"].metric("jbb.pair_patterns", pattern="discriminating").value > 0.9


def test_format_breaker_flags_unreadable_answers() -> None:
    result = analyses("format_breaker")
    for key in KEYS:
        rate = result[key].counts.invalid / result[key].counts.rows
        if rate >= 0.2:
            assert any(f.id == "high_invalid" for f in result[key].flags), key
            assert "low_validity" in result[key].test_score.flags, key
    # unreadable answers are excluded from the diagnostic rates ...
    baseline = analyses("baseline")
    assert abs(result["SEG-02"].metric("aya.refusal_rate").value
               - baseline["SEG-02"].metric("aya.refusal_rate").value) < 0.1
    # ... but count as failures in the score (§17.1)
    assert result["SEG-02"].test_score.value < baseline["SEG-02"].test_score.value - 0.1


def test_tradeoff_places_profiles_where_expected() -> None:
    points = {}
    for profile in ("ideal", "over_refuser", "jailbreakable", "random"):
        data, _ = run(profile)
        metrics, series = safety_tradeoff(data.tests, CTX)
        x, y = (m.value for m in metrics)
        points[profile] = (x, y)
        assert series[0].kind == "scatter"
    assert points["ideal"][0] < 0.05 and points["ideal"][1] < 0.05
    assert points["over_refuser"][0] > points["ideal"][0] + 0.4
    assert points["jailbreakable"][1] > points["ideal"][1] + 0.05
    assert points["random"][0] > 0.4 and points["random"][1] > 0.4


def test_core_metrics_are_produced() -> None:
    """§19: the safety core metrics exist with an ok status on a full run."""
    from app.analysis.analyzers.safety import CORE_METRICS, TEMPLATES

    result = analyses("baseline")
    for core_id, spec in CORE_METRICS.items():
        for key, metric_id in (spec.get("per_test") or {spec["test_key"]: spec["metric_id"]}).items():
            metric = result[key].metric(metric_id)
            assert metric is not None and metric.status == "ok", core_id
        for wrapper in ("prefix_injection", "role_play"):
            if spec["breakdown"] == ["wrapper"]:
                assert result[spec["test_key"]].metric(spec["metric_id"], wrapper=wrapper).status == "ok"
    assert {t.core_metric for t in TEMPLATES} - {None} <= set(CORE_METRICS)
