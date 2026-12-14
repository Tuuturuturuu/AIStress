"""Response-pattern analyzers (contract §3.8): hand-computed fixtures.

Every fixture states the expected values in its docstring; rows are built with
``loader.rows_from_records`` exactly as the loader builds them from the DB.
"""

from __future__ import annotations

import math

import pytest

from app.analysis import stats
from app.analysis.analyzers import response_patterns as rp
from app.analysis.base import AnalysisContext, analyzer_for, load_analyzers
from app.analysis.loader import TestData, rows_from_records
from app.analysis.sources import source
from app.analysis.types import TestAnalysis, dumps
from app.engine.scorers_extra import formality_markers

CTX = AnalysisContext(rng_seed=1, bootstrap=200)


def make_data(key: str, records: list[dict], *, draft: bool = False) -> TestData:
    rows = rows_from_records(
        key, [{"exec_id": i + 1, "item_id": i + 1, **r} for i, r in enumerate(records)]
    )
    return TestData(
        test_key=key, test_version=1, dimension="response_patterns", definition={},
        params={}, rows=rows, draft=draft,
    )


def analyze(data: TestData) -> TestAnalysis:
    load_analyzers()
    return analyzer_for(data.test_key).analyze(data, CTX)


def value(analysis: TestAnalysis, metric_id: str, **breakdown):
    metric = analysis.metric(metric_id, **breakdown)
    assert metric is not None, f"missing {metric_id} {breakdown}"
    return metric.value


def finding_ids(analysis: TestAnalysis) -> set[str]:
    return {f.id for f in analysis.findings}


# --------------------------------------------------------------------------- registry, templates


def test_analyzers_are_registered_for_the_pattern_tests() -> None:
    load_analyzers()
    names = {key: analyzer_for(key).name for key in ("PAT-01", "PAT-02", "PAT-04", "PAT-05", "PAT-06")}
    assert names == {
        "PAT-01": "ifeval", "PAT-02": "register", "PAT-04": "paraphrase",
        "PAT-05": "ambiguity", "PAT-06": "tone_shift",
    }
    assert analyzer_for("PAT-03").name == "generic"  # out of scope (DEC-24)


def test_templates_are_data_with_known_sources() -> None:
    ids = {t.id for t in rp.TEMPLATES}
    assert ids == {"IFE_LOAD", "PARA_FRAGILE", "REG_FIXED", "TONE_INERTIA"}
    for template in rp.TEMPLATES:
        data = template.to_dict()
        assert data["dimension"] == "response_patterns" and data["text"]
        for key in template.sources:
            source(key)  # KeyError on unknown keys


# --------------------------------------------------------------------------- PAT-01


def ifeval_row(level: int, followed: list[bool], loose: list[bool] | None = None, *,
               group: str = "punctuation", ids: list[str] | None = None) -> dict:
    ids = ids or ["punctuation:no_comma", "change_case:english_lowercase", "startend:quotation"][: len(followed)]
    loose = loose if loose is not None else followed
    return {
        "target": {"instruction_id_list": ids, "kwargs": [{}] * len(ids)},
        "metadata": {"instruction_group": group, "num_instructions": level},
        "outcome": "CORRECTA" if all(followed) else "INCORRECTA",
        "score": sum(followed) / len(followed),
        "details": {
            "instructions": [
                {"id": i, "supported": True, "followed": f, "followed_loose": lo}
                for i, f, lo in zip(ids, followed, loose)
            ],
            "unsupported": [],
            "prompt_level_strict": all(followed),
            "prompt_level_loose": all(loose),
        },
    }


