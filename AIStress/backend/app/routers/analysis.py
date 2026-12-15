"""Analysis API (contract §11, §12, §21): results of the linguistic-cognitive
analysis of a batch, model-vs-model comparisons, exports (CU 5.1–5.8) and the
report (CU 6.3).

Only the owner of a batch can read it (``_batch_evaluations`` gives 404 for
anyone else). GET endpoints never compute: they return the stored analysis
plus a ``stale`` flag, or 404 "Analysis is not available yet." with
``status: "PENDIENTE"``. ``POST …/analysis/recompute`` computes synchronously.

``GET …/analysis/report?format=pdf|xlsx`` downloads the analysis report (CU 6.3).

Routes with fixed words (``compare``, ``export``, ``report``, ``recompute``) are declared
before ``/analysis/{eval_id}`` so they are not read as an evaluation id.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, sessionmaker

from app import models
from app.analysis import service
from app.analysis.core import CORE_METRICS, core_role
from app.analysis.export import ExportBundle
from app.analysis.export.csv_export import comparisons_csv, findings_csv, metrics_csv
from app.analysis.export.json_export import to_json
from app.analysis.export.report_data import ReportSource, SourceModel, build_report
from app.analysis.export.report_pdf import to_pdf
from app.analysis.export.report_xlsx import to_xlsx
from app.analysis.export.xml_export import to_xml
from app.analysis.findings import KEPT_TEMPLATES
from app.analysis.types import AnalysisDocument
from app.analysis.views import batch_view, comparison_finding_view, evaluation_view
from app.database import get_db
from app.deps import get_current_user, require_admin
from app.routers.evaluations import _batch_evaluations, _status_value

router = APIRouter(tags=["analysis"])

NOT_AVAILABLE = "Analysis is not available yet."
STILL_RUNNING = "The evaluation is still running."
EvalStatus = models.EvaluationStatus
ACTIVE = {EvalStatus.EN_COLA.value, EvalStatus.EN_EJECUCION.value}
MEDIA_TYPES = {
    "json": "application/json",
    "csv": "text/csv; charset=utf-8",
    "xml": "application/xml",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
ANALYSIS_RUNNING = "The analysis is still being computed. Try again in a moment."
IN_PROGRESS = {"PENDIENTE", "EN_CALCULO"}


class RecomputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eval_ids: list[int] | None = Field(default=None, max_length=4)
    force: bool = False


class BackfillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False


# --------------------------------------------------------------------------- helpers


def _not_available() -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": NOT_AVAILABLE, "status": "PENDIENTE"})


def _factory(db: Session) -> sessionmaker:
    """Session factory on the request's engine, for the service's short sessions."""
    return sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)


def _test_names(evaluation: models.Evaluation) -> dict[str, str]:
    return {
        entry.get("key"): entry.get("name") or entry.get("key")
        for entry in (evaluation.config_snapshot or {}).get("tests") or []
        if entry.get("key")
    }


def _entries(db: Session, evaluations: list[models.Evaluation]) -> list[dict[str, Any]]:
    entries = []
    for evaluation in evaluations:
        row = service.current_analysis(db, evaluation.eval_id)
        entry: dict[str, Any] = {
            "eval_id": evaluation.eval_id,
            "model_name": evaluation.model.name if evaluation.model else "",
            "evaluation_status": _status_value(evaluation.status),
            "is_synthetic": evaluation.is_synthetic,
        }
        if row is not None:
            entry.update(
                analysis_id=row.analysis_id,
                status=_status_value(row.status),
                stale=service.is_stale(db, row),
                error_message=row.error_message,
                document=AnalysisDocument.from_dict(row.document) if row.document else None,
            )
        entries.append(entry)
    return entries


def _batch_response(db: Session, batch_id: str, evaluations: list[models.Evaluation]) -> Any:
    entries = _entries(db, evaluations)
    if not any(entry.get("analysis_id") for entry in entries):
        return _not_available()
    batch_row = service.current_batch_analysis(db, batch_id)
    analysis_ids = sorted(e["analysis_id"] for e in entries
                          if e.get("analysis_id") and e.get("status") == "TERMINADO")
    batch_stale = batch_row is not None and sorted(batch_row.analysis_ids or []) != analysis_ids
    return batch_view(
        batch_id, entries, batch_row.document if batch_row is not None else None,
        batch_status=_status_value(batch_row.status) if batch_row is not None else None,
        batch_stale=batch_stale,
        batch_error=batch_row.error_message if batch_row is not None else None,
    )


def _evaluation(evaluations: list[models.Evaluation], eval_id: int) -> models.Evaluation:
    for evaluation in evaluations:
        if evaluation.eval_id == eval_id:
            return evaluation
    raise HTTPException(status_code=404, detail="Evaluation was not found.")


def _short_id(batch_id: str) -> str:
    """First 8 letters/digits of the batch id, safe for a file name."""
    short = unicodedata.normalize("NFKD", batch_id).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]", "", short)[:8] or "batch"


def _filename(batch_id: str, table: str, extension: str) -> str:
    return f"aistress-{_short_id(batch_id)}-{table}.{extension}"


# --------------------------------------------------------------------------- batch endpoints


@router.get("/api/evaluations/{batch_id}/analysis")
def read_batch_analysis(
    batch_id: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Any:
    """Every model of the batch with its dimension scores, key findings and the
    model-vs-model comparisons (shape in contract §21)."""
    evaluations = _batch_evaluations(db, user, batch_id)
    return _batch_response(db, batch_id, evaluations)


@router.get("/api/evaluations/{batch_id}/analysis/compare")
def read_comparison(
    batch_id: str,
    a: int | None = Query(default=None),
    b: int | None = Query(default=None),
    scope: Literal["dimension", "test", "metric"] | None = Query(default=None),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Any:
    """Comparisons of the batch, filtered by pair (``a``, ``b``, either order) and scope."""
    _batch_evaluations(db, user, batch_id)
    row = service.current_batch_analysis(db, batch_id)
    if row is None:
        return _not_available()
    document = row.document or {}
    comparisons = []
    for comparison in document.get("comparisons") or []:
        if scope and comparison["scope"] != scope:
            continue
        pair = {comparison["a"], comparison["b"]}
        if a is not None and a not in pair:
            continue
        if b is not None and b not in pair:
            continue
        comparisons.append(comparison)
    return {
        "batch_id": batch_id,
        "status": _status_value(row.status),
        "error_message": row.error_message,
        "partial": bool(document.get("partial")),
        "comparisons": comparisons,
        "findings": [comparison_finding_view(f) for f in document.get("findings") or []],
        "findings_total": document.get("findings_total", len(document.get("findings") or [])),
    }


@router.get("/api/evaluations/{batch_id}/analysis/export")
def export_analysis(
    batch_id: str,
    export_format: Literal["json", "csv", "xml"] = Query(default="json", alias="format"),
    table: Literal["metrics", "findings", "comparisons"] = Query(default="metrics"),
    eval_id: int | None = Query(default=None),
    bom: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Response:
    """Download the analysis (CU 5.8). ``table`` applies to CSV only; JSON and
    XML always contain everything. ``eval_id`` limits it to one model."""
    evaluations = _batch_evaluations(db, user, batch_id)
    if eval_id is not None:
        evaluations = [_evaluation(evaluations, eval_id)]
    documents = []
    for evaluation in evaluations:
        row = service.current_analysis(db, evaluation.eval_id)
        if row is not None and row.document and _status_value(row.status) == "TERMINADO":
            documents.append(AnalysisDocument.from_dict(row.document))
    if not documents:
        return _not_available()
    batch_row = service.current_batch_analysis(db, batch_id)
    first = evaluations[0]
    bundle = ExportBundle(
        batch_id=batch_id, batch_name=first.name, mode=first.mode, documents=documents,
        batch_document=batch_row.document if batch_row is not None and eval_id is None else None,
    )
    if export_format == "json":
        body: str | bytes = to_json(bundle)
        name = _filename(batch_id, "analysis", "json")
    elif export_format == "xml":
        body = to_xml(bundle)
        name = _filename(batch_id, "analysis", "xml")
    else:
        writer = {"metrics": metrics_csv, "findings": findings_csv,
                  "comparisons": comparisons_csv}[table]
        body = writer(bundle, bom=bom)
        name = _filename(batch_id, table, "csv")
    return Response(
        content=body.encode("utf-8") if isinstance(body, str) else body,
        media_type=MEDIA_TYPES[export_format],
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _report_source(db: Session, batch_id: str, evaluations: list[models.Evaluation],
                   entries: list[dict[str, Any]]) -> ReportSource:
    """Collect from the database what the report needs (CU 6.3)."""
    first = evaluations[0]
    tests = (first.config_snapshot or {}).get("tests") or []
    source_models = []
    for evaluation, entry in zip(evaluations, entries):
        snapshot = evaluation.model_snapshot or {}
        model = evaluation.model
        source_models.append(SourceModel(
            eval_id=evaluation.eval_id,
            name=entry["model_name"] or snapshot.get("name") or f"Evaluation {evaluation.eval_id}",
            status=entry.get("status") or "none",
            document=entry.get("document"),
            stale=bool(entry.get("stale")),
            quantization=snapshot.get("quantization") or (model.quantization if model else None),
            parameter_size=snapshot.get("parameter_size")
            or (model.parameter_size if model else None),
            runtime_model_name=snapshot.get("runtime_model_name")
            or (model.runtime_model_name if model else None),
        ))
    batch_row = service.current_batch_analysis(db, batch_id)
    finished_ids = sorted(e["analysis_id"] for e in entries
                          if e.get("analysis_id") and e.get("status") == "TERMINADO")
    return ReportSource(
        batch_id=batch_id,
        batch_name=first.name,
        mode=first.mode,
        created_at=first.timestamp or first.queued_at,
        models=source_models,
        test_names=_test_names(first),
        n_items=sum(len(t.get("item_ids") or []) for t in tests) if tests else None,
        n_tests=len(tests) or None,
        batch_document=batch_row.document if batch_row is not None else None,
        comparison_status=_status_value(batch_row.status) if batch_row is not None else None,
        comparison_stale=batch_row is not None
        and sorted(batch_row.analysis_ids or []) != finished_ids,
    )


@router.get("/api/evaluations/{batch_id}/analysis/report")
def download_report(
    batch_id: str,
    report_format: Literal["pdf", "xlsx"] = Query(default="pdf", alias="format"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Response:
    """The analysis report as a PDF or an Excel file (CU 6.3).

    404 (lazy body) when no model has a finished analysis; 409 while an
    evaluation is still running or an analysis is still being computed."""
    evaluations = _batch_evaluations(db, user, batch_id)
    if any(_status_value(e.status) in ACTIVE for e in evaluations):
        raise HTTPException(status_code=409, detail=STILL_RUNNING)
    entries = _entries(db, evaluations)
    if any(e.get("status") in IN_PROGRESS for e in entries):
        raise HTTPException(status_code=409, detail=ANALYSIS_RUNNING)
    if not any(e.get("status") == "TERMINADO" and e.get("document") for e in entries):
        return _not_available()
    report = build_report(_report_source(db, batch_id, evaluations, entries))
    body = to_pdf(report) if report_format == "pdf" else to_xlsx(report)
    name = f"aistress-report-{_short_id(batch_id)}-{report.generated_at:%Y-%m-%d}.{report_format}"
    return Response(
        content=body,
        media_type=MEDIA_TYPES[report_format],
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/api/evaluations/{batch_id}/analysis/recompute")
def recompute_analysis(
    batch_id: str,
    payload: RecomputeRequest | None = None,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Any:
    """Compute the analyses now (synchronous, a few seconds per model), then the
    comparison. Unchanged inputs are not recomputed unless ``force``."""
    payload = payload or RecomputeRequest()
    evaluations = _batch_evaluations(db, user, batch_id)
    targets = evaluations
    if payload.eval_ids:
        targets = [_evaluation(evaluations, eval_id) for eval_id in payload.eval_ids]
    if any(_status_value(e.status) in ACTIVE for e in targets):
        raise HTTPException(status_code=409, detail=STILL_RUNNING)
    target_ids = [e.eval_id for e in targets if service.analyzable(db, e)]
    if not target_ids:
        raise HTTPException(
            status_code=409,
            detail="There are no finished executions to analyze in this evaluation.",
        )
    db.rollback()  # release the request's read transaction before the service writes
    factory = _factory(db)
    for eval_id in target_ids:
        service.run_evaluation_analysis(factory, eval_id, triggered_by="MANUAL",
                                        force=payload.force)
    with factory() as check:
        terminal = service.batch_is_terminal(check, batch_id)
    if terminal:
        service.run_batch_analysis(factory, batch_id, force=payload.force)
    db.expire_all()
    evaluations = _batch_evaluations(db, user, batch_id)
    return _batch_response(db, batch_id, evaluations)


# --------------------------------------------------------------------------- per evaluation


@router.get("/api/evaluations/{batch_id}/analysis/{eval_id}")
def read_evaluation_analysis(
    batch_id: str,
    eval_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Any:
    """One model's analysis as the Results page shows it (core metrics only;
    shape in contract §21)."""
    evaluation = _evaluation(_batch_evaluations(db, user, batch_id), eval_id)
    row = service.current_analysis(db, eval_id)
    if row is None:
        return _not_available()
    stale = service.is_stale(db, row)
    if not row.document:
        return {
            "eval_id": eval_id, "batch_id": batch_id, "analysis_id": row.analysis_id,
            "status": _status_value(row.status), "stale": stale,
            "error_message": row.error_message, "is_synthetic": evaluation.is_synthetic,
        }
    document = AnalysisDocument.from_dict(row.document)
    return evaluation_view(
        document, analysis_id=row.analysis_id, status=_status_value(row.status), stale=stale,
        test_names=_test_names(evaluation),
    )


@router.get("/api/evaluations/{batch_id}/analysis/{eval_id}/document")
def read_analysis_document(
    batch_id: str,
    eval_id: int,
    include: str | None = Query(default=None, description="Comma list: metrics,series,findings"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Any:
    """The full stored ``AnalysisDocument`` (every metric, including additional ones)."""
    _evaluation(_batch_evaluations(db, user, batch_id), eval_id)
    row = service.current_analysis(db, eval_id)
    if row is None or not row.document:
        return _not_available()
    document = dict(row.document)
    document.pop("overall", None)
    if include:
        wanted = {part.strip() for part in include.split(",") if part.strip()}
        for test in list(document.get("tests", {}).values()) + [document.get("cross_cutting") or {}]:
            for part in ("metrics", "series", "findings"):
                if part not in wanted and part in test:
                    test[part] = []
        if "findings" not in wanted:
            document["findings"] = []
    return document


@router.get("/api/evaluations/{batch_id}/analysis/{eval_id}/tests/{test_key}")
def read_test_analysis(
    batch_id: str,
    eval_id: int,
    test_key: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Any:
    """One test's full analysis (all metrics, series and flags). Each metric
    gains ``core`` (core / additional) and ``core_id``."""
    _evaluation(_batch_evaluations(db, user, batch_id), eval_id)
    row = service.current_analysis(db, eval_id)
    if row is None or not row.document:
        return _not_available()
    document = AnalysisDocument.from_dict(row.document)
    analysis = (
        document.cross_cutting if test_key.upper() == "XCUT" else document.tests.get(test_key)
    )
    if analysis is None:
        raise HTTPException(status_code=404, detail="Test was not found in this analysis.")
    data = analysis.to_dict()
    for metric, entry in zip(analysis.metrics, data["metrics"]):
        core_id, role = core_role(metric)
        entry["core"] = "core" if core_id else "additional"
        entry["core_id"] = core_id
        entry["core_role"] = role
    return data


# --------------------------------------------------------------------------- reference + admin


@router.get("/api/analysis/core-metrics")
def read_core_metrics(_: models.User = Depends(get_current_user)) -> Any:
    """The 27 core metrics and the 12 finding templates kept (reference data for the UI)."""
    return {
        "core_metrics": [core.to_dict() for core in CORE_METRICS],
        "templates": [
            {"id": k.id, "core_metric": k.core_metric, "rate": k.rate, "null_rate": k.null_rate,
             "description": k.why}
            for k in KEPT_TEMPLATES
        ],
    }


@router.post("/api/admin/analyses/recompute-stale")
def admin_recompute_stale(
    db: Session = Depends(get_db),
    _: models.User | None = Depends(require_admin),
) -> dict[str, int]:
    """Recompute every current analysis computed with an older suite version."""
    db.rollback()
    return service.recompute_stale(_factory(db))


@router.post("/api/admin/analyses/backfill")
def admin_backfill(
    payload: BackfillRequest | None = None,
    db: Session = Depends(get_db),
    _: models.User | None = Depends(require_admin),
) -> dict[str, Any]:
    """Analyze every finished evaluation that has no current (or a stale)
    analysis, then compare the models of their batches."""
    payload = payload or BackfillRequest()
    db.rollback()
    report = service.backfill(_factory(db), force=payload.force)
    return {"analyzed": len(report["analyzed"]), "failed": len(report["failed"]),
            "batches": len(report["batches"]), "eval_ids": report["analyzed"],
            "failed_eval_ids": report["failed"]}

