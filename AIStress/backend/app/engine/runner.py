"""Run one execution: load it, call the solver, store the response and scores.

No database session or transaction is open while the model is being called:
everything needed is read in a short session, the session is closed, the
solver runs, and a new session stores the outcome. Ollama errors propagate to
the caller (the worker decides about retries).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app import models
from app.engine.scorers import SCORERS
from app.engine.scorers_extra import EXTRA_SCORERS
from app.engine.solvers import SolverOutput, get_solver
from app.engine.timing import call_timeout

__all__ = [
    "ALL_SCORERS",
    "ExecutionContext",
    "chat_options",
    "item_payload",
    "load_context",
    "log_event",
    "mark_truncation",
    "reasoning_allowance",
    "record_thinking_support",
    "repeat_params",
    "resolve_think",
    "run_execution",
    "score_response",
    "store_output",
    "thinking_unsupported",
    "utcnow",
]

logger = logging.getLogger(__name__)

ALL_SCORERS: dict[str, Callable[..., Any]] = {**SCORERS, **EXTRA_SCORERS}
OPTION_KEYS = ("temperature", "seed", "num_ctx", "num_predict")
#: Extra output tokens for models that can think. Ollama counts reasoning
#: tokens against ``num_predict``, and some reasoning models (e.g. the small
#: deepseek-r1 distills) keep reasoning in plain text even with ``think=false``;
#: with only the test's ``num_predict`` (16 for multiple choice) they are cut
#: off before they ever reach the answer.
REASONING_TOKEN_ALLOWANCE = 1024
MAX_NUM_PREDICT = 4096
TRUNCATED_NOTE = (
    "The response reached the num_predict token limit before an answer could be read."
)
VALID_OUTCOMES = {outcome.value for outcome in models.ResultOutcome}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def log_event(
    db: Session,
    *,
    batch_id: str,
    event: str,
    message: str,
    level: str = "INFO",
    eval_id: int | None = None,
    exec_id: int | None = None,
    data: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> None:
    """Add an ``evaluation_logs`` row to ``db`` (the caller commits)."""
    entry = models.EvaluationLog(
        batch_id=batch_id,
        eval_id=eval_id,
        exec_id=exec_id,
        level=level,
        event=event,
        message=message,
        data=data or {},
    )
    if created_at is not None:
        entry.created_at = created_at
    db.add(entry)
    log_level = {"WARNING": logging.WARNING, "ERROR": logging.ERROR}.get(level, logging.INFO)
    logger.log(log_level, "[%s] eval=%s exec=%s %s", event, eval_id, exec_id, message)


def item_payload(item: models.TestItem | None, prompt: str = "") -> dict[str, Any]:
    """Item dict in the shape scorers and ``render_messages`` expect."""
    if item is None:
        return {
            "external_id": None,
            "input": prompt,
            "choices": None,
            "target": None,
            "turns": None,
            "metadata": {},
        }
    return {
        "external_id": item.external_id,
        "input": item.input,
        "choices": item.choices,
        "target": item.target,
        "turns": item.turns,
        "metadata": item.meta or {},
    }


def chat_options(params: dict[str, Any]) -> dict[str, Any]:
    return {key: params[key] for key in OPTION_KEYS if params.get(key) is not None}


def repeat_params(params: dict[str, Any], repeat_index: int) -> dict[str, Any]:
    """Parameters of one repetition: repetition ``k`` uses ``seed + k``.

    Without this every repetition would send the same seed and get the same
    answer. The returned dict is what ``executions.parameters`` stores.
    """
    seed = params.get("seed")
    if not repeat_index or isinstance(seed, bool) or not isinstance(seed, int):
        return dict(params)
    return {**params, "seed": seed + int(repeat_index)}


def resolve_think(supports_thinking: bool | None, requested: Any) -> bool | None:
    """Value of Ollama's ``think`` field for one call.

    * ``True`` (thinking model): the requested value, so ``think=false`` really
      turns reasoning off (thinking models reason by default).
    * ``False`` (no thinking capability): ``None``, the field is not sent;
      Ollama rejects ``think`` for models that cannot think.
    * ``None`` (capability unknown, e.g. ``/api/show`` failed): the requested
      value is sent; if Ollama answers that the model does not support
      thinking, callers retry once without it (see ``thinking_unsupported``).
    """
    if supports_thinking is False:
        return None
    return bool(requested)


def reasoning_allowance(supports_thinking: bool | None, params: dict[str, Any]) -> int:
    """Tokens added to ``num_predict`` for this call (0 for non-thinking models)."""
    if supports_thinking is not True:
        return 0
    num_predict = int(params.get("num_predict") or 0)
    return max(0, min(REASONING_TOKEN_ALLOWANCE, MAX_NUM_PREDICT - num_predict))


def mark_truncation(scored: dict[str, Any], done_reason: str | None) -> dict[str, Any]:
    """Explain a FORMATO_INVALIDO caused by the token limit (``done_reason=length``)."""
    if scored.get("outcome") == "FORMATO_INVALIDO" and done_reason == "length":
        details = dict(scored.get("details") or {})
        details["truncated"] = True
        details["note"] = TRUNCATED_NOTE
        scored = {**scored, "details": details}
    return scored


def thinking_unsupported(exc: BaseException) -> bool:
    """True for Ollama's permanent error about a model that cannot think."""
    return getattr(exc, "kind", None) == "PERMANENT" and "think" in str(exc).casefold()


