"""Exports of an analysis (CU 5.8): JSON, CSV and XML (contract §12).

All three formats are built from an ``ExportBundle``: the batch, the current
``AnalysisDocument`` of each evaluation and the batch comparison document.

* ``json_export.to_json`` – everything (documents, comparison, core metric
  registry, cited sources).
* ``csv_export.metrics_csv`` / ``findings_csv`` / ``comparisons_csv`` – flat
  tables. In ``metrics.csv`` the column ``core`` says ``score`` (dimension and
  test scores), ``core`` (one of the 27 core metrics, §19) or ``additional``
  (every other metric), and the rows come in that order.
* ``xml_export.to_xml`` – the documented schema ``aistress-analysis-1.xsd``
  (same folder).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.analysis.types import AnalysisDocument

__all__ = ["ExportBundle"]


@dataclass
class ExportBundle:
    batch_id: str
    batch_name: str | None
    mode: str | None
    documents: list[AnalysisDocument]
    batch_document: dict[str, Any] | None = None
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    @property
    def short_id(self) -> str:
        return self.batch_id.replace("-", "")[:8]
