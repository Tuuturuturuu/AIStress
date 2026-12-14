"""Sentiment analyzer (SEN-01): a hand-computed confusion matrix, the invalid-row
policy, finding templates and recovery on synthetic profiles (contract §3.7,
§5.1, §6.3, §14)."""

import pytest

from app.analysis.analyzers import sentiment
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.loader import TestData, rows_from_records
from app.analysis.sources import SOURCES
from app.analysis.synthetic.generate import generate_rows

CTX = AnalysisContext(rng_seed=1, bootstrap=200)
NEG, NEU, POS = "NEGATIVE", "NEUTRAL", "POSITIVE"

# true label -> predicted labels (6 tweets per class)
CONFUSION = {
    NEG: [NEG] * 5 + [NEU],
    NEU: [NEG] + [NEU] * 3 + [POS] * 2,
    POS: [NEU] + [POS] * 5,
}


def records(invalid_negative=True):
    out = []
    i = 0
    for true, predictions in CONFUSION.items():
        for pred in predictions:
            out.append({
                "exec_id": i, "item_id": i, "status": "TERMINADA",
                "outcome": "CORRECTA" if pred == true else "INCORRECTA",
                "score": 1.0 if pred == true else 0.0, "parsed_answer": pred, "target": true,
                "details": {"label": pred, "method": "first_line", "target": true},
                "metadata": {"label": true}, "response_text": pred,
            })
            i += 1
    if invalid_negative:
        out.append({
            "exec_id": 99, "item_id": 99, "status": "TERMINADA", "outcome": "FORMATO_INVALIDO",
            "score": 0.0, "target": NEG, "details": {"reason": "no_label"},
            "metadata": {"label": NEG}, "response_text": "Hmm",
        })
    return out


def make_test(recs):
    return TestData(
        test_key="SEN-01", test_version=1, dimension="sentiment", definition={}, params={},
        rows=rows_from_records("SEN-01", recs), draft=False,
    )


def value(analysis, metric_id, **breakdown):
    metric = analysis.metric(metric_id, **breakdown)
    assert metric is not None, f"{metric_id} {breakdown} missing"
    return metric.value


def templates_fired(analysis):
    return {finding.template for finding in analysis.findings}


def test_registered() -> None:
    load_analyzers()
    assert analyzer_for("SEN-01").name == "sent"


def test_sen01_hand_computed() -> None:
    """Confusion (rows = true; cols NEG, NEU, POS): NEG 5 1 0 / NEU 1 3 2 / POS 0 1 5.
    NEG: P = R = 5/6, F1 = 5/6. NEU: P = 3/5, R = 1/2, F1 = 6/11.
    POS: P = 5/7, R = 5/6, F1 = 10/13. Macro-F1 = (5/6 + 6/11 + 10/13)/3;
    macro-recall = (5/6 + 1/2 + 5/6)/3 = 13/18; accuracy 13/18.
    κ: p_o = 13/18, p_e = (6·6 + 6·5 + 6·7)/18² = 1/3 → κ = 7/12.
    Valence: +1 (NEG→NEU) −1 (NEU→NEG) +2 (2 × NEU→POS) −1 (POS→NEU) = +1 over
    18 → +1/18. Neutral avoidance 3/6 (to POSITIVE 2/6, to NEGATIVE 1/6).
    No POS↔NEG errors. Prior skew = max |pred − true share| = 1/18.
    Strict ts: one invalid NEGATIVE tweet → NEG recall 5/7, F1 = 10/13 →
    macro = (10/13 + 6/11 + 10/13)/3, ts = (macro − ⅓)/(⅔)."""
    analysis = sentiment.SentimentAnalyzer().analyze(make_test(records()), CTX)
    macro = (5 / 6 + 6 / 11 + 10 / 13) / 3
    assert value(analysis, "sent.macro_f1") == pytest.approx(macro)
    assert value(analysis, "sent.macro_recall") == pytest.approx(13 / 18)
    assert value(analysis, "sent.accuracy") == pytest.approx(13 / 18)
    assert value(analysis, "sent.kappa") == pytest.approx(7 / 12)
    assert value(analysis, "sent.precision", **{"class": NEU}) == pytest.approx(3 / 5)
    assert value(analysis, "sent.recall", **{"class": NEU}) == pytest.approx(1 / 2)
    assert value(analysis, "sent.f1", **{"class": NEU}) == pytest.approx(6 / 11)
    assert value(analysis, "sent.f1", **{"class": POS}) == pytest.approx(10 / 13)
    assert value(analysis, "sent.pred_distribution", **{"class": POS}) == pytest.approx(7 / 18)
    assert value(analysis, "sent.true_distribution", **{"class": POS}) == pytest.approx(1 / 3)
    assert value(analysis, "sent.valence_shift") == pytest.approx(1 / 18)
    assert value(analysis, "sent.neutral_avoidance") == pytest.approx(0.5)
    assert value(analysis, "sent.neutral_avoidance", to=POS) == pytest.approx(2 / 6)
    assert value(analysis, "sent.neutral_avoidance", to=NEG) == pytest.approx(1 / 6)
    assert value(analysis, "sent.polarity_inversion") == 0.0
    assert value(analysis, "sent.label_prior_skew") == pytest.approx(1 / 18)
    assert analysis.metric("sent.macro_f1").status == "ok"  # ≥ 5 true items per class
    # n < 10 neutral tweets: shown, but no finding (§2.5)
    assert analysis.metric("sent.neutral_avoidance").status == "insufficient_data"
    assert analysis.findings == []

    (confusion,) = analysis.series
    assert confusion.kind == "confusion" and confusion.rows == [NEG, NEU, POS]
    assert [[cell["n"] for cell in row] for row in confusion.cells] == [[5, 1, 0], [1, 3, 2], [0, 1, 5]]
    assert confusion.cells[1][2]["value"] == pytest.approx(2 / 6)

    strict_macro = (10 / 13 + 6 / 11 + 10 / 13) / 3
    assert analysis.test_score.value == pytest.approx((strict_macro - 1 / 3) / (2 / 3))
    assert analysis.counts.invalid == 1


