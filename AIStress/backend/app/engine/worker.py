"""Evaluation worker: takes queued evaluations from the database and runs them.

The database is the queue. Only one worker runs at a time (PostgreSQL advisory
lock ``727274``). Units of work pass ids, never ORM objects, and no session is
open while Ollama is being called. After a crash the worker resets executions
that were in progress and resumes the evaluation that was running.
"""

from __future__ import annotations

import logging
import os
import random
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app import models
from app.engine.runner import (
    REASONING_TOKEN_ALLOWANCE,
    chat_options,
    log_event,
    record_thinking_support,
    resolve_think,
    run_execution,
    thinking_unsupported,
    utcnow,
)
from app.engine.timing import call_timeout

__all__ = [
    "LOCK_KEY",
    "WorkerState",
    "heartbeat",
    "main",
    "process_evaluation",
    "recover",
    "run_once",
]

logger = logging.getLogger(__name__)

LOCK_KEY = 727274
WORKER_ID = "main"
HEARTBEAT_SECONDS = 10
IDLE_SLEEP_SECONDS = 2
ERROR_SLEEP_SECONDS = 5
MAX_ATTEMPTS = 3
#: Attempts for rate-limit / overload answers (HTTP 429 or 503).
MAX_RATE_LIMITED_ATTEMPTS = 5
#: Longest wait honoured from a ``Retry-After`` header, in seconds.
MAX_RETRY_AFTER_SECONDS = 60.0
#: Executions in a row that fail (after their retries) before the model is
#: considered unavailable and the evaluation is aborted.
MAX_CONSECUTIVE_TRANSIENT = 5
WARMUP_MESSAGES = [{"role": "user", "content": "Hello"}]

Status = models.ExecutionStatus
EvalStatus = models.EvaluationStatus
SessionFactory = Callable[[], Session]


@dataclass
class WorkerState:
    worker_id: str = WORKER_ID
    pid: int = field(default_factory=os.getpid)
    started_at: datetime | None = None
    last_heartbeat: datetime | None = None
    last_eval_id: int | None = None


