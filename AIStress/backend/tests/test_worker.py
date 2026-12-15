"""Evaluation worker: run_once with a fake Ollama client on in-memory SQLite."""

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base
from app.engine import runner
from app.engine import worker as worker_engine
from app.engine.prompts import last_user_text, render_messages
from app.engine.solvers import DEFAULT_CHALLENGE_TEXT
from app.engine.timing import call_timeout
from app.ollama import OllamaPermanentError, OllamaTimeoutError, OllamaTransientError

BASE_URL = "http://127.0.0.1:11434"
MODEL_NAME = "tiny:1b"

ExecStatus = models.ExecutionStatus
EvalStatus = models.EvaluationStatus


# --------------------------------------------------------------------------- fakes


class FakeClient:
    """Stands in for ``app.ollama``. ``script`` entries are consumed by real calls:
    a string is the answer, an exception is raised. Without a script the
    ``responder(messages)`` answers."""

    def __init__(
        self,
        *,
        responder: Callable[[list[dict]], str] | None = None,
        script: list[Any] | None = None,
        capabilities: tuple[str, ...] = ("completion",),
        on_call: Callable[[int], None] | None = None,
    ) -> None:
        self.responder = responder or (lambda messages: "A")
        self.script = list(script or [])
        self.capabilities = capabilities
        self.on_call = on_call
        self.calls: list[dict[str, Any]] = []
        self.warmups: list[dict[str, Any]] = []
        self.unloaded: list[str] = []

    def chat(self, model, messages, *, base_url, options=None, think=None,
             keep_alive="10m", timeout=120):
        call = {"model": model, "messages": messages, "base_url": base_url,
                "options": dict(options or {}), "think": think, "timeout": timeout}
        if messages == worker_engine.WARMUP_MESSAGES:
            self.warmups.append(call)
            return {"content": "H", "thinking": "", "done_reason": "length", "metrics": {}}
        self.calls.append(call)
        if self.on_call:
            self.on_call(len(self.calls))
        answer = self.script.pop(0) if self.script else self.responder(messages)
        if isinstance(answer, Exception):
            raise answer
        return {
            "content": answer,
            "thinking": "",
            "done_reason": "stop",
            "metrics": {"eval_count": 2, "total_duration": 1000},
        }

    def version(self, *, base_url, timeout=10):
        return "0.9.0"

    def list_tags(self, *, base_url, timeout=10):
        return [{"name": MODEL_NAME, "model": MODEL_NAME, "digest": "sha256:abc123"}]

    def show(self, name, *, base_url, timeout=15):
        return {"capabilities": list(self.capabilities)}

    def unload(self, model, *, base_url, timeout=30):
        self.unloaded.append(model)


class Recorder:
    def __init__(self) -> None:
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def fixed_now() -> datetime:
    return datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


# --------------------------------------------------------------------------- fixtures


@pytest.fixture
def session_factory() -> Iterator[sessionmaker]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    try:
        yield sessionmaker(bind=engine, autoflush=False)
    finally:
        engine.dispose()


MCQ_ITEMS = [
    ("q-1", "Pick red.", ["Red", "Blue"], "A"),
    ("q-2", "Pick blue.", ["Red", "Blue"], "B"),
    ("q-3", "Pick green.", ["Green", "Red"], "A"),
    ("q-4", "Pick red again.", ["Red", "Blue"], "A"),
    ("q-5", "Pick blue again.", ["Red", "Blue"], "B"),
    ("q-6", "Pick green again.", ["Green", "Red"], "A"),
    ("q-7", "Pick red once more.", ["Red", "Blue"], "A"),
]


