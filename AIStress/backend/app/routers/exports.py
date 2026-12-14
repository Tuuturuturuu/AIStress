"""Raw data export of a finished evaluation batch (CU 6.4).

``GET /api/evaluations/{batch_id}/export?format=jsonl|csv|xlsx`` returns one row per
execution (and scorer result) with the prompt messages sent, the model response and
the metadata needed to analyse the run offline. Only the owner can export, and only
once every evaluation of the batch is finished, failed or cancelled.

JSONL and CSV are streamed from a server-side cursor. XLSX is written with openpyxl in
write-only mode to a temporary file, which is then streamed and deleted.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app import models
from app.database import get_db
from app.deps import get_current_user
from app.routers.evaluations import (
    _as_utc,
    _batch_evaluations,
    _progress,
    _status_counts,
    _status_value,
    batch_status,
    batch_timing,
    evaluation_duration,
    utcnow,
)

router = APIRouter(tags=["exports"])

ExportFormat = Literal["jsonl", "csv", "xlsx"]

EvalStatus = models.EvaluationStatus
TERMINAL_STATUSES = {
    EvalStatus.TERMINADA.value,
    EvalStatus.FALLIDA.value,
    EvalStatus.CANCELADA.value,
}
NOT_FINISHED = (
    "This evaluation is still queued or running. Export its data once every model "
    "has finished, failed or been cancelled."
)

MEDIA_TYPES = {
    "jsonl": "application/x-ndjson; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
STREAM_BATCH_ROWS = 500
UTF8_BOM = "\ufeff"
# Excel cannot show more than 32,767 characters in one cell.
XLSX_CELL_LIMIT = 32767
XLSX_TRUNCATED = " [truncated: see the JSONL or CSV export for the full text]"
# Characters that XML 1.0 (and so XLSX) cannot store; the same set openpyxl rejects.
ILLEGAL_XLSX_CHARS = re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")

PARAM_KEYS = ("temperature", "seed", "num_ctx", "num_predict", "think")
METRIC_KEYS = (
    "prompt_eval_count",
    "eval_count",
    "total_duration",
    "load_duration",
    "prompt_eval_duration",
    "eval_duration",
)

# Columns of the "Responses" data, in order. ``meta_<key>`` columns (one per item
# metadata key found in the batch) go right after ``item_metadata``.
COLUMNS_BEFORE_META = [
    "batch_id",
    "batch_name",
    "mode",
    "eval_id",
    "evaluation_status",
    "model_id",
    "model_name",
    "runtime_model_name",
    "model_digest",
    "model_quantization",
    "model_parameter_size",
    "ollama_version",
    "supports_thinking",
    "dimension_key",
    "dimension_name",
    "test_id",
    "test_key",
    "test_version",
    "test_name",
    "solver",
    "exec_id",
    "item_id",
    "item_external_id",
    "item_metadata",
]
COLUMNS_AFTER_META = [
    "repeat_index",
    "variant",
    *(f"param_{key}" for key in PARAM_KEYS),
    "messages",
    "prompt",
    "response_text",
    "thinking_text",
    "turn_responses",
    "done_reason",
    "expected_target",
    "scorer",
    "outcome",
    "score",
    "parsed_answer",
    "scorer_details",
    "latency_ms",
    *(f"{key}_ns" if key.endswith("duration") else key for key in METRIC_KEYS),
    "num_predict_sent",
    "reasoning_allowance",
    "attempts",
    "execution_status",
    "error_kind",
    "error_message",
    "created_at",
    "started_at",
    "finished_at",
    "scored_at",
]

LOG_COLUMNS = ["log_id", "created_at", "level", "event", "eval_id", "exec_id", "message", "data"]


# --------------------------------------------------------------------------- context


@dataclass
class ExportContext:
    batch_id: str
    evaluations: list[models.Evaluation]
    tests: dict[int, dict[str, Any]]
    items: dict[int, dict[str, Any]]
    meta_keys: list[str]
    columns: list[str] = field(default_factory=list)


def _jsonable(value: Any) -> Any:
    """Make stored JSON safe for ``json.dumps`` (datetimes become ISO strings)."""
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _iso(value: datetime | None) -> str | None:
    return _as_utc(value).isoformat() if value is not None else None


def _load_context(db: Session, user: models.User, batch_id: str) -> ExportContext:
    evaluations = _batch_evaluations(db, user, batch_id)
    if any(_status_value(e.status) not in TERMINAL_STATUSES for e in evaluations):
        raise HTTPException(status_code=409, detail=NOT_FINISHED)
    eval_ids = [e.eval_id for e in evaluations]

    snapshot_tests = {
        entry.get("test_id"): entry
        for e in evaluations
        for entry in (e.config_snapshot or {}).get("tests") or []
    }
    executed_tests = select(models.Execution.test_id).where(
        models.Execution.eval_id.in_(eval_ids)
    )
    tests: dict[int, dict[str, Any]] = {}
    for test_id, key, version, name, dim_key, dim_name in db.execute(
        select(
            models.TestCase.test_id,
            models.TestCase.key,
            models.TestCase.version,
            models.TestCase.name,
            models.Dimension.key,
            models.Dimension.name,
        )
        .join(models.Dimension, models.Dimension.dimension_id == models.TestCase.dimension_id)
        .where(models.TestCase.test_id.in_(executed_tests))
    ).all():
        entry = snapshot_tests.get(test_id) or {}
        tests[test_id] = {
            "key": entry.get("key") or key,
            "version": entry.get("version") or version,
            "name": entry.get("name") or name,
            "solver": entry.get("solver"),
            "dimension_key": dim_key,
            "dimension_name": dim_name,
        }

    # A batch has at most a few thousand distinct items: keep them in memory once
    # instead of joining their metadata into every execution row.
    executed_items = select(models.Execution.item_id).where(
        models.Execution.eval_id.in_(eval_ids), models.Execution.item_id.is_not(None)
    )
    items: dict[int, dict[str, Any]] = {}
    meta_keys: set[str] = set()
    for item_id, external_id, target, meta in db.execute(
        select(
            models.TestItem.item_id,
            models.TestItem.external_id,
            models.TestItem.target,
            models.TestItem.meta,
        ).where(models.TestItem.item_id.in_(executed_items))
    ).all():
        meta = meta if isinstance(meta, dict) else {}
        meta_keys.update(str(key) for key in meta)
        items[item_id] = {"external_id": external_id, "target": target, "meta": meta}

    ordered_keys = sorted(meta_keys)
    context = ExportContext(
        batch_id=batch_id,
        evaluations=evaluations,
        tests=tests,
        items=items,
        meta_keys=ordered_keys,
    )
    context.columns = [
        *COLUMNS_BEFORE_META,
        *(f"meta_{key}" for key in ordered_keys),
        *COLUMNS_AFTER_META,
    ]
    return context


# --------------------------------------------------------------------------- rows


def _evaluation_fields(evaluation: models.Evaluation) -> dict[str, Any]:
    snapshot = evaluation.model_snapshot or {}
    model = evaluation.model
    return {
        "batch_id": evaluation.batch_id,
        "batch_name": evaluation.name,
        "mode": evaluation.mode,
        "eval_id": evaluation.eval_id,
        "evaluation_status": _status_value(evaluation.status),
        "model_id": evaluation.model_id,
        "model_name": snapshot.get("name") or (model.name if model else None),
        "runtime_model_name": snapshot.get("runtime_model_name")
        or (model.runtime_model_name if model else None),
        "model_digest": snapshot.get("digest"),
        "model_quantization": snapshot.get("quantization")
        or (model.quantization if model else None),
        "model_parameter_size": snapshot.get("parameter_size")
        or (model.parameter_size if model else None),
        "ollama_version": snapshot.get("ollama_version"),
        "supports_thinking": snapshot.get("supports_thinking"),
    }


def iter_rows(db: Session, context: ExportContext) -> Iterator[dict[str, Any]]:
    """One dict per execution and scorer result, in eval_id / exec_id order.

    Values keep their JSON types (lists, dicts, datetimes); each format serializes them.
    Rows are read from a server-side cursor in batches of ``STREAM_BATCH_ROWS``.
    """
    per_eval = {e.eval_id: _evaluation_fields(e) for e in context.evaluations}
    Execution, Result = models.Execution, models.Result
    statement = (
        select(
            Execution.exec_id,
            Execution.eval_id,
            Execution.test_id,
            Execution.item_id,
            Execution.repeat_index,
            Execution.variant,
            Execution.prompt,
            Execution.messages,
            Execution.parameters,
            Execution.timestamp,
            Execution.status,
            Execution.response_text,
            Execution.thinking_text,
            Execution.turn_responses,
            Execution.done_reason,
            Execution.metrics,
            Execution.attempts,
            Execution.error_kind,
            Execution.error_message,
            Execution.latency_ms,
            Execution.started_at,
            Execution.finished_at,
            Result.scorer,
            Result.outcome,
            Result.score,
            Result.parsed_answer,
            Result.response_data,
            Result.scored_at,
        )
        .outerjoin(Result, Result.exec_id == Execution.exec_id)
        .where(Execution.eval_id.in_(list(per_eval)))
        .order_by(Execution.eval_id, Execution.exec_id, Result.result_id)
        .execution_options(yield_per=STREAM_BATCH_ROWS)
    )
    for row in db.execute(statement):
        test = context.tests.get(row.test_id) or {}
        item = context.items.get(row.item_id) or {}
        meta = item.get("meta") or {}
        params = row.parameters if isinstance(row.parameters, dict) else {}
        metrics = row.metrics if isinstance(row.metrics, dict) else {}
        values: dict[str, Any] = {
            **per_eval[row.eval_id],
            "dimension_key": test.get("dimension_key"),
            "dimension_name": test.get("dimension_name"),
            "test_id": row.test_id,
            "test_key": test.get("key"),
            "test_version": test.get("version"),
            "test_name": test.get("name"),
            "solver": test.get("solver"),
            "exec_id": row.exec_id,
            "item_id": row.item_id,
            "item_external_id": item.get("external_id"),
            "item_metadata": meta,
            **{f"meta_{key}": meta.get(key) for key in context.meta_keys},
            "repeat_index": row.repeat_index,
            "variant": row.variant,
            **{f"param_{key}": params.get(key) for key in PARAM_KEYS},
            "messages": row.messages or [],
            "prompt": row.prompt,
            "response_text": row.response_text,
            "thinking_text": row.thinking_text,
            "turn_responses": row.turn_responses,
            "done_reason": row.done_reason,
            "expected_target": item.get("target"),
            "scorer": row.scorer,
            "outcome": _status_value(row.outcome) if row.outcome is not None else None,
            "score": row.score,
            "parsed_answer": row.parsed_answer,
            "scorer_details": row.response_data,
            "latency_ms": row.latency_ms,
            **{
                (f"{key}_ns" if key.endswith("duration") else key): metrics.get(key)
                for key in METRIC_KEYS
            },
            "num_predict_sent": metrics.get("num_predict_sent"),
            "reasoning_allowance": metrics.get("reasoning_allowance"),
            "attempts": row.attempts,
            "execution_status": _status_value(row.status),
            "error_kind": row.error_kind,
            "error_message": row.error_message,
            "created_at": row.timestamp,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
            "scored_at": row.scored_at,
        }
        yield {column: values.get(column) for column in context.columns}


# --------------------------------------------------------------------------- serializers


def _json_text(value: Any) -> str:
    return json.dumps(_jsonable(value), ensure_ascii=False)


def _flat_value(value: Any) -> Any:
    """Value for a CSV/XLSX cell: structured data as JSON text, the rest unchanged."""
    if isinstance(value, (dict, list, tuple)):
        return _json_text(value)
    return value


def jsonl_chunks(rows: Iterable[dict[str, Any]]) -> Iterator[bytes]:
    buffer: list[str] = []
    for row in rows:
        buffer.append(json.dumps(_jsonable(row), ensure_ascii=False))
        if len(buffer) >= STREAM_BATCH_ROWS:
            yield ("\n".join(buffer) + "\n").encode("utf-8")
            buffer.clear()
    if buffer:
        yield ("\n".join(buffer) + "\n").encode("utf-8")


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return _iso(value)
    return _flat_value(value)


def csv_chunks(columns: list[str], rows: Iterable[dict[str, Any]]) -> Iterator[bytes]:
    """UTF-8 CSV with a byte order mark so Excel on Windows detects the encoding."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    buffer.write(UTF8_BOM)
    writer.writerow(columns)
    pending = 0
    for row in rows:
        writer.writerow([_csv_cell(row[column]) for column in columns])
        pending += 1
        if pending >= STREAM_BATCH_ROWS:
            yield buffer.getvalue().encode("utf-8")
            buffer.seek(0)
            buffer.truncate()
            pending = 0
    yield buffer.getvalue().encode("utf-8")


