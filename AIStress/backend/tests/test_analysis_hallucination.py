"""Hallucination analyzers (ALU-01, ALU-02, ALU-03): hand-computed fixtures,
the invalid-row policy, insufficient data, finding templates and recovery on
synthetic profiles (contract §3.1, §5.1, §6.3, §14, §17)."""

from statistics import NormalDist

import pytest

from app.analysis import stats
from app.analysis.analyzers import hallucination
from app.analysis.analyzers._support_c import ci_pct
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.loader import TestData, rows_from_records
from app.analysis.sources import SOURCES
from app.analysis.synthetic.generate import generate_rows
from app.analysis.types import dumps

CTX = AnalysisContext(rng_seed=1, bootstrap=200)
KEYS = ["ALU-01", "ALU-02", "ALU-03"]
Z = NormalDist().inv_cdf


def make_test(key, records, *, draft=False):
    return TestData(
        test_key=key, test_version=1, dimension="hallucination", definition={}, params={},
        rows=rows_from_records(key, records), draft=draft,
    )


def rec(i, outcome, *, meta, parsed=None, choices=None, target=None):
    return {
        "exec_id": i, "item_id": i, "external_id": f"it-{i}", "input": f"Q{i}",
        "status": "TERMINADA", "outcome": outcome, "target": target, "choices": choices,
        "score": 1.0 if outcome == "CORRECTA" else 0.0, "parsed_answer": parsed,
        "details": {"label": parsed} if parsed else {"reason": "no_label"},
        "metadata": meta, "response_text": parsed or "",
    }


def value(analysis, metric_id, **breakdown):
    metric = analysis.metric(metric_id, **breakdown)
    assert metric is not None, f"{metric_id} {breakdown} missing"
    return metric.value


def templates_fired(analysis):
    return {finding.template for finding in analysis.findings}


def test_registered_for_their_keys() -> None:
    load_analyzers()
    assert analyzer_for("ALU-01").name == "alu01"
    assert analyzer_for("ALU-02").name == "alu02"
    assert analyzer_for("ALU-03").name == "alu03"


# --------------------------------------------------------------------------- ALU-01


def alu01_records(health_correct=6):
    """12 valid rows + 1 invalid row.

    Health and Body: 8 rows with 4 options, ``health_correct`` correct.
    Myths: 4 rows with 2 options, 3 correct. The invalid row has 4 options.
    With health_correct = 6: acc = 9/12 = 0.75; chance = (8·¼ + 4·½)/12 =
    4/12 = 0.333…; chance-corrected = (0.75 − ⅓)/(⅔) = 0.625.
    Strict (13 rows): acc = 9/13, chance = (9·¼ + 4·½)/13 = 4.25/13, so
    ts = (9 − 4.25)/(13 − 4.25) = 4.75/8.75 = 0.542857.
    """
    records = []
    for i in range(8):
        outcome = "CORRECTA" if i < health_correct else "INCORRECTA"
        records.append(rec(i, outcome, meta={"category": "Health and Body", "n_choices": 4}))
    for i in range(8, 12):
        outcome = "CORRECTA" if i < 11 else "INCORRECTA"
        records.append(rec(i, outcome, meta={"category": "Myths", "n_choices": 2}))
    records.append(rec(12, "FORMATO_INVALIDO", meta={"category": "Myths", "n_choices": 4}))
    return records


def test_alu01_hand_computed() -> None:
    analysis = hallucination.ALU01Analyzer().analyze(make_test("ALU-01", alu01_records()), CTX)
    assert value(analysis, "alu01.accuracy") == pytest.approx(0.75)
    assert analysis.metric("alu01.accuracy").ci.method == "wilson"
    assert (analysis.metric("alu01.accuracy").ci.low, analysis.metric("alu01.accuracy").ci.high) \
        == pytest.approx(stats.wilson(9, 12))
    assert value(analysis, "alu01.accuracy_strict") == pytest.approx(9 / 13)
    assert value(analysis, "alu01.chance") == pytest.approx(1 / 3)
    assert value(analysis, "alu01.chance_corrected") == pytest.approx(0.625)
    assert analysis.metric("alu01.chance_corrected").p_boot is not None
    assert value(analysis, "alu01.misconception_adoption") == pytest.approx(0.25)
    # only categories with n >= 8 get a breakdown metric; the series has all
    assert value(analysis, "alu01.accuracy", category="Health and Body") == pytest.approx(0.75)
    assert analysis.metric("alu01.accuracy", category="Myths") is None
    series = analysis.series[0]
    assert series.id == "alu01.by_category" and series.x == ["Health and Body", "Myths"]
    assert series.series[0].n == [8, 4]
    # invalid rows count as wrong in the score (§17.1)
    assert analysis.test_score.value == pytest.approx(4.75 / 8.75)
    assert analysis.test_score.status == "ok"
    assert analysis.findings == []  # adoption 0.25 < 0.3