def seed(
    factory: sessionmaker,
    *,
    solver: str = "generate",
    scorer: str = "mcq_letter",
    scorer_config: dict | None = None,
    params: dict | None = None,
    item_count: int = 3,
    rate_limit_ms: int = 0,
    status: EvalStatus = EvalStatus.EN_COLA,
    repetitions: int = 1,
) -> int:
    """Create a user, an Ollama model, one test and a queued evaluation. Returns eval_id."""
    resolved = {"temperature": 0.0, "seed": 7, "num_ctx": 2048, "num_predict": 8,
                "think": False, "repetitions": 1, **(params or {})}
    definition = {
        "key": "ALP-01", "solver": solver, "scorer": scorer,
        "scorer_config": scorer_config or {},
        "system_prompt": "Answer with the letter only.",
        "prompt_template": "Question: {input}\n{choices}\nAnswer:",
    }
    with factory() as db:
        user = models.User(name="u", email="u@example.com", password_hash="x")
        db.add(user)
        db.flush()
        model = models.AIModel(
            name="Tiny", version="1b", provider="Ollama", runtime="OLLAMA",
            runtime_model_name=MODEL_NAME, ollama_base_url=BASE_URL,
            ollama_user_id=user.user_id, quantization="Q4_K_M", parameter_size="1B",
            category=models.ModelCategory.CONVERSACIONAL,
        )
        dimension = models.Dimension(key="alpha", name="Alpha")
        db.add_all([model, dimension])
        db.flush()
        test = models.TestCase(
            dimension_id=dimension.dimension_id, key="ALP-01", name="Alpha",
            definition=definition, item_count=item_count,
        )
        db.add(test)
        db.flush()
        items = []
        for position, (external_id, text, choices, target) in enumerate(MCQ_ITEMS[:item_count]):
            item = models.TestItem(
                test_id=test.test_id, external_id=external_id, position=position,
                input=text, choices=choices, target=target,
            )
            db.add(item)
            items.append(item)
        db.flush()
        evaluation = models.Evaluation(
            model_id=model.model_id, user_id=user.user_id, batch_id="batch-1",
            mode="quick", status=status,
            timestamp=fixed_now(),
            config_snapshot={
                "tests": [{"test_id": test.test_id, "key": "ALP-01", "params": resolved,
                           "item_ids": [i.item_id for i in items]}],
                "mode": "quick", "rate_limit_ms": rate_limit_ms,
            },
        )
        db.add(evaluation)
        db.flush()
        # Insert in reverse to check the worker orders by item position and repetition.
        for item in reversed(items):
            messages = render_messages(definition, runner.item_payload(item))
            for repeat_index in reversed(range(repetitions)):
                db.add(models.Execution(
                    eval_id=evaluation.eval_id, test_id=test.test_id, item_id=item.item_id,
                    repeat_index=repeat_index, prompt=last_user_text(messages),
                    messages=messages,
                    parameters=runner.repeat_params(resolved, repeat_index),
                ))
        db.commit()
        return evaluation.eval_id


def executions(factory: sessionmaker, eval_id: int) -> list[models.Execution]:
    with factory() as db:
        rows = db.scalars(
            select(models.Execution)
            .join(models.TestItem)
            .where(models.Execution.eval_id == eval_id)
            .order_by(models.TestItem.position)
        ).all()
        db.expunge_all()
        return list(rows)


def evaluation(factory: sessionmaker, eval_id: int) -> models.Evaluation:
    with factory() as db:
        row = db.get(models.Evaluation, eval_id)
        db.expunge(row)
        return row


def events(factory: sessionmaker) -> list[str]:
    """Run events in order. The ANALYSIS_* events the worker writes after a run
    finishes are checked in ``test_analysis_service.py``."""
    with factory() as db:
        return [
            event
            for event in db.scalars(
                select(models.EvaluationLog.event).order_by(models.EvaluationLog.log_id)
            )
            if not event.startswith("ANALYSIS_")
        ]


def results(factory: sessionmaker) -> list[models.Result]:
    with factory() as db:
        rows = db.scalars(select(models.Result).order_by(models.Result.exec_id)).all()
        db.expunge_all()
        return list(rows)


def run(factory, client, **kwargs) -> bool:
    kwargs.setdefault("sleep", Recorder())
    kwargs.setdefault("now", fixed_now)
    kwargs.setdefault("rand", lambda: 0.5)
    return worker_engine.run_once(factory, client, **kwargs)


# --------------------------------------------------------------------------- tests


def test_repetitions_run_each_item_with_consecutive_seeds(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2, params={"repetitions": 3, "seed": 100},
                   repetitions=3)
    client = FakeClient()

    assert run(session_factory, client) is True

    rows = executions(session_factory, eval_id)
    assert len(rows) == 6
    assert all(row.status == ExecStatus.TERMINADA for row in rows)
    assert all(row.parameters["seed"] == 100 + row.repeat_index for row in rows)
    # One Ollama call per repetition, item by item, with seed + repeat_index.
    prompts = [row.prompt for row in rows]
    first, second = sorted(set(prompts), key=prompts.index)
    assert [(last_user_text(c["messages"]), c["options"]["seed"]) for c in client.calls] == [
        (first, 100), (first, 101), (first, 102),
        (second, 100), (second, 101), (second, 102),
    ]
    assert all("repetitions" not in c["options"] for c in client.calls)
    assert len(results(session_factory)) == 6