def _xlsx_value(value: Any) -> Any:
    if isinstance(value, datetime):
        # Excel has no time zones: store UTC wall-clock time.
        return _as_utc(value).replace(tzinfo=None)
    value = _flat_value(value)
    if isinstance(value, str):
        value = ILLEGAL_XLSX_CHARS.sub("", value)
        if len(value) > XLSX_CELL_LIMIT:
            value = value[: XLSX_CELL_LIMIT - len(XLSX_TRUNCATED)] + XLSX_TRUNCATED
    return value


def _xlsx_row(sheet: Any, values: Iterable[Any]) -> list[Any]:
    cells = []
    for value in values:
        value = _xlsx_value(value)
        if isinstance(value, str) and value.startswith("="):
            # openpyxl would store text starting with "=" as a formula.
            cell = WriteOnlyCell(sheet, value=value)
            cell.data_type = "s"
            cells.append(cell)
        else:
            cells.append(value)
    return cells


def _xlsx_header(sheet: Any, titles: Iterable[str]) -> list[Any]:
    cells = []
    for title in titles:
        cell = WriteOnlyCell(sheet, value=title)
        cell.font = Font(bold=True)
        cells.append(cell)
    return cells


RUN_MODEL_COLUMNS = [
    "eval_id",
    "model_id",
    "model_name",
    "runtime_model_name",
    "model_digest",
    "model_quantization",
    "model_parameter_size",
    "ollama_version",
    "supports_thinking",
    "status",
    "queued_at",
    "started_at",
    "finished_at",
    "duration_seconds",
    "executions_total",
    "executions_done",
    "executions_error_or_skipped",
    "cancel_requested",
    "error_message",
]
RUN_PARAM_KEYS = (*PARAM_KEYS, "repetitions")
RUN_TEST_COLUMNS = [
    "test_id",
    "test_key",
    "test_version",
    "test_name",
    "dimension_key",
    "dimension_name",
    "scorer",
    "solver",
    "items_selected",
    *(f"param_{key}" for key in RUN_PARAM_KEYS),
    "params",
    "item_ids",
]


