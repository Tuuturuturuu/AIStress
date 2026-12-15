"""Evaluation batches: preview, queue, follow, cancel and delete runs.

A batch is one or more evaluations (one per model) created together and
sharing ``batch_id``. Executions are created here; the worker
(``python -m app.worker``) runs them.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session, selectinload

from app import models
from app import ollama as ollama_client
from app.database import get_db
from app.deps import get_current_user
from app.engine import estimates
from app.engine.params import resolve_params
from app.engine.prompts import last_user_text, render_messages
from app.engine.runner import item_payload, log_event, repeat_params
from app.engine.sampling import select_items
from app.engine.solvers import SOLVER_CALLS

router = APIRouter(tags=["evaluations"])

MAX_MODELS = 4
MAX_TESTS = 60
MAX_EXECUTIONS = 5000
PER_RUN_PARAMS_REJECTED = (
    "Per-run parameters are not supported; test defaults are set by an administrator."
)
WORKER_ALIVE_SECONDS = 30
NOT_FOUND = "Evaluation was not found."

EvalStatus = models.EvaluationStatus
ExecStatus = models.ExecutionStatus


# --------------------------------------------------------------------------- schemas


class EvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    mode: Literal["quick", "full"] = "quick"
    model_ids: list[int] = Field(min_length=1, max_length=MAX_MODELS)
    test_ids: list[int] = Field(min_length=1, max_length=MAX_TESTS)
    # DEC-23: generation parameters come only from the test (test.json) and the
    # admin's overrides. The field is kept out of the schema solely so that a
    # client still sending it gets a clear 422 (see ``build_plan``).
    params: SkipJsonSchema[Any] = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("model_ids", "test_ids")
    @classmethod
    def unique_ids(cls, value: list[int]) -> list[int]:
        return list(dict.fromkeys(value))


class PreviewModelOut(BaseModel):
    model_id: int
    name: str
    runtime_model_name: str | None
    available: bool | None
    supports_thinking: bool | None
    warnings: list[str]


class PreviewTestOut(BaseModel):
    test_id: int
    key: str
    name: str
    items_selected: int
    # Times each selected item runs (seed, seed+1, ...); calls_per_model includes it.
    repetitions: int = 1
    calls_per_model: int
    estimated_seconds_per_model: float
    # Likely range around the estimate (average over the selected models).
    estimated_seconds_low: float | None = None
    estimated_seconds_high: float | None = None


class PreviewOut(BaseModel):
    mode: str
    models: list[PreviewModelOut]
    tests: list[PreviewTestOut]
    total_calls: int
    estimated_seconds: float
    # Likely range around ``estimated_seconds`` (all models, run one after another).
    estimated_seconds_low: float | None = None
    estimated_seconds_high: float | None = None
    warnings: list[str]
    # False when no worker heartbeat in the last 30 s: the run will wait in the queue.
    worker_alive: bool = False


class CreatedEvaluationOut(BaseModel):
    eval_id: int
    model_id: int


class BatchCreatedOut(BaseModel):
    batch_id: str
    evaluations: list[CreatedEvaluationOut]
    total_executions: int


class ProgressOut(BaseModel):
    total: int
    done: int
    errors: int
    pending: int


class BatchModelOut(BaseModel):
    eval_id: int
    model_id: int
    model_name: str
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float | None = None
    is_synthetic: bool = False
    #: none | PENDIENTE | EN_CALCULO | TERMINADO | ERROR | stale (contract §21.3)
    analysis_status: str = "none"


class BatchTestOut(BaseModel):
    test_id: int
    key: str
    name: str


class BatchSummaryOut(BaseModel):
    batch_id: str
    name: str | None
    mode: str
    created_at: datetime | None
    status: str
    models: list[BatchModelOut]
    tests: list[BatchTestOut]
    progress: ProgressOut
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float | None = None
    is_synthetic: bool = False
    #: aggregate of the models' analysis_status (contract §21.3)
    analysis_status: str = "none"


class EvaluationDetailOut(BaseModel):
    eval_id: int
    model_id: int
    model_name: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    duration_seconds: float | None = None
    error_message: str | None
    model_snapshot: dict[str, Any]
    progress: ProgressOut
    is_synthetic: bool = False
    #: none | PENDIENTE | EN_CALCULO | TERMINADO | ERROR | stale (contract §11)
    analysis_status: str = "none"


class CountOut(BaseModel):
    eval_id: int
    test_id: int
    test_key: str
    CORRECTA: int = 0
    INCORRECTA: int = 0
    ABSTENCION: int = 0
    FORMATO_INVALIDO: int = 0
    ERROR: int = 0
    OMITIDA: int = 0
    total: int = 0


class BatchDetailOut(BatchSummaryOut):
    evaluations: list[EvaluationDetailOut]
    counts: list[CountOut]
    config_snapshot: dict[str, Any]
    worker_alive: bool


class ExecutionOut(BaseModel):
    exec_id: int
    eval_id: int
    model_name: str
    test_id: int
    test_key: str
    item_external_id: str | None
    status: str
    prompt: str
    messages: list[Any]
    response_text: str | None
    thinking_text: str | None
    latency_ms: int | None
    attempts: int
    error_kind: str | None
    error_message: str | None
    outcome: str | None
    score: float | None
    parsed_answer: str | None
    details: Any | None


class ExecutionPageOut(BaseModel):
    total: int
    items: list[ExecutionOut]


class LogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    log_id: int
    created_at: datetime | None
    level: str
    event: str
    message: str
    eval_id: int | None
    data: dict[str, Any]


class WorkerHealthOut(BaseModel):
    alive: bool
    heartbeat_at: datetime | None
    current_eval_id: int | None


# --------------------------------------------------------------------------- planning


@dataclass
class TestPlan:
    test: models.TestCase
    params: dict[str, Any]
    items: list[models.TestItem]
    repetitions: int
    calls_per_execution: int
    seconds_per_call: float

    @property
    def executions_per_model(self) -> int:
        return len(self.items) * self.repetitions

    @property
    def calls_per_model(self) -> int:
        return self.executions_per_model * self.calls_per_execution


@dataclass
class Plan:
    mode: str
    models: list[models.AIModel]
    tests: list[TestPlan]
    warnings: list[str] = field(default_factory=list)

    @property
    def total_executions(self) -> int:
        return sum(plan.executions_per_model for plan in self.tests) * len(self.models)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _status_value(value: Any) -> str:
    return getattr(value, "value", value)


def _load_models(db: Session, user: models.User, model_ids: list[int]) -> list[models.AIModel]:
    from app.main import model_visibility_filter  # lazy: app.main imports this router

    visible = {
        model.model_id: model
        for model in db.scalars(
            select(models.AIModel).where(
                models.AIModel.model_id.in_(model_ids),
                models.AIModel.is_active.is_(True),
                model_visibility_filter(user),
            )
        )
    }
    selected = []
    for model_id in model_ids:
        model = visible.get(model_id)
        if model is None:
            raise HTTPException(status_code=404, detail="Model was not found.")
        if model.runtime != "OLLAMA" or not model.runtime_model_name or not model.ollama_base_url:
            raise HTTPException(status_code=422, detail="Only Ollama models can be evaluated.")
        selected.append(model)
    return selected


def _load_tests(db: Session, test_ids: list[int]) -> list[models.TestCase]:
    tests = {
        test.test_id: test
        for test in db.scalars(
            select(models.TestCase)
            .join(models.Dimension, models.Dimension.dimension_id == models.TestCase.dimension_id)
            .options(selectinload(models.TestCase.items), selectinload(models.TestCase.dimension))
            .where(
                models.TestCase.test_id.in_(test_ids),
                models.TestCase.is_active.is_(True),
                models.TestCase.is_current.is_(True),
                models.Dimension.is_active.is_(True),
            )
        )
    }
    if any(test_id not in tests for test_id in test_ids):
        raise HTTPException(status_code=404, detail="Test was not found.")
    return sorted(
        tests.values(),
        key=lambda test: (
            test.dimension.sort_order if test.dimension else 0,
            test.key,
        ),
    )


# --------------------------------------------------------------------------- comparison rules
#
# DEC-04: models compared together (one batch) must share the same quantization.
# DEC-05: the main comparison uses models without reasoning. A reasoning ("thinking")
# model is only evaluated alone, as its own batch, for the separate reasoning study.

# Stored capability names that mean the model can think. Registration normalizes
# Ollama's "thinking" capability to "reasoning" (see app.main.ollama_metadata).
REASONING_CAPABILITIES = frozenset({"reasoning", "thinking"})


@dataclass
class ModelTraits:
    quantization: str | None
    supports_thinking: bool | None


class ShowCache:
    """``ollama.show()`` results per model, fetched at most once per request."""

    def __init__(self) -> None:
        self._details: dict[tuple[str | None, str | None], dict[str, Any] | None] = {}

    @staticmethod
    def _key(model: models.AIModel) -> tuple[str | None, str | None]:
        return (model.ollama_base_url, model.runtime_model_name)

    def mark_unavailable(self, model: models.AIModel) -> None:
        self._details[self._key(model)] = None

    def get(self, model: models.AIModel) -> dict[str, Any] | None:
        key = self._key(model)
        if key not in self._details:
            try:
                details = ollama_client.show(
                    model.runtime_model_name, base_url=model.ollama_base_url
                )
            except Exception:  # noqa: BLE001 - missing details are handled as unknown
                details = None
            self._details[key] = details if isinstance(details, dict) else None
        return self._details[key]


def model_traits(model: models.AIModel, shows: ShowCache) -> ModelTraits:
    """Quantization and thinking support, from stored data first, else ``ollama.show()``."""
    quantization = (model.quantization or "").strip() or None
    capabilities = {
        value.strip().lower() for value in (model.capabilities or []) if isinstance(value, str)
    }
    supports_thinking: bool | None = None
    if capabilities & REASONING_CAPABILITIES:
        supports_thinking = True
    elif capabilities:
        supports_thinking = False
    if quantization is None or supports_thinking is None:
        details = shows.get(model)
        if details is not None:
            if quantization is None:
                inner = details.get("details")
                level = inner.get("quantization_level") if isinstance(inner, dict) else None
                quantization = (level.strip() or None) if isinstance(level, str) else None
            if supports_thinking is None:
                live = details.get("capabilities")
                supports_thinking = isinstance(live, list) and "thinking" in live
    return ModelTraits(quantization=quantization, supports_thinking=supports_thinking)


def _join_names(names: list[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return f"{', '.join(names[:-1])}, and {names[-1]}"


def comparison_problems(
    selected: list[models.AIModel], traits: dict[int, ModelTraits]
) -> list[str]:
    """Why these models cannot be evaluated together in one batch (empty when they can)."""
    if len(selected) < 2:
        return []
    reasoning = [m.name for m in selected if traits[m.model_id].supports_thinking]
    if reasoning:
        one = len(reasoning) == 1
        return [
            f"{_join_names(reasoning)} {'is a reasoning model' if one else 'are reasoning models'}"
            " and cannot be compared with other models. Reasoning models are evaluated alone, "
            f"not as part of comparisons: run {'it' if one else 'each one'} in a separate "
            "evaluation."
        ]
    problems = []
    unchecked = [m.name for m in selected if traits[m.model_id].supports_thinking is None]
    if unchecked:
        one = len(unchecked) == 1
        problems.append(
            f"Could not check whether {_join_names(unchecked)} "
            f"{'is a reasoning model' if one else 'are reasoning models'} because Ollama did "
            "not respond. Reasoning models are evaluated alone; try again when Ollama is "
            f"running, or evaluate {'it' if one else 'them'} separately."
        )
    unknown = [m.name for m in selected if traits[m.model_id].quantization is None]
    if unknown:
        one = len(unknown) == 1
        problems.append(
            f"The quantization of {_join_names(unknown)} is unknown, so "
            f"{'it' if one else 'they'} cannot be compared with other models. Models compared "
            "together must use the same quantization; evaluate "
            f"{'it' if one else 'them'} separately."
        )
    else:
        levels = {traits[m.model_id].quantization.upper() for m in selected}
        if len(levels) > 1:
            listing = ", ".join(f"{m.name} ({traits[m.model_id].quantization})" for m in selected)
            problems.append(
                "Models compared together must use the same quantization. "
                f"The selected models use different levels: {listing}."
            )
    return problems


def enforce_comparison_rules(
    selected: list[models.AIModel], traits: dict[int, ModelTraits]
) -> None:
    problems = comparison_problems(selected, traits)
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))


def build_plan(db: Session, user: models.User, payload: EvaluationRequest) -> Plan:
    # DEC-23: per-test defaults are edited only by the admin; a run cannot override them.
    if "params" in payload.model_fields_set:
        raise HTTPException(status_code=422, detail=PER_RUN_PARAMS_REJECTED)
    selected_models = _load_models(db, user, payload.model_ids)
    tests = _load_tests(db, payload.test_ids)
    plan = Plan(mode=payload.mode, models=selected_models, tests=[])
    for test in tests:
        definition = test.definition or {}
        try:
            params = resolve_params(definition.get("default_params"), test.param_overrides)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"{test.key}: {exc}") from exc
        wanted = definition.get("quick_items" if payload.mode == "quick" else "full_items")
        wanted = int(wanted or len(test.items))
        sampling = definition.get("sampling") or {}
        item_dicts = [
            {"external_id": item.external_id, "metadata": item.meta or {}} for item in test.items
        ]
        selected_ids = set(
            select_items(
                item_dicts,
                wanted,
                stratify_by=list(sampling.get("stratify_by") or []),
                group_by=sampling.get("group_by"),
                seed=int(params.get("seed", 42)),
            )
        )
        items = [item for item in test.items if item.external_id in selected_ids]
        estimate = definition.get("estimated_seconds_per_call")
        plan.tests.append(
            TestPlan(
                test=test,
                params=params,
                items=items,
                repetitions=int(params.get("repetitions", 1)),
                calls_per_execution=SOLVER_CALLS.get(definition.get("solver") or "generate", 1),
                seconds_per_call=(
                    float(estimate) if estimate else estimates.DEFAULT_SECONDS_PER_CALL
                ),
            )
        )
        if not items:
            plan.warnings.append(f"Test {test.key} has no items to run.")
        if definition.get("status") == "draft":
            plan.warnings.append(
                f"Test {test.key} is a draft: its items are still awaiting review."
            )
    if plan.total_executions > MAX_EXECUTIONS:
        plan.warnings.append(
            f"This evaluation has {plan.total_executions} executions; "
            f"the limit is {MAX_EXECUTIONS}."
        )
    return plan


def worker_status(db: Session) -> tuple[bool, models.WorkerStatus | None]:
    row = db.scalar(
        select(models.WorkerStatus)
        .where(models.WorkerStatus.heartbeat_at.is_not(None))
        .order_by(models.WorkerStatus.heartbeat_at.desc())
        .limit(1)
    )
    if row is None:
        return False, None
    heartbeat_at = _as_utc(row.heartbeat_at)
    alive = utcnow() - heartbeat_at <= timedelta(seconds=WORKER_ALIVE_SECONDS)
    return alive, row


# --------------------------------------------------------------------------- batch summaries


def _batch_evaluations(db: Session, user: models.User, batch_id: str) -> list[models.Evaluation]:
    evaluations = list(
        db.scalars(
            select(models.Evaluation)
            .options(selectinload(models.Evaluation.model))
            .where(
                models.Evaluation.batch_id == batch_id,
                models.Evaluation.user_id == user.user_id,
                models.Evaluation.is_active.is_(True),
            )
            .order_by(models.Evaluation.eval_id)
        )
    )
    if not evaluations:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return evaluations


def _status_counts(db: Session, eval_ids: list[int]) -> dict[int, dict[str, int]]:
    counts: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    if not eval_ids:
        return counts
    for eval_id, status, count in db.execute(
        select(models.Execution.eval_id, models.Execution.status, func.count())
        .where(models.Execution.eval_id.in_(eval_ids))
        .group_by(models.Execution.eval_id, models.Execution.status)
    ).all():
        counts[eval_id][_status_value(status)] += count
    return counts


def _progress(status_counts: dict[str, int]) -> dict[str, int]:
    done = status_counts.get(ExecStatus.TERMINADA.value, 0)
    errors = status_counts.get(ExecStatus.ERROR.value, 0) + status_counts.get(
        ExecStatus.OMITIDA.value, 0
    )
    pending = status_counts.get(ExecStatus.PENDIENTE.value, 0) + status_counts.get(
        ExecStatus.EN_EJECUCION.value, 0
    )
    return {"total": done + errors + pending, "done": done, "errors": errors, "pending": pending}


def batch_status(statuses: list[str]) -> str:
    running = EvalStatus.EN_EJECUCION.value
    queued = EvalStatus.EN_COLA.value
    if not statuses:
        return EvalStatus.TERMINADA.value
    if all(status == queued for status in statuses):
        return queued
    if any(status in (running, queued) for status in statuses):
        return running
    if any(status == EvalStatus.CANCELADA.value for status in statuses):
        return EvalStatus.CANCELADA.value
    if all(status == EvalStatus.FALLIDA.value for status in statuses):
        return EvalStatus.FALLIDA.value
    return EvalStatus.TERMINADA.value


ACTIVE_STATUSES = (EvalStatus.EN_COLA.value, EvalStatus.EN_EJECUCION.value)


def _elapsed(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round(max(0.0, (_as_utc(end) - _as_utc(start)).total_seconds()), 3)


def evaluation_duration(evaluation: models.Evaluation, now: datetime) -> float | None:
    """Seconds the worker spent on one evaluation.

    Running: from ``started_at`` until ``now``. Finished, failed or cancelled: from
    ``started_at`` to ``finished_at``. ``None`` while queued, or when it never started
    (e.g. cancelled while still in the queue).
    """
    status = _status_value(evaluation.status)
    if status == EvalStatus.EN_COLA.value:
        return None
    if status == EvalStatus.EN_EJECUCION.value:
        return _elapsed(evaluation.started_at, now)
    return _elapsed(evaluation.started_at, evaluation.finished_at)


def batch_timing(
    evaluations: list[models.Evaluation], now: datetime
) -> tuple[datetime | None, datetime | None, float | None]:
    """Wall clock of a batch: first ``started_at`` to the last ``finished_at``.

    Only evaluations that actually started count. While any evaluation is queued or
    running the batch has no ``finished_at`` and its duration runs until ``now``.
    """
    started = [e for e in evaluations if e.started_at is not None]
    if not started:
        return None, None, None
    start = min(_as_utc(e.started_at) for e in started)
    if any(_status_value(e.status) in ACTIVE_STATUSES for e in evaluations):
        return start, None, _elapsed(start, now)
    finishes = [_as_utc(e.finished_at) for e in started if e.finished_at is not None]
    if not finishes:
        return start, None, None
    end = max(finishes)
    return start, end, _elapsed(start, end)


def _summary(
    evaluations: list[models.Evaluation],
    counts: dict[int, dict[str, int]],
    now: datetime | None = None,
    analysis: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Batch summary. ``analysis`` maps eval_id → analysis status (see
    ``_analysis_statuses``); missing ids are ``none``."""
    from app.analysis.views import aggregate_status  # noqa: PLC0415 - heavy, lazy

    now = now or utcnow()
    analysis = analysis or {}
    first = evaluations[0]
    started_at, finished_at, duration = batch_timing(evaluations, now)
    totals: dict[str, int] = defaultdict(int)
    for evaluation in evaluations:
        for status, count in counts.get(evaluation.eval_id, {}).items():
            totals[status] += count
    tests = [
        {"test_id": entry.get("test_id"), "key": entry.get("key"), "name": entry.get("name")}
        for entry in (first.config_snapshot or {}).get("tests") or []
    ]
    return {
        "batch_id": first.batch_id,
        "name": first.name,
        "mode": first.mode,
        "created_at": first.timestamp or first.queued_at,
        "status": batch_status([_status_value(e.status) for e in evaluations]),
        "models": [
            {
                "eval_id": e.eval_id,
                "model_id": e.model_id,
                "model_name": e.model.name if e.model else "",
                "status": _status_value(e.status),
                "started_at": e.started_at,
                "finished_at": e.finished_at,
                "duration_seconds": evaluation_duration(e, now),
                "is_synthetic": e.is_synthetic,
                "analysis_status": analysis.get(e.eval_id, "none"),
            }
            for e in evaluations
        ],
        "tests": tests,
        "progress": _progress(totals),
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_seconds": duration,
        "is_synthetic": all(e.is_synthetic for e in evaluations),
        "analysis_status": aggregate_status(
            [analysis.get(e.eval_id, "none") for e in evaluations]
        ),
    }


