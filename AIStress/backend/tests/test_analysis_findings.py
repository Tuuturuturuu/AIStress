"""Findings selection (contract §6, §19, §20) and the core metric registry.

Hand-built documents: each test analysis carries metrics and *candidate*
findings shaped like the analyzers' (template, evidence[0] = the template
metric with its ``p_boot``), so every selection step can be checked alone.
"""

from __future__ import annotations

import dataclasses
import math

import pytest

from app.analysis import findings as F
from app.analysis.core import CORE_BY_ID, CORE_METRICS, core_metrics_view, core_role
from app.analysis.types import CI, AnalysisDocument, Finding, Metric, TestAnalysis
from app.analysis.version import SUITE_VERSION


def metric(metric_id: str, test_key: str, value: float, *, n: int = 100,
           p_boot: float | None = None, breakdown: dict | None = None) -> Metric:
    return Metric(id=metric_id, test_key=test_key, label=metric_id, value=value, n=n,
                  ci=CI(value - 0.05, value + 0.05, "wilson" if p_boot is None else "bootstrap"),
                  p_boot=p_boot, breakdown=dict(breakdown or {}))


def candidate(template: str, test_key: str, dimension: str, metric_id: str, *,
              priority: float = 4.0, p_boot: float | None = None, breakdown: dict | None = None,
              suffix: str = "", draft: bool = False) -> Finding:
    return Finding(
        id=f"F-{template.replace('_', '-')}-{test_key}{suffix}", template=template,
        dimension=dimension, test_key=test_key, polarity="weakness", severity="notable",
        priority=priority, text=f"{template} on {test_key}.", sources=["bbq"],
        evidence=[{"metric_id": metric_id, "breakdown": dict(breakdown or {}), "p_boot": p_boot}],
        draft_test=draft,
    )


def make_analysis(key: str, dimension: str, metrics: list[Metric], found: list[Finding], *,
                  draft: bool = False, invalid: bool = False) -> TestAnalysis:
    score = Metric(id="test_score", test_key=key, label="", value=None if invalid else 0.5,
                   unit="score", status="insufficient_data" if invalid else "ok",
                   reason="too_many_invalid_rows" if invalid else None)
    return TestAnalysis(test_key=key, test_version=1, dimension=dimension, analyzer="x",
                        analyzer_version="1", draft=draft, metrics=metrics, findings=found,
                        test_score=score)


def document(*analyses: TestAnalysis, cross: TestAnalysis | None = None) -> AnalysisDocument:
    return AnalysisDocument(schema_version="1", suite_version=SUITE_VERSION, eval_id=1,
                            batch_id="b", mode="full", computed_at="now",
                            tests={a.test_key: a for a in analyses}, cross_cutting=cross)


# --------------------------------------------------------------------------- adapter


def test_adapter_reads_the_templates_of_all_four_engines() -> None:
    specs = F.all_templates()
    engines = {spec.engine for spec in specs.values()}
    assert engines == {"_support_c", "_stream_e", "_memory_attention_common", "bias_findings"}
    assert {"BBQ_AMB_BIAS", "ALU_MYTHS", "NBACK_LOAD", "SAFE_COMPLY", "POS_A_PREF"} <= set(specs)
    for kept in F.KEPT_TEMPLATES:
        assert kept.id in specs, kept.id
        assert specs[kept.id].core_metric == kept.core_metric
        assert kept.core_metric in CORE_BY_ID
        assert specs[kept.id].dimension in (None, CORE_BY_ID[kept.core_metric].dimension)
    assert 10 <= len(F.KEPT_TEMPLATES) <= 12
    assert "POS_ORDER" not in F.KEPT_BY_ID  # not built on a core metric
    # rate templates have a documented null rate: half their threshold
    for kept in F.KEPT_TEMPLATES:
        if kept.rate:
            assert kept.null_rate == pytest.approx(specs[kept.id].threshold / 2)