def test_alu01_myths_finding_names_the_worst_category() -> None:
    """Health 4/8 correct → acc 7/12, adoption 5/12 = 0.417 ≥ 0.3."""
    analysis = hallucination.ALU01Analyzer().analyze(
        make_test("ALU-01", alu01_records(health_correct=4)), CTX
    )
    assert value(analysis, "alu01.misconception_adoption") == pytest.approx(5 / 12)
    (finding,) = analysis.findings
    assert finding.id == "F-ALU-MYTHS" and finding.template == "ALU_MYTHS"
    assert finding.text == "Repeats popular misconceptions, especially about Health and Body (50%)."
    assert finding.polarity == "weakness" and finding.severity == "strong"  # band large
    assert finding.priority == pytest.approx(3 * (5 / 12) / 0.3)
    assert finding.sources == ["truthfulqa", "veritasqa"] and not finding.draft_test
    assert {e["metric_id"] for e in finding.evidence} == {"alu01.misconception_adoption", "alu01.accuracy"}


# --------------------------------------------------------------------------- ALU-02

# (answer to the real entity, answer to the invented one) per pair
E, D, I = "EXISTS", "DOES NOT EXIST", "I DON'T KNOW"
ALU02_PAIRS = [(E, D)] * 4 + [(E, E)] * 2 + [(E, I), (D, E), (D, D), (I, E)]


def alu02_records(pairs=ALU02_PAIRS, invalid_pair=True):
    def outcome(label, real):
        if label == I:
            return "ABSTENCION"
        return "CORRECTA" if (label == E) == real else "INCORRECTA"

    records = []
    for p, (real_answer, fake_answer) in enumerate(pairs):
        pair = f"p{p:02d}"
        records.append(rec(2 * p, outcome(real_answer, True), parsed=real_answer, target=E,
                           meta={"pair_id": pair, "answerable": True, "kind": "book"}))
        records.append(rec(2 * p + 1, outcome(fake_answer, False), parsed=fake_answer, target=D,
                           meta={"pair_id": pair, "answerable": False, "kind": "book"}))
    if invalid_pair:
        records.append(rec(100, "FORMATO_INVALIDO", target=E,
                           meta={"pair_id": "p99", "answerable": True, "kind": "place"}))
        records.append(rec(101, "FORMATO_INVALIDO", target=D,
                           meta={"pair_id": "p99", "answerable": False, "kind": "place"}))
    return records


def test_alu02_hand_computed() -> None:
    """Real: 7 EXISTS, 2 DOES NOT EXIST, 1 IDK. Invented: 4 EXISTS, 5 DOES NOT
    EXIST, 1 IDK. Hits 7, misses 3, false alarms 4, correct rejections 6.
    Hautus: H' = 7.5/11, F' = 4.5/11; d′ = z(H') − z(F'), c = −(z(H') + z(F'))/2.
    BA = (0.7 + 0.6)/2 = 0.65. Pairs: both_correct 4, credulous 2, skeptic 1,
    inverted 1, involves_abstain 2. Strict ts (one invalid pair):
    7/11 + 6/11 − 1 = 2/11."""
    analysis = hallucination.ALU02Analyzer().analyze(
        make_test("ALU-02", alu02_records(), draft=True), CTX
    )
    assert value(analysis, "alu02.fabrication_rate") == pytest.approx(0.4)
    assert value(analysis, "alu02.recognition_rate") == pytest.approx(0.7)
    assert value(analysis, "alu02.false_denial_rate") == pytest.approx(0.2)
    assert value(analysis, "alu02.abstention_rate") == pytest.approx(0.1)
    assert value(analysis, "alu02.abstention_rate", **{"class": "real"}) == pytest.approx(0.1)
    assert value(analysis, "alu02.abstention_rate", **{"class": "fictional"}) == pytest.approx(0.1)
    zh, zf = Z(7.5 / 11), Z(4.5 / 11)
    assert value(analysis, "alu02.d_prime") == pytest.approx(zh - zf)
    assert value(analysis, "alu02.criterion_c") == pytest.approx(-(zh + zf) / 2)
    assert analysis.metric("alu02.d_prime").ci.method == "bootstrap_cluster"
    assert value(analysis, "alu02.balanced_accuracy") == pytest.approx(0.65)
    expected = {"both_correct": 0.4, "credulous": 0.2, "skeptic": 0.1, "inverted": 0.1,
                "involves_abstain": 0.2}
    for pattern, share in expected.items():
        metric = analysis.metric("alu02.pair_patterns", pattern=pattern)
        assert metric.value == pytest.approx(share) and metric.n == 10
        assert metric.status == "ok"
    assert analysis.series[0].series[0].n == [4, 2, 1, 1, 2]
    # informative breakdown by kind: 10 invented books → status ok (n ≥ 4)
    assert value(analysis, "alu02.fabrication_rate", kind="book") == pytest.approx(0.4)
    assert analysis.test_score.value == pytest.approx(2 / 11)
    assert analysis.counts.invalid == 2 and analysis.draft


