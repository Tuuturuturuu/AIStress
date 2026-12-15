"""API views of analyses: what the Results page receives (contract §11, §19, §20).

The stored ``AnalysisDocument`` holds everything (all metrics, all series). The
views below keep what the UI shows:

* ``evaluation_view`` – one model: dimension scores (0–100) with their tests,
  strengths/weaknesses, the 27 core metrics, the findings (with source
  citations), chart-ready series of the core metrics, validity notes and the
  synthetic flag;
* ``batch_view`` – every model of a batch plus the model-vs-model comparisons,
  the radar-chart ``profile`` and the "best model" marks per dimension and per
  use context (``best_model.py``, computed here at read time).

No view contains an overall score (§20).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.analysis.best_model import best_models, contenders_from_documents
from app.analysis.core import CORE_BY_ID, core_metrics_view
from app.analysis.findings import KEPT_BY_ID
from app.analysis.scoring import validity_notes
from app.analysis.sources import SOURCES
from app.analysis.types import AnalysisDocument, Finding, ProfileEntry, round_floats

__all__ = [
    "batch_profile",
    "batch_view",
    "comparison_finding_view",
    "evaluation_view",
    "finding_view",
    "test_view",
]


def _ci_pair(ci: Any, scale: float = 1.0) -> list[float | None] | None:
    if ci is None or ci.low is None or ci.high is None:
        return None
    return [ci.low * scale, ci.high * scale]


def _source(key: str) -> dict[str, Any]:
    entry = SOURCES.get(key) or {}
    return {"key": key, "short": entry.get("short", key), "url": entry.get("url")}


def finding_view(finding: Finding, *, key_ids: Sequence[str] = ()) -> dict[str, Any]:
    data = finding.to_dict()
    kept = KEPT_BY_ID.get(finding.template)
    data["sources"] = [_source(key) for key in finding.sources]
    data["core_metric"] = kept.core_metric if kept else None
    data["is_key"] = finding.id in key_ids
    return data


def comparison_finding_view(finding: dict[str, Any]) -> dict[str, Any]:
    """A batch (model vs model) finding in the same shape as ``finding_view``,
    plus ``a`` (higher model) and ``b`` (lower model)."""
    data = dict(finding)
    data["sources"] = [_source(key) if isinstance(key, str) else key
                       for key in finding.get("sources") or []]
    data.setdefault("test_key", "DIM")
    data.setdefault("polarity", "neutral")
    data.setdefault("severity", "notable")
    data.setdefault("priority", 0.0)
    data.setdefault("draft_test", False)
    data["core_metric"] = None
    data["is_key"] = True
    return data


#: aggregate analysis status of a batch: the first of these found among its models
STATUS_ORDER = ("EN_CALCULO", "PENDIENTE", "ERROR", "stale", "TERMINADO", "none")


def aggregate_status(statuses: Sequence[str]) -> str:
    """One analysis status for a set of models (batch list and batch view):
    in progress first, then errors, then stale, then finished; ``none`` when no
    model has an analysis."""
    present = set(statuses)
    return next((s for s in STATUS_ORDER if s in present), "none")


def _entry(entry: ProfileEntry) -> dict[str, Any]:
    return {
        "key": entry.key, "name": entry.name,
        "score": entry.value * 100 if entry.value is not None else None,
        "ci": [v * 100 if v is not None else None for v in entry.ci] if entry.ci else None,
        "relative": entry.relative, "top_finding_id": entry.top_finding_id,
    }


def _series_for_core(document: AnalysisDocument) -> list[dict[str, Any]]:
    """Chart data of the series linked to core metrics (§19)."""
    wanted: dict[tuple[str, str], list[str]] = {}
    for core in CORE_BY_ID.values():
        for series_id in core.series:
            for test_key in core.tests:
                wanted.setdefault((test_key, series_id), []).append(core.id)
    tests = dict(document.tests)
    if document.cross_cutting is not None:
        tests["XCUT"] = document.cross_cutting
    out = []
    for test_key in sorted(tests):
        for series in tests[test_key].series:
            core_ids = wanted.get((test_key, series.id))
            if core_ids:
                out.append({**series.to_dict(), "test_key": test_key, "core_metrics": core_ids})
    # §20: the pooled safety trade-off point is additional data, kept as a chart only
    if document.cross_cutting is not None:
        for series in document.cross_cutting.series:
            if series.id == "safety.tradeoff":
                out.append({**series.to_dict(), "test_key": "XCUT", "core_metrics": [],
                            "additional": True})
    return out


def test_view(document: AnalysisDocument, test_key: str) -> dict[str, Any] | None:
    """Score summary of one test inside ``evaluation_view``."""
    analysis = document.tests.get(test_key)
    if analysis is None:
        return None
    score = analysis.test_score
    name = (analysis.test_key)
    return {
        "test_key": test_key,
        "name": name,
        "dimension": analysis.dimension,
        "draft": analysis.draft,
        "score": score.value * 100 if score is not None and score.value is not None else None,
        "ci": _ci_pair(score.ci, 100) if score is not None else None,
        "status": score.status if score is not None else "insufficient_data",
        "reason": score.reason if score is not None else "no_score",
        "flags": list(score.flags) if score is not None else [],
        "n_valid": score.n if score is not None else 0,
        "counts": analysis.counts.to_dict(),
    }


def evaluation_view(document: AnalysisDocument, *, analysis_id: int | None = None,
                    status: str = "TERMINADO", stale: bool = False,
                    test_names: dict[str, str] | None = None) -> dict[str, Any]:
    """The per-model analysis for the Results page (see contract §21 for the shape)."""
    names = test_names or {}
    dimensions = []
    for dimension in document.dimensions:
        score = dimension.score
        tests = []
        for key in dimension.tests:
            view = test_view(document, key)
            if view is not None:
                view["name"] = names.get(key, key)
                tests.append(view)
        dimensions.append({
            "key": dimension.key,
            "name": dimension.name,
            "score": score.value if score is not None else None,
            "ci": _ci_pair(score.ci) if score is not None else None,
            "status": score.status if score is not None else "insufficient_data",
            "coverage": dimension.coverage,
            "indicative": dimension.indicative,
            "tests": tests,
        })
    return round_floats({
        "eval_id": document.eval_id,
        "batch_id": document.batch_id,
        "analysis_id": analysis_id,
        "status": status,
        "stale": stale,
        "is_synthetic": document.is_synthetic,
        "is_partial": document.is_partial,
        "mode": document.mode,
        "suite_version": document.suite_version,
        "computed_at": document.computed_at,
        "bootstrap": document.bootstrap,
        "model": dict(document.model),
        "dimensions": dimensions,
        "strengths": [_entry(e) for e in document.strengths],
        "weaknesses": [_entry(e) for e in document.weaknesses],
        "core_metrics": core_metrics_view(document),
        "findings": [finding_view(f, key_ids=document.key_findings) for f in document.findings],
        "key_findings": list(document.key_findings),
        "series": _series_for_core(document),
        "validity_notes": validity_notes(document),
        "flags": [f.to_dict() for f in document.flags],
        "warnings": list(document.warnings),
    })


def batch_profile(documents: Sequence[AnalysisDocument],
                  comparison_findings: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    """Radar-chart data for every model of a batch (no overall score, §20).

    ``{"models": [{id, eval_id, name, strengths, weaknesses}],
    "dimensions": [{key, name, values: [0–100 | null per model],
    ci: [[low, high] | null per model]}], "findings": [text]}``.
    """
    order: list[tuple[str, str]] = []
    for document in documents:
        for dimension in document.dimensions:
            if (dimension.key, dimension.name) not in order:
                order.append((dimension.key, dimension.name))
    dims = []
    for key, name in order:
        values, cis = [], []
        for document in documents:
            match = next((d for d in document.dimensions if d.key == key), None)
            score = match.score if match is not None else None
            values.append(score.value if score is not None else None)
            cis.append(_ci_pair(score.ci) if score is not None else None)
        dims.append({"key": key, "name": name, "values": values, "ci": cis})
    if len(documents) > 1:
        texts = [f["text"] for f in comparison_findings]
    else:
        texts = []
        for document in documents:
            by_id = {f.id: f for f in document.findings}
            texts += [by_id[i].text for i in document.key_findings if i in by_id]
    return round_floats({
        "models": [
            {
                "id": document.eval_id, "eval_id": document.eval_id,
                "name": document.model.get("name") or f"Evaluation {document.eval_id}",
                "strengths": [_entry(e) for e in document.strengths],
                "weaknesses": [_entry(e) for e in document.weaknesses],
            }
            for document in documents
        ],
        "dimensions": dims,
        "findings": texts,
    })


def batch_view(
    batch_id: str,
    entries: Sequence[dict[str, Any]],
    batch_document: dict[str, Any] | None,
    *,
    batch_status: str | None,
    batch_stale: bool,
    batch_error: str | None = None,
) -> dict[str, Any]:
    """The batch analysis (``GET /api/evaluations/{batch_id}/analysis``).

    ``entries``: one dict per evaluation with ``eval_id``, ``model_name``,
    ``evaluation_status`` and, when analyzed, ``document``, ``analysis_id``,
    ``status``, ``stale``, ``error_message``.
    """
    evaluations = []
    documents = []
    names: dict[int, str] = {}
    for entry in entries:
        document: AnalysisDocument | None = entry.get("document")
        item: dict[str, Any] = {
            "eval_id": entry["eval_id"],
            "model_name": entry["model_name"],
            "evaluation_status": entry["evaluation_status"],
            "analysis_id": entry.get("analysis_id"),
            # none = never analyzed; PENDIENTE / EN_CALCULO = on its way (placeholder row)
            "status": entry.get("status") or "none",
            "stale": bool(entry.get("stale")),
            "error_message": entry.get("error_message"),
            "is_synthetic": bool(entry.get("is_synthetic")),
            "is_partial": False,
            "computed_at": None,
            "dimensions": [],
            "strengths": [],
            "weaknesses": [],
            "key_findings": [],
        }
        if document is not None:
            documents.append(document)
            names[document.eval_id] = entry["model_name"]
            by_id = {f.id: f for f in document.findings}
            item.update(
                is_partial=document.is_partial,
                is_synthetic=document.is_synthetic,
                computed_at=document.computed_at,
                dimensions=[
                    {"key": d.key, "name": d.name,
                     "score": d.score.value if d.score else None,
                     "ci": _ci_pair(d.score.ci) if d.score else None,
                     "indicative": d.indicative}
                    for d in document.dimensions
                ],
                strengths=[_entry(e) for e in document.strengths],
                weaknesses=[_entry(e) for e in document.weaknesses],
                key_findings=[
                    finding_view(by_id[i], key_ids=document.key_findings)
                    for i in document.key_findings if i in by_id
                ],
            )
        evaluations.append(item)
    batch_document = batch_document or {}
    raw_findings = batch_document.get("findings") or []
    comparison_findings = [comparison_finding_view(f) for f in raw_findings]
    # CU 7.4: best model per dimension and per use context, from the stored comparison
    # (nothing is recomputed). Only with 2+ analyzed models and a finished comparison.
    comparisons = batch_document.get("comparisons") or []
    best: dict[str, list[dict[str, Any]]] = {"best_by_dimension": [], "use_contexts": []}
    if len(documents) > 1 and batch_status == "TERMINADO":
        best = best_models(contenders_from_documents(documents, names), comparisons)
    statuses = [e["status"] for e in evaluations if e.get("analysis_id")]
    if "TERMINADO" in statuses:
        status = "TERMINADO"  # results to show, even if another model is still pending
    else:
        status = aggregate_status(statuses)
        status = "PENDIENTE" if status == "none" else status
    return round_floats({
        "batch_id": batch_id,
        "status": status,
        "comparison_status": batch_status or "PENDIENTE",
        "error_message": batch_error if batch_status == "ERROR" else None,
        "stale": batch_stale or any(e["stale"] for e in evaluations),
        "suite_version": batch_document.get("suite_version")
        or (documents[0].suite_version if documents else None),
        "computed_at": batch_document.get("computed_at"),
        "is_synthetic": bool(evaluations) and all(e["is_synthetic"] for e in evaluations),
        "partial": bool(batch_document.get("partial")),
        "evaluations": evaluations,
        "comparisons": comparisons,
        "findings": comparison_findings,
        "findings_total": batch_document.get("findings_total", len(raw_findings)),
        "profile": batch_profile(documents, comparison_findings),
        "best_by_dimension": best["best_by_dimension"],
        "use_contexts": best["use_contexts"],
    })