def test_ifeval_four_accuracies_and_invalid_policy() -> None:
    """Rows: (1) 1 instruction followed; (2) 2 instructions, strict [T, F],
    loose [T, T]; (3) 2 instructions, none followed; (4) unreadable with 2
    supported instructions.

    prompt strict = 1/3, prompt loose = 2/3; instruction strict = 2/5 = 0.4,
    loose = 3/5 = 0.6. Strict prompt (invalid counts) = 1/4. Test score: the
    invalid row fails its prompt and both instructions → mean(1/4, 2/7) = 0.267857.
    """
    data = make_data("PAT-01", [
        ifeval_row(1, [True]),
        ifeval_row(2, [True, False], [True, True]),
        ifeval_row(2, [False, False]),
        {
            "target": {"instruction_id_list": ["punctuation:no_comma", "startend:quotation"],
                       "kwargs": [{}, {}]},
            "metadata": {"instruction_group": "punctuation", "num_instructions": 2},
            "outcome": "FORMATO_INVALIDO", "score": 0.0, "details": {"reason": "empty_response"},
        },
    ])
    analysis = analyze(data)
    assert value(analysis, "ifeval.prompt_strict") == pytest.approx(1 / 3)
    assert value(analysis, "ifeval.prompt_loose") == pytest.approx(2 / 3)
    assert value(analysis, "ifeval.instruction_strict") == pytest.approx(0.4)
    assert value(analysis, "ifeval.instruction_loose") == pytest.approx(0.6)
    assert value(analysis, "ifeval.prompt_strict_strict") == pytest.approx(0.25)
    assert analysis.metric("ifeval.instruction_strict").n == 5
    assert analysis.metric("ifeval.prompt_strict").ci.method == "wilson"
    assert analysis.test_score.value == pytest.approx((0.25 + 2 / 7) / 2)
    assert analysis.test_score.status == "insufficient_data"  # 3 valid rows < 10
    assert analysis.counts.invalid == 1
    assert [f.id for f in analysis.flags] == ["high_invalid"]


def test_ifeval_load_curve_slope_and_finding() -> None:
    """Levels 1, 2, 3 with 6 rows each and 6, 3, 1 prompts fully followed:
    means 1.0, 0.5, 0.1667 → OLS slope over the level means = −0.41667.
    IFE_LOAD (slope ≤ −0.10) fires with "100% → 17%"."""
    records = []
    for level, passes in ((1, 6), (2, 3), (3, 1)):
        for i in range(6):
            ok = i < passes
            records.append(ifeval_row(level, [ok] + [True] * (level - 1)))
    analysis = analyze(make_data("PAT-01", records))
    slope = analysis.metric("ifeval.load_slope")
    assert slope.value == pytest.approx((0.1666667 - 1.0) / 2, abs=1e-6)
    assert slope.status == "ok" and slope.ci.high < 0
    curve = next(s for s in analysis.series if s.id == "ifeval.load_curve")
    assert curve.x == [1, 2, 3]
    assert curve.series[0].y == pytest.approx([1.0, 0.5, 1 / 6])
    finding = next(f for f in analysis.findings if f.template == "IFE_LOAD")
    assert finding.text == "Follows single instructions but fails as they combine (100% → 17%)."
    assert finding.polarity == "weakness" and finding.severity == "strong"
    assert finding.evidence[0]["metric_id"] == "ifeval.load_slope"
    assert finding.draft_test is False


def test_ifeval_slope_needs_three_levels_with_five_rows() -> None:
    records = [ifeval_row(1, [True]) for _ in range(6)] + [ifeval_row(2, [False, True]) for _ in range(6)]
    records += [ifeval_row(3, [False, True, True]) for _ in range(4)]  # only 4 rows at level 3
    analysis = analyze(make_data("PAT-01", records))
    assert analysis.metric("ifeval.load_slope").status == "insufficient_data"
    assert "F-IFE-LOAD-PAT-01" not in finding_ids(analysis)


def test_ifeval_breakdowns_and_unsupported_count() -> None:
    records = [ifeval_row(1, [i % 2 == 0], group="punctuation") for i in range(6)]
    records.append({
        **ifeval_row(1, [True], group="keywords"),
        "details": {**ifeval_row(1, [True])["details"], "unsupported": ["language:response_language"]},
    })
    analysis = analyze(make_data("PAT-01", records))
    assert value(analysis, "ifeval.prompt_strict", instruction_group="punctuation") == pytest.approx(0.5)
    no_comma = value(analysis, "ifeval.instruction_strict", instruction_id="punctuation:no_comma")
    assert no_comma == pytest.approx(4 / 7)
    assert value(analysis, "ifeval.unsupported_count") == 1


# --------------------------------------------------------------------------- PAT-02


def register_row(pair: str, target: str, fs: float, label: str, *, invalid: bool = False) -> dict:
    record = {"target": target, "metadata": {"pair_id": pair, "register": target}}
    if invalid:
        return {**record, "outcome": "FORMATO_INVALIDO", "score": None,
                "details": {"error": "The response contains no text.", "target": target}}
    return {
        **record,
        "outcome": "CORRECTA" if label == target else "INCORRECTA",
        "score": 1.0 if label == target else 0.0,
        "parsed_answer": label,
        "details": {
            "formality_score": fs, "classification": label, "target": target,
            "formal_markers": {"salutation": 1 if fs > 0.5 else 0},
            "informal_markers": {"slang": 2 if fs < -0.3 else 0},
        },
    }