class RateLimitedClient:
    """Wraps an Ollama client and enforces a minimum interval between chat calls."""

    def __init__(
        self,
        client: Any,
        interval_ms: int,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._interval = max(0, int(interval_ms or 0)) / 1000.0
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None

    def chat(self, *args: Any, **kwargs: Any) -> Any:
        if self._interval and self._last is not None:
            wait = self._interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        try:
            return self._client.chat(*args, **kwargs)
        finally:
            self._last = self._clock()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


# --------------------------------------------------------------------------- helpers


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def heartbeat(
    session_factory: SessionFactory,
    state: WorkerState,
    current_eval_id: int | None,
    *,
    now: Callable[[], datetime] = utcnow,
    force: bool = False,
) -> None:
    """Upsert ``worker_status`` at most every ``HEARTBEAT_SECONDS``."""
    moment = now()
    if (
        not force
        and state.last_heartbeat is not None
        and current_eval_id == state.last_eval_id
        and moment - state.last_heartbeat < timedelta(seconds=HEARTBEAT_SECONDS)
    ):
        return
    if state.started_at is None:
        state.started_at = moment
    with session_factory() as db:
        row = db.get(models.WorkerStatus, state.worker_id)
        if row is None:
            row = models.WorkerStatus(worker_id=state.worker_id)
            db.add(row)
        row.pid = state.pid
        row.started_at = state.started_at
        row.heartbeat_at = moment
        row.current_eval_id = current_eval_id
        db.commit()
    state.last_heartbeat = moment
    state.last_eval_id = current_eval_id


def recover(session_factory: SessionFactory, *, now: Callable[[], datetime] = utcnow) -> int:
    """Put executions left in progress by a dead worker back to PENDIENTE."""
    with session_factory() as db:
        rows = db.execute(
            select(models.Execution.eval_id, models.Evaluation.batch_id)
            .join(models.Evaluation, models.Evaluation.eval_id == models.Execution.eval_id)
            .where(models.Execution.status == Status.EN_EJECUCION)
        ).all()
        if not rows:
            return 0
        per_eval: dict[int, tuple[str, int]] = {}
        for eval_id, batch_id in rows:
            count = per_eval.get(eval_id, (batch_id, 0))[1]
            per_eval[eval_id] = (batch_id, count + 1)
        db.execute(
            update(models.Execution)
            .where(models.Execution.status == Status.EN_EJECUCION)
            .values(status=Status.PENDIENTE)
        )
        for eval_id, (batch_id, count) in per_eval.items():
            log_event(
                db,
                batch_id=batch_id,
                eval_id=eval_id,
                level="WARNING",
                event="WORKER_RECOVERED",
                message=f"{count} interrupted execution(s) were queued again.",
                data={"executions": count},
                created_at=now(),
            )
        db.commit()
    return len(rows)


def _claim_evaluation(
    session_factory: SessionFactory, now: Callable[[], datetime]
) -> int | None:
    with session_factory() as db:
        evaluation = db.scalar(
            select(models.Evaluation)
            .where(models.Evaluation.status == EvalStatus.EN_EJECUCION)
            .order_by(models.Evaluation.started_at, models.Evaluation.eval_id)
            .limit(1)
        )
        if evaluation is not None:
            return evaluation.eval_id
        evaluation = db.scalar(
            select(models.Evaluation)
            .where(models.Evaluation.status == EvalStatus.EN_COLA)
            .order_by(models.Evaluation.queued_at, models.Evaluation.eval_id)
            .limit(1)
        )
        if evaluation is None:
            return None
        evaluation.status = EvalStatus.EN_EJECUCION
        evaluation.started_at = now()
        eval_id = evaluation.eval_id
        log_event(
            db,
            batch_id=evaluation.batch_id,
            eval_id=eval_id,
            event="RUN_STARTED",
            message="The evaluation started.",
            created_at=now(),
        )
        db.commit()
        return eval_id


@dataclass
class _EvalInfo:
    eval_id: int
    batch_id: str
    model_id: int
    model_name: str
    runtime_model_name: str | None
    base_url: str | None
    quantization: str | None
    parameter_size: str | None
    model_snapshot: dict[str, Any]
    config_snapshot: dict[str, Any]


def _load_eval(session_factory: SessionFactory, eval_id: int) -> _EvalInfo:
    with session_factory() as db:
        evaluation = db.get(models.Evaluation, eval_id)
        model = db.get(models.AIModel, evaluation.model_id)
        return _EvalInfo(
            eval_id=eval_id,
            batch_id=evaluation.batch_id,
            model_id=model.model_id,
            model_name=model.name,
            runtime_model_name=model.runtime_model_name,
            base_url=model.ollama_base_url,
            quantization=model.quantization,
            parameter_size=model.parameter_size,
            model_snapshot=dict(evaluation.model_snapshot or {}),
            config_snapshot=dict(evaluation.config_snapshot or {}),
        )


def _find_digest(tags: list[dict[str, Any]], name: str) -> str | None:
    candidates = {name} if ":" in name else {name, f"{name}:latest"}
    for tag in tags:
        if tag.get("name") in candidates or tag.get("model") in candidates:
            digest = tag.get("digest")
            return digest if isinstance(digest, str) else None
    return None


def _take_snapshot(
    session_factory: SessionFactory,
    client: Any,
    info: _EvalInfo,
    now: Callable[[], datetime],
) -> dict[str, Any]:
    name, base_url = info.runtime_model_name, info.base_url
    errors: list[str] = []
    ollama_version = digest = None
    # None = unknown (``show`` failed): calls then try ``think`` and fall back.
    supports_thinking: bool | None = None
    try:
        ollama_version = client.version(base_url=base_url)
    except Exception as exc:  # noqa: BLE001 - the snapshot is best effort
        errors.append(f"version: {exc}")
    try:
        digest = _find_digest(client.list_tags(base_url=base_url), name)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"tags: {exc}")
    try:
        capabilities = client.show(name, base_url=base_url).get("capabilities") or []
        supports_thinking = "thinking" in capabilities
    except Exception as exc:  # noqa: BLE001
        errors.append(f"show: {exc}")
    snapshot: dict[str, Any] = {
        "name": info.model_name,
        "runtime_model_name": name,
        "base_url": base_url,
        "digest": digest,
        "quantization": info.quantization,
        "parameter_size": info.parameter_size,
        "ollama_version": ollama_version,
        "supports_thinking": supports_thinking,
    }
    if errors:
        snapshot["errors"] = errors
    with session_factory() as db:
        evaluation = db.get(models.Evaluation, info.eval_id)
        evaluation.model_snapshot = snapshot
        log_event(
            db,
            batch_id=info.batch_id,
            eval_id=info.eval_id,
            level="WARNING" if errors else "INFO",
            event="MODEL_SNAPSHOT",
            message=(
                f"Model {name}"
                + (f" ({digest[:19]})" if digest else "")
                + (f", Ollama {ollama_version}" if ollama_version else "")
                + (
                    f", thinking supported (each call gets {REASONING_TOKEN_ALLOWANCE} extra "
                    "output tokens so the answer fits after the reasoning)."
                    if supports_thinking
                    else ", thinking support unknown."
                    if supports_thinking is None
                    else "."
                )
            ),
            data=snapshot,
            created_at=now(),
        )
        db.commit()
    return snapshot