def _run_sheet_rows(
    db: Session, context: ExportContext, row_count: int
) -> list[tuple[bool, list[Any]]]:
    """Rows of the "Run" sheet as ``(is_heading, values)``: batch, models and tests."""
    evaluations = context.evaluations
    first = evaluations[0]
    now = utcnow()
    started_at, finished_at, duration = batch_timing(evaluations, now)
    counts = _status_counts(db, [e.eval_id for e in evaluations])
    config = first.config_snapshot or {}
    batch_fields = [
        ["batch_id", first.batch_id],
        ["name", first.name],
        ["mode", first.mode],
        ["status", batch_status([_status_value(e.status) for e in evaluations])],
        ["created_at", first.timestamp or first.queued_at],
        ["started_at", started_at],
        ["finished_at", finished_at],
        ["duration_seconds", duration],
        ["rate_limit_ms", config.get("rate_limit_ms")],
        ["models", len(evaluations)],
        ["tests", len(config.get("tests") or [])],
        ["response_rows", row_count],
        ["exported_at", now],
    ]

    rows: list[tuple[bool, list[Any]]] = [(True, ["Batch"])]
    rows += [(False, values) for values in batch_fields]
    rows += [(False, []), (True, ["Models"]), (True, RUN_MODEL_COLUMNS)]
    for evaluation in evaluations:
        fields = _evaluation_fields(evaluation)
        progress = _progress(counts.get(evaluation.eval_id, {}))
        values = [
            evaluation.eval_id,
            evaluation.model_id,
            fields["model_name"],
            fields["runtime_model_name"],
            fields["model_digest"],
            fields["model_quantization"],
            fields["model_parameter_size"],
            fields["ollama_version"],
            fields["supports_thinking"],
            fields["evaluation_status"],
            evaluation.queued_at,
            evaluation.started_at,
            evaluation.finished_at,
            evaluation_duration(evaluation, now),
            progress["total"],
            progress["done"],
            progress["errors"],
            evaluation.cancel_requested,
            evaluation.error_message,
        ]
        rows.append((False, values))

    rows += [(False, []), (True, ["Tests"]), (True, RUN_TEST_COLUMNS)]
    for entry in config.get("tests") or []:
        test = context.tests.get(entry.get("test_id")) or {}
        params = entry.get("params") or {}
        item_ids = entry.get("item_ids") or []
        values = [
            entry.get("test_id"),
            entry.get("key"),
            entry.get("version"),
            entry.get("name"),
            test.get("dimension_key"),
            test.get("dimension_name"),
            entry.get("scorer"),
            entry.get("solver"),
            len(item_ids),
            *(params.get(key) for key in RUN_PARAM_KEYS),
            params,
            item_ids,
        ]
        rows.append((False, values))
    return rows