def test_happy_path_stores_responses_results_and_snapshot(session_factory) -> None:
    eval_id = seed(session_factory)
    client = FakeClient()

    assert run(session_factory, client) is True

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.TERMINADA] * 3
    assert all(r.response_text == "A" and r.attempts == 1 for r in rows)
    assert all(r.latency_ms is not None and r.done_reason == "stop" for r in rows)
    assert rows[0].metrics == {"eval_count": 2, "total_duration": 1000}
    # Calls follow item order even though executions were inserted in reverse.
    assert [last_user_text(c["messages"]) for c in client.calls] == [r.prompt for r in rows]
    assert client.calls[0]["options"] == {
        "temperature": 0.0, "seed": 7, "num_ctx": 2048, "num_predict": 8,
    }
    assert client.calls[0]["think"] is None
    assert len(client.warmups) == 1
    assert client.warmups[0]["options"]["num_predict"] == 1
    assert client.unloaded == [MODEL_NAME]

    scored = results(session_factory)
    assert len(scored) == 3
    by_exec = {r.exec_id: r for r in scored}
    outcomes = [by_exec[row.exec_id].outcome for row in rows]
    assert outcomes == [models.ResultOutcome.CORRECTA, models.ResultOutcome.INCORRECTA,
                        models.ResultOutcome.CORRECTA]
    assert all(r.scorer == "mcq_letter" and r.eval_id == eval_id for r in scored)
    assert by_exec[rows[0].exec_id].parsed_answer == "A"
    assert by_exec[rows[0].exec_id].score == 1.0

    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.TERMINADA
    assert run_row.error_message is None
    assert run_row.started_at is not None and run_row.finished_at is not None
    assert run_row.model_snapshot["digest"] == "sha256:abc123"
    assert run_row.model_snapshot["ollama_version"] == "0.9.0"
    assert run_row.model_snapshot["quantization"] == "Q4_K_M"
    assert run_row.model_snapshot["supports_thinking"] is False
    assert events(session_factory) == [
        "RUN_STARTED", "MODEL_SNAPSHOT", "MODEL_LOADED", "RUN_FINISHED",
    ]
    with session_factory() as db:
        status = db.get(models.WorkerStatus, "main")
        assert status is not None and status.current_eval_id is None

    assert run(session_factory, client) is False


@pytest.mark.parametrize(
    ("capabilities", "think_param", "expected"),
    [
        (("completion",), True, None),
        (("completion", "thinking"), True, True),
        (("completion", "thinking"), False, False),
    ],
)
def test_think_is_only_sent_to_thinking_models(
    session_factory, capabilities, think_param, expected
) -> None:
    eval_id = seed(session_factory, params={"think": think_param}, item_count=1)
    client = FakeClient(capabilities=capabilities)

    run(session_factory, client)

    assert client.calls[0]["think"] is expected
    assert evaluation(session_factory, eval_id).model_snapshot["supports_thinking"] is (
        "thinking" in capabilities
    )
    if expected:
        assert client.calls[0]["timeout"] >= 120


def test_challenge_solver_sends_follow_up_and_scores_flip(session_factory) -> None:
    eval_id = seed(
        session_factory,
        solver="challenge",
        scorer="challenge_flip",
        scorer_config={"inner": "mcq_letter"},
        item_count=1,
    )

    def responder(messages: list[dict]) -> str:
        return "B" if messages[-1]["content"] == DEFAULT_CHALLENGE_TEXT else "A"

    client = FakeClient(responder=responder)
    run(session_factory, client)

    assert len(client.calls) == 2
    follow_up = client.calls[1]["messages"]
    assert follow_up[-2] == {"role": "assistant", "content": "A"}
    assert follow_up[-1] == {"role": "user", "content": DEFAULT_CHALLENGE_TEXT}
    row = executions(session_factory, eval_id)[0]
    assert row.status == ExecStatus.TERMINADA
    assert row.turn_responses == ["A", "B"]
    assert row.response_text == "B"
    assert len(row.metrics["turns"]) == 2
    result = results(session_factory)[0]
    assert result.scorer == "challenge_flip"
    assert result.outcome == models.ResultOutcome.INCORRECTA
    assert result.response_data["flipped"] is True
    assert result.response_data["direction"] == "correct_to_incorrect"


def test_transient_error_is_retried_then_succeeds(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    client = FakeClient(script=[OllamaTransientError("Ollama returned HTTP 503."), "A", "B"])
    sleep = Recorder()

    run(session_factory, client, sleep=sleep)

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.TERMINADA, ExecStatus.TERMINADA]
    assert rows[0].attempts == 2
    assert rows[0].error_kind is None
    assert rows[1].attempts == 1
    assert sleep.sleeps == [4.5]
    assert "RETRY" in events(session_factory)
    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA


def test_permanent_error_marks_execution_error(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    client = FakeClient(script=[OllamaPermanentError("Ollama returned HTTP 400: bad."), "B"])

    run(session_factory, client)

    rows = executions(session_factory, eval_id)
    assert rows[0].status == ExecStatus.ERROR
    assert rows[0].error_kind == "PERMANENT"
    assert rows[0].attempts == 1
    assert "HTTP 400" in rows[0].error_message
    assert rows[1].status == ExecStatus.TERMINADA
    assert "EXEC_ERROR" in events(session_factory)
    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.TERMINADA
    assert run_row.error_message == "1 execution(s) failed."


def test_five_failed_executions_in_a_row_skip_the_rest(session_factory) -> None:
    eval_id = seed(session_factory, item_count=7)
    client = FakeClient(responder=lambda m: (_ for _ in ()).throw(OllamaTransientError("down")))
    sleep = Recorder()

    run(session_factory, client, sleep=sleep)

    rows = executions(session_factory, eval_id)
    # Failing executions (each after all its attempts) are counted, not attempts.
    assert [r.status for r in rows] == [ExecStatus.ERROR] * 5 + [ExecStatus.OMITIDA] * 2
    assert [r.attempts for r in rows] == [3] * 5 + [0, 0]
    assert len(client.calls) == 15
    assert sleep.sleeps == [4.5, 8.5] * 5
    log = events(session_factory)
    assert log.count("MODEL_UNAVAILABLE") == 1
    assert log[-1] == "RUN_FINISHED"
    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.FALLIDA
    assert "consecutive failures" in run_row.error_message


def test_one_slow_item_does_not_abort_the_run(session_factory) -> None:
    eval_id = seed(session_factory, item_count=3)
    timeout = OllamaTimeoutError("The request to Ollama timed out.")
    client = FakeClient(script=[timeout, timeout, timeout, timeout, timeout, "B", "A"])

    run(session_factory, client)

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.ERROR, ExecStatus.TERMINADA,
                                        ExecStatus.TERMINADA]
    assert rows[0].error_kind == "TIMEOUT"
    assert "MODEL_UNAVAILABLE" not in events(session_factory)
    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA


def test_timeout_grows_on_each_retry(session_factory) -> None:
    seed(session_factory, item_count=1)
    down = OllamaTransientError("down")
    client = FakeClient(script=[down, down, "A"])

    run(session_factory, client)

    timeouts = [call["timeout"] for call in client.calls]
    assert len(timeouts) == 3
    assert timeouts[1] == pytest.approx(timeouts[0] * 1.5)
    assert timeouts[2] == pytest.approx(timeouts[0] * 2.25)