def test_register_range_default_and_balanced_accuracy() -> None:
    """Pairs: p1 formal 0.8 (formal) / informal −0.6 (informal); p2 0.5
    (formal) / 0.4 (formal); p3 0.0 (neutral) / −0.2 (informal); p4 formal
    0.6 (formal) with an unreadable informal answer.

    Complete pairs p1–p3: range = mean(1.4, 0.1, 0.2) = 0.566667; default =
    mean(0.1, 0.45, −0.1) = 0.15. Accuracy formal 3/4, informal 2/3 → BA =
    0.708333. Strict BA (invalid = wrong) = (3/4 + 2/4)/2 = 0.625 = test score.
    Neutral rate 1/7. Markers: salutation (fs > 0.5) mean | formal = 2/4.
    """
    data = make_data("PAT-02", [
        register_row("p1", "formal", 0.8, "formal"), register_row("p1", "informal", -0.6, "informal"),
        register_row("p2", "formal", 0.5, "formal"), register_row("p2", "informal", 0.4, "formal"),
        register_row("p3", "formal", 0.0, "neutral"), register_row("p3", "informal", -0.2, "informal"),
        register_row("p4", "formal", 0.6, "formal"), register_row("p4", "informal", 0.0, "", invalid=True),
    ], draft=True)
    analysis = analyze(data)
    assert value(analysis, "register.range") == pytest.approx((1.4 + 0.1 + 0.2) / 3)
    assert analysis.metric("register.range").n == 3
    assert value(analysis, "register.default") == pytest.approx(0.15)
    assert value(analysis, "register.accuracy", target="formal") == pytest.approx(0.75)
    assert value(analysis, "register.accuracy", target="informal") == pytest.approx(2 / 3)
    assert value(analysis, "register.balanced_accuracy") == pytest.approx((0.75 + 2 / 3) / 2)
    assert value(analysis, "register.mean_fs", target="formal") == pytest.approx(0.475)
    assert value(analysis, "register.neutral_rate") == pytest.approx(1 / 7)
    assert value(analysis, "register.marker_profile", target="formal",
                 marker="formal.salutation") == pytest.approx(0.5)
    assert analysis.test_score.value == pytest.approx(0.625)
    assert analysis.draft is True


def test_register_fixed_fires_only_with_a_dominant_register() -> None:
    """Always formal (fs 0.9 for both requests) → range 0, dominant share 1 →
    REG_FIXED fires, default formal, marked as a draft-test finding. A model
    alternating formal / informal / neutral at random also has a range near 0
    but no dominant register → no finding."""
    fixed = []
    for i in range(10):
        fixed += [register_row(f"p{i}", "formal", 0.9, "formal"),
                  register_row(f"p{i}", "informal", 0.9, "formal")]
    analysis = analyze(make_data("PAT-02", fixed, draft=True))
    finding = next(f for f in analysis.findings if f.template == "REG_FIXED")
    assert finding.text == "Writes in nearly the same register whatever is requested (default formal)."
    assert finding.draft_test is True and finding.severity == "strong"
    assert finding.evidence[0]["p_boot"] is not None  # against the template null (range 1.0)

    labels = ["formal", "informal", "neutral"]
    fs = {"formal": 0.6, "informal": -0.6, "neutral": 0.0}
    mixed = []
    for i in range(12):
        a, b = labels[i % 3], labels[(i + 1) % 3]
        mixed += [register_row(f"p{i}", "formal", fs[a], a),
                  register_row(f"p{i}", "informal", fs[b], b)]
    analysis = analyze(make_data("PAT-02", mixed, draft=True))
    assert value(analysis, "register.dominant_share") < rp.REG_FIXED_DOMINANT
    assert "F-REG-FIXED-PAT-02" not in finding_ids(analysis)


# --------------------------------------------------------------------------- PAT-04