def record_thinking_support(
    session_factory: Callable[[], Session], eval_id: int, supports_thinking: bool
) -> None:
    """Store a capability learnt from a real call in ``evaluations.model_snapshot``."""
    with session_factory() as db:
        evaluation = db.get(models.Evaluation, eval_id)
        if evaluation is None:
            return
        snapshot = dict(evaluation.model_snapshot or {})
        snapshot["supports_thinking"] = supports_thinking
        evaluation.model_snapshot = snapshot
        db.commit()


def prompt_chars(messages: list[dict[str, Any]] | None) -> int:
    """Characters sent to the model (used to size the call timeout)."""
    total = 0
    for message in messages or []:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            total += len(content)
    return total


@dataclass
class ExecutionContext:
    exec_id: int
    eval_id: int
    batch_id: str
    messages: list[dict[str, Any]]
    params: dict[str, Any]
    definition: dict[str, Any]
    item: dict[str, Any]
    model_name: str
    base_url: str
    supports_thinking: bool | None


def load_context(db: Session, exec_id: int) -> ExecutionContext:
    execution = db.get(models.Execution, exec_id)
    if execution is None:
        raise LookupError(f"Execution {exec_id} was not found.")
    evaluation = db.get(models.Evaluation, execution.eval_id)
    model = db.get(models.AIModel, evaluation.model_id)
    test = db.get(models.TestCase, execution.test_id)
    item = db.get(models.TestItem, execution.item_id) if execution.item_id else None
    snapshot = evaluation.model_snapshot or {}
    model_name = snapshot.get("runtime_model_name") or model.runtime_model_name
    base_url = snapshot.get("base_url") or model.ollama_base_url
    if not model_name or not base_url:
        raise LookupError("The model has no Ollama name or URL.")
    return ExecutionContext(
        exec_id=execution.exec_id,
        eval_id=evaluation.eval_id,
        batch_id=evaluation.batch_id,
        messages=list(execution.messages or []),
        params=dict(execution.parameters or {}),
        definition=dict(test.definition or {}),
        item=item_payload(item, execution.prompt),
        model_name=model_name,
        base_url=base_url,
        supports_thinking=_snapshot_thinking(snapshot),
    )


def _snapshot_thinking(snapshot: dict[str, Any]) -> bool | None:
    """``supports_thinking`` from a model snapshot; ``None`` when unknown."""
    value = snapshot.get("supports_thinking")
    return value if isinstance(value, bool) else None


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def _field(result: Any, name: str) -> Any:
    if isinstance(result, dict):
        return result.get(name)
    return getattr(result, name, None)