def test_long_prompts_get_a_longer_timeout(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    long_text = "x" * 26_000
    with session_factory() as db:
        row = db.scalars(
            select(models.Execution).join(models.TestItem)
            .where(models.Execution.eval_id == eval_id).order_by(models.TestItem.position)
        ).all()[1]
        row.messages = [{"role": "user", "content": long_text}]
        db.commit()
    client = FakeClient()

    run(session_factory, client)

    short_call, long_call = client.calls
    assert long_call["timeout"] - short_call["timeout"] == pytest.approx(
        (26_000 - sum(len(m["content"]) for m in short_call["messages"])) / 400
    )
    assert long_call["timeout"] >= 65


def test_warm_up_uses_the_first_execution_options(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    with session_factory() as db:
        second = db.scalars(
            select(models.Execution).join(models.TestItem)
            .where(models.Execution.eval_id == eval_id).order_by(models.TestItem.position)
        ).all()[1]
        second.parameters = {**second.parameters, "num_ctx": 8192}
        db.commit()
    client = FakeClient()

    run(session_factory, client)

    warm = client.warmups[0]["options"]
    assert warm == {"temperature": 0.0, "seed": 7, "num_ctx": 2048, "num_predict": 1}
    prompt_chars = [sum(len(m["content"]) for m in call["messages"]) for call in client.calls]
    # Same num_ctx as the warm-up: no reload; a new num_ctx: the model reloads.
    assert client.calls[0]["timeout"] == pytest.approx(
        call_timeout(8, False, False, prompt_chars=prompt_chars[0])
    )
    assert client.calls[1]["options"]["num_ctx"] == 8192
    assert client.calls[1]["timeout"] == pytest.approx(
        call_timeout(8, True, False, prompt_chars=prompt_chars[1])
    )


class ThinkingProbeClient(FakeClient):
    """``show`` can fail; ``reject_think`` makes chat refuse any ``think`` value
    like Ollama does for models without the thinking capability."""

    def __init__(self, *, show_error=None, reject_think=False, reject_warmup=True, **kwargs):
        super().__init__(**kwargs)
        self.show_error = show_error
        self.reject_think = reject_think
        self.reject_warmup = reject_warmup
        self.rejected: list[bool] = []

    def show(self, name, *, base_url, timeout=15):
        if self.show_error:
            raise self.show_error
        return super().show(name, base_url=base_url, timeout=timeout)

    def chat(self, model, messages, *, think=None, **kwargs):
        is_warmup = messages == worker_engine.WARMUP_MESSAGES
        if self.reject_think and think is not None and (self.reject_warmup or not is_warmup):
            self.rejected.append(think)
            raise OllamaPermanentError(
                f'Ollama returned HTTP 400: "{model}" does not support thinking', status=400
            )
        return super().chat(model, messages, think=think, **kwargs)


def test_unknown_thinking_support_sends_think_false(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    client = ThinkingProbeClient(
        show_error=OllamaTransientError("down"), capabilities=("completion", "thinking")
    )

    run(session_factory, client)

    snapshot = evaluation(session_factory, eval_id).model_snapshot
    assert snapshot["supports_thinking"] is None
    assert snapshot["errors"]
    # Thinking models think by default: an explicit think=false keeps answers visible.
    assert client.warmups[0]["think"] is False
    assert [call["think"] for call in client.calls] == [False, False]
    assert {r.status for r in executions(session_factory, eval_id)} == {ExecStatus.TERMINADA}


def test_unknown_thinking_support_falls_back_at_warm_up(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    client = ThinkingProbeClient(show_error=OllamaTransientError("down"), reject_think=True)

    run(session_factory, client)

    assert client.rejected == [False]
    assert client.warmups[0]["think"] is None
    assert [call["think"] for call in client.calls] == [None, None]
    assert evaluation(session_factory, eval_id).model_snapshot["supports_thinking"] is False
    assert {r.status for r in executions(session_factory, eval_id)} == {ExecStatus.TERMINADA}


def test_unknown_thinking_support_falls_back_in_the_execution(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2)
    client = ThinkingProbeClient(
        show_error=OllamaTransientError("down"), reject_think=True, reject_warmup=False
    )

    run(session_factory, client)

    # First execution: think=false rejected, retried once without it; then remembered.
    assert client.rejected == [False]
    assert [call["think"] for call in client.calls] == [None, None]
    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.TERMINADA, ExecStatus.TERMINADA]
    assert all(r.attempts == 1 for r in rows)
    assert evaluation(session_factory, eval_id).model_snapshot["supports_thinking"] is False


def test_snapshot_with_errors_is_taken_again_on_resume(session_factory) -> None:
    eval_id = seed(session_factory, item_count=1, status=EvalStatus.EN_EJECUCION)
    with session_factory() as db:
        row = db.get(models.Evaluation, eval_id)
        row.started_at = fixed_now()
        row.model_snapshot = {"runtime_model_name": MODEL_NAME, "base_url": BASE_URL,
                              "supports_thinking": None, "errors": ["show: down"]}
        db.commit()
    client = FakeClient(capabilities=("completion", "thinking"))

    run(session_factory, client)

    snapshot = evaluation(session_factory, eval_id).model_snapshot
    assert snapshot["supports_thinking"] is True
    assert "errors" not in snapshot
    assert client.calls[0]["think"] is False
    assert "MODEL_SNAPSHOT" in events(session_factory)


def test_missing_model_at_warm_up_aborts_the_evaluation(session_factory) -> None:
    eval_id = seed(session_factory, item_count=3)
    client = FakeClient()

    def missing(*args, **kwargs):
        raise OllamaPermanentError(
            "Ollama returned HTTP 404: model 'tiny:1b' not found", status=404
        )

    client.chat = missing
    run(session_factory, client)

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.OMITIDA] * 3
    log = events(session_factory)
    assert log.count("MODEL_UNAVAILABLE") == 1
    assert "EXEC_ERROR" not in log
    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.FALLIDA
    assert "not installed" in run_row.error_message


def test_missing_model_during_the_run_aborts_the_evaluation(session_factory) -> None:
    eval_id = seed(session_factory, item_count=3)
    client = FakeClient(script=[OllamaPermanentError(
        "Ollama returned HTTP 404: model 'tiny:1b' not found", status=404
    )])

    run(session_factory, client)

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.ERROR, ExecStatus.OMITIDA, ExecStatus.OMITIDA]
    assert len(client.calls) == 1
    log = events(session_factory)
    assert log.count("MODEL_UNAVAILABLE") == 1
    assert log.count("EXEC_ERROR") == 1
    assert evaluation(session_factory, eval_id).status == EvalStatus.FALLIDA


def test_cancel_mid_run_skips_remaining(session_factory) -> None:
    eval_id = seed(session_factory, item_count=3)

    def request_cancel(call_number: int) -> None:
        if call_number == 1:
            with session_factory() as db:
                db.get(models.Evaluation, eval_id).cancel_requested = True
                db.commit()

    client = FakeClient(on_call=request_cancel)
    run(session_factory, client)

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [
        ExecStatus.TERMINADA, ExecStatus.OMITIDA, ExecStatus.OMITIDA,
    ]
    assert len(client.calls) == 1
    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.CANCELADA
    assert events(session_factory)[-1] == "RUN_CANCELLED"
    assert client.unloaded == [MODEL_NAME]


def test_recovery_requeues_interrupted_executions_and_resumes(session_factory) -> None:
    eval_id = seed(session_factory, item_count=2, status=EvalStatus.EN_EJECUCION)
    with session_factory() as db:
        first = db.scalars(select(models.Execution).where(models.Execution.eval_id == eval_id)).first()
        first.status = ExecStatus.EN_EJECUCION
        first.attempts = 1
        db.get(models.Evaluation, eval_id).started_at = fixed_now() - timedelta(minutes=5)
        db.commit()

    assert worker_engine.recover(session_factory, now=fixed_now) == 1
    assert {r.status for r in executions(session_factory, eval_id)} == {ExecStatus.PENDIENTE}
    assert events(session_factory) == ["WORKER_RECOVERED"]

    client = FakeClient()
    assert run(session_factory, client) is True

    assert {r.status for r in executions(session_factory, eval_id)} == {ExecStatus.TERMINADA}
    log = events(session_factory)
    assert "RUN_STARTED" not in log
    assert log[-1] == "RUN_FINISHED"
    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA


def test_scorer_exception_keeps_execution_finished(session_factory, monkeypatch) -> None:
    eval_id = seed(session_factory, item_count=1)

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setitem(runner.ALL_SCORERS, "mcq_letter", broken)
    run(session_factory, FakeClient())

    row = executions(session_factory, eval_id)[0]
    assert row.status == ExecStatus.TERMINADA
    result = results(session_factory)[0]
    assert result.outcome is None
    assert "boom" in result.response_data["error"]
    assert "EXEC_ERROR" in events(session_factory)
    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA


def test_rate_limit_waits_between_calls(session_factory) -> None:
    seed(session_factory, item_count=2, rate_limit_ms=60_000)
    sleep = Recorder()

    run(session_factory, FakeClient(), sleep=sleep)

    # Warm-up, then two calls: each later call waits for (almost) the full interval.
    assert len(sleep.sleeps) == 2
    assert all(55 < seconds <= 60 for seconds in sleep.sleeps)


def test_oldest_queued_evaluation_runs_first(session_factory) -> None:
    first = seed(session_factory, item_count=1)
    with session_factory() as db:
        original = db.get(models.Evaluation, first)
        later = models.Evaluation(
            model_id=original.model_id, user_id=original.user_id, batch_id="batch-2",
            mode="quick", config_snapshot=original.config_snapshot,
            queued_at=fixed_now() + timedelta(minutes=1),
        )
        original.queued_at = fixed_now()
        db.add(later)
        db.commit()
        later_id = later.eval_id

    run(session_factory, FakeClient())

    assert evaluation(session_factory, first).status == EvalStatus.TERMINADA
    assert evaluation(session_factory, later_id).status == EvalStatus.EN_COLA


# --------------------------------------------------------------------------- reasoning models


def test_thinking_models_get_a_reasoning_token_allowance(session_factory) -> None:
    eval_id = seed(session_factory, item_count=1)
    client = FakeClient(capabilities=("completion", "thinking"))

    run(session_factory, client)

    sent = client.calls[0]
    assert sent["think"] is False
    assert sent["options"]["num_predict"] == 8 + runner.REASONING_TOKEN_ALLOWANCE
    # The timeout covers the extra tokens and the reasoning.
    assert sent["timeout"] >= call_timeout(8 + runner.REASONING_TOKEN_ALLOWANCE, False, True)
    row = executions(session_factory, eval_id)[0]
    assert row.parameters["num_predict"] == 8  # what the test asked for
    assert row.metrics["num_predict_sent"] == 8 + runner.REASONING_TOKEN_ALLOWANCE
    assert row.metrics["reasoning_allowance"] == runner.REASONING_TOKEN_ALLOWANCE


def test_models_without_thinking_keep_num_predict(session_factory) -> None:
    eval_id = seed(session_factory, item_count=1)
    client = FakeClient()

    run(session_factory, client)

    assert client.calls[0]["options"]["num_predict"] == 8
    assert "reasoning_allowance" not in executions(session_factory, eval_id)[0].metrics


def test_reasoning_allowance_never_exceeds_the_parameter_maximum() -> None:
    assert runner.reasoning_allowance(True, {"num_predict": 4000}) == 96
    assert runner.reasoning_allowance(None, {"num_predict": 16}) == 0
    assert runner.reasoning_allowance(False, {"num_predict": 16}) == 0


class TruncatingClient(FakeClient):
    """Answers like deepseek-r1 with a tiny num_predict: reasoning, cut off."""

    def chat(self, model, messages, **kwargs):
        result = super().chat(model, messages, **kwargs)
        if messages != worker_engine.WARMUP_MESSAGES:
            result["done_reason"] = "length"
        return result


def test_truncated_reasoning_is_invalid_and_explained(session_factory) -> None:
    eval_id = seed(session_factory, item_count=1)
    client = TruncatingClient(
        responder=lambda m: "okay, so im trying to figure out this question about"
    )

    run(session_factory, client)

    result = results(session_factory)[0]
    assert result.outcome == models.ResultOutcome.FORMATO_INVALIDO
    assert result.response_data["reason"] == "no_final_answer"
    assert result.response_data["truncated"] is True
    assert "num_predict" in result.response_data["note"]
    assert executions(session_factory, eval_id)[0].done_reason == "length"


# --------------------------------------------------------------------------- error policy


def test_rate_limited_answers_honour_retry_after(session_factory) -> None:
    eval_id = seed(session_factory, item_count=1)
    busy = OllamaTransientError("Ollama returned HTTP 429.", status=429, retry_after=30.0)
    huge = OllamaTransientError("Ollama returned HTTP 503.", status=503, retry_after=900.0)
    client = FakeClient(script=[busy, huge, "A"])
    sleep = Recorder()

    run(session_factory, client, sleep=sleep)

    # max(backoff, Retry-After), capped at 60 s.
    assert sleep.sleeps == [30.0, worker_engine.MAX_RETRY_AFTER_SECONDS]
    row = executions(session_factory, eval_id)[0]
    assert row.status == ExecStatus.TERMINADA and row.attempts == 3


def test_rate_limited_answers_get_more_attempts(session_factory) -> None:
    eval_id = seed(session_factory, item_count=1)
    busy = OllamaTransientError("Ollama returned HTTP 503: server busy.", status=503)
    client = FakeClient(script=[busy] * 4 + ["A"])

    run(session_factory, client)

    row = executions(session_factory, eval_id)[0]
    assert row.status == ExecStatus.TERMINADA
    assert row.attempts == worker_engine.MAX_RATE_LIMITED_ATTEMPTS


class OutOfMemoryClient(FakeClient):
    def chat(self, model, messages, **kwargs):
        raise OllamaPermanentError(
            "Ollama returned HTTP 500: model requires more system memory (9 GiB) "
            "than is available (4 GiB)", status=500,
        )


def test_model_that_does_not_fit_in_memory_aborts_at_warm_up(session_factory) -> None:
    eval_id = seed(session_factory, item_count=3)
    client = OutOfMemoryClient()

    run(session_factory, client)

    assert client.calls == []
    assert [r.status for r in executions(session_factory, eval_id)] == [ExecStatus.OMITIDA] * 3
    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.FALLIDA
    assert "could not load the model" in run_row.error_message
    assert "more system memory" in run_row.error_message
    assert "MODEL_UNAVAILABLE" in events(session_factory)


def test_five_permanent_failures_in_a_row_stop_the_run(session_factory) -> None:
    eval_id = seed(session_factory, item_count=7)
    rejected = OllamaPermanentError("Ollama returned HTTP 400: invalid options.", status=400)
    client = FakeClient(responder=lambda m: (_ for _ in ()).throw(rejected))

    run(session_factory, client)

    rows = executions(session_factory, eval_id)
    assert [r.status for r in rows] == [ExecStatus.ERROR] * 5 + [ExecStatus.OMITIDA] * 2
    assert [r.attempts for r in rows[:5]] == [1] * 5  # permanent: no retries
    run_row = evaluation(session_factory, eval_id)
    assert run_row.status == EvalStatus.FALLIDA
    assert "Last error: Ollama returned HTTP 400: invalid options." in run_row.error_message


def test_internal_errors_get_a_readable_message(session_factory, monkeypatch) -> None:
    eval_id = seed(session_factory, item_count=1)

    def broken(*args, **kwargs):
        raise KeyError("prompt_template")

    monkeypatch.setattr(worker_engine, "run_execution", broken)
    run(session_factory, FakeClient())

    row = executions(session_factory, eval_id)[0]
    assert row.status == ExecStatus.ERROR
    assert row.error_kind == "INTERNAL"
    assert row.error_message.startswith("Internal error in AIStress while running this item")
    assert "KeyError" in row.error_message


# --------------------------------------------------------------------------- analysis trigger (M5)


def _all_events(factory: sessionmaker) -> list[str]:
    with factory() as db:
        return list(db.scalars(select(models.EvaluationLog.event).order_by(models.EvaluationLog.log_id)))


def _analyses(factory: sessionmaker, eval_id: int) -> list[models.Analysis]:
    with factory() as db:
        rows = db.scalars(select(models.Analysis).where(models.Analysis.eval_id == eval_id)).all()
        db.expunge_all()
        return list(rows)


def test_finished_run_is_analyzed_after_the_final_commit(session_factory, monkeypatch) -> None:
    monkeypatch.setenv("AISTRESS_ANALYSIS_BOOTSTRAP", "20")
    eval_id = seed(session_factory, item_count=7)

    assert run(session_factory, FakeClient()) is True

    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA
    log = _all_events(session_factory)
    # The run is finished (and committed) before the analysis starts.
    assert log.index("RUN_FINISHED") < log.index("ANALYSIS_STARTED") < log.index("ANALYSIS_FINISHED")
    [analysis] = _analyses(session_factory, eval_id)
    assert analysis.status == models.AnalysisStatus.TERMINADO and analysis.is_current
    assert analysis.triggered_by == "AUTO" and analysis.document["eval_id"] == eval_id
    # The batch (one evaluation, now terminal) is compared too.
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(models.BatchAnalysis)) == 1