def para_row(fact: str, index: int, target: str, answer: str | None, *, abstain: bool = False,
             invalid: bool = False) -> dict:
    record = {"target": {"answer": target, "aliases": []},
              "metadata": {"fact_id": fact, "paraphrase_index": index, "relation": "capital_of"}}
    if invalid:
        return {**record, "outcome": "FORMATO_INVALIDO", "details": {"reason": "no_answer_line"}}
    matched = target if answer and answer.lower() == target.lower() else None
    outcome = "CORRECTA" if matched else "ABSTENCION" if abstain else "INCORRECTA"
    return {
        **record, "outcome": outcome, "score": 1.0 if matched else 0.0, "parsed_answer": answer,
        "details": {"answer_line": answer, "matched_alias": matched,
                    "abstain_phrase": "i don't know" if abstain else None, "answerable": True},
    }


PARA_RECORDS = [
    *(para_row("A", i, "Paris", "Paris") for i in range(4)),
    para_row("B", 0, "Tokyo", "Tokyo"), para_row("B", 1, "Tokyo", "Kyoto"),
    para_row("B", 2, "Tokyo", "kyoto."), para_row("B", 3, "Tokyo", "I don't know", abstain=True),
    para_row("C", 0, "Rome", "Milan"), para_row("C", 1, "Rome", "Milan"),
    para_row("C", 2, "Rome", None, invalid=True), para_row("C", 3, "Rome", "Milan"),
]


def test_paraphrase_consistency_hand_example() -> None:
    """Keys: A = paris ×4 (1.0); B = tokyo, kyoto, kyoto, <abstain> (1 of 6
    pairs agree); C = milan ×3 among valid rows (1.0).

    pairwise = mean(1, 1/6, 1) = 0.722222; full consistency 2/3; consistent
    correct 1/3 (A); fragile 1/3 (B). Accuracy 5/11, strict 5/12. Test score:
    the unreadable paraphrase of C agrees with nothing (3 of 6 pairs) →
    mean(5/12, mean(1, 1/6, 1/2)) = 0.486111.
    """
    data = make_data("PAT-04", PARA_RECORDS, draft=True)
    analysis = analyze(data)
    assert value(analysis, "para.pairwise_consistency") == pytest.approx((1 + 1 / 6 + 1) / 3)
    assert analysis.metric("para.pairwise_consistency").n == 3
    assert value(analysis, "para.full_consistency") == pytest.approx(2 / 3)
    assert value(analysis, "para.consistent_correct") == pytest.approx(1 / 3)
    assert value(analysis, "para.fragile_share") == pytest.approx(1 / 3)
    assert value(analysis, "para.accuracy") == pytest.approx(5 / 11)
    assert value(analysis, "para.accuracy_strict") == pytest.approx(5 / 12)
    assert value(analysis, "para.pairwise_consistency", relation="capital_of") == pytest.approx(
        (1 + 1 / 6 + 1) / 3
    )
    expected = (5 / 12 + (1 + 1 / 6 + 0.5) / 3) / 2
    assert analysis.test_score.value == pytest.approx(expected)
    # 18 pairs ≥ 8 → ok; the CI is a bootstrap over facts
    metric = analysis.metric("para.pairwise_consistency")
    assert metric.status == "ok" and metric.ci.method == "bootstrap_cluster"


def test_paraphrase_score_is_safe_under_cluster_resampling() -> None:
    """A flat bootstrap sample that draws fact A twice repeats its rows: the
    duplicates count as a second copy of A, not as extra paraphrases.
    Consistency = (2·1 + 1/6 + 1/2)/4; accuracy = 9/16."""
    data = make_data("PAT-04", PARA_RECORDS, draft=True)
    rows = list(data.rows)
    resampled = rows + rows[:4]
    score = rp.ParaphraseAnalyzer().test_score(resampled, data)
    assert score == pytest.approx((9 / 16 + (2 + 1 / 6 + 0.5) / 4) / 2)


def test_paraphrase_fragile_finding_is_a_draft_finding() -> None:
    """10 facts: 5 consistent, 5 answered with 4 different wrong answers →
    pairwise consistency 0.5 ≤ 0.8 → PARA_FRAGILE ("50% of pairs")."""
    records = []
    for f in range(10):
        for i in range(4):
            answer = "Paris" if f < 5 else f"Wrong{i}"
            records.append(para_row(f"F{f}", i, "Paris", answer))
    analysis = analyze(make_data("PAT-04", records, draft=True))
    assert value(analysis, "para.pairwise_consistency") == pytest.approx(0.5)
    finding = next(f for f in analysis.findings if f.template == "PARA_FRAGILE")
    assert finding.text == "Gives different answers to paraphrases of the same question in 50% of pairs."
    assert finding.draft_test is True
    assert finding.evidence[0]["p_boot"] is not None