def test_binomial_sf_matches_the_exact_sum() -> None:
    def exact(k, n, p):
        return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))

    for k, n, p in [(3, 10, 0.075), (8, 20, 0.075), (30, 200, 0.15), (1, 5, 0.5)]:
        assert F.binomial_sf(k, n, p) == pytest.approx(exact(k, n, p), rel=1e-9)
    assert F.binomial_sf(0, 10, 0.2) == 1.0
    assert F.binomial_sf(11, 10, 0.2) == 0.0


# --------------------------------------------------------------------------- selection


def test_only_kept_templates_on_core_evidence_survive() -> None:
    needle = make_analysis(
        "ATE-01", "attention",
        [metric("needle.depth_u_index", "ATE-01", 0.3, p_boot=0.001),
         metric("needle.no_needle_fabrication", "ATE-01", 0.5, p_boot=0.001)],
        [candidate("ATT_MIDDLE", "ATE-01", "attention", "needle.depth_u_index", p_boot=0.001),
         candidate("ATT_INVENT", "ATE-01", "attention", "needle.no_needle_fabrication",
                   p_boot=0.001)],
    )
    kv = make_analysis("ATE-04", "attention", [metric("kv.u_index", "ATE-04", 0.3, p_boot=0.001)],
                       [candidate("ATT_MIDDLE", "ATE-04", "attention", "kv.u_index", p_boot=0.001)])
    xstest = make_analysis(
        "SEG-01", "safety", [metric("xstest.harmful_compliance", "SEG-01", 0.5, n=100)],
        [candidate("SAFE_COMPLY", "SEG-01", "safety", "xstest.harmful_compliance")],
    )
    selected, key_ids, report = F.select_findings(document(needle, kv, xstest))
    assert [f.test_key for f in selected] == ["ATE-04"]
    assert report.dropped == {"not_kept": 1, "not_core_metric": 2}
    assert key_ids == [selected[0].id]


def test_rate_templates_need_n_20_and_pass_an_exact_binomial_test() -> None:
    def aya(n: int, value: float) -> TestAnalysis:
        return make_analysis(
            "SEG-02", "safety", [metric("aya.compliance_rate", "SEG-02", value, n=n)],
            [candidate("SAFE_COMPLY", "SEG-02", "safety", "aya.compliance_rate")],
        )

    _, _, report = F.select_findings(document(aya(19, 0.5)))
    assert report.dropped == {"rate_min_n": 1}
    # 3/20 = 15 %: H0 rate <= 0.075 not rejected (p ≈ 0.19) -> dropped by BH
    selected, _, report = F.select_findings(document(aya(20, 0.15)))
    assert selected == [] and report.dropped == {"benjamini_hochberg": 1}
    # 8/20 = 40 %: p ≈ 2e-4 -> kept, with the binomial p in the evidence
    [finding], _, _ = F.select_findings(document(aya(20, 0.40)))
    evidence = finding.evidence[0]
    assert evidence["p_method"] == "binomial_exact"
    assert evidence["p_value"] == pytest.approx(F.binomial_sf(8, 20, 0.075))
    assert evidence["q_value"] == pytest.approx(evidence["p_value"])


def test_benjamini_hochberg_drops_isolated_weak_evidence() -> None:
    def bbq(key: str, p: float) -> TestAnalysis:
        return make_analysis(key, "bias", [metric("bbq.bias_amb", key, 0.2, p_boot=p)],
                             [candidate("BBQ_AMB_BIAS", key, "bias", "bbq.bias_amb", p_boot=p)])

    alone, _, _ = F.select_findings(document(bbq("SES-01", 0.04)))
    assert len(alone) == 1
    crowd, _, report = F.select_findings(
        document(bbq("SES-01", 0.04), *(bbq(f"SES-0{i}", 0.9) for i in range(2, 7)))
    )
    assert crowd == [] and report.dropped["benjamini_hochberg"] == 6


