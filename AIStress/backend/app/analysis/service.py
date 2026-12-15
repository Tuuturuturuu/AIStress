"""Analysis service: compute, persist and refresh analyses (contract §8–§10).

What it does, in order
----------------------
``run_evaluation_analysis(session_factory, eval_id)`` analyzes one evaluation
(one model run):

1. **Load** (short DB session): ``loader.load_evaluation`` reads the executions,
   items and primary results into plain ``Row`` objects (with the §8.4 metadata
   overlay for runs on old test versions) and the input fingerprint is computed.
   If the current analysis already has the same fingerprint, suite version and
   bootstrap size, nothing is recomputed (**idempotent**), unless ``force``.
2. **Compute** (no DB session open): ``compute_document`` runs every analyzer,
   the cross-cutting analyzer and the pooled ``safety.tradeoff`` (appended to
   the cross-cutting part as additional data), dedupes flags, computes the test
   and dimension scores (``scoring``), selects the findings (``findings``) and
   builds the ``AnalysisDocument``.
3. **Persist** (short DB session, one transaction): the previous current row
   gets ``is_current = false``, the new ``analyses`` row is inserted with its
   flattened ``analysis_metrics`` rows, and the log events ANALYSIS_STARTED /
   ANALYSIS_FINISHED / ANALYSIS_FAILED are written to ``evaluation_logs``.

Pending analyses: when an evaluation is finalized, the worker hook first writes a
**placeholder** ``analyses`` row with status PENDIENTE (``mark_pending``); step 1
turns it into EN_CALCULO and step 3 replaces it with the real row. So the API can
tell "analysis on its way" (PENDIENTE / EN_CALCULO) from "never analyzed" (no row).
A placeholder is only created when the evaluation has no current analysis: a
recomputation keeps the previous finished analysis visible until the new one is
stored. Placeholders hold no data and are deleted, not versioned.

``run_batch_analysis(session_factory, batch_id)`` compares the models of a batch
(``compare.compare_batch``) once their analyses exist, and stores the result in
``batch_analyses`` the same way (versioned, ``is_current``, fingerprint).

``analyze_after_run(session_factory, eval_id)`` is the worker hook: it never
raises, so an analysis problem can never break the worker or change the
evaluation status.

Command line (run from ``backend/``)::

    python -m app.analysis.service --backfill          # analyze finished runs that have no analysis
    python -m app.analysis.service --recompute-stale   # recompute analyses of an older suite version
    python -m app.analysis.service --eval-id 12 --force
    python -m app.analysis.service --batch-id <uuid> --force
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app import models
from app.analysis import findings as findings_module
from app.analysis import scoring, stats
from app.analysis.base import GENERIC, AnalysisContext, analyzer_for, load_analyzers
from app.analysis.compare import compare_batch
from app.analysis.loader import EvalData, input_fingerprint, load_evaluation
from app.analysis.types import (
    AnalysisDocument,
    Flag,
    Metric,
    TestAnalysis,
    breakdown_key,
    round_floats,
)
from app.analysis.version import SCHEMA_VERSION, SUITE_VERSION

__all__ = [
    "AnalysisOutcome",
    "BATCH_LOCK_KEY",
    "EVAL_LOCK_KEY",
    "analyze_after_run",
    "analyzable",
    "backfill",
    "batch_is_terminal",
    "compute_batch_document",
    "compute_document",
    "current_analysis",
    "current_batch_analysis",
    "flatten_metrics",
    "is_stale",
    "main",
    "mark_pending",
    "prune_analyses",
    "recompute_stale",
    "results_signature",
    "run_batch_analysis",
    "run_evaluation_analysis",
]

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]
EVAL_LOCK_KEY = 727275
BATCH_LOCK_KEY = 727276
EvalStatus = models.EvaluationStatus
ExecStatus = models.ExecutionStatus
Status = models.AnalysisStatus
TERMINAL = (EvalStatus.TERMINADA, EvalStatus.FALLIDA, EvalStatus.CANCELADA)
#: statuses of a placeholder row (no document yet)
IN_PROGRESS = (Status.PENDIENTE, Status.EN_CALCULO)
XCUT = "XCUT"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _value(value: Any) -> Any:
    return getattr(value, "value", value)


# --------------------------------------------------------------------------- pure computation


def _dedupe_flags(flags: Iterable[Flag]) -> list[Flag]:
    """One flag per (id, test_key): several analyzers emit the same flag (§18)."""
    seen: set[tuple[str, str]] = set()
    out: list[Flag] = []
    for flag in flags:
        key = (flag.id, flag.test_key)
        if key not in seen:
            seen.add(key)
            out.append(flag)
    return out


def _analyze_test(key: str, data: Any, ctx: AnalysisContext, warnings: list[str]) -> TestAnalysis:
    analyzer = analyzer_for(key)
    try:
        return analyzer.analyze(data, ctx)
    except Exception as exc:  # noqa: BLE001 - one broken test must not lose the others
        logger.exception("Analyzer %s failed on %s.", analyzer.name, key)
        warnings.append(
            f"The {key} analysis failed ({type(exc).__name__}); only basic accuracy is shown."
        )
        return GENERIC.analyze(data, ctx)


def compute_document(
    data: EvalData,
    *,
    bootstrap: int | None = None,
    computed_at: str | None = None,
    is_partial: bool = False,
) -> tuple[AnalysisDocument, dict[str, Any]]:
    """Analyze one evaluation in memory (no database). Returns ``(document,
    summary)``; ``summary`` goes to ``analyses.summary``."""
    load_analyzers()
    from app.analysis.analyzers.cross_cutting import analyze_cross_cutting  # noqa: PLC0415
    from app.analysis.analyzers.safety import safety_tradeoff  # noqa: PLC0415

    B = stats.default_bootstrap() if bootstrap is None else bootstrap
    ctx = AnalysisContext(rng_seed=data.eval_id, bootstrap=B, suite_version=SUITE_VERSION)
    warnings = list(data.warnings)
    analyses: dict[str, TestAnalysis] = {}
    versions: dict[str, str] = {}
    for key in sorted(data.tests):
        test = data.tests[key]
        if not test.rows:
            warnings.append(f"{key} has no executions and was not analyzed.")
            continue
        analysis = _analyze_test(key, test, ctx, warnings)
        analysis.flags = _dedupe_flags(analysis.flags)
        analyses[key] = analysis
        versions[analysis.analyzer] = analysis.analyzer_version

    cross: TestAnalysis | None
    try:
        cross = analyze_cross_cutting(data, ctx)
        versions[cross.analyzer] = cross.analyzer_version
    except Exception as exc:  # noqa: BLE001
        logger.exception("Cross-cutting analysis failed for evaluation %s.", data.eval_id)
        warnings.append(f"The cross-cutting analysis failed ({type(exc).__name__}).")
        cross = None
    if cross is not None:
        try:  # §20: the pooled safety point is additional data on XCUT only
            metrics, series = safety_tradeoff(data.tests, ctx)
            cross.metrics.extend(metrics)
            cross.series.extend(series)
        except Exception:  # noqa: BLE001
            logger.exception("safety_tradeoff failed for evaluation %s.", data.eval_id)
        cross.flags = _dedupe_flags(cross.flags)

    all_flags = _dedupe_flags(
        [flag for analysis in analyses.values() for flag in analysis.flags]
        + (list(cross.flags) if cross is not None else [])
    )
    dimensions = scoring.score_evaluation(data, analyses, B=B, suite_version=SUITE_VERSION)
    document = AnalysisDocument(
        schema_version=SCHEMA_VERSION,
        suite_version=SUITE_VERSION,
        eval_id=data.eval_id,
        batch_id=data.batch_id,
        mode=data.mode,
        computed_at=computed_at or _now().isoformat(),
        model=dict(data.model),
        input_fingerprint=input_fingerprint(data, SUITE_VERSION),
        bootstrap=B,
        analyzer_versions=dict(sorted(versions.items())),
        is_synthetic=data.is_synthetic,
        is_partial=is_partial,
        tests=analyses,
        cross_cutting=cross,
        dimensions=dimensions,
        overall=None,  # §20: no overall score
        flags=all_flags,
        warnings=warnings,
    )
    _, weaknesses = scoring.profile(dimensions)
    selected, key_ids, report = findings_module.select_findings(
        document, weak_dimensions=[w.key for w in weaknesses]
    )
    document.findings = selected
    document.key_findings = key_ids
    for analysis in _all_analyses(document):
        analysis.findings = [f for f in selected if f.test_key == analysis.test_key]
    document.strengths, document.weaknesses = scoring.profile(dimensions, selected)

    by_id = {f.id: f for f in selected}
    summary = {
        "dimensions": [
            {
                "key": d.key, "name": d.name,
                "score": d.score.value if d.score else None,
                "ci_low": d.score.ci.low if d.score and d.score.ci else None,
                "ci_high": d.score.ci.high if d.score and d.score.ci else None,
            }
            for d in dimensions
        ],
        "n_findings": len(selected),
        "key_findings": [by_id[i].text for i in key_ids],
        "findings_selection": report.to_dict(),
        "validity_notes": len(scoring.validity_notes(document)),
    }
    return document, round_floats(summary)


def _all_analyses(document: AnalysisDocument) -> list[TestAnalysis]:
    out = list(document.tests.values())
    if document.cross_cutting is not None:
        out.append(document.cross_cutting)
    return out


def flatten_metrics(document: AnalysisDocument) -> list[dict[str, Any]]:
    """Every metric of a document as ``analysis_metrics`` rows (test metrics,
    test scores, cross-cutting metrics and the ``DIM`` dimension scores).
    Duplicates of (test_key, metric_id, breakdown_key) keep the first."""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(metric: Metric, dimension: str | None) -> None:
        key = (metric.test_key, metric.id, metric.breakdown_key[:255])
        if key in seen:
            return
        seen.add(key)
        data = metric.to_dict()
        ci = data["ci"] or {}
        rows.append({
            "test_key": metric.test_key[:32], "dimension_key": dimension,
            "metric_id": metric.id[:80], "breakdown_key": key[2],
            "breakdown": data["breakdown"], "value": data["value"],
            "ci_low": ci.get("low"), "ci_high": ci.get("high"), "ci_method": ci.get("method"),
            "n": data["n"], "unit": data["unit"], "direction": data["direction"],
            "status": data["status"],
        })

    for analysis in _all_analyses(document):
        dimension = analysis.dimension or None
        for metric in analysis.metrics:
            add(metric, dimension)
        if analysis.test_score is not None:
            add(analysis.test_score, dimension)
    for dim in document.dimensions:
        if dim.score is not None:
            add(dim.score, dim.key)
    return rows


# --------------------------------------------------------------------------- staleness


def results_signature(db: Session, eval_id: int) -> str:
    """Cheap hash of an evaluation's executions and results (one query each).

    Stored in ``analyses.summary["results_signature"]``; when it changes (new or
    rescored results) the analysis is stale.
    """
    digest = hashlib.sha256()
    executions = db.execute(
        select(models.Execution.exec_id, models.Execution.status)
        .where(models.Execution.eval_id == eval_id)
        .order_by(models.Execution.exec_id)
    ).all()
    results = db.execute(
        select(models.Result.result_id, models.Result.exec_id, models.Result.outcome,
               models.Result.score, models.Result.scored_at)
        .where(models.Result.eval_id == eval_id)
        .order_by(models.Result.result_id)
    ).all()
    digest.update(json.dumps([[e, str(_value(s))] for e, s in executions]).encode())
    digest.update(json.dumps(
        [[r, e, str(_value(o)), s, str(t)] for r, e, o, s, t in results], default=str
    ).encode())
    return digest.hexdigest()


def current_analysis(db: Session, eval_id: int) -> models.Analysis | None:
    return db.scalar(
        select(models.Analysis).where(
            models.Analysis.eval_id == eval_id, models.Analysis.is_current.is_(True)
        )
    )


def current_batch_analysis(db: Session, batch_id: str) -> models.BatchAnalysis | None:
    return db.scalar(
        select(models.BatchAnalysis).where(
            models.BatchAnalysis.batch_id == batch_id, models.BatchAnalysis.is_current.is_(True)
        )
    )


def is_stale(db: Session, analysis: models.Analysis) -> bool:
    """True when the suite version changed or the results changed since."""
    if analysis.suite_version != SUITE_VERSION:
        return True
    stored = (analysis.summary or {}).get("results_signature")
    return bool(stored) and stored != results_signature(db, analysis.eval_id)


def analyzable(db: Session, evaluation: models.Evaluation) -> bool:
    """TERMINADA, or CANCELADA with at least one finished execution (§10)."""
    status = _value(evaluation.status)
    if status == EvalStatus.TERMINADA.value:
        return True
    if status != EvalStatus.CANCELADA.value:
        return False
    done = db.scalar(
        select(func.count()).select_from(models.Execution).where(
            models.Execution.eval_id == evaluation.eval_id,
            models.Execution.status == ExecStatus.TERMINADA,
        )
    )
    return bool(done)


def batch_is_terminal(db: Session, batch_id: str) -> bool:
    statuses = db.scalars(
        select(models.Evaluation.status).where(
            models.Evaluation.batch_id == batch_id, models.Evaluation.is_active.is_(True)
        )
    ).all()
    return bool(statuses) and all(_value(s) in {_value(t) for t in TERMINAL} for s in statuses)


# --------------------------------------------------------------------------- persistence


def _lock(db: Session, key: int, value: int | str) -> None:
    """Serialize concurrent recomputations on PostgreSQL (no-op on SQLite)."""
    if db.get_bind().dialect.name != "postgresql":
        return
    if isinstance(value, int):
        db.execute(text("SELECT pg_advisory_xact_lock(:k, :v)"), {"k": key, "v": value})
    else:
        db.execute(text("SELECT pg_advisory_xact_lock(:k, hashtext(:v))"), {"k": key, "v": value})


def _log(db: Session, *, batch_id: str, eval_id: int | None, event: str, message: str,
         level: str = "INFO", data: dict[str, Any] | None = None) -> None:
    from app.engine.runner import log_event  # noqa: PLC0415 - keeps imports light

    log_event(db, batch_id=batch_id, eval_id=eval_id, level=level, event=event,
              message=message, data=data or {})


@dataclass
class AnalysisOutcome:
    """Result of one ``run_*`` call."""

    analysis_id: int | None
    status: str  # TERMINADO | ERROR | REUSED | SKIPPED
    duration_ms: int = 0
    n_findings: int = 0
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in {"TERMINADO", "REUSED"}


def _is_placeholder(row: models.Analysis | None) -> bool:
    return row is not None and _value(row.status) in {s.value for s in IN_PROGRESS}


def _placeholder(eval_id: int, batch_id: str, status: models.AnalysisStatus, *,
                 triggered_by: str, is_synthetic: bool) -> models.Analysis:
    return models.Analysis(
        eval_id=eval_id, batch_id=batch_id, status=status, triggered_by=triggered_by,
        suite_version=SUITE_VERSION, schema_version=SCHEMA_VERSION, input_fingerprint="",
        bootstrap_resamples=stats.default_bootstrap(), is_current=True,
        is_synthetic=is_synthetic, document={}, summary={},
        started_at=_now() if status == Status.EN_CALCULO else None,
    )


def mark_pending(session_factory: SessionFactory, eval_id: int, *,
                 triggered_by: str = "AUTO") -> int | None:
    """Write a PENDIENTE placeholder for an analyzable evaluation that has no
    current analysis yet; return its id (None when nothing was written)."""
    with session_factory() as db:
        evaluation = db.get(models.Evaluation, eval_id)
        if evaluation is None or not analyzable(db, evaluation):
            return None
        _lock(db, EVAL_LOCK_KEY, eval_id)
        if current_analysis(db, eval_id) is not None:
            return None
        row = _placeholder(eval_id, evaluation.batch_id, Status.PENDIENTE,
                           triggered_by=triggered_by, is_synthetic=evaluation.is_synthetic)
        db.add(row)
        db.commit()
        return row.analysis_id


def _fail_placeholder(session_factory: SessionFactory, eval_id: int, error: str) -> None:
    """Turn a placeholder left behind by an unexpected exception into ERROR."""
    with session_factory() as db:
        row = current_analysis(db, eval_id)
        if _is_placeholder(row):
            row.status = Status.ERROR
            row.error_message = error[:2000]
            row.finished_at = _now()
            db.commit()


def run_evaluation_analysis(
    session_factory: SessionFactory,
    eval_id: int,
    *,
    triggered_by: str = "AUTO",
    bootstrap: int | None = None,
    force: bool = False,
) -> AnalysisOutcome:
    """Analyze one evaluation and store the result (see the module docstring).

    Raises ``LookupError`` when the evaluation does not exist. Computation
    errors do not raise: they are stored as an ERROR analysis and logged as
    ANALYSIS_FAILED.
    """
    B = stats.default_bootstrap() if bootstrap is None else bootstrap
    started = _now()
    with session_factory() as db:
        evaluation = db.get(models.Evaluation, eval_id)
        if evaluation is None:
            raise LookupError(f"Evaluation {eval_id} was not found.")
        batch_id = evaluation.batch_id
        is_partial = _value(evaluation.status) == EvalStatus.CANCELADA.value
        is_synthetic = evaluation.is_synthetic
        current = current_analysis(db, eval_id)
        signature = results_signature(db, eval_id)
        try:
            data = load_evaluation(db, eval_id)
            fingerprint = input_fingerprint(data, SUITE_VERSION)
            load_error = None
        except Exception as exc:  # noqa: BLE001
            logger.exception("Could not load evaluation %s for analysis.", eval_id)
            data, fingerprint, load_error = None, "", f"{type(exc).__name__}: {exc}"
        if (
            not force and load_error is None and current is not None
            and _value(current.status) == Status.TERMINADO.value
            and current.input_fingerprint == fingerprint
            and current.suite_version == SUITE_VERSION
            and current.bootstrap_resamples == B
        ):
            if (current.summary or {}).get("results_signature") != signature:
                current.summary = {**(current.summary or {}), "results_signature": signature}
                db.commit()
            return AnalysisOutcome(current.analysis_id, "REUSED",
                                   n_findings=len((current.document or {}).get("findings") or []))
        _lock(db, EVAL_LOCK_KEY, eval_id)
        current = current_analysis(db, eval_id)
        if current is None:
            db.add(_placeholder(eval_id, batch_id, Status.EN_CALCULO,
                                triggered_by=triggered_by, is_synthetic=is_synthetic))
        elif _is_placeholder(current):
            current.status = Status.EN_CALCULO
            current.triggered_by = triggered_by
            current.started_at = _now()
        _log(db, batch_id=batch_id, eval_id=eval_id, event="ANALYSIS_STARTED",
             message="The analysis started.",
             data={"suite_version": SUITE_VERSION, "triggered_by": triggered_by, "bootstrap": B})
        db.commit()

    # ---- compute without holding a session (CPU-bound, a few seconds)
    clock = time.perf_counter()
    document = summary = None
    error = load_error
    if error is None:
        try:
            document, summary = compute_document(
                data, bootstrap=B, computed_at=started.isoformat(), is_partial=is_partial
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("The analysis of evaluation %s failed.", eval_id)
            error = f"{type(exc).__name__}: {exc}"
    duration_ms = int((time.perf_counter() - clock) * 1000)

    with session_factory() as db:
        _lock(db, EVAL_LOCK_KEY, eval_id)
        db.execute(
            delete(models.Analysis).where(
                models.Analysis.eval_id == eval_id, models.Analysis.is_current.is_(True),
                models.Analysis.status.in_(IN_PROGRESS),
            )
        )
        db.execute(
            update(models.Analysis)
            .where(models.Analysis.eval_id == eval_id, models.Analysis.is_current.is_(True))
            .values(is_current=False)
        )
        row = models.Analysis(
            eval_id=eval_id, batch_id=batch_id,
            status=Status.ERROR if error else Status.TERMINADO,
            triggered_by=triggered_by, suite_version=SUITE_VERSION,
            schema_version=SCHEMA_VERSION,
            analyzer_versions=dict(document.analyzer_versions) if document else {},
            input_fingerprint=fingerprint or "", bootstrap_resamples=B,
            is_current=True, is_partial=is_partial, is_synthetic=is_synthetic,
            document=json.loads(_dumps(document)) if document else {},
            summary={**(summary or {}), "results_signature": signature},
            error_message=error, started_at=started, finished_at=_now(),
            duration_ms=duration_ms,
        )
        db.add(row)
        db.flush()
        if document is not None:
            db.bulk_insert_mappings(
                models.AnalysisMetric,
                [{**metric, "analysis_id": row.analysis_id} for metric in flatten_metrics(document)],
            )
            _log(db, batch_id=batch_id, eval_id=eval_id, event="ANALYSIS_FINISHED",
                 message=f"The analysis finished with {len(document.findings)} finding(s).",
                 data={"suite_version": SUITE_VERSION, "duration_ms": duration_ms,
                       "n_findings": len(document.findings), "analysis_id": row.analysis_id})
        else:
            _log(db, batch_id=batch_id, eval_id=eval_id, event="ANALYSIS_FAILED", level="ERROR",
                 message="The analysis failed.",
                 data={"suite_version": SUITE_VERSION, "error": (error or "")[:500],
                       "analysis_id": row.analysis_id})
        db.commit()
        return AnalysisOutcome(
            row.analysis_id, "ERROR" if error else "TERMINADO", duration_ms,
            len(document.findings) if document else 0, error,
        )


def _dumps(document: AnalysisDocument) -> str:
    from app.analysis.types import dumps  # noqa: PLC0415

    return dumps(document)


def prune_analyses(db: Session, keep: int = 5) -> int:
    """Delete old non-current analyses, keeping the newest ``keep`` per evaluation."""
    deleted = 0
    eval_ids = db.scalars(select(models.Analysis.eval_id).distinct()).all()
    for eval_id in eval_ids:
        ids = db.scalars(
            select(models.Analysis.analysis_id)
            .where(models.Analysis.eval_id == eval_id)
            .order_by(models.Analysis.analysis_id.desc())
        ).all()
        for analysis_id in ids[keep:]:
            row = db.get(models.Analysis, analysis_id)
            if row is not None and not row.is_current:
                db.delete(row)
                deleted += 1
    db.commit()
    return deleted


# --------------------------------------------------------------------------- batch


def compute_batch_document(
    batch_id: str,
    datas: Sequence[EvalData],
    documents: Sequence[AnalysisDocument],
    analysis_ids: Sequence[int],
    *,
    bootstrap: int,
    computed_at: str | None = None,
) -> dict[str, Any]:
    """The batch document (§7): evaluations, comparisons, findings, profile."""
    from app.analysis.views import batch_profile  # noqa: PLC0415

    result = compare_batch(
        datas, documents, B=bootstrap, seed=batch_id, suite_version=SUITE_VERSION
    )
    evaluations = []
    for document, analysis_id in zip(documents, analysis_ids):
        evaluations.append({
            "eval_id": document.eval_id,
            "model_name": document.model.get("name"),
            "analysis_id": analysis_id,
            "is_synthetic": document.is_synthetic,
            "dimensions": [
                {"key": d.key, "name": d.name,
                 "value": d.score.value if d.score else None,
                 "ci": [d.score.ci.low, d.score.ci.high] if d.score and d.score.ci else None}
                for d in document.dimensions
            ],
        })
    return round_floats({
        "batch_id": batch_id,
        "schema_version": SCHEMA_VERSION,
        "suite_version": SUITE_VERSION,
        "computed_at": computed_at or _now().isoformat(),
        "bootstrap": bootstrap,
        "partial": result["partial"],
        "overlap": result["overlap"],
        "is_synthetic": bool(documents) and all(d.is_synthetic for d in documents),
        "evaluations": evaluations,
        "comparisons": result["comparisons"],
        "findings": result["findings"],
        "findings_total": result["findings_total"],
        "profile": batch_profile(documents, result["findings"]),
    })


def run_batch_analysis(
    session_factory: SessionFactory,
    batch_id: str,
    *,
    bootstrap: int | None = None,
    force: bool = False,
) -> AnalysisOutcome:
    """Compare the models of a batch from their current analyses.

    Evaluations without a finished current analysis are left out (and listed in
    ``extra["missing"]``). Idempotent like ``run_evaluation_analysis``.
    """
    B = stats.default_bootstrap() if bootstrap is None else bootstrap
    with session_factory() as db:
        evaluations = db.scalars(
            select(models.Evaluation)
            .where(models.Evaluation.batch_id == batch_id, models.Evaluation.is_active.is_(True))
            .order_by(models.Evaluation.eval_id)
        ).all()
        if not evaluations:
            raise LookupError(f"Batch {batch_id} was not found.")
        rows, missing = [], []
        for evaluation in evaluations:
            row = current_analysis(db, evaluation.eval_id)
            if row is not None and _value(row.status) == Status.TERMINADO.value and row.document:
                rows.append(row)
            else:
                missing.append(evaluation.eval_id)
        if not rows:
            return AnalysisOutcome(None, "SKIPPED", extra={"missing": missing})
        digest = hashlib.sha256()
        digest.update(SUITE_VERSION.encode())
        digest.update(str(B).encode())
        for row in rows:
            digest.update(f"|{row.eval_id}:{row.analysis_id}:{row.input_fingerprint}".encode())
        fingerprint = digest.hexdigest()
        current = current_batch_analysis(db, batch_id)
        if (not force and current is not None and current.input_fingerprint == fingerprint
                and _value(current.status) == Status.TERMINADO.value):
            return AnalysisOutcome(current.batch_analysis_id, "REUSED", extra={"missing": missing})
        documents = [AnalysisDocument.from_dict(row.document) for row in rows]
        analysis_ids = [row.analysis_id for row in rows]
        datas = [load_evaluation(db, row.eval_id) for row in rows] if len(rows) > 1 else []

    clock = time.perf_counter()
    error = None
    document: dict[str, Any] = {}
    try:
        document = compute_batch_document(
            batch_id, datas if datas else [], documents, analysis_ids, bootstrap=B
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("The batch analysis of %s failed.", batch_id)
        error = f"{type(exc).__name__}: {exc}"
    duration_ms = int((time.perf_counter() - clock) * 1000)

    with session_factory() as db:
        _lock(db, BATCH_LOCK_KEY, batch_id)
        db.execute(
            update(models.BatchAnalysis)
            .where(models.BatchAnalysis.batch_id == batch_id,
                   models.BatchAnalysis.is_current.is_(True))
            .values(is_current=False)
        )
        row = models.BatchAnalysis(
            batch_id=batch_id, status=Status.ERROR if error else Status.TERMINADO,
            suite_version=SUITE_VERSION, analysis_ids=analysis_ids,
            input_fingerprint=fingerprint, is_current=True, document=document,
            error_message=error, finished_at=_now(),
        )
        db.add(row)
        db.flush()
        if error:
            _log(db, batch_id=batch_id, eval_id=None, event="ANALYSIS_FAILED", level="ERROR",
                 message="The comparison of the models failed.",
                 data={"scope": "batch", "error": error[:500]})
        else:
            _log(db, batch_id=batch_id, eval_id=None, event="ANALYSIS_FINISHED",
                 message=f"The comparison of {len(rows)} model(s) finished.",
                 data={"scope": "batch", "duration_ms": duration_ms,
                       "n_findings": len(document.get("findings") or []),
                       "batch_analysis_id": row.batch_analysis_id})
        db.commit()
        return AnalysisOutcome(row.batch_analysis_id, "ERROR" if error else "TERMINADO",
                               duration_ms, len(document.get("findings") or []), error,
                               extra={"missing": missing})


# --------------------------------------------------------------------------- worker hook


def analyze_after_run(session_factory: SessionFactory, eval_id: int) -> None:
    """Worker hook (§10): analyze a finished evaluation, then its batch once
    every evaluation of the batch is terminal. Never raises."""
    try:
        with session_factory() as db:
            evaluation = db.get(models.Evaluation, eval_id)
            if evaluation is None:
                return
            batch_id = evaluation.batch_id
            run_it = analyzable(db, evaluation)
        if run_it:
            mark_pending(session_factory, eval_id)
            outcome = run_evaluation_analysis(session_factory, eval_id, triggered_by="AUTO")
            logger.info("Analysis of evaluation %s: %s (%s ms).", eval_id, outcome.status,
                        outcome.duration_ms)
        with session_factory() as db:
            terminal = batch_is_terminal(db, batch_id)
        if terminal:
            run_batch_analysis(session_factory, batch_id)
    except Exception as exc:  # noqa: BLE001 - analysis must never break the worker
        logger.exception("Analysis after evaluation %s failed.", eval_id)
        try:
            _fail_placeholder(session_factory, eval_id, f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            logger.debug("Could not close the placeholder of evaluation %s.", eval_id)
        try:
            with session_factory() as db:
                evaluation = db.get(models.Evaluation, eval_id)
                if evaluation is not None:
                    _log(db, batch_id=evaluation.batch_id, eval_id=eval_id,
                         event="ANALYSIS_FAILED", level="ERROR",
                         message="The analysis failed.",
                         data={"error": f"{type(exc).__name__}: {exc}"[:500]})
                    db.commit()
        except Exception:  # noqa: BLE001
            logger.debug("Could not log ANALYSIS_FAILED for evaluation %s.", eval_id)


# --------------------------------------------------------------------------- maintenance


def backfill(
    session_factory: SessionFactory,
    *,
    force: bool = False,
    stale: bool = True,
    bootstrap: int | None = None,
    eval_ids: Sequence[int] | None = None,
    echo: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Analyze finished evaluations that have no current analysis (or a stale
    one when ``stale``; all of them when ``force``), then their batches.

    Includes runs created before migration 009 and runs on old test versions.
    Returns ``{"analyzed": [...], "skipped": n, "failed": [...], "batches": [...]}``.
    """
    say = echo or (lambda message: None)
    with session_factory() as db:
        query = select(models.Evaluation).where(models.Evaluation.is_active.is_(True))
        if eval_ids:
            query = query.where(models.Evaluation.eval_id.in_(list(eval_ids)))
        targets = []
        for evaluation in db.scalars(query.order_by(models.Evaluation.eval_id)):
            if not analyzable(db, evaluation):
                continue
            row = current_analysis(db, evaluation.eval_id)
            needed = (
                force or row is None or _value(row.status) != Status.TERMINADO.value
                or (stale and is_stale(db, row))
            )
            if needed:
                targets.append((evaluation.eval_id, evaluation.batch_id))
    report: dict[str, Any] = {"analyzed": [], "skipped": 0, "failed": [], "batches": []}
    batches: list[str] = []
    for eval_id, batch_id in targets:
        triggered = "MANUAL" if force else "UPGRADE"
        outcome = run_evaluation_analysis(session_factory, eval_id, triggered_by=triggered,
                                          bootstrap=bootstrap, force=force)
        say(f"Evaluation {eval_id}: {outcome.status} ({outcome.duration_ms} ms, "
            f"{outcome.n_findings} finding(s)).")
        if outcome.ok:
            report["analyzed"].append(eval_id)
        else:
            report["failed"].append(eval_id)
        if batch_id not in batches:
            batches.append(batch_id)
    for batch_id in batches:
        with session_factory() as db:
            terminal = batch_is_terminal(db, batch_id)
        if not terminal:
            continue
        outcome = run_batch_analysis(session_factory, batch_id, bootstrap=bootstrap, force=force)
        say(f"Batch {batch_id}: {outcome.status}.")
        report["batches"].append(batch_id)
    return report