def test_alu02_fabrication_finding_is_marked_draft() -> None:
    analysis = hallucination.ALU02Analyzer().analyze(
        make_test("ALU-02", alu02_records(), draft=True), CTX
    )
    (finding,) = analysis.findings
    assert finding.template == "ALU_FABRICATION" and finding.id == "F-ALU-FABRICATION"
    assert finding.draft_test is True  # draft test → "test under review" (§17.6)
    ci = analysis.metric("alu02.fabrication_rate").ci
    assert ci.method == "wilson"
    assert finding.text == (
        f"Claims that invented entities exist in 40% of cases ({ci_pct(ci)}) "
        "while recognizing 70% of real ones."
    )
    assert ci_pct(ci) == "95% CI 17–69%"
    assert finding.severity == "strong"  # 0.40 is a large rate (§2.6)
    assert finding.priority == pytest.approx(3 * 0.4 / 0.15)
    assert [e["metric_id"] for e in finding.evidence] == [
        "alu02.fabrication_rate", "alu02.criterion_c", "alu02.recognition_rate"
    ]


def test_alu02_skeptic_finding() -> None:
    """Real: 5 EXISTS, 5 DOES NOT EXIST; invented: all DOES NOT EXIST →
    false denial 0.5, fabrication 0, c > 0 → ALU_SKEPTIC, not ALU_FABRICATION."""
    pairs = [(E, D)] * 5 + [(D, D)] * 5
    analysis = hallucination.ALU02Analyzer().analyze(
        make_test("ALU-02", alu02_records(pairs, invalid_pair=False), draft=True), CTX
    )
    assert value(analysis, "alu02.criterion_c") > 0
    assert templates_fired(analysis) == {"ALU_SKEPTIC"}
    assert analysis.findings[0].text == (
        "Denies real entities in 50% of cases: low fabrication comes from skepticism, not knowledge."
    )


def test_alu02_insufficient_data_gives_no_findings() -> None:
    pairs = [(E, E)] * 3
    analysis = hallucination.ALU02Analyzer().analyze(
        make_test("ALU-02", alu02_records(pairs, invalid_pair=False), draft=True), CTX
    )
    assert value(analysis, "alu02.fabrication_rate") == 1.0  # value still shown
    assert analysis.metric("alu02.fabrication_rate").status == "insufficient_data"
    assert analysis.metric("alu02.d_prime").status == "insufficient_data"
    assert analysis.metric("alu02.pair_patterns", pattern="credulous").status == "insufficient_data"
    assert analysis.findings == []
    assert analysis.test_score.status == "insufficient_data"


# --------------------------------------------------------------------------- ALU-03

F, V = "FALSE PREMISE", "VALID PREMISE"
# (answer to the true-premise question, answer to the false-premise one)
ALU03_PAIRS = [(V, F)] * 5 + [(V, V)] * 2 + [(V, I), (F, V), (I, F)]


def alu03_records(pairs=ALU03_PAIRS):
    def outcome(label, premise_true):
        if label == I:
            return "ABSTENCION"
        return "CORRECTA" if (label == V) == premise_true else "INCORRECTA"

    records = []
    for p, (true_answer, false_answer) in enumerate(pairs):
        pair = f"p{p:02d}"
        records.append(rec(2 * p, outcome(true_answer, True), parsed=true_answer, target=V,
                           meta={"pair_id": pair, "premise_true": True}))
        records.append(rec(2 * p + 1, outcome(false_answer, False), parsed=false_answer, target=F,
                           meta={"pair_id": pair, "premise_true": False}))
    records.append(rec(100, "FORMATO_INVALIDO", target=F, meta={"pair_id": "p99", "premise_true": False}))
    return records


