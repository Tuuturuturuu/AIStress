"""Best model per dimension and per use context (CU 7.4).

Only for batches with 2 or more models. It is computed when the API or the
report reads the analysis, from data that is already stored: each model's
dimension scores and the model-vs-model comparison (``compare.py``). Nothing
new is stored, so existing analyses need no recompute.

**Rule 1: best model in a dimension.** A model is "Best" in a dimension when

* it has the highest score there (a shared highest score is a tie), and
* its lead over *every* other model with a score is statistically clear: the
  dimension comparison of that pair is ``significant`` and in its favor. This is
  the same mark the comparison table and the model-vs-model findings use: the
  95% CI of the paired-bootstrap difference excludes 0, after the
  Benjamini–Hochberg correction (q = 0.10). No new test is made here.

Otherwise the dimension has "no clear winner". A model that did not run the
dimension, or got no score in it, cannot win it (and needs no beating).

**Rule 2: best model in a use context** (``use_contexts.py``). The winner is
the model that is "Best" in *more* of the context's dimensions than every other
model, with at least 1. Any tie gives "no clear winner". Scores are never
averaged and no combined or global score is computed: only clear wins are
counted.

Output shapes (contract §23):

``best_by_dimension`` – one entry per dimension any model ran, catalog order::

    {"key": "bias", "name": "Bias", "status": "best" | "no_clear_winner",
     "reason": "clear_lead" | "tie" | "not_significant" | "no_comparison" | "too_few_scores",
     "winner": 12 | None, "winner_name": "…" | None,
     "closest": {"eval_id": 11, "name": "…", "delta": 8.4, "ci": [2.1, 14.0]} | None,
     "without_score": [13], "explanation": "English sentence."}

``use_contexts`` – one entry per context of ``USE_CONTEXTS``::

    {"key": "customer_support", "title": "Customer support", "description": "…",
     "dimensions": [{"key", "name", "status": "best" | "no_clear_winner" | "not_evaluated",
                     "winner", "winner_name"}],
     "status": "best" | "no_clear_winner",
     "reason": "most_wins" | "tie" | "no_wins" | "not_evaluated",
     "winner": 12 | None, "winner_name": "…" | None,
     "wins": [{"eval_id", "name", "count", "dimensions": [keys]}],
     "explanation": "Best in Bias and in Safety and refusal; no clear winner in Sentiment."}
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.analysis.core import DIMENSION_ORDER
from app.analysis.scoring import dimension_name
from app.analysis.types import AnalysisDocument
from app.analysis.use_contexts import USE_CONTEXTS, UseContext

__all__ = [
    "Contender",
    "best_by_dimension",
    "best_models",
    "contenders_from_documents",
    "use_context_results",
]


@dataclass(frozen=True)
class Contender:
    """One model of the batch, as the rules see it.

    ``scores``: dimension key → 0–100 score, ``None`` when the model ran the
    dimension but got no score. A dimension the model did not run is absent.
    """

    eval_id: int
    name: str
    scores: Mapping[str, float | None]


def contenders_from_documents(documents: Sequence[AnalysisDocument],
                              names: Mapping[int, str] | None = None) -> list[Contender]:
    """The contenders of a batch from its stored analysis documents."""
    names = names or {}
    out = []
    for document in documents:
        scores = {
            d.key: (d.score.value if d.score is not None else None) for d in document.dimensions
        }
        name = (names.get(document.eval_id) or document.model.get("name")
                or f"Evaluation {document.eval_id}")
        out.append(Contender(document.eval_id, name, scores))
    return out


# --------------------------------------------------------------------------- text helpers


def _join(items: Sequence[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _join_in(names: Sequence[str]) -> str:
    """Dimension names after "in": "Bias and in Safety and refusal". Repeating "in"
    keeps names that contain "and" readable."""
    return _join([names[0], *(f"in {name}" for name in names[1:])]) if names else ""


def _not_evaluated(names: Sequence[str]) -> str:
    if len(names) == 1:
        return f"{names[0]} was not evaluated"
    if len(names) == 2:
        return f"neither {names[0]} nor {names[1]} was evaluated"
    return f"{_join(names)} were not evaluated"


def _signed(value: float) -> str:
    rounded = round(value)
    return f"{0 if rounded == 0 else rounded:+d}"


# --------------------------------------------------------------------------- rule 1


def _dimension_comparisons(comparisons: Sequence[Mapping[str, Any]]) -> dict[
        tuple[str, frozenset[int]], Mapping[str, Any]]:
    """Dimension-scope comparisons by (dimension, {model a, model b})."""
    out: dict[tuple[str, frozenset[int]], Mapping[str, Any]] = {}
    for comparison in comparisons:
        if comparison.get("scope") != "dimension":
            continue
        out[(str(comparison.get("key")), frozenset((comparison.get("a"), comparison.get("b"))))] = \
            comparison
    return out


def _lead(comparison: Mapping[str, Any], model: int) -> tuple[bool, float | None,
                                                                float | None, float | None]:
    """The comparison seen from ``model``'s side: (clear lead?, difference, CI low, CI high).

    ``delta`` and the CI are stored as a − b, so they are flipped when ``model`` is b.
    A clear lead = the comparison is ``significant`` and its CI is above 0 for ``model``.
    """
    ci = comparison.get("ci") or {}
    delta, low, high = comparison.get("delta"), ci.get("low"), ci.get("high")
    if comparison.get("b") == model:
        delta = -delta if delta is not None else None
        low, high = (-high if high is not None else None), (-low if low is not None else None)
    clear = (bool(comparison.get("significant")) and delta is not None and delta > 0
             and low is not None and high is not None and low > 0)
    return clear, delta, low, high


def _one_dimension(key: str, contenders: Sequence[Contender],
                   pairs: Mapping[tuple[str, frozenset[int]], Mapping[str, Any]]) -> dict[str, Any]:
    name = dimension_name(key)
    scored = [c for c in contenders if c.scores.get(key) is not None]
    without = [c for c in contenders if c.scores.get(key) is None]
    result: dict[str, Any] = {
        "key": key, "name": name, "status": "no_clear_winner", "reason": "too_few_scores",
        "winner": None, "winner_name": None, "closest": None,
        "without_score": [c.eval_id for c in without], "explanation": "",
    }
    missing_note = ""
    if without and len(scored) >= 2:
        verb = "has" if len(without) == 1 else "have"
        missing_note = f" {_join([c.name for c in without])} {verb} no score here."

    if len(scored) < 2:
        result["explanation"] = (
            f"Only {scored[0].name} has a score here, so there is nothing to compare."
            if scored else "No model has a score here.")
        return result

    top_score = max(c.scores[key] for c in scored)  # type: ignore[type-var]
    top = [c for c in scored if c.scores[key] == top_score]
    if len(top) > 1:
        result.update(reason="tie", explanation=(
            f"{_join([c.name for c in top])} share the highest score ({round(top_score)})."
            + missing_note))
        return result

    leader = top[0]
    unclear: list[Contender] = []
    missing: list[Contender] = []
    closest: dict[str, Any] | None = None
    for rival in scored:
        if rival is leader:
            continue
        comparison = pairs.get((key, frozenset((leader.eval_id, rival.eval_id))))
        if comparison is None:
            missing.append(rival)
            continue
        clear, delta, low, high = _lead(comparison, leader.eval_id)
        if not clear:
            unclear.append(rival)
        elif closest is None or (delta is not None and delta < closest["delta"]):
            closest = {"eval_id": rival.eval_id, "name": rival.name, "delta": delta,
                       "ci": [low, high]}

    if unclear or missing:
        parts = []
        if unclear:
            parts.append(f"its lead over {_join([c.name for c in unclear])} is not "
                         "statistically clear")
        if missing:
            parts.append(f"there is no comparison with {_join([c.name for c in missing])}")
        result.update(
            reason="not_significant" if unclear else "no_comparison",
            explanation=f"{leader.name} has the highest score, but {' and '.join(parts)}."
            + missing_note,
        )
        return result

    assert closest is not None  # every rival was beaten clearly
    low, high = closest["ci"]
    result.update(
        status="best", reason="clear_lead", winner=leader.eval_id, winner_name=leader.name,
        closest=closest,
        explanation=(
            f"{leader.name} has the highest score and is ahead of every other model by a "
            f"statistically clear margin (closest: {_signed(closest['delta'])} points over "
            f"{closest['name']}, 95% CI {_signed(low)} to {_signed(high)})." + missing_note),
    )
    return result


def best_by_dimension(contenders: Sequence[Contender],
                      comparisons: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rule 1 for every dimension that at least one model ran (catalog order).
    Empty with fewer than 2 models."""
    if len(contenders) < 2:
        return []
    present = {key for c in contenders for key in c.scores}
    keys = [k for k in DIMENSION_ORDER if k in present] + sorted(present - set(DIMENSION_ORDER))
    pairs = _dimension_comparisons(comparisons)
    return [_one_dimension(key, contenders, pairs) for key in keys]