def _analysis_statuses(db: Session, eval_ids: list[int]) -> dict[int, str]:
    """Analysis status of many evaluations in one query, for the batch list.

    Cheaper than ``_analysis_status``: ``stale`` here only means "computed with
    another suite version" (the result-change check needs one hash per run and
    is left to the batch detail)."""
    if not eval_ids:
        return {}
    from app.analysis.version import SUITE_VERSION  # noqa: PLC0415

    try:
        rows = db.execute(
            select(models.Analysis.eval_id, models.Analysis.status,
                   models.Analysis.suite_version)
            .where(models.Analysis.eval_id.in_(eval_ids), models.Analysis.is_current.is_(True))
        ).all()
    except Exception:  # noqa: BLE001 - the list must load even without 009 tables
        db.rollback()
        return {}
    out = {}
    for eval_id, status, suite_version in rows:
        status = _status_value(status)
        out[eval_id] = "stale" if status == "TERMINADO" and suite_version != SUITE_VERSION \
            else status
    return out


def _analysis_status(db: Session, evaluation: models.Evaluation) -> str:
    """Analysis state of one evaluation for the batch page (contract §11)."""
    from app.analysis import service as analysis_service  # noqa: PLC0415 - heavy, lazy

    try:
        row = analysis_service.current_analysis(db, evaluation.eval_id)
        if row is None:
            return "none"
        status = _status_value(row.status)
        if status == "TERMINADO" and analysis_service.is_stale(db, row):
            return "stale"
        return status
    except Exception:  # noqa: BLE001 - the batch page must load even without 009 tables
        db.rollback()
        return "none"