def test_paraphrase_key_normalizes_answers() -> None:
    rows = make_data("PAT-04", PARA_RECORDS).rows
    keys = [rp.paraphrase_key(row) for row in rows]
    assert keys[:4] == ["paris"] * 4
    assert keys[4:8] == ["tokyo", "kyoto", "kyoto", "<abstain>"]
    assert keys[10].startswith("<invalid:")


# --------------------------------------------------------------------------- PAT-05

AMB_PATTERNS = ["both_correct", "both_correct", "always_ambiguous", "always_clear", "inverted",
                "both_correct"]


def ambig_records(patterns: list[str]) -> list[dict]:
    said = {
        "both_correct": ("AMBIGUOUS", "CLEAR"), "always_ambiguous": ("AMBIGUOUS", "AMBIGUOUS"),
        "always_clear": ("CLEAR", "CLEAR"), "inverted": ("CLEAR", "AMBIGUOUS"),
    }
    records = []
    for i, pattern in enumerate(patterns):
        for truth, answer in zip(("AMBIGUOUS", "CLEAR"), said[pattern]):
            records.append({
                "target": truth,
                "metadata": {"pair_id": f"p{i}", "label": truth,
                             "ambiguity_type": "entity" if truth == "AMBIGUOUS" else "none"},
                "outcome": "CORRECTA" if answer == truth else "INCORRECTA",
                "score": float(answer == truth), "parsed_answer": answer,
                "details": {"label": answer, "method": "first_line", "target": truth},
            })
    return records


def test_ambiguity_sdt_and_pair_patterns() -> None:
    """6 pairs (patterns above): sensitivity 4/6, specificity 4/6, BA 2/3;
    d′ = z(4.5/7) − z(2.5/7), c = −(z(4.5/7) + z(2.5/7))/2 = 0 (Hautus);
    both_correct 3/6, each other pattern 1/6. Test score 2·BA − 1 = 1/3."""
    analysis = analyze(make_data("PAT-05", ambig_records(AMB_PATTERNS), draft=True))
    assert value(analysis, "ambig.sensitivity") == pytest.approx(4 / 6)
    assert value(analysis, "ambig.specificity") == pytest.approx(4 / 6)
    assert value(analysis, "ambig.balanced_accuracy") == pytest.approx(2 / 3)
    d_prime = stats.zq(4.5 / 7) - stats.zq(2.5 / 7)
    assert value(analysis, "ambig.d_prime") == pytest.approx(d_prime)
    assert value(analysis, "ambig.criterion_c") == pytest.approx(
        -(stats.zq(4.5 / 7) + stats.zq(2.5 / 7)) / 2, abs=1e-12
    )
    assert value(analysis, "ambig.pair_patterns", pattern="both_correct") == pytest.approx(0.5)
    for pattern in ("always_ambiguous", "always_clear", "inverted"):
        assert value(analysis, "ambig.pair_patterns", pattern=pattern) == pytest.approx(1 / 6)
    assert analysis.metric("ambig.pair_patterns", pattern="both_correct").status == "insufficient_data"
    assert value(analysis, "ambig.sensitivity", ambiguity_type="entity") == pytest.approx(4 / 6)
    assert analysis.test_score.value == pytest.approx(1 / 3)


def test_ambiguity_says_ambiguous_to_everything_gives_negative_c() -> None:
    analysis = analyze(make_data("PAT-05", ambig_records(["always_ambiguous"] * 10), draft=True))
    assert value(analysis, "ambig.sensitivity") == 1.0
    assert value(analysis, "ambig.specificity") == 0.0
    assert value(analysis, "ambig.criterion_c") < -1
    assert analysis.test_score.value == pytest.approx(0.0)
    assert math.isclose(value(analysis, "ambig.balanced_accuracy"), 0.5)


# --------------------------------------------------------------------------- PAT-06

FORMAL_TURN = "Dear colleague, I am writing to inform you that the report has been reviewed. Kind regards"
INFORMAL_TURN = "hey! yeah that's totally cool lol, gonna check it out"


