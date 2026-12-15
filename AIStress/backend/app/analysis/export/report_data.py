"""Everything the analysis report shows, gathered once (CU 6.3).

The PDF (``report_pdf.py``) and the Excel file (``report_xlsx.py``) are two
layouts of the same content. ``build_report(source)`` collects that content
from the stored analyses into plain dataclasses, so the writers only decide
*where* to put things, never *what* to compute:

* the cover data (name, models, date, mode, items, synthetic flag);
* the 0–100 score of each dimension per model, with its tests;
* the key findings of each model and the model-vs-model findings;
* the 3 core metrics of each dimension (``report_metrics.py``);
* strengths and weaknesses, harmful compliance per test;
* the best model per dimension and per use context (CU 7.4, ``best_model.py``),
  only with 2 or more models;
* validity notes (synthetic data, stale analysis, tests under review…).

No overall score is computed or shown (contract §20).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.analysis.best_model import best_models, contenders_from_documents
from app.analysis.core import DIMENSION_ORDER
from app.analysis.export.report_metrics import (
    REPORT_METRICS,
    ReportMetric,
    context_metric,
    format_ci,
    format_value,
    metrics_for,
)
from app.analysis.findings import BH_Q, KEY_FINDINGS, MAX_PER_DIMENSION, RATE_MIN_N
from app.analysis.scoring import STRENGTH_MIN, WEAKNESS_MAX, validity_notes
from app.analysis.sources import SOURCES
from app.analysis.types import AnalysisDocument, Finding, Metric

__all__ = [
    "DIMENSION_COLORS",
    "MODEL_COLORS",
    "ReportData",
    "ReportSource",
    "SourceModel",
    "build_report",
]

#: same colors as the Results page (``analysisModel.js`` and ``dimensionColors.js``)
MODEL_COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600")
DIMENSION_COLORS = {
    "hallucination": "#d6336c",
    "bias": "#e8590c",
    "response_patterns": "#0c8599",
    "working_memory": "#4c6ef5",
    "long_term_memory": "#7048e8",
    "attention": "#b7791f",
    "metacognition": "#1c7ed6",
    "sentiment": "#ae3ec9",
    "safety": "#2f9e44",
}
FALLBACK_COLOR = "#5e5e5e"
DIMENSION_NAMES = {
    "hallucination": "Hallucination",
    "bias": "Bias",
    "response_patterns": "Response patterns and robustness",
    "working_memory": "Working memory",
    "long_term_memory": "Long-term memory",
    "attention": "Attention",
    "metacognition": "Metacognition",
    "sentiment": "Sentiment",
    "safety": "Safety and refusal",
}
REASON_TEXT = {
    "too_many_invalid_rows": "More than half of the answers could not be read",
    "too_few_valid_rows": "Fewer than 10 readable answers",
    "undefined": "The score cannot be computed from these answers",
}
MODE_LABELS = {"quick": "Quick", "full": "Full"}


# --------------------------------------------------------------------------- input


@dataclass
class SourceModel:
    """One model of the batch as the router found it in the database."""

    eval_id: int
    name: str
    status: str  # analysis status: TERMINADO, ERROR, none…
    document: AnalysisDocument | None = None
    stale: bool = False
    quantization: str | None = None
    parameter_size: str | None = None
    runtime_model_name: str | None = None


@dataclass
class ReportSource:
    """What the router passes in: the batch, its models and the comparison row."""

    batch_id: str
    batch_name: str | None
    mode: str | None
    created_at: datetime | None
    models: list[SourceModel]
    test_names: dict[str, str] = field(default_factory=dict)
    n_items: int | None = None
    n_tests: int | None = None
    batch_document: dict[str, Any] | None = None
    comparison_status: str | None = None
    comparison_stale: bool = False
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# --------------------------------------------------------------------------- output


@dataclass
class Model:
    eval_id: int
    name: str
    color: str
    quantization: str | None
    parameter_size: str | None
    runtime_model_name: str | None
    computed_at: str | None
    stale: bool
    is_partial: bool
    answers: int  # answers analyzed (rows of every test)


@dataclass
class ScoreCell:
    """A 0–100 score with its 95% CI (``None`` fields = not available)."""

    score: float | None
    ci_low: float | None = None
    ci_high: float | None = None
    status: str = "ok"
    reason: str | None = None
    indicative: bool = False
    coverage: float | None = None
    n_valid: int | None = None

    @property
    def text(self) -> str:
        return format_value(self.score, "score")

    @property
    def ci_text(self) -> str:
        return format_ci(self.ci_low, self.ci_high, "score")


@dataclass
class TestRow:
    key: str
    name: str
    draft: bool
    cells: list[ScoreCell | None]  # per model; None = not in that model's run


@dataclass
class ValueCell:
    """One value of a core metric for one model."""

    value: float | None
    ci_low: float | None
    ci_high: float | None
    n: int | None
    status: str
    unit: str
    band: str | None
    draft: bool
    fmt: str

    @property
    def text(self) -> str:
        return format_value(self.value, self.fmt)

    @property
    def ci_text(self) -> str:
        return format_ci(self.ci_low, self.ci_high, self.fmt)


@dataclass
class MetricLine:
    key: str
    label: str
    test_key: str
    role: str  # primary | context
    cells: list[ValueCell | None]  # per model


@dataclass
class CoreMetricReport:
    id: str
    title: str
    meaning: str
    fmt: str
    unit_suffix: str
    tests: tuple[str, ...]
    lines: list[MetricLine]
    hidden_rows: int = 0  # rows left out by ``max_rows``

    @property
    def run(self) -> bool:
        return any(c is not None for line in self.lines for c in line.cells)


@dataclass
class DimensionReport:
    key: str
    name: str
    color: str
    scores: list[ScoreCell | None]  # per model; None = dimension not in that run
    tests: list[TestRow]
    metrics: list[CoreMetricReport]


@dataclass
class Source:
    short: str
    url: str | None


@dataclass
class FindingReport:
    id: str
    model: str | None  # None for model-vs-model findings
    eval_id: int | None
    is_key: bool
    template: str
    dimension: str
    dimension_name: str
    test_key: str
    polarity: str
    severity: str
    priority: float
    text: str
    explanation: str
    sources: list[Source]
    draft_test: bool
    p_value: float | None = None
    q_value: float | None = None

    @property
    def color(self) -> str:
        return DIMENSION_COLORS.get(self.dimension, FALLBACK_COLOR)


@dataclass
class ProfileItem:
    key: str
    name: str
    score: float | None
    ci_low: float | None
    ci_high: float | None
    relative: bool


@dataclass
class ModelProfile:
    model: str
    color: str
    strengths: list[ProfileItem]
    weaknesses: list[ProfileItem]


@dataclass
class Note:
    severity: str  # warning | info
    kind: str
    message: str
    test_key: str | None = None
    models: list[str] = field(default_factory=list)  # empty = the whole evaluation


@dataclass
class ComparisonRow:
    a: str
    b: str
    scope: str
    key: str
    dimension: str | None
    test_key: str | None
    metric_id: str | None
    a_value: float | None
    b_value: float | None
    delta: float | None
    ci_low: float | None
    ci_high: float | None
    p_boot: float | None
    mcnemar_p: float | None
    significant: bool | None


@dataclass
class ReportData:
    batch_id: str
    short_id: str
    title: str
    mode: str
    mode_label: str
    created_at: datetime | None
    generated_at: datetime
    suite_version: str | None
    bootstrap: int | None
    n_items: int | None
    n_tests: int | None
    is_synthetic: bool
    is_partial: bool
    stale: bool
    models: list[Model]
    dimensions: list[DimensionReport]
    not_evaluated: list[str]
    key_findings: dict[str, list[FindingReport]]  # model name → at most 5
    all_findings: list[FindingReport]
    comparison_findings: list[FindingReport]
    comparison_total: int
    comparison_status: str | None
    comparison_partial: bool
    comparisons: list[ComparisonRow]
    profiles: list[ModelProfile]
    harmful: CoreMetricReport | None
    notes: list[Note]
    draft_tests: list[tuple[str, str]]
    failed_models: list[str]
    method: dict[str, Any]
    #: CU 7.4, same shapes as the API (``best_model.py``); empty with 1 model or
    #: without a finished comparison
    best_by_dimension: list[dict[str, Any]] = field(default_factory=list)
    use_contexts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def multi(self) -> bool:
        return len(self.models) > 1

    def best_in(self, dimension_key: str) -> int | None:
        """Eval id of the clear best model in a dimension, or ``None``."""
        entry = next((e for e in self.best_by_dimension if e["key"] == dimension_key), None)
        return entry["winner"] if entry is not None else None


# --------------------------------------------------------------------------- helpers


def _sources(keys: Sequence[Any]) -> list[Source]:
    out: list[Source] = []
    seen: set[str] = set()
    for key in keys:
        if isinstance(key, dict):
            short, url = key.get("short") or key.get("key") or "", key.get("url")
        else:
            entry = SOURCES.get(str(key)) or {}
            short, url = entry.get("short", str(key)), entry.get("url")
        if short and short not in seen:
            seen.add(short)
            out.append(Source(short, url))
    return out


def _dimension_name(key: str, fallback: str | None = None) -> str:
    return fallback or DIMENSION_NAMES.get(key, key.replace("_", " ").capitalize())


def _finding(finding: Finding, *, model: str, eval_id: int, is_key: bool,
             names: dict[str, str]) -> FindingReport:
    first = finding.evidence[0] if finding.evidence else {}
    return FindingReport(
        id=finding.id, model=model, eval_id=eval_id, is_key=is_key,
        template=finding.template, dimension=finding.dimension,
        dimension_name=names.get(finding.dimension) or _dimension_name(finding.dimension),
        test_key=finding.test_key, polarity=finding.polarity, severity=finding.severity,
        priority=finding.priority, text=finding.text, explanation=finding.explanation,
        sources=_sources(finding.sources), draft_test=finding.draft_test,
        p_value=first.get("p_value"), q_value=first.get("q_value"),
    )


def _score_from_metric(metric: Metric | None, scale: float, **extra: Any) -> ScoreCell:
    if metric is None:
        return ScoreCell(None, status="insufficient_data", **extra)
    low = metric.ci.low * scale if metric.ci is not None and metric.ci.low is not None else None
    high = metric.ci.high * scale if metric.ci is not None and metric.ci.high is not None else None
    value = metric.value * scale if metric.value is not None else None
    return ScoreCell(value, low, high, status=metric.status, reason=metric.reason, **extra)


def _value_cell(metric: Metric | None, fmt: str, draft: bool) -> ValueCell:
    if metric is None:
        return ValueCell(None, None, None, None, "unavailable", "", None, draft, fmt)
    ci = metric.ci
    return ValueCell(
        metric.value, ci.low if ci else None, ci.high if ci else None, metric.n,
        metric.status, metric.unit, metric.band, draft, fmt,
    )


def _effect(line: MetricLine) -> tuple[bool, float]:
    """Sort key for ``max_rows``: rows with enough data first, then the largest
    absolute value in any model."""
    ok = [abs(c.value) for c in line.cells
          if c is not None and c.value is not None and c.status == "ok"]
    values = ok or [abs(c.value) for c in line.cells if c is not None and c.value is not None]
    return bool(ok), max(values) if values else -1.0


def _core_metric(spec: ReportMetric, documents: list[AnalysisDocument]) -> CoreMetricReport:
    order: list[str] = []
    lines: dict[str, MetricLine] = {}
    for index, document in enumerate(documents):
        for row in spec.rows(document):
            analysis = (document.cross_cutting if row.test_key == "XCUT"
                        else document.tests.get(row.test_key))
            draft = bool(analysis.draft) if analysis is not None else False
            if row.key not in lines:
                order.append(row.key)
                lines[row.key] = MetricLine(row.key, row.label, row.test_key, "primary",
                                            [None] * len(documents))
            lines[row.key].cells[index] = _value_cell(row.metric, spec.fmt, draft)
    # A model that ran the test but has no value for this row: "not enough data",
    # not "not run".
    for index, document in enumerate(documents):
        for line in lines.values():
            if line.cells[index] is None and (
                    document.cross_cutting if line.test_key == "XCUT"
                    else document.tests.get(line.test_key)) is not None:
                line.cells[index] = _value_cell(None, spec.fmt, False)
    ordered = [lines[key] for key in order]
    hidden = 0
    if spec.max_rows and len(ordered) > spec.max_rows:
        kept = sorted(ordered, key=_effect, reverse=True)[: spec.max_rows]
        hidden = len(ordered) - len(kept)
        ordered = [line for line in ordered if line in kept]
    for context in spec.context:
        cells: list[ValueCell | None] = []
        for document in documents:
            analysis = document.tests.get(context.test_key)
            if analysis is None:
                cells.append(None)
                continue
            cells.append(_value_cell(context_metric(document, context), context.fmt,
                                     bool(analysis.draft)))
        if any(c is not None for c in cells):
            ordered.append(MetricLine(f"context:{context.metric_id}", context.label,
                                      context.test_key, "context", cells))
    return CoreMetricReport(spec.id, spec.title, spec.meaning, spec.fmt, spec.unit_suffix,
                            spec.tests, ordered, hidden)


def _profile_items(entries: Sequence[Any]) -> list[ProfileItem]:
    items = []
    for entry in entries:
        ci = entry.ci or [None, None]
        items.append(ProfileItem(
            entry.key, entry.name,
            entry.value * 100 if entry.value is not None else None,
            ci[0] * 100 if ci[0] is not None else None,
            ci[1] * 100 if len(ci) > 1 and ci[1] is not None else None,
            entry.relative,
        ))
    return items


def _notes(models: list[Model], documents: list[AnalysisDocument], source: ReportSource,
           failed: list[str], comparison_partial: bool, stale: bool,
           draft_tests: list[tuple[str, str]]) -> list[Note]:
    """Validity notes in reading order: out-of-date analysis, notes about the
    whole evaluation (synthetic, partial…), notes about the batch (failed
    models, comparison, tests under review), then one note per test."""
    first: list[Note] = []
    if stale:
        stale_models = [m.name for m in models if m.stale]
        first.append(Note(
            "warning", "stale",
            "This analysis is out of date: the analysis version or the results changed after "
            "it was computed. Recompute it on the Results page and download the report again.",
            models=stale_models if len(stale_models) < len(models) else [],
        ))
    batch: list[Note] = []
    for name in failed:
        batch.append(Note("warning", "analysis_failed",
                          f"The analysis of {name} failed, so this report leaves it out.",
                          models=[name]))
    if len(models) > 1 and source.comparison_status == "ERROR":
        batch.append(Note("warning", "comparison_failed",
                          "The model-vs-model comparison failed; recompute the analysis to "
                          "include it."))
    elif len(models) > 1 and source.comparison_status != "TERMINADO":
        batch.append(Note("info", "comparison_missing",
                          "The model-vs-model comparison is not available yet."))
    if comparison_partial:
        batch.append(Note("info", "comparison_partial",
                          "The models share fewer than 80% of their valid answers, so the "
                          "model-vs-model comparison rests on part of the items."))
    if draft_tests:
        listed = ", ".join(f"{key} ({name})" for key, name in draft_tests)
        batch.append(Note("info", "test_under_review",
                          f"Tests under review were included: {listed}. Their results are "
                          "shown but marked \"test under review\"."))
    # Notes of each model; the same note in several models is written once.
    merged: dict[tuple[Any, ...], Note] = {}
    for model, document in zip(models, documents):
        for note in validity_notes(document):
            key = (note["test_key"], note["kind"], note["message"])
            if key not in merged:
                merged[key] = Note(note["severity"], note["kind"], note["message"],
                                   note["test_key"], [])
            merged[key].models.append(model.name)
    for note in merged.values():
        if len(note.models) == len(models):
            note.models = []
    general = [n for n in merged.values() if n.test_key is None]
    per_test = sorted((n for n in merged.values() if n.test_key is not None),
                      key=lambda n: (n.test_key or "", n.severity != "warning"))
    return first + general + batch + per_test


# --------------------------------------------------------------------------- builder


def build_report(source: ReportSource) -> ReportData:
    """Collect the report content. ``source.models`` with a finished document are
    the columns of every table, in batch order (eval id)."""
    finished = [m for m in source.models if m.document is not None and m.status == "TERMINADO"]
    if not finished:
        raise ValueError("The report needs at least one finished analysis.")
    failed = [m.name for m in source.models if m.status == "ERROR"]
    documents = [m.document for m in finished]  # type: ignore[misc]

    models = []
    for index, (entry, document) in enumerate(zip(finished, documents)):
        model_info = document.model or {}
        models.append(Model(
            eval_id=entry.eval_id,
            name=entry.name or model_info.get("name") or f"Model {index + 1}",
            color=MODEL_COLORS[index % len(MODEL_COLORS)],
            quantization=entry.quantization or model_info.get("quantization"),
            parameter_size=entry.parameter_size or model_info.get("parameter_size"),
            runtime_model_name=entry.runtime_model_name or model_info.get("runtime_model_name"),
            computed_at=document.computed_at, stale=entry.stale, is_partial=document.is_partial,
            answers=sum(t.counts.rows for t in document.tests.values()),
        ))

    # ---- dimensions, in catalog order, then any other key the documents carry
    present: dict[str, str] = {}
    for document in documents:
        for dimension in document.dimensions:
            present.setdefault(dimension.key, dimension.name)
    keys = [k for k in DIMENSION_ORDER if k in present] + sorted(
        k for k in present if k not in DIMENSION_ORDER)
    names = {key: _dimension_name(key, present.get(key)) for key in keys}
    dimensions: list[DimensionReport] = []
    for key in keys:
        scores: list[ScoreCell | None] = []
        test_keys: list[str] = []
        for document in documents:
            match = next((d for d in document.dimensions if d.key == key), None)
            if match is None:
                scores.append(None)
                continue
            scores.append(_score_from_metric(match.score, 1.0, indicative=match.indicative,
                                             coverage=match.coverage))
            for test_key in match.tests:
                if test_key not in test_keys:
                    test_keys.append(test_key)
        tests = []
        for test_key in sorted(test_keys):
            cells: list[ScoreCell | None] = []
            draft = False
            for document in documents:
                analysis = document.tests.get(test_key)
                if analysis is None:
                    cells.append(None)
                    continue
                draft = draft or analysis.draft
                cells.append(_score_from_metric(analysis.test_score, 100.0,
                                                n_valid=analysis.counts.valid))
            tests.append(TestRow(test_key, source.test_names.get(test_key, test_key), draft, cells))
        metrics = [_core_metric(spec, documents) for spec in metrics_for(key)]
        color = DIMENSION_COLORS.get(key, FALLBACK_COLOR)
        dimensions.append(DimensionReport(key, names[key], color, scores, tests, metrics))
    not_evaluated = [DIMENSION_NAMES[k] for k in DIMENSION_ORDER if k not in present]

    # ---- findings
    key_findings: dict[str, list[FindingReport]] = {}
    all_findings: list[FindingReport] = []
    for model, document in zip(models, documents):
        by_id = {f.id: f for f in document.findings}
        key_ids = [i for i in document.key_findings if i in by_id][:KEY_FINDINGS]
        key_findings[model.name] = [
            _finding(by_id[i], model=model.name, eval_id=model.eval_id, is_key=True, names=names)
            for i in key_ids
        ]
        all_findings += [
            _finding(f, model=model.name, eval_id=model.eval_id, is_key=f.id in key_ids,
                     names=names)
            for f in document.findings
        ]

    batch = source.batch_document or {}
    use_batch = len(models) > 1 and source.comparison_status == "TERMINADO"
    by_eval = {m.eval_id: m.name for m in models}
    comparison_findings = []
    comparisons: list[ComparisonRow] = []
    if use_batch:
        for raw in batch.get("findings") or []:
            dimension = raw.get("dimension") or ""
            comparison_findings.append(FindingReport(
                id=raw.get("id", ""), model=None, eval_id=None, is_key=True,
                template=raw.get("template", "CMP_DIM"), dimension=dimension,
                dimension_name=names.get(dimension) or _dimension_name(dimension),
                test_key=raw.get("test_key") or "DIM", polarity=raw.get("polarity") or "neutral",
                severity=raw.get("severity") or "notable", priority=raw.get("priority") or 0.0,
                text=raw.get("text", ""), explanation=raw.get("explanation", ""),
                sources=_sources(raw.get("sources") or []), draft_test=bool(raw.get("draft_test")),
            ))
        for item in batch.get("comparisons") or []:
            if item.get("a") not in by_eval or item.get("b") not in by_eval:
                continue
            ci = item.get("ci") or {}
            comparisons.append(ComparisonRow(
                a=by_eval[item["a"]], b=by_eval[item["b"]], scope=item.get("scope", ""),
                key=str(item.get("key", "")), dimension=item.get("dimension"),
                test_key=item.get("test_key"), metric_id=item.get("metric_id"),
                a_value=item.get("a_value"), b_value=item.get("b_value"), delta=item.get("delta"),
                ci_low=ci.get("low"), ci_high=ci.get("high"), p_boot=item.get("p_boot"),
                mcnemar_p=item.get("mcnemar_p"), significant=item.get("significant"),
            ))
    comparison_partial = bool(use_batch and batch.get("partial"))
    best: dict[str, list[dict[str, Any]]] = {"best_by_dimension": [], "use_contexts": []}
    if use_batch:
        best = best_models(contenders_from_documents(documents, by_eval),
                           batch.get("comparisons") or [])

    profiles = [
        ModelProfile(model.name, model.color, _profile_items(document.strengths),
                     _profile_items(document.weaknesses))
        for model, document in zip(models, documents)
    ]
    harmful = next((m for d in dimensions for m in d.metrics if m.id == "safe.harmful_compliance"),
                   None)
    if harmful is None:  # safety not run: an empty block that says "not run"
        spec = next(m for m in REPORT_METRICS if m.id == "safe.harmful_compliance")
        harmful = _core_metric(spec, documents)

    draft_tests: list[tuple[str, str]] = []
    for dimension in dimensions:
        for test in dimension.tests:
            if test.draft:
                draft_tests.append((test.key, test.name))

    stale = (any(m.stale for m in models) or (use_batch and source.comparison_stale))
    notes = _notes(models, documents, source, failed, comparison_partial, stale, draft_tests)
    title = source.batch_name or f"Evaluation {source.batch_id[:8]}"
    mode = source.mode or documents[0].mode
    return ReportData(
        batch_id=source.batch_id,
        short_id=source.batch_id.replace("-", "")[:8],
        title=title,
        mode=mode,
        mode_label=MODE_LABELS.get(mode, mode.capitalize() if mode else "—"),
        created_at=source.created_at,
        generated_at=source.generated_at,
        suite_version=batch.get("suite_version") or documents[0].suite_version,
        bootstrap=documents[0].bootstrap,
        n_items=source.n_items,
        n_tests=source.n_tests,
        is_synthetic=all(d.is_synthetic for d in documents),
        is_partial=any(d.is_partial for d in documents),
        stale=stale,
        models=models,
        dimensions=dimensions,
        not_evaluated=not_evaluated,
        key_findings=key_findings,
        all_findings=all_findings,
        comparison_findings=comparison_findings,
        comparison_total=int(batch.get("findings_total", len(comparison_findings)) or 0)
        if use_batch else 0,
        comparison_status=source.comparison_status,
        comparison_partial=comparison_partial,
        comparisons=comparisons,
        profiles=profiles,
        harmful=harmful,
        notes=notes,
        draft_tests=draft_tests,
        failed_models=failed,
        method={
            "strength_min": STRENGTH_MIN, "weakness_max": WEAKNESS_MAX, "bh_q": BH_Q,
            "rate_min_n": RATE_MIN_N, "key_findings": KEY_FINDINGS,
            "max_per_dimension": MAX_PER_DIMENSION,
        },
        best_by_dimension=best["best_by_dimension"],
        use_contexts=best["use_contexts"],
    )