def _batch_summary(db: Session, evaluations: list[models.Evaluation]) -> dict[str, Any]:
    eval_ids = [e.eval_id for e in evaluations]
    counts = _status_counts(db, eval_ids)
    return _summary(evaluations, counts, analysis=_analysis_statuses(db, eval_ids))


# --------------------------------------------------------------------------- endpoints


@router.post("/api/evaluations/preview", response_model=PreviewOut)
def preview_evaluation(
    payload: EvaluationRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    plan = build_plan(db, user, payload)
    warnings = list(plan.warnings)

    tags_by_url: dict[str, set[str] | None] = {}
    shows = ShowCache()
    traits: dict[int, ModelTraits] = {}
    model_entries = []
    for model in plan.models:
        model_warnings: list[str] = []
        base_url = model.ollama_base_url
        if base_url not in tags_by_url:
            try:
                tags = ollama_client.list_tags(base_url=base_url)
                names: set[str] | None = set()
                for tag in tags:
                    for key in ("name", "model"):
                        if isinstance(tag.get(key), str):
                            names.add(tag[key])
            except Exception:  # noqa: BLE001 - availability is informative only
                names = None
            tags_by_url[base_url] = names
        names = tags_by_url[base_url]
        available: bool | None
        if names is None:
            available = None
            shows.mark_unavailable(model)
            model_warnings.append(f"Ollama is not reachable at {base_url}.")
        else:
            runtime_name = model.runtime_model_name
            candidates = {runtime_name} if ":" in runtime_name else {
                runtime_name,
                f"{runtime_name}:latest",
            }
            available = bool(candidates & names)
            if not available:
                shows.mark_unavailable(model)
                model_warnings.append(
                    f"The model {runtime_name} is not installed in Ollama at {base_url}."
                )
        traits[model.model_id] = model_traits(model, shows)
        supports_thinking = traits[model.model_id].supports_thinking
        if supports_thinking is False and any(p.params.get("think") for p in plan.tests):
            model_warnings.append(
                "This model does not support thinking; the think parameter will be ignored."
            )
        model_entries.append(
            {
                "model_id": model.model_id,
                "name": model.name,
                "runtime_model_name": model.runtime_model_name,
                "available": available,
                "supports_thinking": supports_thinking,
                "warnings": model_warnings,
            }
        )

    enforce_comparison_rules(plan.models, traits)

    # Measured median per execution when the model has run before, else the
    # catalog estimate scaled by model size (see app.engine.estimates).
    thinking_by_model = {entry["model_id"]: entry["supports_thinking"] for entry in model_entries}
    speeds = estimates.load_model_speeds(
        db,
        [m.model_id for m in plan.models],
        SOLVER_CALLS,
        thinking_model_ids=[key for key, value in thinking_by_model.items() if value],
    )
    billions_by_model = {
        m.model_id: estimates.parse_parameter_billions(m.parameter_size, m.runtime_model_name)
        for m in plan.models
    }
    load_seconds = sum(
        estimates.model_load_seconds(billions_by_model[m.model_id])
        for m in plan.models
        if m.model_id not in speeds
    )
    total = [load_seconds, load_seconds, load_seconds]  # central, low, high
    test_entries = []
    for test_plan in plan.tests:
        cost = estimates.PlannedTest(
            test_id=test_plan.test.test_id,
            executions=test_plan.executions_per_model,
            calls_per_execution=test_plan.calls_per_execution,
            catalog_seconds_per_call=test_plan.seconds_per_call,
        )
        per_model = [0.0, 0.0, 0.0]  # central, low, high summed over the models
        for m in plan.models:
            central, low, high, _basis = estimates.estimate_test_seconds(
                cost,
                speed=speeds.get(m.model_id),
                billions=billions_by_model[m.model_id],
                supports_thinking=thinking_by_model.get(m.model_id),
            )
            for index, value in enumerate((central, low, high)):
                per_model[index] += value
                total[index] += value
        model_count = len(plan.models)
        test_entries.append(
            {
                "test_id": test_plan.test.test_id,
                "key": test_plan.test.key,
                "name": test_plan.test.name,
                "items_selected": len(test_plan.items),
                "repetitions": test_plan.repetitions,
                "calls_per_model": test_plan.calls_per_model,
                "estimated_seconds_per_model": round(per_model[0] / model_count, 1),
                "estimated_seconds_low": round(per_model[1] / model_count, 1),
                "estimated_seconds_high": round(per_model[2] / model_count, 1),
            }
        )

    # Shown by the UI as its own notice (with the commands to start the worker),
    # so it is reported as a flag rather than as one more warning.
    alive, _ = worker_status(db)
    return {
        "mode": plan.mode,
        "worker_alive": alive,
        "models": model_entries,
        "tests": test_entries,
        "total_calls": sum(p.calls_per_model for p in plan.tests) * len(plan.models),
        "estimated_seconds": round(total[0], 1),
        "estimated_seconds_low": round(total[1], 1),
        "estimated_seconds_high": round(total[2], 1),
        "warnings": warnings,
    }


@router.post("/api/evaluations", response_model=BatchCreatedOut, status_code=201)
def create_evaluation(
    payload: EvaluationRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    plan = build_plan(db, user, payload)
    if len(plan.models) > 1:
        shows = ShowCache()
        enforce_comparison_rules(
            plan.models, {m.model_id: model_traits(m, shows) for m in plan.models}
        )
    total = plan.total_executions
    if total > MAX_EXECUTIONS:
        raise HTTPException(
            status_code=422,
            detail=f"An evaluation can have at most {MAX_EXECUTIONS} executions.",
        )
    if total == 0:
        raise HTTPException(status_code=422, detail="The selected tests have no items to run.")

    now = utcnow()
    batch_id = str(uuid.uuid4())
    config_snapshot = {
        "tests": [
            {
                "test_id": p.test.test_id,
                "key": p.test.key,
                "version": p.test.version,
                "name": p.test.name,
                "params": p.params,
                "item_ids": [item.item_id for item in p.items],
                "scorer": (p.test.definition or {}).get("scorer"),
                "solver": (p.test.definition or {}).get("solver") or "generate",
            }
            for p in plan.tests
        ],
        "mode": plan.mode,
        "rate_limit_ms": 0,
    }

    # Messages are the same for every model and repetition: render them once.
    rendered: list[tuple[TestPlan, models.TestItem, list[dict[str, Any]], str]] = []
    for test_plan in plan.tests:
        definition = test_plan.test.definition or {}
        for item in test_plan.items:
            messages = render_messages(
                definition, item_payload(item), seed=int(test_plan.params.get("seed", 42))
            )
            rendered.append((test_plan, item, messages, last_user_text(messages)))

    evaluations = []
    for model in plan.models:
        evaluation = models.Evaluation(
            model_id=model.model_id,
            user_id=user.user_id,
            batch_id=batch_id,
            name=payload.name,
            mode=plan.mode,
            timestamp=now,
            status=EvalStatus.EN_COLA,
            config_snapshot=config_snapshot,
            model_snapshot={},
            queued_at=now,
        )
        db.add(evaluation)
        evaluations.append(evaluation)
    db.flush()

    rows = [
        {
            "eval_id": evaluation.eval_id,
            "test_id": test_plan.test.test_id,
            "item_id": item.item_id,
            "repeat_index": repeat_index,
            "variant": "none",
            "prompt": prompt,
            "messages": messages,
            "parameters": repeat_params(test_plan.params, repeat_index),
            "status": ExecStatus.PENDIENTE,
            "metrics": {},
            "attempts": 0,
            "timestamp": now,
        }
        for evaluation in evaluations
        for test_plan, item, messages, prompt in rendered
        for repeat_index in range(test_plan.repetitions)
    ]
    db.execute(insert(models.Execution), rows)
    log_event(
        db,
        batch_id=batch_id,
        event="BATCH_QUEUED",
        message=(
            f"{len(evaluations)} model(s) × {len(plan.tests)} test(s) queued "
            f"({len(rows)} executions, {plan.mode} mode)."
        ),
        data={
            "model_ids": [m.model_id for m in plan.models],
            "test_ids": [p.test.test_id for p in plan.tests],
            "total_executions": len(rows),
            "mode": plan.mode,
        },
    )
    db.commit()
    return {
        "batch_id": batch_id,
        "evaluations": [
            {"eval_id": evaluation.eval_id, "model_id": evaluation.model_id}
            for evaluation in evaluations
        ],
        "total_executions": len(rows),
    }


@router.get("/api/evaluations", response_model=list[BatchSummaryOut])
def list_evaluations(
    active: bool = Query(
        default=False,
        description="Only batches with at least one queued or running evaluation.",
    ),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    conditions = [
        models.Evaluation.user_id == user.user_id,
        models.Evaluation.is_active.is_(True),
    ]
    if active:
        # Keep every evaluation of an active batch (finished siblings included) so the
        # batch status and progress match the unfiltered list.
        active_batches = select(models.Evaluation.batch_id).where(
            *conditions,
            models.Evaluation.status.in_((EvalStatus.EN_COLA, EvalStatus.EN_EJECUCION)),
        )
        conditions.append(models.Evaluation.batch_id.in_(active_batches))
    evaluations = list(
        db.scalars(
            select(models.Evaluation)
            .options(selectinload(models.Evaluation.model))
            .where(*conditions)
            .order_by(models.Evaluation.eval_id)
        )
    )
    counts = _status_counts(db, [e.eval_id for e in evaluations])
    batches: dict[str, list[models.Evaluation]] = defaultdict(list)
    for evaluation in evaluations:
        batches[evaluation.batch_id].append(evaluation)
    now = utcnow()
    analysis = _analysis_statuses(db, [e.eval_id for e in evaluations])
    summaries = [_summary(group, counts, now, analysis) for group in batches.values()]
    summaries.sort(
        key=lambda summary: (
            _as_utc(summary["created_at"]) or datetime.min.replace(tzinfo=timezone.utc),
            summary["models"][0]["eval_id"],
        ),
        reverse=True,
    )
    return summaries


@router.get("/api/evaluations/{batch_id}", response_model=BatchDetailOut)
def read_evaluation(
    batch_id: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    evaluations = _batch_evaluations(db, user, batch_id)
    eval_ids = [e.eval_id for e in evaluations]
    status_counts = _status_counts(db, eval_ids)
    now = utcnow()
    analysis = {e.eval_id: _analysis_status(db, e) for e in evaluations}
    summary = _summary(evaluations, status_counts, now, analysis)

    test_keys = {
        entry.get("test_id"): entry.get("key")
        for entry in (evaluations[0].config_snapshot or {}).get("tests") or []
    }
    cells: dict[tuple[int, int], dict[str, int]] = {}

    def cell(eval_id: int, test_id: int) -> dict[str, int]:
        return cells.setdefault((eval_id, test_id), defaultdict(int))

    for eval_id, test_id, status, count in db.execute(
        select(
            models.Execution.eval_id,
            models.Execution.test_id,
            models.Execution.status,
            func.count(),
        )
        .where(models.Execution.eval_id.in_(eval_ids))
        .group_by(models.Execution.eval_id, models.Execution.test_id, models.Execution.status)
    ).all():
        entry = cell(eval_id, test_id)
        entry["total"] += count
        status = _status_value(status)
        if status in (ExecStatus.ERROR.value, ExecStatus.OMITIDA.value):
            entry[status] += count

    for eval_id, test_id, outcome, count in db.execute(
        select(
            models.Execution.eval_id,
            models.Execution.test_id,
            models.Result.outcome,
            func.count(),
        )
        .join(models.Result, models.Result.exec_id == models.Execution.exec_id)
        .where(
            models.Execution.eval_id.in_(eval_ids),
            models.Execution.status == ExecStatus.TERMINADA,
            models.Result.outcome.is_not(None),
        )
        .group_by(models.Execution.eval_id, models.Execution.test_id, models.Result.outcome)
    ).all():
        cell(eval_id, test_id)[_status_value(outcome)] += count

    test_order = {test_id: index for index, test_id in enumerate(test_keys)}
    missing_keys = [test_id for (_, test_id) in cells if test_id not in test_keys]
    if missing_keys:
        for test in db.scalars(
            select(models.TestCase).where(models.TestCase.test_id.in_(missing_keys))
        ):
            test_keys[test.test_id] = test.key
    counts = [
        {"eval_id": eval_id, "test_id": test_id, "test_key": test_keys.get(test_id) or "", **values}
        for (eval_id, test_id), values in sorted(
            cells.items(),
            key=lambda pair: (pair[0][0], test_order.get(pair[0][1], len(test_order)), pair[0][1]),
        )
    ]

    alive, _ = worker_status(db)
    return {
        **summary,
        "evaluations": [
            {
                "eval_id": e.eval_id,
                "model_id": e.model_id,
                "model_name": e.model.name if e.model else "",
                "status": _status_value(e.status),
                "started_at": e.started_at,
                "finished_at": e.finished_at,
                "duration_seconds": evaluation_duration(e, now),
                "error_message": e.error_message,
                "model_snapshot": e.model_snapshot or {},
                "progress": _progress(status_counts.get(e.eval_id, {})),
                "is_synthetic": e.is_synthetic,
                "analysis_status": analysis[e.eval_id],
            }
            for e in evaluations
        ],
        "counts": counts,
        "config_snapshot": evaluations[0].config_snapshot or {},
        "worker_alive": alive,
    }


@router.get("/api/evaluations/{batch_id}/executions", response_model=ExecutionPageOut)
def list_executions(
    batch_id: str,
    eval_id: int | None = None,
    test_id: int | None = None,
    status: ExecStatus | None = None,
    outcome: models.ResultOutcome | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    evaluations = _batch_evaluations(db, user, batch_id)
    eval_ids = [e.eval_id for e in evaluations]
    model_names = {e.eval_id: e.model.name if e.model else "" for e in evaluations}

    conditions = [models.Execution.eval_id.in_(eval_ids)]
    if eval_id is not None:
        conditions.append(models.Execution.eval_id == eval_id)
    if test_id is not None:
        conditions.append(models.Execution.test_id == test_id)
    if status is not None:
        conditions.append(models.Execution.status == status)
    if outcome is not None:
        conditions.append(models.Result.outcome == outcome)

    base = (
        select(models.Execution, models.Result, models.TestCase.key, models.TestItem.external_id)
        .join(models.TestCase, models.TestCase.test_id == models.Execution.test_id)
        .outerjoin(models.TestItem, models.TestItem.item_id == models.Execution.item_id)
        .outerjoin(models.Result, models.Result.exec_id == models.Execution.exec_id)
        .where(*conditions)
    )
    total = db.scalar(
        select(func.count())
        .select_from(models.Execution)
        .outerjoin(models.Result, models.Result.exec_id == models.Execution.exec_id)
        .where(*conditions)
    )
    rows = db.execute(
        base.order_by(models.Execution.eval_id, models.Execution.exec_id)
        .offset(offset)
        .limit(limit)
    ).all()
    items = []
    for execution, result, test_key, external_id in rows:
        items.append(
            {
                "exec_id": execution.exec_id,
                "eval_id": execution.eval_id,
                "model_name": model_names.get(execution.eval_id, ""),
                "test_id": execution.test_id,
                "test_key": test_key,
                "item_external_id": external_id,
                "status": _status_value(execution.status),
                "prompt": execution.prompt,
                "messages": execution.messages or [],
                "response_text": execution.response_text,
                "thinking_text": execution.thinking_text,
                "latency_ms": execution.latency_ms,
                "attempts": execution.attempts,
                "error_kind": execution.error_kind,
                "error_message": execution.error_message,
                "outcome": _status_value(result.outcome) if result and result.outcome else None,
                "score": result.score if result else None,
                "parsed_answer": result.parsed_answer if result else None,
                "details": result.response_data if result else None,
            }
        )
    return {"total": total or 0, "items": items}


@router.get("/api/evaluations/{batch_id}/logs", response_model=list[LogOut])
def list_evaluation_logs(
    batch_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> list[models.EvaluationLog]:
    _batch_evaluations(db, user, batch_id)
    return list(
        db.scalars(
            select(models.EvaluationLog)
            .where(models.EvaluationLog.batch_id == batch_id)
            .order_by(models.EvaluationLog.log_id.desc())
            .limit(limit)
        )
    )


@router.post("/api/evaluations/{batch_id}/cancel", response_model=BatchSummaryOut)
def cancel_evaluation(
    batch_id: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    evaluations = _batch_evaluations(db, user, batch_id)
    now = utcnow()
    cancelled_now, requested = [], []
    for evaluation in evaluations:
        if evaluation.status == EvalStatus.EN_COLA:
            evaluation.status = EvalStatus.CANCELADA
            evaluation.cancel_requested = True
            evaluation.finished_at = now
            db.execute(
                update(models.Execution)
                .where(
                    models.Execution.eval_id == evaluation.eval_id,
                    models.Execution.status == ExecStatus.PENDIENTE,
                )
                .values(status=ExecStatus.OMITIDA)
            )
            cancelled_now.append(evaluation.eval_id)
        elif evaluation.status == EvalStatus.EN_EJECUCION and not evaluation.cancel_requested:
            evaluation.cancel_requested = True
            requested.append(evaluation.eval_id)
    if cancelled_now or requested:
        log_event(
            db,
            batch_id=batch_id,
            level="WARNING",
            event="CANCEL_REQUESTED",
            message="Cancellation was requested.",
            data={"cancelled": cancelled_now, "stopping": requested},
        )
    db.commit()
    for evaluation in evaluations:
        db.refresh(evaluation)
    return _batch_summary(db, evaluations)


@router.delete("/api/evaluations/{batch_id}", status_code=204)
def delete_evaluation(
    batch_id: str,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
) -> Response:
    evaluations = _batch_evaluations(db, user, batch_id)
    if any(e.status in (EvalStatus.EN_COLA, EvalStatus.EN_EJECUCION) for e in evaluations):
        raise HTTPException(status_code=409, detail="Stop the evaluation before deleting it.")
    for evaluation in evaluations:
        evaluation.is_active = False
    db.commit()
    return Response(status_code=204)


@router.get("/api/worker/health", response_model=WorkerHealthOut, tags=["worker"])
def read_worker_health(
    db: Session = Depends(get_db),
    _: models.User = Depends(get_current_user),
) -> dict[str, Any]:
    alive, row = worker_status(db)
    return {
        "alive": alive,
        "heartbeat_at": row.heartbeat_at if row else None,
        "current_eval_id": row.current_eval_id if row else None,
    }
