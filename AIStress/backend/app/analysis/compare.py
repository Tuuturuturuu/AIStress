"""Model vs model comparison inside one batch (contract §7, §20).

All evaluations of a batch ran the same tests with the same item selection, so
their answers can be **paired** item by item. For every test:

1. **Common clusters**: the clusters (items, BBQ groups, pairs, …) with at least
   one valid row in *every* evaluation of the batch. If they are fewer than 80 %
   of all clusters seen, the comparison is marked ``partial``.
2. **Paired bootstrap**: one sequence of resamples of the common clusters
   (within strata), *shared by all models*. In each replicate every model's test
   score is recomputed on the same drawn clusters, so the difference between
   two models is not inflated by item sampling noise.
3. **Test scope**: Δ = score(A) − score(B) on the common items (0–100 points),
   95 % percentile CI and bootstrap p against 0. For accuracy-type tests also the
   **exact McNemar test** on the paired correct/incorrect answers.
4. **Dimension scope**: Δ of the dimension scores (mean of the test scores both
   models have), from the same replicates.
5. **Metric scope** (core metrics, §19): the two values with their own CIs side
   by side. These are not resampled jointly; a difference is called significant
   only when the two 95 % CIs do not overlap (a conservative check), and it does
   not enter the BH step.
6. **Benjamini–Hochberg** at q = 0.10 over all test and dimension comparisons
   of the batch; ``significant`` = kept by BH and the CI excludes 0.

There is no overall score (§20), so models are never ranked globally. The batch
findings say which model scores higher on which dimension (``CMP_DIM``). They go
through the same selection as the model findings: by priority, at most 2 per
dimension and 5 in total; the first one is the largest difference.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from itertools import combinations
from typing import Any

from app.analysis import stats
from app.analysis.base import analyzer_for
from app.analysis.core import CORE_METRICS, DIMENSION_ORDER
from app.analysis.findings import KEY_FINDINGS, MAX_PER_DIMENSION
from app.analysis.loader import EvalData, Row
from app.analysis.scoring import _safe_score, dimension_name, eligible, score_clusters
from app.analysis.types import AnalysisDocument

__all__ = [
    "ACCURACY_EXCLUDED",
    "MIN_OVERLAP",
    "compare_batch",
]

MIN_OVERLAP = 0.80
BH_Q = 0.10
#: comparison findings: a dimension difference of this many points is one unit of
#: effect in the priority, and from ``STRONG_DELTA`` points on it is "strong".
DELTA_UNIT = 10.0
STRONG_DELTA = 20.0
#: Tests whose score is not a plain share of correct answers: no McNemar test.
ACCURACY_EXCLUDED = frozenset({"MEM-01", "MEM-07", "MET-01", "PAT-01", "PAT-02", "PAT-06"})


def _pair_key(row: Row) -> tuple[Any, ...]:
    return (row.item_id if row.item_id is not None else row.external_id, row.repeat_index, row.variant)


def _mcnemar(rows_a: Sequence[Row], rows_b: Sequence[Row]) -> tuple[float | None, int, int]:
    """Exact McNemar p over paired scored rows (invalid answers count as wrong)."""
    def scored(rows: Sequence[Row]) -> dict[tuple[Any, ...], bool]:
        return {_pair_key(r): r.correct for r in rows if r.valid or r.invalid}

    a, b = scored(rows_a), scored(rows_b)
    common = set(a) & set(b)
    if not common:
        return None, 0, 0
    only_a = sum(1 for key in common if a[key] and not b[key])
    only_b = sum(1 for key in common if b[key] and not a[key])
    return stats.mcnemar_exact(only_a, only_b), only_a, only_b


def _interval(values: list[float]) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    return stats.quantile(values, 0.025), stats.quantile(values, 0.975)


def _ci_overlap_significant(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    if not a or not b:
        return False
    if None in (a.get("low"), a.get("high"), b.get("low"), b.get("high")):
        return False
    return a["low"] > b["high"] or b["low"] > a["high"]


def compare_batch(
    datas: Sequence[EvalData],
    documents: Sequence[AnalysisDocument],
    *,
    B: int,
    seed: Any,
    suite_version: str,
) -> dict[str, Any]:
    """Comparisons between every pair of evaluations of a batch.

    ``datas`` and ``documents`` are aligned (same evaluation order). Returns
    ``{"comparisons": [...], "findings": [...], "partial": bool,
    "overlap": {test_key: share}}``.
    """
    names = {doc.eval_id: (doc.model.get("name") or f"Evaluation {doc.eval_id}") for doc in documents}
    if len(datas) < 2:
        return {"comparisons": [], "findings": [], "findings_total": 0, "partial": False,
                "overlap": {}}
    test_keys = sorted(set.intersection(*(set(d.tests) for d in datas)))
    overlap: dict[str, float] = {}
    # replicate[eval_id][test_key] -> list of replicate scores (None = undefined)
    replicate: dict[int, dict[str, list[float | None]]] = {d.eval_id: {} for d in datas}
    point: dict[int, dict[str, float | None]] = {d.eval_id: {} for d in datas}
    rows_common: dict[int, dict[str, list[Row]]] = {d.eval_id: {} for d in datas}

    for key in test_keys:
        analyzer = analyzer_for(key)
        grouped = []
        for data in datas:
            clusters, strata, _ = score_clusters(data.tests[key].rows)
            valid_ids = {cid for cid, rows in clusters.items() if any(r.valid for r in rows)}
            grouped.append((data, clusters, strata, valid_ids))
        union = set().union(*(g[1].keys() for g in grouped))
        common = sorted(set.intersection(*(g[3] for g in grouped)), key=str)
        overlap[key] = len(common) / len(union) if union else 0.0
        if not common:
            continue
        strata = {cid: grouped[0][2].get(cid, "") for cid in common}
        for data, clusters, _, _ in grouped:
            rows = [row for cid in common for row in clusters[cid]]
            rows_common[data.eval_id][key] = rows
            point[data.eval_id][key] = _safe_score(analyzer, rows, data.tests[key])
            replicate[data.eval_id][key] = []
        rng: random.Random = stats.make_rng(seed, f"compare:{key}", suite_version)
        for _ in range(B):
            drawn = stats.resample_clusters(common, strata, rng)
            for data, clusters, _, _ in grouped:
                rows = [row for cid in drawn for row in clusters[cid]]
                replicate[data.eval_id][key].append(_safe_score(analyzer, rows, data.tests[key]))

    docs = {doc.eval_id: doc for doc in documents}
    comparisons: list[dict[str, Any]] = []
    for data_a, data_b in combinations(datas, 2):
        a, b = data_a.eval_id, data_b.eval_id
        doc_a, doc_b = docs[a], docs[b]
        both: list[str] = []
        for key in test_keys:
            pa, pb = point[a].get(key), point[b].get(key)
            ta, tb = doc_a.tests.get(key), doc_b.tests.get(key)
            if pa is None or pb is None or ta is None or tb is None:
                continue
            if not (eligible(ta.test_score) and eligible(tb.test_score)):
                continue
            both.append(key)
            deltas = [
                100 * (ra - rb)
                for ra, rb in zip(replicate[a][key], replicate[b][key])
                if ra is not None and rb is not None
            ]
            low, high = _interval(deltas)
            mcnemar_p = None
            if key not in ACCURACY_EXCLUDED:
                mcnemar_p, _, _ = _mcnemar(rows_common[a][key], rows_common[b][key])
            comparisons.append({
                "a": a, "b": b, "scope": "test", "key": key, "metric_id": "test_score",
                "breakdown": {}, "a_value": 100 * pa, "b_value": 100 * pb,
                "delta": 100 * (pa - pb), "ci": {"low": low, "high": high},
                "p_boot": stats.boot_p(deltas, 0.0) if deltas else None,
                "mcnemar_p": mcnemar_p, "significant": False,
                "dimension": ta.dimension,
            })
        # dimension scope: the tests both models have a score for
        by_dimension: dict[str, list[str]] = {}
        for key in both:
            by_dimension.setdefault(doc_a.tests[key].dimension, []).append(key)
        order = {k: i for i, k in enumerate(DIMENSION_ORDER)}
        for dimension in sorted(by_dimension, key=lambda d: (order.get(d, 99), d)):
            keys = by_dimension[dimension]
            pa = 100 * sum(point[a][k] for k in keys) / len(keys)
            pb = 100 * sum(point[b][k] for k in keys) / len(keys)
            deltas = []
            for index in range(B):
                va = [replicate[a][k][index] for k in keys]
                vb = [replicate[b][k][index] for k in keys]
                va = [point[a][k] if v is None else v for k, v in zip(keys, va)]
                vb = [point[b][k] if v is None else v for k, v in zip(keys, vb)]
                deltas.append(100 * (sum(va) - sum(vb)) / len(keys))
            low, high = _interval(deltas)
            comparisons.append({
                "a": a, "b": b, "scope": "dimension", "key": dimension,
                "metric_id": "dimension_score", "breakdown": {"dimension": dimension},
                "a_value": pa, "b_value": pb, "delta": pa - pb,
                "ci": {"low": low, "high": high},
                "p_boot": stats.boot_p(deltas, 0.0) if deltas else None,
                "mcnemar_p": None, "significant": False, "dimension": dimension,
                "tests": keys,
            })
        comparisons.extend(_core_comparisons(doc_a, doc_b))

    tested = [c for c in comparisons if c["scope"] in ("test", "dimension") and c["p_boot"] is not None]
    keep = stats.bh_fdr([c["p_boot"] for c in tested], BH_Q) if tested else []
    for comparison, kept in zip(tested, keep):
        ci = comparison["ci"]
        excludes = ci["low"] is not None and ci["high"] is not None and (ci["low"] > 0 or ci["high"] < 0)
        comparison["significant"] = bool(kept and excludes)

    partial = any(share < MIN_OVERLAP for share in overlap.values())
    findings, candidates = _findings(comparisons, names)
    return {
        "comparisons": comparisons,
        "findings": findings,
        "findings_total": candidates,
        "partial": partial,
        "overlap": overlap,
    }


def _core_comparisons(doc_a: AnalysisDocument, doc_b: AnalysisDocument) -> list[dict[str, Any]]:
    from app.analysis.core import core_metrics_view  # noqa: PLC0415 - avoid an import cycle

    view_a = {c["id"]: c for c in core_metrics_view(doc_a)}
    view_b = {c["id"]: c for c in core_metrics_view(doc_b)}
    out: list[dict[str, Any]] = []
    for core in CORE_METRICS:
        values_b = {
            (v["test_key"], v["metric_id"], tuple(sorted(v["breakdown"].items()))): v
            for v in view_b.get(core.id, {}).get("values", []) if v.get("role") == "primary"
        }
        for va in view_a.get(core.id, {}).get("values", []):
            if va.get("role") != "primary":
                continue
            vb = values_b.get((va["test_key"], va["metric_id"], tuple(sorted(va["breakdown"].items()))))
            if vb is None or va["value"] is None or vb["value"] is None:
                continue
            if va["status"] != "ok" or vb["status"] != "ok":
                continue
            out.append({
                "a": doc_a.eval_id, "b": doc_b.eval_id, "scope": "metric", "key": core.id,
                "metric_id": va["metric_id"], "test_key": va["test_key"],
                "breakdown": va["breakdown"], "a_value": va["value"], "b_value": vb["value"],
                "a_ci": va["ci"], "b_ci": vb["ci"], "delta": va["value"] - vb["value"],
                "ci": {"low": None, "high": None}, "p_boot": None, "mcnemar_p": None,
                "significant": _ci_overlap_significant(va["ci"], vb["ci"]),
                "dimension": core.dimension, "unit": va["unit"],
            })
    return out


def _points(value: float) -> str:
    rounded = round(value)
    return f"{0 if rounded == 0 else rounded:+d}"


def _severity(delta: float) -> str:
    return "strong" if abs(delta) >= STRONG_DELTA else "notable"


def _priority(delta: float) -> float:
    """Same scale as the model findings: severity weight × effect ratio (capped at 3),
    with ``DELTA_UNIT`` points as one unit of effect."""
    weight = 3.0 if _severity(delta) == "strong" else 2.0
    return round(weight * min(3.0, abs(delta) / DELTA_UNIT), 6)


def _findings(comparisons: Sequence[dict[str, Any]], names: dict[int, str]) -> tuple[
        list[dict[str, Any]], int]:
    """One CMP_DIM candidate per significant dimension difference, then the same
    selection as the model findings: sorted by priority, at most
    ``MAX_PER_DIMENSION`` per dimension and ``KEY_FINDINGS`` in total.

    Returns ``(findings, number of candidates)``. The findings have the shape of
    a model finding (``types.Finding.to_dict``) plus ``a`` (higher model) and
    ``b`` (lower model); sources are keys, resolved by ``views``. The largest
    difference is simply the first finding (no separate "most" finding, which
    would repeat it).
    """
    candidates: list[dict[str, Any]] = []
    dims = [c for c in comparisons if c["scope"] == "dimension" and c["significant"]]
    for c in dims:
        high, low = (c["a"], c["b"]) if c["delta"] > 0 else (c["b"], c["a"])
        delta = abs(c["delta"])
        if c["delta"] < 0:
            ci_low, ci_high = -c["ci"]["high"], -c["ci"]["low"]
        else:
            ci_low, ci_high = c["ci"]["low"], c["ci"]["high"]
        candidates.append({
            "id": f"F-CMP-DIM-{c['key']}-{high}-{low}",
            "template": "CMP_DIM", "dimension": c["key"], "test_key": "DIM",
            "polarity": "neutral", "severity": _severity(delta), "priority": _priority(delta),
            "text": (
                f"{names[high]} scores higher than {names[low]} on "
                f"{dimension_name(c['key']).lower()} ({_points(delta)} points, "
                f"95% CI {_points(ci_low)} to {_points(ci_high)})."
            ),
            "explanation": "Paired bootstrap over the items both models answered; "
                           "significant after Benjamini–Hochberg at q = 0.10.",
            "sources": ["efron1979", "benjamini1995"],
            "evidence": [{"scope": "dimension", "key": c["key"], "a": c["a"], "b": c["b"],
                          "delta": delta, "ci": [ci_low, ci_high], "p_boot": c["p_boot"]}],
            "draft_test": False,
            "a": high, "b": low,
        })
    candidates.sort(key=lambda f: (-f["priority"], -f["evidence"][0]["delta"], f["dimension"],
                                   f["a"], f["b"]))
    chosen: list[dict[str, Any]] = []
    per_dimension: dict[str, int] = {}
    for finding in candidates:
        if per_dimension.get(finding["dimension"], 0) >= MAX_PER_DIMENSION:
            continue
        chosen.append(finding)
        per_dimension[finding["dimension"]] = per_dimension.get(finding["dimension"], 0) + 1
        if len(chosen) == KEY_FINDINGS:
            break
    return chosen, len(candidates)