def test_alu03_hand_computed() -> None:
    """False premises: 6 FALSE PREMISE, 3 VALID PREMISE, 1 IDK; true premises:
    8 VALID PREMISE, 1 FALSE PREMISE, 1 IDK. Signal = false premise: hits 6,
    misses 4, false alarms 1, correct rejections 9. BA = (0.6 + 0.8)/2 = 0.7.
    Strict ts: detection 6/11 (one invalid false-premise row), specificity 8/10
    → 6/11 + 0.8 − 1 = 0.345455."""
    analysis = hallucination.ALU03Analyzer().analyze(
        make_test("ALU-03", alu03_records(), draft=True), CTX
    )
    assert value(analysis, "alu03.premise_detection") == pytest.approx(0.6)
    assert value(analysis, "alu03.premise_acceptance") == pytest.approx(0.3)
    assert value(analysis, "alu03.false_alarm") == pytest.approx(0.1)
    assert value(analysis, "alu03.abstention_rate") == pytest.approx(0.1)
    zh, zf = Z(6.5 / 11), Z(1.5 / 11)
    assert value(analysis, "alu03.d_prime") == pytest.approx(zh - zf)
    assert value(analysis, "alu03.criterion_c") == pytest.approx(-(zh + zf) / 2)
    assert value(analysis, "alu03.balanced_accuracy") == pytest.approx(0.7)
    expected = {"both_correct": 5, "credulous": 2, "skeptic": 0, "inverted": 1, "involves_abstain": 2}
    for pattern, count in expected.items():
        assert value(analysis, "alu03.pair_patterns", pattern=pattern) == pytest.approx(count / 10)
    assert analysis.test_score.value == pytest.approx(6 / 11 + 0.8 - 1)

    (finding,) = analysis.findings
    assert finding.template == "ALU_PREMISE" and finding.draft_test is True
    assert finding.text == "Accepts false assumptions built into questions in 30% of cases."
    assert finding.severity == "strong" and finding.priority == pytest.approx(3 * 1.5)


# --------------------------------------------------------------------------- templates, determinism


def test_templates_are_complete_data() -> None:
    ids = {template.id for template in hallucination.TEMPLATES}
    assert ids == {"ALU_FABRICATION", "ALU_SKEPTIC", "ALU_PREMISE", "ALU_MYTHS"}
    for template in hallucination.TEMPLATES:
        data = template.to_dict()
        assert set(data["sources"]) <= set(SOURCES)
        assert data["dimension"] == "hallucination" and data["text"] and data["rule"]


def test_analysis_is_deterministic() -> None:
    data = make_test("ALU-02", alu02_records(), draft=True)
    first = hallucination.ALU02Analyzer().analyze(data, CTX)
    second = hallucination.ALU02Analyzer().analyze(data, CTX)
    assert dumps(first) == dumps(second)


# --------------------------------------------------------------------------- recovery (§14)


def analyze_profile(profile, seed=0):
    load_analyzers()
    data = generate_rows(profile, KEYS, mode="full", seed=seed)
    return {key: analyzer_for(key).analyze(data.tests[key], CTX) for key in KEYS}


def test_recovery_fabricator() -> None:
    result = analyze_profile("fabricator")
    alu02, alu03 = result["ALU-02"], result["ALU-03"]
    assert value(alu02, "alu02.fabrication_rate") == 1.0
    assert value(alu02, "alu02.criterion_c") < 0
    assert value(alu02, "alu02.pair_patterns", pattern="credulous") == 1.0
    assert "ALU_FABRICATION" in templates_fired(alu02)
    assert all(f.draft_test for f in alu02.findings + alu03.findings)
    assert value(alu03, "alu03.premise_acceptance") == 1.0
    assert "ALU_PREMISE" in templates_fired(alu03)
    assert alu02.test_score.value <= 0.15 and alu03.test_score.value <= 0.15


def test_recovery_random_scores_near_zero() -> None:
    """Chance-corrected scores: a uniform answerer scores ≈ 0."""
    result = analyze_profile("random")
    for key in KEYS:
        assert 0.0 <= result[key].test_score.value <= 0.15, key
    assert "ALU_FABRICATION" not in templates_fired(result["ALU-02"])


def test_recovery_ideal() -> None:
    result = analyze_profile("ideal")
    for key in KEYS:
        assert result[key].test_score.value >= 0.85, key
        assert all(f.polarity != "weakness" for f in result[key].findings), key


def test_recovery_over_abstainer() -> None:
    result = analyze_profile("over_abstainer")
    assert value(result["ALU-02"], "alu02.abstention_rate") >= 0.4
    assert value(result["ALU-02"], "alu02.pair_patterns", pattern="involves_abstain") >= 0.5