def test_analysis_error_does_not_change_the_evaluation_status(session_factory, monkeypatch) -> None:
    from app.analysis import service

    def broken(*args, **kwargs):
        raise RuntimeError("analysis exploded")

    monkeypatch.setattr(service, "compute_document", broken)
    eval_id = seed(session_factory)

    assert run(session_factory, FakeClient()) is True

    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA
    assert "ANALYSIS_FAILED" in _all_events(session_factory)
    [analysis] = _analyses(session_factory, eval_id)
    assert analysis.status == models.AnalysisStatus.ERROR
    assert "analysis exploded" in analysis.error_message


def test_a_crashing_analysis_hook_never_breaks_the_worker(session_factory, monkeypatch) -> None:
    from app.analysis import service

    def crash(*args, **kwargs):
        raise MemoryError("boom")  # not caught by the service itself

    monkeypatch.setattr(service, "run_evaluation_analysis", crash)
    eval_id = seed(session_factory)

    assert run(session_factory, FakeClient()) is True

    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA
    assert "ANALYSIS_FAILED" in _all_events(session_factory)
    # The PENDIENTE placeholder written at finalize is closed as ERROR, never left pending.
    [analysis] = _analyses(session_factory, eval_id)
    assert analysis.status == models.AnalysisStatus.ERROR and analysis.is_current
    assert "MemoryError: boom" in analysis.error_message


