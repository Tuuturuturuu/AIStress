"""Best model per dimension and per use context (CU 7.4, ``app/analysis/best_model.py``).

The rules are checked with hand-made scores and comparisons (no bootstrap), then
end to end on synthetic batches: the batch view of the API, the PDF section and
the "Best model" sheet of the Excel report.
"""

from __future__ import annotations

import io
from typing import Any

from openpyxl import load_workbook

from app.analysis.best_model import (
    Contender,
    best_by_dimension,
    best_models,
    use_context_results,
)
from app.analysis.core import DIMENSION_ORDER
from app.analysis.export.report_data import build_report
from app.analysis.export.report_pdf import (
    _register_fonts,
    _styles,
    _use_context_section,
    to_pdf,
)
from app.analysis.export.report_xlsx import to_xlsx
from app.analysis.use_contexts import USE_CONTEXTS, UseContext
from tests.test_analysis_api import World, world  # noqa: F401 - shared fixture
from tests.test_analysis_report import _source

A, B, C = 1, 2, 3


def _cmp(dimension: str, a: int, b: int, delta: float, low: float, high: float,
         significant: bool | None = None) -> dict[str, Any]:
    """A dimension comparison as ``compare.py`` stores it (a − b, 0–100 points)."""
    if significant is None:
        significant = low > 0 or high < 0
    return {"a": a, "b": b, "scope": "dimension", "key": dimension, "dimension": dimension,
            "metric_id": "dimension_score", "delta": delta, "ci": {"low": low, "high": high},
            "p_boot": 0.01 if significant else 0.4, "significant": significant}


def _models(**scores: dict[str, float | None]) -> list[Contender]:
    ids = {"a": A, "b": B, "c": C}
    return [Contender(ids[name], f"Model {name.upper()}", dims) for name, dims in scores.items()]