def _model_missing(exc: BaseException) -> bool:
    """Ollama answered that the model does not exist (HTTP 404)."""
    if getattr(exc, "kind", None) != "PERMANENT":
        return False
    text = str(exc).casefold()
    return getattr(exc, "status", None) == 404 or ("model" in text and "not found" in text)


def _model_unusable(exc: BaseException) -> bool:
    """Ollama cannot load the model at all (e.g. not enough memory)."""
    if getattr(exc, "kind", None) != "PERMANENT":
        return False
    return "requires more system memory" in str(exc).casefold()


def _max_attempts(exc: BaseException) -> int:
    return MAX_RATE_LIMITED_ATTEMPTS if getattr(exc, "rate_limited", False) else MAX_ATTEMPTS


def _retry_delay(exc: BaseException, attempts: int, rand: Callable[[], float]) -> float:
    """Exponential backoff with jitter, at least the server's ``Retry-After`` (capped)."""
    delay = 2 ** attempts * 2 + rand()
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, (int, float)) and not isinstance(retry_after, bool):
        delay = max(delay, min(MAX_RETRY_AFTER_SECONDS, float(retry_after)))
    return delay


def _warm_up(
    session_factory: SessionFactory,
    client: Any,
    info: _EvalInfo,
    supports_thinking: bool | None,
    params: dict[str, Any],
    now: Callable[[], datetime],
) -> str:
    """Load the model with the options of the first execution.

    Uses the same ``num_ctx`` (and other options) as the first real call so
    Ollama does not reload the model for it. Returns ``"loaded"``,
    ``"failed"`` (executions retry and classify) or ``"missing"`` (the model
    does not exist in Ollama).
    """
    options = {**chat_options(params), "num_predict": 1}
    think = resolve_think(supports_thinking, False)
    timeout = call_timeout(1, True, False)
    started = time.perf_counter()

    def call(think_value: bool | None) -> None:
        client.chat(
            info.runtime_model_name,
            WARMUP_MESSAGES,
            base_url=info.base_url,
            options=options,
            think=think_value,
            timeout=timeout,
        )

    try:
        try:
            call(think)
        except Exception as exc:  # noqa: BLE001 - classified below
            if supports_thinking is not None or think is None or not thinking_unsupported(exc):
                raise
            record_thinking_support(session_factory, info.eval_id, False)
            info.model_snapshot = {**info.model_snapshot, "supports_thinking": False}
            call(None)
    except Exception as exc:  # noqa: BLE001 - executions will retry and classify
        if _model_missing(exc):
            return "missing"
        if _model_unusable(exc):
            info.model_snapshot = {**info.model_snapshot, "load_error": str(exc)}
            return "unusable"
        with session_factory() as db:
            log_event(
                db,
                batch_id=info.batch_id,
                eval_id=info.eval_id,
                level="WARNING",
                event="EXEC_ERROR",
                message=f"The model could not be loaded: {exc}",
                data={"error_kind": getattr(exc, "kind", "INTERNAL")},
                created_at=now(),
            )
            db.commit()
        return "failed"
    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
    with session_factory() as db:
        log_event(
            db,
            batch_id=info.batch_id,
            eval_id=info.eval_id,
            event="MODEL_LOADED",
            message=f"Model {info.runtime_model_name} loaded in {elapsed_ms / 1000:.1f} s.",
            data={"load_ms": elapsed_ms, "num_ctx": options.get("num_ctx")},
            created_at=now(),
        )
        db.commit()
    return "loaded"


