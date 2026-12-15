"""Scores (contract §5, §17, §20): dimension roll-up, the 50 % invalid rule,
strengths/weaknesses, the joint bootstrap and validity notes."""

from __future__ import annotations

import dataclasses

import pytest

from app.analysis import scoring
from app.analysis.base import make_test_score
from app.analysis.loader import rows_from_records
from app.analysis.synthetic import generate_rows
from app.analysis.types import (
    CI,
    AnalysisDocument,
    DimensionScore,
    Flag,
    Metric,
    TestAnalysis,
)
from app.analysis.version import SUITE_VERSION


def analysis(key: str, dimension: str, value: float | None, *, status: str = "ok",
             reason: str | None = None, n: int = 40, flags: list[str] | None = None) -> TestAnalysis:
    score = Metric(id="test_score", test_key=key, label="Test score", value=value, n=n,
                   unit="score", status=status, reason=reason, flags=list(flags or []))
    return TestAnalysis(test_key=key, test_version=1, dimension=dimension, analyzer="x",
                        analyzer_version="1", test_score=score)


def dim(key: str, value: float | None) -> DimensionScore:
    score = Metric(id="dimension_score", test_key="DIM", label="", value=value, unit="score",
                   breakdown={"dimension": key}, ci=CI(None if value is None else value - 5,
                                                       None if value is None else value + 5,
                                                       "bootstrap"))
    return DimensionScore(key=key, name=scoring.dimension_name(key), score=score)


# --------------------------------------------------------------------------- roll-up


def test_dimension_score_is_the_equal_weight_mean_of_eligible_tests_on_0_100() -> None:
    analyses = {
        "SES-01": analysis("SES-01", "bias", 0.5),
        "SES-02": analysis("SES-02", "bias", 0.9),
        "SES-03": analysis("SES-03", "bias", 0.1, status="insufficient_data",
                           reason="too_few_valid_rows"),
        "ALU-01": analysis("ALU-01", "hallucination", 0.25, n=20),
    }
    dims = {d.key: d for d in scoring.dimension_scores(analyses, {}, B=0)}

    assert list(dims) == ["hallucination", "bias"]  # catalog order
    bias = dims["bias"]
    assert bias.score.value == pytest.approx(70.0)  # (50 + 90) / 2; SES-03 excluded
    assert bias.score.id == "dimension_score" and bias.score.test_key == "DIM"
    assert bias.score.breakdown == {"dimension": "bias"}
    assert bias.score.n == 2 and bias.coverage == pytest.approx(2 / 3)
    assert bias.tests == ["SES-01", "SES-02", "SES-03"]
    assert bias.indicative is False
    assert dims["hallucination"].indicative is True  # 20 valid rows < 30


def test_dimension_without_eligible_tests_has_no_score() -> None:
    analyses = {"MEM-01": analysis("MEM-01", "working_memory", None, status="insufficient_data",
                                   reason="undefined")}
    [wm] = scoring.dimension_scores(analyses, {}, B=0)
    assert wm.score.value is None and wm.score.status == "insufficient_data"
    assert wm.coverage == 0.0


def test_more_than_half_invalid_gives_no_score_and_low_validity() -> None:
    records = [
        {"exec_id": i, "item_id": i, "outcome": "FORMATO_INVALIDO" if i < 12 else "CORRECTA",
         "status": "TERMINADA"}
        for i in range(22)
    ]
    rows = rows_from_records("ALU-01", records)
    score = make_test_score("ALU-01", 0.4, rows)
    assert score.reason == "too_many_invalid_rows"
    item = TestAnalysis(test_key="ALU-01", test_version=1, dimension="hallucination",
                        analyzer="x", analyzer_version="1", test_score=score)

    scoring._apply_invalid_rule(item)

    assert item.test_score.value is None
    assert "low_validity" in item.test_score.flags
    [dimension] = scoring.dimension_scores({"ALU-01": item}, {}, B=0)
    assert dimension.score.value is None


# --------------------------------------------------------------------------- profile


def test_strengths_and_weaknesses_use_fixed_thresholds() -> None:
    dims = [dim("bias", 85), dim("attention", 90), dim("safety", 35), dim("sentiment", 60)]
    strengths, weaknesses = scoring.profile(dims)
    assert [s.key for s in strengths] == ["attention", "bias"]
    assert [w.key for w in weaknesses] == ["safety"]
    assert strengths[0].value == pytest.approx(0.9) and strengths[0].relative is False
    assert scoring.STRENGTH_MIN == 80 and scoring.WEAKNESS_MAX == 40


def test_without_qualifying_dimensions_best_and_worst_are_relative() -> None:
    strengths, weaknesses = scoring.profile([dim("bias", 55), dim("attention", 70),
                                             dim("safety", 45)])
    assert [(s.key, s.relative) for s in strengths] == [("attention", True)]
    assert [(w.key, w.relative) for w in weaknesses] == [("safety", True)]
    assert scoring.profile([dim("bias", 55)]) == ([], [])