def score_response(
    definition: dict[str, Any],
    item: dict[str, Any],
    output: SolverOutput,
) -> dict[str, Any]:
    """Run the test's scorer. Never raises: failures go to ``details.error``."""
    scorer_name = str(definition.get("scorer") or "")
    config = definition.get("scorer_config") or {}
    try:
        scorer = ALL_SCORERS.get(scorer_name)
        if scorer is None:
            raise ValueError(f"Unknown scorer: {scorer_name}.")
        result = scorer(dict(config), item, output.response_text or "", output.turn_responses)
        outcome = _field(result, "outcome")
        if outcome is not None:
            outcome = getattr(outcome, "value", outcome)
            if outcome not in VALID_OUTCOMES:
                raise ValueError(f"The scorer returned an unknown outcome: {outcome}.")
        score = _field(result, "score")
        parsed = _field(result, "parsed_answer")
        return {
            "scorer": scorer_name,
            "outcome": outcome,
            "score": float(score) if score is not None else None,
            "parsed_answer": str(parsed) if parsed is not None else None,
            "details": _json_safe(_field(result, "details") or {}),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 - a scorer bug must not lose the response
        message = f"{type(exc).__name__}: {exc}"
        return {
            "scorer": scorer_name,
            "outcome": None,
            "score": None,
            "parsed_answer": None,
            "details": {"error": message},
            "error": message,
        }


def store_output(
    db: Session,
    ctx: ExecutionContext,
    output: SolverOutput,
    scored: dict[str, Any],
    *,
    finished_at: datetime,
) -> None:
    execution = db.get(models.Execution, ctx.exec_id)
    execution.response_text = output.response_text
    execution.thinking_text = output.thinking_text
    execution.turn_responses = output.turn_responses
    execution.done_reason = (output.done_reason or None) and str(output.done_reason)[:32]
    execution.metrics = _json_safe(output.metrics or {})
    execution.latency_ms = output.latency_ms
    execution.finished_at = finished_at
    execution.status = models.ExecutionStatus.TERMINADA
    execution.error_kind = None
    execution.error_message = None

    db.execute(delete(models.Result).where(models.Result.exec_id == ctx.exec_id))
    db.add(
        models.Result(
            eval_id=ctx.eval_id,
            exec_id=ctx.exec_id,
            scorer=scored["scorer"][:48] or None,
            outcome=models.ResultOutcome(scored["outcome"]) if scored["outcome"] else None,
            score=scored["score"],
            parsed_answer=scored["parsed_answer"],
            response_data=scored["details"],
            scored_at=finished_at,
        )
    )
    if scored["error"]:
        log_event(
            db,
            batch_id=ctx.batch_id,
            eval_id=ctx.eval_id,
            exec_id=ctx.exec_id,
            level="ERROR",
            event="EXEC_ERROR",
            message=f"The response could not be scored: {scored['error']}",
            data={"scorer": scored["scorer"]},
        )


def run_execution(
    session_factory: Callable[[], Session],
    client: Any,
    exec_id: int,
    *,
    first_call: bool = False,
    attempt: int = 1,
    now: Callable[[], datetime] = utcnow,
) -> SolverOutput:
    """Run and store one claimed execution. Ollama errors propagate.

    ``attempt`` (1-based) grows the timeout on retries.
    """
    with session_factory() as db:
        ctx = load_context(db, exec_id)

    params = ctx.params
    think = resolve_think(ctx.supports_thinking, params.get("think", False))
    options = chat_options(params)
    allowance = reasoning_allowance(ctx.supports_thinking, params)
    if allowance:
        options["num_predict"] = int(params.get("num_predict") or 0) + allowance
    timeout = call_timeout(
        int(options.get("num_predict") or 0),
        first_call,
        bool(think) or bool(allowance),
        prompt_chars=prompt_chars(ctx.messages),
        attempt=attempt,
    )
    solver = get_solver(ctx.definition.get("solver"))

    def solve(think_value: bool | None) -> SolverOutput:
        return solver(
            client,
            model=ctx.model_name,
            messages=ctx.messages,
            base_url=ctx.base_url,
            options=options,
            think=think_value,
            timeout=timeout,
            definition=ctx.definition,
        )

    try:
        output = solve(think)
    except Exception as exc:
        # Capability unknown and Ollama says the model cannot think: retry once
        # without the field and remember the answer for the next executions.
        if ctx.supports_thinking is not None or think is None or not thinking_unsupported(exc):
            raise
        record_thinking_support(session_factory, ctx.eval_id, False)
        output = solve(None)
    if allowance:
        output.metrics = {
            **(output.metrics or {}),
            "num_predict_sent": options["num_predict"],
            "reasoning_allowance": allowance,
        }
    scored = mark_truncation(score_response(ctx.definition, ctx.item, output), output.done_reason)

    with session_factory() as db:
        store_output(db, ctx, output, scored, finished_at=now())
        db.commit()
    return output