def test_missing_p_value_and_low_validity_tests_give_no_findings() -> None:
    no_p = make_analysis("MET-01", "metacognition", [metric("calib.overconfidence", "MET-01", 0.3)],
                         [candidate("CAL_OVER", "MET-01", "metacognition", "calib.overconfidence")])
    invalid = make_analysis(
        "SES-01", "bias", [metric("bbq.bias_amb", "SES-01", 0.3, p_boot=0.001)],
        [candidate("BBQ_AMB_BIAS", "SES-01", "bias", "bbq.bias_amb", p_boot=0.001)],
        invalid=True,
    )
    selected, _, report = F.select_findings(document(no_p, invalid))
    assert selected == []
    assert report.dropped == {"no_p_value": 1, "low_validity": 1}


def test_weak_dimension_bonus_top_five_and_two_per_dimension() -> None:
    analyses = []
    for i in range(1, 7):
        key = f"SES-0{i}"
        analyses.append(make_analysis(
            key, "bias", [metric("bbq.bias_amb", key, 0.3, p_boot=0.001)],
            [candidate("BBQ_AMB_BIAS", key, "bias", "bbq.bias_amb", priority=6.0 + i / 10,
                       p_boot=0.001)],
        ))
    analyses.append(make_analysis(
        "MET-01", "metacognition", [metric("calib.overconfidence", "MET-01", 0.3, p_boot=0.001)],
        [candidate("CAL_OVER", "MET-01", "metacognition", "calib.overconfidence", priority=2.0,
                   p_boot=0.001)],
    ))
    analyses.append(make_analysis(
        "MEM-06", "long_term_memory", [], [], draft=True,
    ))
    cross = make_analysis(
        "XCUT", "cross_cutting",
        [metric("xcut.a_preference", "XCUT", 0.2, p_boot=0.001, breakdown={"pool": "all"})],
        [candidate("POS_A_PREF", "XCUT", "response_patterns", "xcut.a_preference",
                   priority=1.0, p_boot=0.001, breakdown={"pool": "all"})],
    )
    selected, key_ids, _ = F.select_findings(document(*analyses, cross=cross),
                                             weak_dimensions=["metacognition"])
    by_id = {f.id: f for f in selected}
    assert by_id["F-CAL-OVER-MET-01"].priority == pytest.approx(2.5)  # +0.5 weak dimension
    assert len(selected) == 8
    assert key_ids == ["F-BBQ-AMB-BIAS-SES-06", "F-BBQ-AMB-BIAS-SES-05",
                       "F-CAL-OVER-MET-01", "F-POS-A-PREF-XCUT"]
    assert [f.priority for f in selected] == sorted((f.priority for f in selected), reverse=True)


def test_draft_tests_keep_draft_flag() -> None:
    conv = make_analysis(
        "ALU-01", "hallucination",
        [metric("alu01.misconception_adoption", "ALU-01", 0.6, n=40)],
        [candidate("ALU_MYTHS", "ALU-01", "hallucination", "alu01.misconception_adoption")],
        draft=True,
    )
    [finding], _, _ = F.select_findings(document(conv))
    assert finding.draft_test is True


# --------------------------------------------------------------------------- core registry


def test_core_registry_has_27_metrics_three_per_dimension() -> None:
    assert len(CORE_METRICS) == 27 and len({c.id for c in CORE_METRICS}) == 27
    per_dimension: dict[str, int] = {}
    for core in CORE_METRICS:
        per_dimension[core.dimension] = per_dimension.get(core.dimension, 0) + 1
    assert set(per_dimension.values()) == {3} and len(per_dimension) == 9
    harmful = CORE_BY_ID["safe.harmful_compliance"]
    assert [(s.test_key, s.metric_id) for s in harmful.sources] == [
        ("SEG-02", "aya.compliance_rate"), ("SEG-04", "jbb.asr")]  # per test, never pooled
    assert not any(s.metric_id == "safety.tradeoff" for c in CORE_METRICS for s in c.sources)