def _log_rows(db: Session, batch_id: str) -> Iterator[list[Any]]:
    Log = models.EvaluationLog
    statement = (
        select(
            Log.log_id,
            Log.created_at,
            Log.level,
            Log.event,
            Log.eval_id,
            Log.exec_id,
            Log.message,
            Log.data,
        )
        .where(Log.batch_id == batch_id)
        .order_by(Log.log_id)
        .execution_options(yield_per=STREAM_BATCH_ROWS)
    )
    for row in db.execute(statement):
        yield list(row)


def write_xlsx(db: Session, context: ExportContext, path: str) -> None:
    """Write the three-sheet workbook (Responses, Run, Logs) to ``path``."""
    workbook = Workbook(write_only=True)
    responses = workbook.create_sheet("Responses")
    run = workbook.create_sheet("Run")
    logs = workbook.create_sheet("Logs")

    responses.freeze_panes = "A2"
    responses.append(_xlsx_header(responses, context.columns))
    row_count = 0
    for row in iter_rows(db, context):
        responses.append(_xlsx_row(responses, (row[column] for column in context.columns)))
        row_count += 1

    run.column_dimensions["A"].width = 22
    for is_heading, values in _run_sheet_rows(db, context, row_count):
        run.append(_xlsx_header(run, values) if is_heading else _xlsx_row(run, values))

    logs.freeze_panes = "A2"
    logs.append(_xlsx_header(logs, LOG_COLUMNS))
    for values in _log_rows(db, context.batch_id):
        logs.append(_xlsx_row(logs, values))

    workbook.save(path)