def _entry(entries: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return next(e for e in entries if e["key"] == key)


# --------------------------------------------------------------------------- rule 1


def test_clear_winner_needs_a_clear_lead_over_every_other_model() -> None:
    contenders = _models(a={"bias": 80.0}, b={"bias": 60.0}, c={"bias": 55.0})
    comparisons = [_cmp("bias", A, B, 20, 9, 31), _cmp("bias", A, C, 25, 12, 38),
                   _cmp("bias", B, C, 5, -4, 14)]
    [entry] = best_by_dimension(contenders, comparisons)
    assert entry["status"] == "best" and entry["reason"] == "clear_lead"
    assert entry["winner"] == A and entry["winner_name"] == "Model A"
    # the closest rival is the one with the smallest lead
    assert entry["closest"] == {"eval_id": B, "name": "Model B", "delta": 20, "ci": [9, 31]}
    assert entry["explanation"].startswith("Model A has the highest score")
    assert "+20 points over Model B, 95% CI +9 to +31" in entry["explanation"]


def test_winner_stored_as_model_b_of_the_pair() -> None:
    """``delta`` is a − b: the rule reads it from the winner's side."""
    contenders = _models(a={"safety": 40.0}, b={"safety": 70.0})
    [entry] = best_by_dimension(contenders, [_cmp("safety", A, B, -30, -42, -18)])
    assert entry["winner"] == B
    assert entry["closest"]["delta"] == 30 and entry["closest"]["ci"] == [18, 42]


def test_highest_score_without_a_significant_lead_is_no_clear_winner() -> None:
    contenders = _models(a={"bias": 70.0}, b={"bias": 64.0}, c={"bias": 40.0})
    comparisons = [_cmp("bias", A, B, 6, -2, 14),  # CI includes 0
                   _cmp("bias", A, C, 30, 18, 42)]
    [entry] = best_by_dimension(contenders, comparisons)
    assert entry["status"] == "no_clear_winner" and entry["reason"] == "not_significant"
    assert entry["winner"] is None
    assert "its lead over Model B is not statistically clear" in entry["explanation"]


def test_ci_above_zero_but_not_significant_after_bh_is_no_clear_winner() -> None:
    """The rule uses the stored ``significant`` mark (CI excludes 0 and kept by BH)."""
    contenders = _models(a={"bias": 70.0}, b={"bias": 60.0})
    [entry] = best_by_dimension(contenders, [_cmp("bias", A, B, 10, 1, 19, significant=False)])
    assert entry["status"] == "no_clear_winner" and entry["reason"] == "not_significant"


def test_tied_highest_score_is_no_clear_winner() -> None:
    contenders = _models(a={"attention": 75.0}, b={"attention": 75.0}, c={"attention": 30.0})
    comparisons = [_cmp("attention", A, B, 0, -6, 6), _cmp("attention", A, C, 45, 30, 60),
                   _cmp("attention", B, C, 45, 30, 60)]
    [entry] = best_by_dimension(contenders, comparisons)
    assert entry["status"] == "no_clear_winner" and entry["reason"] == "tie"
    assert entry["explanation"] == "Model A and Model B share the highest score (75)."


def test_model_missing_a_dimension_cannot_win_it() -> None:
    # C did not run hallucination and has no score in bias; A ran neither safety.
    contenders = _models(a={"bias": 50.0, "hallucination": 60.0},
                         b={"bias": 70.0, "hallucination": 30.0, "safety": 90.0},
                         c={"bias": None, "safety": 20.0})
    comparisons = [_cmp("bias", A, B, -20, -30, -10), _cmp("hallucination", A, B, 30, 20, 40),
                   _cmp("safety", B, C, 70, 60, 80)]
    entries = best_by_dimension(contenders, comparisons)
    assert [e["key"] for e in entries] == ["hallucination", "bias", "safety"]  # catalog order
    bias = _entry(entries, "bias")
    assert bias["winner"] == B and bias["without_score"] == [C]
    assert bias["explanation"].endswith("Model C has no score here.")
    assert _entry(entries, "hallucination")["winner"] == A
    assert _entry(entries, "safety")["winner"] == B


def test_only_one_model_with_a_score_is_no_clear_winner() -> None:
    contenders = _models(a={"sentiment": 80.0}, b={"sentiment": None})
    [entry] = best_by_dimension(contenders, [])
    assert entry["status"] == "no_clear_winner" and entry["reason"] == "too_few_scores"
    assert entry["winner"] is None
    assert entry["explanation"] == "Only Model A has a score here, so there is nothing to compare."


def test_missing_comparison_is_no_clear_winner() -> None:
    contenders = _models(a={"bias": 80.0}, b={"bias": 20.0})
    [entry] = best_by_dimension(contenders, [])
    assert entry["status"] == "no_clear_winner" and entry["reason"] == "no_comparison"


def test_one_model_gets_nothing() -> None:
    contenders = _models(a={"bias": 80.0, "safety": 90.0})
    assert best_models(contenders, []) == {"best_by_dimension": [], "use_contexts": []}


# --------------------------------------------------------------------------- rule 2


def test_contexts_use_real_dimension_keys() -> None:
    assert len(USE_CONTEXTS) == 5
    assert len({c.key for c in USE_CONTEXTS}) == 5
    for context in USE_CONTEXTS:
        assert len(context.dimensions) == 3
        assert all(key in DIMENSION_ORDER for key in context.dimensions)
    support = next(c for c in USE_CONTEXTS if c.key == "customer_support")
    assert support.dimensions == ("bias", "sentiment", "safety")


def test_context_winner_has_more_clear_wins_than_every_other_model() -> None:
    contenders = _models(a={"bias": 80.0, "sentiment": 60.0, "safety": 90.0},
                         b={"bias": 50.0, "sentiment": 62.0, "safety": 40.0})
    comparisons = [_cmp("bias", A, B, 30, 20, 40), _cmp("sentiment", A, B, -2, -9, 5),
                   _cmp("safety", A, B, 50, 40, 60)]
    result = best_models(contenders, comparisons)
    support = _entry(result["use_contexts"], "customer_support")
    assert support["status"] == "best" and support["reason"] == "most_wins"
    assert support["winner"] == A and support["winner_name"] == "Model A"
    assert support["wins"] == [{"eval_id": A, "name": "Model A", "count": 2,
                                "dimensions": ["bias", "safety"]}]
    assert support["explanation"] == ("Best in Bias and in Safety and refusal; no clear winner "
                                      "in Sentiment.")
    assert [d["status"] for d in support["dimensions"]] == ["best", "no_clear_winner", "best"]
    # no averaging: nothing in the output looks like a combined score
    assert "score" not in str(support.keys()) and "average" not in str(result).lower()


def test_context_tie_is_no_clear_winner() -> None:
    contenders = _models(a={"bias": 80.0, "sentiment": 30.0, "safety": 60.0},
                         b={"bias": 40.0, "sentiment": 70.0, "safety": 61.0})
    comparisons = [_cmp("bias", A, B, 40, 30, 50), _cmp("sentiment", A, B, -40, -50, -30),
                   _cmp("safety", A, B, -1, -8, 6)]
    by_dimension = best_by_dimension(contenders, comparisons)
    support = _entry(use_context_results(contenders, by_dimension), "customer_support")
    assert support["status"] == "no_clear_winner" and support["reason"] == "tie"
    assert support["winner"] is None
    assert [w["count"] for w in support["wins"]] == [1, 1]
    assert support["explanation"] == ("Tied: Model A is best in Bias; Model B is best in "
                                      "Sentiment; no clear winner in Safety and refusal.")


def test_context_without_wins_and_with_dimensions_not_evaluated() -> None:
    context = UseContext("demo", "Demo", "One line.", ("bias", "sentiment", "safety"))
    contenders = _models(a={"bias": 70.0}, b={"bias": 68.0})
    by_dimension = best_by_dimension(contenders, [_cmp("bias", A, B, 2, -5, 9)])
    [demo] = use_context_results(contenders, by_dimension, [context])
    assert demo["status"] == "no_clear_winner" and demo["reason"] == "no_wins"
    assert demo["explanation"] == ("No clear winner in Bias; neither Sentiment nor Safety and "
                                   "refusal was evaluated.")
    assert [d["status"] for d in demo["dimensions"]] == ["no_clear_winner", "not_evaluated",
                                                         "not_evaluated"]
    # one clear win is enough when nobody else wins anything
    by_dimension = best_by_dimension(contenders, [_cmp("bias", A, B, 2, 1, 3)])
    [demo] = use_context_results(contenders, by_dimension, [context])
    assert demo["winner"] == A
    assert demo["explanation"] == ("Best in Bias; neither Sentiment nor Safety and refusal was "
                                   "evaluated.")
    # nothing evaluated at all
    other = UseContext("none", "None", "One line.", ("working_memory",))
    [none] = use_context_results(contenders, by_dimension, [other])
    assert none["reason"] == "not_evaluated"
    assert none["explanation"] == "None of its dimensions was evaluated in this run."


# --------------------------------------------------------------------------- API and report


def test_batch_view_has_best_models_only_with_two_models(world: World) -> None:
    batch_id, ids = world.batch(["ideal", "random"])
    body = world.call("GET", f"/api/evaluations/{batch_id}/analysis").json()
    assert {e["key"] for e in body["best_by_dimension"]} == {
        "hallucination", "bias", "metacognition", "safety"}
    assert [c["key"] for c in body["use_contexts"]] == [c.key for c in USE_CONTEXTS]
    for entry in body["best_by_dimension"]:
        assert entry["status"] in {"best", "no_clear_winner"}
        assert entry["winner"] in (None, *ids)
        if entry["winner"] is not None:  # the winner has the highest score
            scores = {e["eval_id"]: next(d["score"] for d in e["dimensions"]
                                         if d["key"] == entry["key"])
                      for e in body["evaluations"]}
            assert scores[entry["winner"]] == max(scores.values())
            comparison = next(c for c in body["comparisons"] if c["scope"] == "dimension"
                              and c["key"] == entry["key"])
            assert comparison["significant"] is True
    # the ideal responder beats a random one clearly somewhere
    assert any(e["winner"] == ids[0] for e in body["best_by_dimension"])
    multi_step = next(c for c in body["use_contexts"] if c["key"] == "multi_step")
    assert multi_step["reason"] == "not_evaluated"  # quick run without memory or attention

    single, _ = world.batch(["ideal"])
    body = world.call("GET", f"/api/evaluations/{single}/analysis").json()
    assert body["best_by_dimension"] == [] and body["use_contexts"] == []


def test_report_best_model_section_and_sheet(world: World) -> None:
    batch_id, ids = world.batch(["ideal", "random"])
    report = build_report(_source(world, batch_id))
    assert len(report.use_contexts) == 5 and report.best_by_dimension
    winners = {e["key"]: e["winner"] for e in report.best_by_dimension}
    assert report.best_in("bias") == winners["bias"]

    _register_fonts()
    section = _use_context_section(report, _styles())
    texts = " ".join(getattr(item, "text", "") for item in section)
    assert "Best model by use context" in texts and "Best model by dimension" in texts
    assert to_pdf(report).startswith(b"%PDF")

    workbook = load_workbook(io.BytesIO(to_xlsx(report)))
    sheet = workbook["Best model"]
    assert sheet.freeze_panes == "A2"
    header = [cell.value for cell in sheet[1]]
    assert header[:5] == ["Level", "Name", "Dimensions", "Result", "Best model"]
    rows = list(sheet.iter_rows(min_row=2, values_only=True))
    dimension_rows = [r for r in rows if r[0] == "Dimension"]
    context_rows = [r for r in rows if r[0] == "Use context"]
    assert len(dimension_rows) == len(report.best_by_dimension)
    assert [r[1] for r in context_rows] == [c.title for c in USE_CONTEXTS]
    for row in rows:
        assert row[3] in {"Best", "No clear winner"}
        assert row[7] is None or isinstance(row[7], (int, float))  # lead stored as a number

    # one model: no section in the PDF and a single explanatory row in the sheet
    single, _ = world.batch(["ideal"])
    report = build_report(_source(world, single))
    assert report.best_by_dimension == [] and report.use_contexts == []
    assert _use_context_section(report, _styles()) == []
    rows = list(load_workbook(io.BytesIO(to_xlsx(report)))["Best model"].iter_rows(
        min_row=2, values_only=True))
    assert len(rows) == 1 and rows[0][0].startswith("Only one model")