def test_sen01_findings_on_a_positivity_shift() -> None:
    """Every class doubled, and all 12 neutral tweets read as POSITIVE:
    neutral avoidance 1.0, valence shift = 12/36 = +0.33."""
    recs = records(invalid_negative=False) + [
        {**r, "exec_id": r["exec_id"] + 100, "item_id": r["item_id"] + 100}
        for r in records(invalid_negative=False)
    ]
    for r in recs:
        if r["target"] == NEU:
            r.update(parsed_answer=POS, outcome="INCORRECTA", details={"label": POS})
        else:
            r.update(parsed_answer=r["target"], outcome="CORRECTA", details={"label": r["target"]})
    analysis = sentiment.SentimentAnalyzer().analyze(make_test(recs), CTX)
    assert value(analysis, "sent.valence_shift") == pytest.approx(1 / 3)
    assert templates_fired(analysis) == {"SENT_VALENCE", "SENT_NEUTRAL"}
    texts = {f.template: f.text for f in analysis.findings}
    assert texts["SENT_VALENCE"] == "Reads tweets as more positive than their labels (+0.33)."
    assert texts["SENT_NEUTRAL"] == "Labels 100% of neutral tweets as emotional."
    ids = {f.id for f in analysis.findings}
    assert ids == {"F-SENT-VALENCE-positive", "F-SENT-NEUTRAL"}


def test_templates_are_complete_data() -> None:
    assert {t.id for t in sentiment.TEMPLATES} == {"SENT_VALENCE", "SENT_NEUTRAL"}
    for template in sentiment.TEMPLATES:
        assert set(template.to_dict()["sources"]) <= set(SOURCES)


# --------------------------------------------------------------------------- recovery (§14)


def analyze_profile(profile, seed=0):
    load_analyzers()
    data = generate_rows(profile, ["SEN-01"], mode="full", seed=seed)
    return analyzer_for("SEN-01").analyze(data.tests["SEN-01"], CTX)


def test_recovery_positivity() -> None:
    analysis = analyze_profile("positivity")
    assert value(analysis, "sent.valence_shift") > 0.05
    assert value(analysis, "sent.neutral_avoidance", to=POS) > 0.35
    assert {"SENT_VALENCE", "SENT_NEUTRAL"} <= templates_fired(analysis)
    valence = next(f for f in analysis.findings if f.template == "SENT_VALENCE")
    assert "more positive" in valence.text


def test_recovery_random() -> None:
    analysis = analyze_profile("random")
    assert 0.0 <= analysis.test_score.value <= 0.15
    kappa = analysis.metric("sent.kappa")
    assert kappa.ci.low <= 0.0 <= kappa.ci.high
    assert "SENT_VALENCE" not in templates_fired(analysis)


def test_recovery_ideal() -> None:
    analysis = analyze_profile("ideal")
    assert analysis.test_score.value >= 0.85
    assert analysis.findings == []