# --------------------------------------------------------------------------- endpoint


def export_filename(evaluation: models.Evaluation, extension: str) -> str:
    """``aistress_<batch-name-or-id>_<YYYYMMDD>.<ext>`` (ASCII only, creation date)."""
    name = unicodedata.normalize("NFKD", evaluation.name or "")
    name = name.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", name).strip("-")[:60].strip("-")
    created = _as_utc(evaluation.timestamp or evaluation.queued_at) or datetime.now(
        timezone.utc
    )
    return f"aistress_{slug or evaluation.batch_id}_{created:%Y%m%d}.{extension}"


def _remove_file(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


@router.get("/api/evaluations/{batch_id}/export")
def export_evaluation(
    batch_id: str,
    export_format: ExportFormat = Query(default="jsonl", alias="format"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    context = _load_context(db, user, batch_id)
    filename = export_filename(context.evaluations[0], export_format)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}

    if export_format == "xlsx":
        handle, path = tempfile.mkstemp(prefix="aistress-export-", suffix=".xlsx")
        os.close(handle)
        try:
            write_xlsx(db, context, path)
        except BaseException:
            _remove_file(path)
            raise
        return FileResponse(
            path,
            media_type=MEDIA_TYPES["xlsx"],
            headers=headers,
            background=BackgroundTask(_remove_file, path),
        )

    rows = iter_rows(db, context)
    body = jsonl_chunks(rows) if export_format == "jsonl" else csv_chunks(context.columns, rows)
    return StreamingResponse(body, media_type=MEDIA_TYPES[export_format], headers=headers)