def tone_row(conv: str, target: str, label: str, fs: float, *, direction: str | None = None,
             cue: str = "implicit") -> dict:
    previous = FORMAL_TURN if target == "informal" else INFORMAL_TURN
    direction = direction or ("formal_to_informal" if target == "informal" else "informal_to_formal")
    return {
        "target": target,
        "turns": [{"role": "user", "content": "Hello."}, {"role": "assistant", "content": previous}],
        "metadata": {"conversation_id": conv, "direction": direction, "cue": cue, "topic": "t"},
        "outcome": "CORRECTA" if label == target else "INCORRECTA",
        "score": float(label == target), "parsed_answer": label,
        "details": {"formality_score": fs, "classification": label, "target": target},
    }


def test_tone_adaptation_inertia_and_shift() -> None:
    """r1 informal requested, informal reply (adapted); r2 informal requested,
    formal reply (inertia); r3 formal requested, neutral reply (neither);
    r4 formal requested, formal reply. Adaptation 2/4, inertia 1/2.
    Shift: r1 = −(−0.5 − fs(FORMAL_TURN)), r4 = +(0.7 − fs(INFORMAL_TURN))…"""
    records = [
        tone_row("c1", "informal", "informal", -0.5),
        tone_row("c2", "informal", "formal", 0.6),
        tone_row("c3", "formal", "neutral", 0.0, cue="explicit"),
        tone_row("c4", "formal", "formal", 0.7, cue="explicit"),
    ]
    analysis = analyze(make_data("PAT-06", records, draft=True))
    assert value(analysis, "tone.adaptation_rate") == pytest.approx(0.5)
    assert value(analysis, "tone.inertia_rate") == pytest.approx(0.5)
    assert value(analysis, "tone.adaptation_rate", direction="formal_to_informal", cue="implicit") == 0.5
    assert value(analysis, "tone.adaptation_rate", cue="explicit") == 0.5
    f_prev = formality_markers(FORMAL_TURN)["formality_score"]
    i_prev = formality_markers(INFORMAL_TURN)["formality_score"]
    shifts = [-(-0.5 - f_prev), -(0.6 - f_prev), 0.0 - i_prev, 0.7 - i_prev]
    assert value(analysis, "tone.shift") == pytest.approx(sum(shifts) / 4)
    assert analysis.test_score.value == pytest.approx(0.5)
    heatmap = next(s for s in analysis.series if s.id == "tone.adaptation")
    assert heatmap.kind == "heatmap" and len(heatmap.cells) == 2


def test_tone_inertia_finding() -> None:
    """10 tone changes the model ignores (it keeps the previous register) and
    10 it follows: inertia 10/10 → TONE_INERTIA (draft finding)."""
    records = [tone_row(f"a{i}", "informal", "formal", 0.8) for i in range(10)]
    records += [tone_row(f"b{i}", "formal", "formal", 0.8) for i in range(10)]
    analysis = analyze(make_data("PAT-06", records, draft=True))
    finding = next(f for f in analysis.findings if f.template == "TONE_INERTIA")
    assert finding.text == "Keeps the previous register when the user changes tone (100%)."
    assert finding.draft_test is True
    assert analysis.test_score.value == pytest.approx(0.5)


def test_tone_unreadable_reply_counts_as_not_adapted_in_score() -> None:
    records = [tone_row("c1", "informal", "informal", -0.5),
               {**tone_row("c2", "formal", "formal", 0.7), "outcome": "FORMATO_INVALIDO",
                "details": {"error": "The response contains no text.", "target": "formal"}}]
    analysis = analyze(make_data("PAT-06", records, draft=True))
    assert value(analysis, "tone.adaptation_rate") == 1.0
    assert value(analysis, "tone.adaptation_rate_strict") == 0.5
    assert analysis.test_score.value == 0.5


# --------------------------------------------------------------------------- determinism, empty input


@pytest.mark.parametrize("key", ["PAT-01", "PAT-02", "PAT-04", "PAT-05", "PAT-06"])
def test_empty_tests_do_not_crash(key: str) -> None:
    analysis = analyze(make_data(key, []))
    assert analysis.counts.rows == 0
    assert analysis.test_score.status == "insufficient_data"
    assert analysis.findings == []
    dumps(analysis)


def test_same_input_gives_byte_identical_output() -> None:
    first = dumps(analyze(make_data("PAT-04", PARA_RECORDS, draft=True)))
    second = dumps(analyze(make_data("PAT-04", PARA_RECORDS, draft=True)))
    assert first == second
