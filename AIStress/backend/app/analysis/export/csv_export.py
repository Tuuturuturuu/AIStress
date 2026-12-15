"""CSV exports (contract §12.2): ``metrics``, ``findings`` and ``comparisons``.

Common rules: RFC 4180 (CRLF line ends), UTF-8, one header row, numbers with
``.`` rounded to 6 decimals, empty cell for null; ``bom=True`` adds a byte order
mark so Excel detects UTF-8.

``metrics.csv`` has one row per evaluation × test (or ``XCUT``/``DIM``) ×
metric × breakdown. Its ``core`` column is ``score`` for dimension and test
scores, ``core`` for the 27 core metrics (§19; ``core_id`` names it and
``core_role`` is primary/context) and ``additional`` for everything else. Rows
come in that order (scores, core, additional) per evaluation.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Sequence
from typing import Any

from app.analysis.core import DIMENSION_ORDER, core_role
from app.analysis.export import ExportBundle
from app.analysis.findings import KEPT_BY_ID
from app.analysis.types import AnalysisDocument, Metric, TestAnalysis, round_floats

__all__ = [
    "COMPARISON_COLUMNS",
    "FINDING_COLUMNS",
    "METRIC_COLUMNS",
    "comparisons_csv",
    "findings_csv",
    "metric_rows",
    "metrics_csv",
    "write_csv",
]

UTF8_BOM = "﻿"

METRIC_COLUMNS = [
    "batch_id", "eval_id", "model_name", "runtime_model_name", "model_digest", "mode",
    "core", "core_id", "core_role",
    "dimension", "test_key", "test_version", "analyzer", "analyzer_version",
    "metric_id", "metric_label", "breakdown", "breakdown_json",
    "value", "ci_low", "ci_high", "ci_method", "ci_level", "n", "unit", "direction",
    "status", "reason", "band", "p_boot", "flags",
    "suite_version", "computed_at", "is_synthetic", "is_partial",
]
FINDING_COLUMNS = [
    "batch_id", "eval_id", "model_name", "finding_id", "template", "core_metric", "dimension",
    "test_key", "polarity", "severity", "priority", "is_key_finding", "draft_test", "text",
    "explanation", "sources", "evidence", "p_value", "p_method", "q_value",
]
COMPARISON_COLUMNS = [
    "batch_id", "a_eval_id", "a_model", "b_eval_id", "b_model", "scope", "key", "dimension",
    "test_key", "metric_id", "breakdown", "a_value", "b_value", "delta", "ci_low", "ci_high",
    "p_boot", "mcnemar_p", "significant",
]
_GROUP_RANK = {"score": 0, "core": 1, "additional": 2}


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        value = round_floats(value)
        return "" if value is None else repr(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def write_csv(columns: Sequence[str], rows: Iterable[dict[str, Any]], *, bom: bool = False) -> str:
    buffer = io.StringIO()
    if bom:
        buffer.write(UTF8_BOM)
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(column)) for column in columns])
    return buffer.getvalue()


def _breakdown(breakdown: dict[str, Any]) -> str:
    return ";".join(f"{key}={breakdown[key]}" for key in sorted(breakdown))


def _metric_row(document: AnalysisDocument, analysis: TestAnalysis | None, metric: Metric,
                group: str, core_id: str | None, role: str | None,
                dimension: str | None) -> dict[str, Any]:
    data = metric.to_dict()
    ci = data["ci"] or {}
    return {
        "batch_id": document.batch_id, "eval_id": document.eval_id,
        "model_name": document.model.get("name"),
        "runtime_model_name": document.model.get("runtime_model_name"),
        "model_digest": document.model.get("digest"), "mode": document.mode,
        "core": group, "core_id": core_id, "core_role": role,
        "dimension": dimension,
        "test_key": metric.test_key,
        "test_version": analysis.test_version if analysis else None,
        "analyzer": analysis.analyzer if analysis else "scoring",
        "analyzer_version": analysis.analyzer_version if analysis else document.suite_version,
        "metric_id": metric.id, "metric_label": metric.label,
        "breakdown": _breakdown(data["breakdown"]),
        "breakdown_json": json.dumps(data["breakdown"], sort_keys=True, ensure_ascii=False),
        "value": data["value"], "ci_low": ci.get("low"), "ci_high": ci.get("high"),
        "ci_method": ci.get("method"), "ci_level": ci.get("level"), "n": data["n"],
        "unit": data["unit"], "direction": data["direction"], "status": data["status"],
        "reason": data["reason"], "band": data["band"], "p_boot": data["p_boot"],
        "flags": ";".join(data["flags"]),
        "suite_version": document.suite_version, "computed_at": document.computed_at,
        "is_synthetic": document.is_synthetic, "is_partial": document.is_partial,
    }


def metric_rows(document: AnalysisDocument) -> list[dict[str, Any]]:
    """The flat metric table of one evaluation, scores first, then core, then additional."""
    order = {key: index for index, key in enumerate(DIMENSION_ORDER)}
    rows: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for dimension in document.dimensions:
        if dimension.score is not None:
            row = _metric_row(document, None, dimension.score, "score", None, None, dimension.key)
            rows.append(((0, 0, order.get(dimension.key, 99), "DIM", "", ""), row))
    analyses = [document.tests[key] for key in sorted(document.tests)]
    if document.cross_cutting is not None:
        analyses.append(document.cross_cutting)
    for analysis in analyses:
        dim_rank = order.get(analysis.dimension, 99)
        if analysis.test_score is not None:
            row = _metric_row(document, analysis, analysis.test_score, "score", None, None,
                              analysis.dimension)
            rows.append(((0, 1, dim_rank, analysis.test_key, "", ""), row))
        for metric in analysis.metrics:
            core_id, role = core_role(metric)
            group = "core" if core_id else "additional"
            row = _metric_row(document, analysis, metric, group, core_id, role,
                              analysis.dimension or None)
            rows.append(((_GROUP_RANK[group], 0, dim_rank, analysis.test_key, metric.id,
                          metric.breakdown_key), row))
    rows.sort(key=lambda pair: pair[0])
    return [row for _, row in rows]


def metrics_csv(bundle: ExportBundle, *, bom: bool = False) -> str:
    rows = [row for document in bundle.documents for row in metric_rows(document)]
    return write_csv(METRIC_COLUMNS, rows, bom=bom)


def _evidence_text(evidence: list[dict[str, Any]]) -> str:
    parts = []
    for entry in evidence:
        breakdown = _breakdown(entry.get("breakdown") or {})
        parts.append(f"{entry.get('metric_id')}[{breakdown}]")
    return ";".join(parts)


def findings_csv(bundle: ExportBundle, *, bom: bool = False) -> str:
    rows = []
    for document in bundle.documents:
        for finding in document.findings:
            first = finding.evidence[0] if finding.evidence else {}
            kept = KEPT_BY_ID.get(finding.template)
            rows.append({
                "batch_id": document.batch_id, "eval_id": document.eval_id,
                "model_name": document.model.get("name"), "finding_id": finding.id,
                "template": finding.template,
                "core_metric": kept.core_metric if kept else None,
                "dimension": finding.dimension, "test_key": finding.test_key,
                "polarity": finding.polarity, "severity": finding.severity,
                "priority": finding.priority,
                "is_key_finding": finding.id in document.key_findings,
                "draft_test": finding.draft_test, "text": finding.text,
                "explanation": finding.explanation, "sources": ";".join(finding.sources),
                "evidence": _evidence_text(finding.evidence),
                "p_value": first.get("p_value"), "p_method": first.get("p_method"),
                "q_value": first.get("q_value"),
            })
    return write_csv(FINDING_COLUMNS, rows, bom=bom)


def comparisons_csv(bundle: ExportBundle, *, bom: bool = False) -> str:
    names = {d.eval_id: d.model.get("name") for d in bundle.documents}
    rows = []
    for c in (bundle.batch_document or {}).get("comparisons") or []:
        ci = c.get("ci") or {}
        rows.append({
            "batch_id": bundle.batch_id, "a_eval_id": c["a"], "a_model": names.get(c["a"]),
            "b_eval_id": c["b"], "b_model": names.get(c["b"]), "scope": c["scope"],
            "key": c["key"], "dimension": c.get("dimension"), "test_key": c.get("test_key"),
            "metric_id": c["metric_id"], "breakdown": _breakdown(c.get("breakdown") or {}),
            "a_value": c.get("a_value"), "b_value": c.get("b_value"), "delta": c.get("delta"),
            "ci_low": ci.get("low"), "ci_high": ci.get("high"), "p_boot": c.get("p_boot"),
            "mcnemar_p": c.get("mcnemar_p"), "significant": c.get("significant"),
        })
    return write_csv(COMPARISON_COLUMNS, rows, bom=bom)