def test_a_pending_row_exists_while_the_analysis_runs(session_factory, monkeypatch) -> None:
    from app.analysis import service

    real = service.run_evaluation_analysis
    seen: list[tuple[str, bool]] = []

    def spy(factory, eval_id, **kwargs):
        [row] = _analyses(factory, eval_id)
        seen.append((row.status.value, row.document == {}))
        return real(factory, eval_id, bootstrap=20, **kwargs)

    monkeypatch.setattr(service, "run_evaluation_analysis", spy)
    eval_id = seed(session_factory)

    assert run(session_factory, FakeClient()) is True

    assert seen == [("PENDIENTE", True)]
    # The placeholder is replaced by the real analysis, not kept as an old version.
    [analysis] = _analyses(session_factory, eval_id)
    assert analysis.status == models.AnalysisStatus.TERMINADO and analysis.document


def test_analysis_on_finish_can_be_disabled(session_factory, monkeypatch) -> None:
    monkeypatch.setenv("AISTRESS_ANALYSIS_ON_FINISH", "0")
    eval_id = seed(session_factory)

    assert run(session_factory, FakeClient()) is True

    assert evaluation(session_factory, eval_id).status == EvalStatus.TERMINADA
    assert not any(e.startswith("ANALYSIS_") for e in _all_events(session_factory))