def _ordered_pending(
    session_factory: SessionFactory, info: _EvalInfo
) -> list[tuple[int, dict[str, Any]]]:
    """Pending executions in run order, with their parameters."""
    test_order = {
        entry.get("test_id"): index
        for index, entry in enumerate(info.config_snapshot.get("tests") or [])
    }
    with session_factory() as db:
        rows = db.execute(
            select(
                models.Execution.exec_id,
                models.Execution.test_id,
                models.TestItem.position,
                models.Execution.repeat_index,
                models.Execution.parameters,
            )
            .outerjoin(models.TestItem, models.TestItem.item_id == models.Execution.item_id)
            .where(
                models.Execution.eval_id == info.eval_id,
                models.Execution.status == Status.PENDIENTE,
            )
        ).all()
    rows.sort(
        key=lambda row: (
            test_order.get(row.test_id, len(test_order)),
            row.position if row.position is not None else 0,
            row.repeat_index,
            row.exec_id,
        )
    )
    return [(row.exec_id, dict(row.parameters or {})) for row in rows]


def _cancel_requested(session_factory: SessionFactory, eval_id: int) -> bool:
    with session_factory() as db:
        return bool(
            db.scalar(
                select(models.Evaluation.cancel_requested).where(
                    models.Evaluation.eval_id == eval_id
                )
            )
        )


