"""JSON export (contract §12.1): the whole analysis of a batch in one file.

``{"export_schema": "aistress.analysis/1", "generated_at", "suite_version",
"batch_id", "batch_name", "mode", "evaluations": [AnalysisDocument, ...],
"comparison": batch document | null, "core_metrics": [registry],
"kept_templates": [...], "sources": {key: {short, url}}}``.

Each evaluation document round-trips through ``AnalysisDocument.from_dict``.
There is no overall score (§20).
"""

from __future__ import annotations

import json
from typing import Any

from app.analysis.core import CORE_METRICS
from app.analysis.export import ExportBundle
from app.analysis.findings import KEPT_TEMPLATES
from app.analysis.sources import SOURCES
from app.analysis.types import round_floats
from app.analysis.version import SUITE_VERSION

__all__ = ["EXPORT_SCHEMA", "build_json", "to_json"]

EXPORT_SCHEMA = "aistress.analysis/1"


def _source_keys(bundle: ExportBundle) -> set[str]:
    keys: set[str] = set()
    for document in bundle.documents:
        for finding in document.findings:
            keys.update(finding.sources)
    for finding in (bundle.batch_document or {}).get("findings") or []:
        keys.update(finding.get("sources") or [])
    return keys


def build_json(bundle: ExportBundle) -> dict[str, Any]:
    evaluations = []
    for document in bundle.documents:
        data = document.to_dict()
        data.pop("overall", None)  # §20: no overall score in exports
        evaluations.append(data)
    return round_floats({
        "export_schema": EXPORT_SCHEMA,
        "generated_at": bundle.generated_at,
        "suite_version": SUITE_VERSION,
        "batch_id": bundle.batch_id,
        "batch_name": bundle.batch_name,
        "mode": bundle.mode,
        "evaluations": evaluations,
        "comparison": bundle.batch_document,
        "core_metrics": [core.to_dict() for core in CORE_METRICS],
        "kept_templates": [
            {"id": k.id, "core_metric": k.core_metric, "rate": k.rate, "null_rate": k.null_rate}
            for k in KEPT_TEMPLATES
        ],
        "sources": {key: SOURCES[key] for key in sorted(_source_keys(bundle)) if key in SOURCES},
    })


def to_json(bundle: ExportBundle) -> str:
    return json.dumps(build_json(bundle), ensure_ascii=False, sort_keys=True, indent=1)