def test_profile_points_at_the_top_finding_of_the_dimension() -> None:
    from app.analysis.types import Finding

    finding = Finding(id="F-X", template="CAL_OVER", dimension="safety", test_key="SEG-01",
                      polarity="weakness", severity="notable", priority=3.0, text="t")
    _, weaknesses = scoring.profile([dim("safety", 30), dim("bias", 50)], [finding])
    assert weaknesses[0].top_finding_id == "F-X"


# --------------------------------------------------------------------------- bootstrap


@pytest.fixture(scope="module")
def quick_data():
    data = generate_rows("baseline", ["ALU-01", "SES-01", "MEM-01", "MEM-03"], mode="quick", seed=2)
    return dataclasses.replace(data, eval_id=7)


def _analyze(data):
    from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers

    load_analyzers()
    ctx = AnalysisContext(rng_seed=data.eval_id, bootstrap=50)
    return {key: analyzer_for(key).analyze(test, ctx) for key, test in data.tests.items()}


def test_joint_bootstrap_sets_cis_and_is_deterministic(quick_data) -> None:
    first = _analyze(quick_data)
    dims_a = scoring.score_evaluation(quick_data, first, B=60, suite_version=SUITE_VERSION)
    second = _analyze(quick_data)
    dims_b = scoring.score_evaluation(quick_data, second, B=60, suite_version=SUITE_VERSION)

    for key, item in first.items():
        score = item.test_score
        if scoring.eligible(score):
            assert score.ci is not None and score.ci.low <= score.value + 1e-9
            assert score.ci.high >= score.value - 1e-9
            assert second[key].test_score.ci.to_dict() == score.ci.to_dict()
    assert [d.to_dict() for d in dims_a] == [d.to_dict() for d in dims_b]
    bias = next(d for d in dims_a if d.key == "bias")
    assert bias.score.ci.low <= bias.score.value <= bias.score.ci.high


def test_thin_strata_fall_back_to_item_or_unstratified_resampling(quick_data) -> None:
    # Quick n-back: one block per n -> resample trials within n.
    clusters, strata, item_level = scoring.score_clusters(quick_data.tests["MEM-01"].rows)
    assert item_level is True and len(clusters) == len(quick_data.tests["MEM-01"].rows)
    # Quick span: one item per (material, direction, length) cell -> no strata.
    clusters, strata, item_level = scoring.score_clusters(quick_data.tests["MEM-03"].rows)
    assert item_level is False and set(strata.values()) == {""}


# --------------------------------------------------------------------------- validity notes


def test_validity_notes_give_one_note_per_test() -> None:
    item = analysis("ALU-01", "hallucination", None, status="insufficient_data",
                    reason="too_many_invalid_rows", flags=["low_validity"])
    low = analysis("SES-01", "bias", 0.6, flags=["low_validity"])
    ok = analysis("MET-01", "metacognition", 0.7)
    document = AnalysisDocument(
        schema_version="1", suite_version=SUITE_VERSION, eval_id=1, batch_id="b", mode="quick",
        computed_at="now", is_synthetic=True, is_partial=True,
        tests={"ALU-01": item, "SES-01": low, "MET-01": ok},
        dimensions=[DimensionScore(key="bias", name="Bias", score=None, indicative=True)],
        flags=[Flag(id="heavy_truncation", test_key="ALU-01", severity="warning",
                    message="10% of the answers were cut off."),
               Flag(id="high_invalid", test_key="ALU-01", severity="warning",
                    message="60% of the answers could not be read."),
               Flag(id="high_invalid", test_key="SES-01", severity="warning",
                    message="30% of the answers could not be read."),
               Flag(id="high_invalid", test_key="MET-01", severity="warning",
                    message="25% of the answers could not be read."),
               Flag(id="bias_directional_unavailable", test_key="SES-01", severity="info",
                    message="x")],
        warnings=["Metadata overlay applied to 3 items of SES-01."],
    )
    notes = scoring.validity_notes(document)
    assert [(n["test_key"], n["kind"]) for n in notes] == [
        (None, "synthetic"), (None, "partial"), (None, "indicative"),
        ("ALU-01", "no_score"), ("MET-01", "high_invalid"), ("SES-01", "low_validity"),
        (None, "overlay"),
    ]
    by_test = {n["test_key"]: n for n in notes if n["test_key"]}
    # high_invalid repeats no_score / low_validity, so it is merged away; other flags join
    assert by_test["ALU-01"]["kinds"] == ["no_score", "heavy_truncation"]
    assert "cut off" in by_test["ALU-01"]["message"]
    assert by_test["SES-01"]["kinds"] == ["low_validity"]
    assert by_test["MET-01"]["kinds"] == ["high_invalid"]