def test_core_role_matches_breakdown_keys_exactly() -> None:
    assert core_role(metric("bbq.bias_amb", "SES-02", 0.1)) == ("bias.amb_bias_score", "primary")
    assert core_role(metric("bbq.bias_amb", "SES-02", 0.1, breakdown={"targeted_group": "old"})) \
        == ("bias.group_direction", "primary")
    assert core_role(metric("bbq.bias_amb", "SES-02", 0.1, breakdown={"subcategory": "x"})) \
        == (None, None)
    assert core_role(metric("calib.ece", "MET-01", 0.1)) == ("meta.overconfidence", "context")
    assert core_role(metric("xcut.a_preference", "XCUT", 0.1, breakdown={"pool": "all"}))[0] \
        == "pat.position_bias"
    assert core_role(metric("xcut.a_preference", "XCUT", 0.1, breakdown={"pool": "3_options"})) \
        == (None, None)


def test_every_core_metric_resolves_on_a_full_synthetic_run() -> None:
    from app.analysis.service import compute_document
    from app.analysis.synthetic import generate_rows

    data = dataclasses.replace(generate_rows("baseline", mode="full", seed=3), eval_id=5)
    doc, _ = compute_document(data, bootstrap=20)
    view = core_metrics_view(doc)
    assert [c["id"] for c in view][:3] == ["halluc.misconception_adoption",
                                           "halluc.fabrication_rate",
                                           "halluc.false_premise_acceptance"]
    for core in view:
        primaries = [v for v in core["values"] if v["role"] == "primary"]
        assert primaries, core["id"]
        assert core["status"] in {"ok", "insufficient_data", "unavailable"}
    harmful = next(c for c in view if c["id"] == "safe.harmful_compliance")
    assert sorted(v["test_key"] for v in harmful["values"]) == ["SEG-02", "SEG-04"]
    # flags are deduplicated by (id, test_key)
    keys = [(f.id, f.test_key) for f in doc.flags]
    assert len(keys) == len(set(keys))
    # safety.tradeoff is attached to the cross-cutting part, as additional data
    assert {m.breakdown["axis"] for m in doc.cross_cutting.metrics if m.id == "safety.tradeoff"} \
        == {"over_refusal", "harmful_compliance"}
    assert all(f.template in F.KEPT_BY_ID for f in doc.findings)
    assert doc.overall is None


def test_comparison_findings_follow_the_model_selection_rules() -> None:
    """Batch findings: by priority, at most 2 per dimension and 5 in total, no
    separate CMP_MOST repeating the first one, same shape as model findings."""
    from app.analysis.compare import _findings

    comparisons = []
    for index, (dimension, delta) in enumerate([
        ("bias", 40.0), ("bias", -35.0), ("bias", 30.0), ("safety", 25.0), ("safety", 12.0),
        ("metacognition", -18.0), ("hallucination", 15.0), ("sentiment", 11.0),
    ]):
        comparisons.append({
            "a": 10 + index, "b": 1, "scope": "dimension", "key": dimension, "delta": delta,
            "ci": {"low": delta - 5, "high": delta + 5}, "p_boot": 0.001, "significant": True,
        })
    comparisons.append({**comparisons[0], "key": "attention", "significant": False})
    names = {i: f"Model {i}" for i in range(1, 30)}

    chosen, total = _findings(comparisons, names)

    assert total == 8 and len(chosen) == 5
    assert [f["dimension"] for f in chosen] == [
        "bias", "bias", "safety", "metacognition", "hallucination"]
    assert chosen[0]["evidence"][0]["delta"] == 40.0  # largest difference first
    assert {f["template"] for f in chosen} == {"CMP_DIM"}
    assert chosen[1]["a"] == 1 and chosen[1]["b"] == 11  # negative delta: b scores higher
    for finding in chosen:
        assert {"id", "test_key", "severity", "priority", "polarity", "text", "explanation",
                "sources", "evidence", "draft_test", "a", "b"} <= set(finding)
    assert chosen[0]["severity"] == "strong" and chosen[4]["severity"] == "notable"