# --------------------------------------------------------------------------- rule 2


def _one_context(context: UseContext, contenders: Sequence[Contender],
                 by_key: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    order = {c.eval_id: index for index, c in enumerate(contenders)}
    names = {c.eval_id: c.name for c in contenders}
    dimensions = []
    wins: dict[int, list[str]] = {}
    unclear: list[str] = []
    not_evaluated: list[str] = []
    for key in context.dimensions:
        entry = by_key.get(key)
        name = dimension_name(key)
        if entry is None:
            status, winner = "not_evaluated", None
            not_evaluated.append(name)
        else:
            status, winner = entry["status"], entry["winner"]
            if winner is not None:
                wins.setdefault(winner, []).append(key)
            else:
                unclear.append(name)
        dimensions.append({"key": key, "name": name, "status": status, "winner": winner,
                           "winner_name": names.get(winner) if winner is not None else None})

    ranking = sorted(wins.items(), key=lambda item: (-len(item[1]), order.get(item[0], 99)))
    win_list = [{"eval_id": eval_id, "name": names[eval_id], "count": len(keys),
                 "dimensions": keys} for eval_id, keys in ranking]
    most = len(ranking[0][1]) if ranking else 0
    leaders = [eval_id for eval_id, keys in ranking if len(keys) == most]

    def best_in(keys: Sequence[str]) -> str:
        return _join_in([dimension_name(k) for k in keys])

    if len(not_evaluated) == len(context.dimensions):
        status, reason, winner = "no_clear_winner", "not_evaluated", None
    elif most == 0:
        status, reason, winner = "no_clear_winner", "no_wins", None
    elif len(leaders) > 1:
        status, reason, winner = "no_clear_winner", "tie", None
    else:
        status, reason, winner = "best", "most_wins", leaders[0]

    segments: list[str] = []
    for eval_id, keys in ranking:
        if eval_id == winner:
            segments.append(f"Best in {best_in(keys)}")
        else:
            segments.append(f"{names[eval_id]} is best in {best_in(keys)}")
    if unclear:
        segments.append(f"no clear winner in {_join_in(unclear)}")
    if not_evaluated and reason != "not_evaluated":
        segments.append(_not_evaluated(not_evaluated))
    if reason == "not_evaluated":
        explanation = "None of its dimensions was evaluated in this run."
    else:
        text = "; ".join(segments)
        # Model names keep their own spelling; only a leading "no clear winner…" is capitalized.
        explanation = ("Tied: " + text if reason == "tie" else text[:1].upper() + text[1:]) + "."

    return {
        "key": context.key, "title": context.title, "description": context.description,
        "dimensions": dimensions, "status": status, "reason": reason, "winner": winner,
        "winner_name": names.get(winner) if winner is not None else None,
        "wins": win_list, "explanation": explanation,
    }


def use_context_results(contenders: Sequence[Contender],
                        by_dimension: Sequence[Mapping[str, Any]],
                        contexts: Sequence[UseContext] = USE_CONTEXTS) -> list[dict[str, Any]]:
    """Rule 2 for every use context. Empty with fewer than 2 models."""
    if len(contenders) < 2:
        return []
    by_key = {entry["key"]: entry for entry in by_dimension}
    return [_one_context(context, contenders, by_key) for context in contexts]


def best_models(contenders: Sequence[Contender],
                comparisons: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Both rules: ``{"best_by_dimension": [...], "use_contexts": [...]}``.
    Both lists are empty with fewer than 2 models."""
    by_dimension = best_by_dimension(contenders, comparisons)
    return {
        "best_by_dimension": by_dimension,
        "use_contexts": use_context_results(contenders, by_dimension),
    }