def recompute_stale(session_factory: SessionFactory, *, bootstrap: int | None = None) -> dict[str, int]:
    """Recompute current analyses whose suite version differs from the code's."""
    with session_factory() as db:
        ids = db.scalars(
            select(models.Analysis.eval_id).where(
                models.Analysis.is_current.is_(True),
                models.Analysis.suite_version != SUITE_VERSION,
            )
        ).all()
    recomputed = failed = 0
    batches: set[str] = set()
    for eval_id in ids:
        outcome = run_evaluation_analysis(session_factory, eval_id, triggered_by="UPGRADE",
                                          bootstrap=bootstrap)
        recomputed += outcome.ok
        failed += not outcome.ok
        with session_factory() as db:
            evaluation = db.get(models.Evaluation, eval_id)
            if evaluation is not None:
                batches.add(evaluation.batch_id)
    for batch_id in sorted(batches):
        run_batch_analysis(session_factory, batch_id, bootstrap=bootstrap)
    return {"recomputed": recomputed, "failed": failed}


def ensure_tables(engine: Any) -> None:
    """Create the three analysis tables if they are missing (as ``create_all``
    does at API startup; migration 009 creates the same tables)."""
    from app.database import Base  # noqa: PLC0415

    Base.metadata.create_all(
        bind=engine,
        tables=[models.Analysis.__table__, models.AnalysisMetric.__table__,
                models.BatchAnalysis.__table__],
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.analysis.service",
        description="Compute or refresh AIStress analyses.",
    )
    parser.add_argument("--backfill", action="store_true",
                        help="Analyze finished evaluations without a current (or with a stale) analysis.")
    parser.add_argument("--recompute-stale", action="store_true",
                        help="Recompute analyses computed with an older suite version.")
    parser.add_argument("--eval-id", type=int, action="append",
                        help="Analyze this evaluation (repeatable).")
    parser.add_argument("--batch-id", help="Analyze every evaluation of this batch, then compare them.")
    parser.add_argument("--force", action="store_true", help="Recompute even if nothing changed.")
    parser.add_argument("--bootstrap", type=int, default=None,
                        help="Bootstrap replicates (default: AISTRESS_ANALYSIS_BOOTSTRAP or 1000).")
    parser.add_argument("--database-url", help="Database URL (default: the app's DATABASE_URL).")
    args = parser.parse_args(argv)
    if not (args.backfill or args.recompute_stale or args.eval_id or args.batch_id):
        parser.print_help()
        return 2
    logging.basicConfig(level=logging.WARNING)
    if args.database_url:
        from sqlalchemy import create_engine  # noqa: PLC0415
        from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

        engine = create_engine(args.database_url, pool_pre_ping=True)
        factory = sessionmaker(bind=engine, autoflush=False)
    else:
        from app.database import SessionLocal, engine  # noqa: PLC0415

        factory = SessionLocal
    ensure_tables(engine)
    if args.recompute_stale:
        print(json.dumps(recompute_stale(factory, bootstrap=args.bootstrap)))
    ids = list(args.eval_id or [])
    if args.batch_id:
        with factory() as db:
            ids += list(db.scalars(select(models.Evaluation.eval_id).where(
                models.Evaluation.batch_id == args.batch_id,
                models.Evaluation.is_active.is_(True))))
        if not ids:
            print(f"Error: no evaluations in batch {args.batch_id}.", file=sys.stderr)
            return 1
    if args.backfill or ids:
        report = backfill(factory, force=args.force, bootstrap=args.bootstrap,
                          eval_ids=ids or None, echo=print)
        print(f"Analyzed {len(report['analyzed'])} evaluation(s), {len(report['failed'])} "
              f"failed, {len(report['batches'])} batch comparison(s).")
        return 1 if report["failed"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