def _claim_execution(
    session_factory: SessionFactory, exec_id: int, now: Callable[[], datetime]
) -> int | None:
    """PENDIENTE → EN_EJECUCION; returns the new attempt count or None."""
    with session_factory() as db:
        result = db.execute(
            update(models.Execution)
            .where(
                models.Execution.exec_id == exec_id,
                models.Execution.status == Status.PENDIENTE,
            )
            .values(
                status=Status.EN_EJECUCION,
                attempts=models.Execution.attempts + 1,
                started_at=now(),
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return None
        db.commit()
        return db.scalar(
            select(models.Execution.attempts).where(models.Execution.exec_id == exec_id)
        )


def _set_execution(
    session_factory: SessionFactory,
    info: _EvalInfo,
    exec_id: int,
    *,
    status: models.ExecutionStatus,
    error_kind: str,
    error_message: str,
    event: str,
    level: str,
    log_message: str,
    data: dict[str, Any],
    now: Callable[[], datetime],
) -> None:
    with session_factory() as db:
        values: dict[str, Any] = {
            "status": status,
            "error_kind": error_kind,
            "error_message": error_message[:2000],
        }
        if status == Status.ERROR:
            values["finished_at"] = now()
        db.execute(
            update(models.Execution).where(models.Execution.exec_id == exec_id).values(**values)
        )
        log_event(
            db,
            batch_id=info.batch_id,
            eval_id=info.eval_id,
            exec_id=exec_id,
            level=level,
            event=event,
            message=log_message,
            data=data,
            created_at=now(),
        )
        db.commit()


def _skip_pending(session_factory: SessionFactory, eval_id: int) -> int:
    with session_factory() as db:
        result = db.execute(
            update(models.Execution)
            .where(
                models.Execution.eval_id == eval_id,
                models.Execution.status.in_([Status.PENDIENTE, Status.EN_EJECUCION]),
            )
            .values(status=Status.OMITIDA)
        )
        db.commit()
        return result.rowcount or 0


def _error_kind(exc: BaseException) -> str:
    kind = getattr(exc, "kind", None)
    return kind if kind in {"TRANSIENT", "PERMANENT", "TIMEOUT"} else "INTERNAL"


def _is_transient(exc: BaseException) -> bool:
    return _error_kind(exc) in {"TRANSIENT", "TIMEOUT"}


def _finalize(
    session_factory: SessionFactory,
    client: Any,
    info: _EvalInfo,
    *,
    unavailable_reason: str | None,
    now: Callable[[], datetime],
) -> None:
    if info.runtime_model_name and info.base_url:
        try:
            client.unload(info.runtime_model_name, base_url=info.base_url)
        except Exception:  # noqa: BLE001 - unloading is best effort
            logger.info("Could not unload %s; ignoring.", info.runtime_model_name)

    with session_factory() as db:
        evaluation = db.get(models.Evaluation, info.eval_id)
        cancelled = bool(evaluation.cancel_requested)
        skipped_on_cancel = 0
        if cancelled:
            skipped_on_cancel = (
                db.execute(
                    update(models.Execution)
                    .where(
                        models.Execution.eval_id == info.eval_id,
                        models.Execution.status.in_([Status.PENDIENTE, Status.EN_EJECUCION]),
                    )
                    .values(status=Status.OMITIDA)
                ).rowcount
                or 0
            )
        counts = {status: 0 for status in Status}
        for status, count in db.execute(_status_counts_statement(info.eval_id)).all():
            counts[Status(status)] = count

        done = counts[Status.TERMINADA]
        errors = counts[Status.ERROR]
        skipped = counts[Status.OMITIDA]
        parts = []
        if unavailable_reason:
            parts.append(unavailable_reason)
        if errors:
            parts.append(f"{errors} execution(s) failed.")
        if skipped:
            parts.append(f"{skipped} execution(s) were skipped.")

        if cancelled:
            evaluation.status = EvalStatus.CANCELADA
            event, message, level = "RUN_CANCELLED", "The evaluation was cancelled.", "WARNING"
        elif done == 0 and (errors or skipped):
            evaluation.status = EvalStatus.FALLIDA
            event, message, level = "RUN_FINISHED", "The evaluation failed.", "ERROR"
        else:
            evaluation.status = EvalStatus.TERMINADA
            event, message, level = (
                "RUN_FINISHED",
                "The evaluation finished.",
                "WARNING" if (errors or skipped) else "INFO",
            )
        evaluation.finished_at = now()
        evaluation.error_message = " ".join(parts) or None
        log_event(
            db,
            batch_id=info.batch_id,
            eval_id=info.eval_id,
            level=level,
            event=event,
            message=message + (f" {evaluation.error_message}" if parts else ""),
            data={
                "done": done,
                "errors": errors,
                "skipped": skipped,
                "skipped_on_cancel": skipped_on_cancel,
            },
            created_at=now(),
        )
        db.commit()

    _run_analysis(session_factory, info.eval_id)


def _run_analysis(session_factory: SessionFactory, eval_id: int) -> None:
    """Analyze the evaluation once it is terminal (contract §10).

    Runs after the final commit, with its own short sessions, and never raises:
    an analysis problem is logged (ANALYSIS_FAILED) but can never change the
    evaluation status or stop the worker. Set ``AISTRESS_ANALYSIS_ON_FINISH=0``
    to skip it (the analyses can be computed later with
    ``python -m app.analysis.service --backfill``).
    """
    if os.getenv("AISTRESS_ANALYSIS_ON_FINISH", "1").strip().lower() in {"0", "false", "no"}:
        return
    try:
        from app.analysis.service import analyze_after_run  # noqa: PLC0415 - heavy import

        analyze_after_run(session_factory, eval_id)
    except Exception:  # noqa: BLE001 - never break the worker
        logger.exception("The analysis of evaluation %s could not run.", eval_id)


def _status_counts_statement(eval_id: int):
    return (
        select(models.Execution.status, func.count())
        .where(models.Execution.eval_id == eval_id)
        .group_by(models.Execution.status)
    )


def _abort_unavailable(
    session_factory: SessionFactory,
    info: _EvalInfo,
    message: str,
    last_error: str,
    now: Callable[[], datetime],
) -> None:
    """Skip every remaining execution and log one MODEL_UNAVAILABLE event."""
    skipped = _skip_pending(session_factory, info.eval_id)
    with session_factory() as db:
        log_event(
            db,
            batch_id=info.batch_id,
            eval_id=info.eval_id,
            level="ERROR",
            event="MODEL_UNAVAILABLE",
            message=f"{message} {skipped} remaining execution(s) were skipped.",
            data={"skipped": skipped, "last_error": last_error},
            created_at=now(),
        )
        db.commit()


def process_evaluation(
    session_factory: SessionFactory,
    client: Any,
    eval_id: int,
    *,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = utcnow,
    state: WorkerState | None = None,
    rand: Callable[[], float] = random.random,
) -> None:
    state = state or WorkerState()
    info = _load_eval(session_factory, eval_id)

    # Executions left in progress by a previous run of this worker go back to the queue.
    with session_factory() as db:
        db.execute(
            update(models.Execution)
            .where(
                models.Execution.eval_id == eval_id,
                models.Execution.status == Status.EN_EJECUCION,
            )
            .values(status=Status.PENDIENTE)
        )
        db.commit()

    if not info.runtime_model_name or not info.base_url:
        _skip_pending(session_factory, eval_id)
        with session_factory() as db:
            log_event(
                db,
                batch_id=info.batch_id,
                eval_id=eval_id,
                level="ERROR",
                event="MODEL_UNAVAILABLE",
                message="The model has no Ollama name or URL.",
                created_at=now(),
            )
            db.commit()
        _finalize(session_factory, client, info, unavailable_reason=None, now=now)
        return

    rate_limit_ms = int(info.config_snapshot.get("rate_limit_ms") or 0)
    if rate_limit_ms > 0:
        client = RateLimitedClient(client, rate_limit_ms, sleep=sleep)

    # A snapshot with errors (e.g. ``show`` failed) is taken again on resume so
    # an unknown thinking capability gets a second chance.
    snapshot = info.model_snapshot
    if not snapshot or snapshot.get("errors"):
        snapshot = _take_snapshot(session_factory, client, info, now)
        info.model_snapshot = snapshot
    supports_thinking = snapshot.get("supports_thinking")
    if not isinstance(supports_thinking, bool):
        supports_thinking = None

    pending = _ordered_pending(session_factory, info)
    missing_message = (
        f"The model {info.runtime_model_name} is not installed in Ollama at {info.base_url}."
    )
    loaded = False
    loaded_ctx: Any = None
    if pending and not _cancel_requested(session_factory, eval_id):
        warm_params = pending[0][1]
        warm = _warm_up(session_factory, client, info, supports_thinking, warm_params, now)
        if warm == "missing":
            _abort_unavailable(
                session_factory, info, missing_message, "HTTP 404: model not found", now
            )
            _finalize(session_factory, client, info, unavailable_reason=missing_message, now=now)
            return
        if warm == "unusable":
            load_error = str(info.model_snapshot.get("load_error") or "")
            reason = f"Ollama could not load the model {info.runtime_model_name}: {load_error}"
            _abort_unavailable(session_factory, info, reason, load_error, now)
            _finalize(session_factory, client, info, unavailable_reason=reason, now=now)
            return
        loaded = warm == "loaded"
        loaded_ctx = warm_params.get("num_ctx")

    consecutive_failed = 0
    unavailable_reason: str | None = None
    for exec_id, params in pending:
        stop = False
        num_ctx = params.get("num_ctx")
        while True:
            heartbeat(session_factory, state, eval_id, now=now)
            if _cancel_requested(session_factory, eval_id):
                stop = True
                break
            attempts = _claim_execution(session_factory, exec_id, now)
            if attempts is None:
                break
            # A different context size makes Ollama reload the model.
            first_call = not loaded or num_ctx != loaded_ctx
            try:
                run_execution(
                    session_factory, client, exec_id,
                    first_call=first_call, attempt=attempts, now=now,
                )
            except Exception as exc:  # noqa: BLE001 - classified below
                kind = _error_kind(exc)
                message = str(exc) or type(exc).__name__
                if kind == "INTERNAL":
                    logger.exception("Execution %s failed with an internal error.", exec_id)
                    message = (
                        f"Internal error in AIStress while running this item "
                        f"({type(exc).__name__}: {message})."
                    )
                if _is_transient(exc) and attempts < _max_attempts(exc):
                    delay = _retry_delay(exc, attempts, rand)
                    sleep(delay)
                    _set_execution(
                        session_factory, info, exec_id,
                        status=Status.PENDIENTE, error_kind=kind, error_message=message,
                        event="RETRY", level="WARNING",
                        log_message=f"Attempt {attempts} failed ({message}); retrying.",
                        data={"attempts": attempts, "error_kind": kind, "delay_s": round(delay, 2)},
                        now=now,
                    )
                    continue
                _set_execution(
                    session_factory, info, exec_id,
                    status=Status.ERROR, error_kind=kind, error_message=message,
                    event="EXEC_ERROR", level="ERROR",
                    log_message=f"Execution failed: {message}",
                    data={"attempts": attempts, "error_kind": kind},
                    now=now,
                )
                if _model_missing(exc):
                    _abort_unavailable(session_factory, info, missing_message, message, now)
                    unavailable_reason = missing_message
                    stop = True
                elif _model_unusable(exc):
                    reason = f"Ollama could not load the model {info.runtime_model_name}: {message}"
                    _abort_unavailable(session_factory, info, reason, message, now)
                    unavailable_reason = reason
                    stop = True
                else:
                    # Count failed executions, not attempts: one slow item that
                    # times out three times must not abort the whole run, but
                    # five failing items in a row (Ollama down, the same
                    # rejection every time) stop it instead of grinding on.
                    consecutive_failed += 1
                    if consecutive_failed >= MAX_CONSECUTIVE_TRANSIENT:
                        _abort_unavailable(
                            session_factory, info,
                            f"The model failed {consecutive_failed} executions in a row;",
                            message, now,
                        )
                        unavailable_reason = (
                            f"The model stopped responding after {MAX_CONSECUTIVE_TRANSIENT} "
                            f"consecutive failures. Last error: {message}"
                        )
                        stop = True
                break
            else:
                consecutive_failed = 0
                loaded = True
                loaded_ctx = num_ctx
                break
        if stop:
            break

    _finalize(session_factory, client, info, unavailable_reason=unavailable_reason, now=now)


def run_once(
    session_factory: SessionFactory,
    client: Any,
    *,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = utcnow,
    state: WorkerState | None = None,
    rand: Callable[[], float] = random.random,
) -> bool:
    """Heartbeat, then claim and process one evaluation. Returns False when idle."""
    state = state or WorkerState()
    heartbeat(session_factory, state, None, now=now)
    eval_id = _claim_evaluation(session_factory, now)
    if eval_id is None:
        return False
    heartbeat(session_factory, state, eval_id, now=now, force=True)
    try:
        process_evaluation(
            session_factory, client, eval_id, sleep=sleep, now=now, state=state, rand=rand
        )
    finally:
        try:
            heartbeat(session_factory, state, None, now=now, force=True)
        except Exception:  # noqa: BLE001 - the main loop logs database errors
            logger.debug("Heartbeat after evaluation %s failed.", eval_id)
    return True


def _heartbeat_loop(
    session_factory: SessionFactory, state: WorkerState, stop: threading.Event
) -> None:
    """Keep the heartbeat fresh while a long model call blocks the main loop."""
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            heartbeat(session_factory, state, state.last_eval_id, force=True)
        except Exception:  # noqa: BLE001 - the next beat retries
            logger.warning("Could not write the worker heartbeat.", exc_info=True)


def main() -> int:
    from app import ollama
    from app.database import SessionLocal, engine

    lock_connection = None
    if engine.dialect.name == "postgresql":
        lock_connection = engine.connect()
        acquired = lock_connection.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_KEY}
        ).scalar()
        lock_connection.commit()
        if not acquired:
            logger.error("Another worker is already running.")
            lock_connection.close()
            return 1

    state = WorkerState(worker_id=WORKER_ID)
    logger.info(
        "Evaluation worker started on %s (pid %s).", socket.gethostname(), state.pid
    )
    stop_heartbeat = threading.Event()
    threading.Thread(
        target=_heartbeat_loop,
        args=(SessionLocal, state, stop_heartbeat),
        name="worker-heartbeat",
        daemon=True,
    ).start()
    recovered = False
    try:
        while True:
            try:
                if not recovered:
                    count = recover(SessionLocal)
                    recovered = True
                    if count:
                        logger.info("Recovered %s interrupted execution(s).", count)
                if not run_once(SessionLocal, ollama, state=state):
                    time.sleep(IDLE_SLEEP_SECONDS)
            except Exception:  # noqa: BLE001 - keep the worker alive
                logger.exception("Worker loop failed; retrying in %s s.", ERROR_SLEEP_SECONDS)
                time.sleep(ERROR_SLEEP_SECONDS)
    except KeyboardInterrupt:
        logger.info("Evaluation worker stopped.")
        return 0
    finally:
        stop_heartbeat.set()
        if lock_connection is not None:
            lock_connection.close()
