"""Evaluations API: preview, batch creation, history, detail, cancel and delete."""

import asyncio
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main, models
from app import ollama as ollama_module
from app.auth import create_session_token
from app.database import Base, get_db
from app.routers.evaluations import batch_status

BASE_URL = "http://127.0.0.1:11434"
ExecStatus = models.ExecutionStatus
EvalStatus = models.EvaluationStatus


# --------------------------------------------------------------------------- fixtures


@pytest.fixture
def db_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    monkeypatch.setenv("AUTH_SESSION_SECRET", "test-evaluations-secret-0123456789012345678")
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    db = Session(engine)

    def override_get_db() -> Iterator[Session]:
        yield db

    main.app.dependency_overrides[get_db] = override_get_db
    try:
        yield db
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        db.close()
        engine.dispose()


@pytest.fixture
def ollama_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ollama_module, "list_tags",
        lambda *, base_url, timeout=10: [{"name": "tiny:1b", "model": "tiny:1b"}],
    )
    monkeypatch.setattr(
        ollama_module, "show",
        lambda name, *, base_url, timeout=15: {"capabilities": ["completion", "thinking"]},
    )


def api_call(method: str, path: str, *, payload: dict | None = None,
             cookie: str | None = None) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=main.app)
        headers = {"Cookie": f"aistress_session={cookie}"} if cookie else {}
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, json=payload, headers=headers)

    return asyncio.run(send())


class World:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.alice = self._user("alice@example.com")
        self.bob = self._user("bob@example.com")
        self.alice_cookie = create_session_token(self.alice.user_id)
        self.bob_cookie = create_session_token(self.bob.user_id)
        self.tiny = self._ollama_model(self.alice, "Tiny", "tiny:1b")
        self.small = self._ollama_model(self.alice, "Small", "small:3b")
        self.bobs_model = self._ollama_model(self.bob, "Bob model", "tiny:1b")
        self.external = models.AIModel(
            name="GPT", version="4", provider="OpenAI", runtime="EXTERNAL",
            category=models.ModelCategory.CONVERSACIONAL,
        )
        db.add(self.external)
        dimension = models.Dimension(key="alpha", name="Alpha", sort_order=1)
        db.add(dimension)
        db.flush()
        self.dimension = dimension
        self.mcq = self._test("ALP-01", quick=5, full=12, items=30)
        self.labels = self._test("ALP-02", quick=2, full=4, items=4, solver="challenge")
        self.hidden = self._test("ALP-03", quick=2, full=2, items=2, active=False)
        self.old = self._test("ALP-04", quick=2, full=2, items=2, current=False)
        db.commit()

    def _user(self, email: str) -> models.User:
        user = models.User(name=email.split("@")[0], email=email, password_hash="x")
        self.db.add(user)
        self.db.flush()
        return user

    def _ollama_model(self, owner: models.User, name: str, runtime: str, *,
                      quantization: str | None = "Q4_K_M",
                      capabilities: list[str] | None = None) -> models.AIModel:
        model = models.AIModel(
            name=name, version="1", provider="Ollama", runtime="OLLAMA",
            runtime_model_name=runtime, ollama_base_url=BASE_URL,
            ollama_user_id=owner.user_id, category=models.ModelCategory.CONVERSACIONAL,
            quantization=quantization,
            capabilities=["text"] if capabilities is None else capabilities,
        )
        self.db.add(model)
        self.db.flush()
        return model

    def _test(self, key: str, *, quick: int, full: int, items: int, active: bool = True,
              current: bool = True, solver: str = "generate") -> models.TestCase:
        definition = {
            "key": key, "solver": solver, "scorer": "mcq_letter", "scorer_config": {},
            "system_prompt": "Answer with the letter only.",
            "prompt_template": "Question: {input}\n{choices}\nAnswer:",
            "default_params": {"temperature": 0, "num_predict": 8},
            "quick_items": quick, "full_items": full,
            "sampling": {"stratify_by": ["category"], "group_by": None},
            "estimated_seconds_per_call": 2,
            "status": "ready",
        }
        test = models.TestCase(
            dimension_id=self.dimension.dimension_id, key=key, name=f"Test {key}",
            definition=definition, item_count=items, is_active=active, is_current=current,
        )
        self.db.add(test)
        self.db.flush()
        for position in range(items):
            self.db.add(models.TestItem(
                test_id=test.test_id, external_id=f"{key}-{position}", position=position,
                input=f"Question {position}?", choices=["Yes", "No"], target="A",
                meta={"category": "odd" if position % 2 else "even"},
            ))
        self.db.flush()
        return test

    def make_reasoning(self, model: models.AIModel) -> None:
        model.capabilities = ["text", "reasoning"]
        self.db.commit()

    def body(self, **overrides) -> dict:
        payload = {"mode": "quick", "model_ids": [self.tiny.model_id],
                   "test_ids": [self.mcq.test_id]}
        payload.update(overrides)
        return payload

    def create(self, **overrides) -> dict:
        response = api_call("POST", "/api/evaluations", payload=self.body(**overrides),
                            cookie=self.alice_cookie)
        assert response.status_code == 201, response.text
        return response.json()


@pytest.fixture
def world(db_session: Session) -> World:
    return World(db_session)


def count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


# --------------------------------------------------------------------------- permissions


def test_endpoints_require_a_session(world: World) -> None:
    assert api_call("GET", "/api/evaluations").status_code == 401
    assert api_call("POST", "/api/evaluations/preview", payload=world.body()).status_code == 401
    assert api_call("GET", "/api/worker/health").status_code == 401


def test_other_users_cannot_see_a_batch(world: World) -> None:
    batch_id = world.create()["batch_id"]
    for path in (f"/api/evaluations/{batch_id}", f"/api/evaluations/{batch_id}/executions",
                 f"/api/evaluations/{batch_id}/logs"):
        response = api_call("GET", path, cookie=world.bob_cookie)
        assert response.status_code == 404
        assert response.json()["detail"] == "Evaluation was not found."
    assert api_call("POST", f"/api/evaluations/{batch_id}/cancel",
                    cookie=world.bob_cookie).status_code == 404
    assert api_call("DELETE", f"/api/evaluations/{batch_id}",
                    cookie=world.bob_cookie).status_code == 404
    assert api_call("GET", "/api/evaluations", cookie=world.bob_cookie).json() == []


def test_models_must_be_visible_active_ollama(world: World) -> None:
    response = api_call("POST", "/api/evaluations",
                        payload=world.body(model_ids=[world.bobs_model.model_id]),
                        cookie=world.alice_cookie)
    assert response.status_code == 404
    assert response.json()["detail"] == "Model was not found."

    response = api_call("POST", "/api/evaluations",
                        payload=world.body(model_ids=[world.external.model_id]),
                        cookie=world.alice_cookie)
    assert response.status_code == 422
    assert response.json()["detail"] == "Only Ollama models can be evaluated."

    world.small.is_active = False
    world.db.commit()
    response = api_call("POST", "/api/evaluations",
                        payload=world.body(model_ids=[world.small.model_id]),
                        cookie=world.alice_cookie)
    assert response.status_code == 404

    response = api_call("POST", "/api/evaluations",
                        payload=world.body(model_ids=[1, 2, 3, 4, 5]), cookie=world.alice_cookie)
    assert response.status_code == 422


def test_hidden_or_superseded_tests_are_rejected(world: World) -> None:
    for test in (world.hidden, world.old):
        response = api_call("POST", "/api/evaluations",
                            payload=world.body(test_ids=[test.test_id]),
                            cookie=world.alice_cookie)
        assert response.status_code == 404
        assert response.json()["detail"] == "Test was not found."
    response = api_call("POST", "/api/evaluations", payload=world.body(test_ids=[]),
                        cookie=world.alice_cookie)
    assert response.status_code == 422


def test_tests_of_a_hidden_dimension_are_rejected(world: World) -> None:
    world.dimension.is_active = False
    world.db.commit()
    response = api_call("POST", "/api/evaluations", payload=world.body(),
                        cookie=world.alice_cookie)
    assert response.status_code == 404
    assert response.json()["detail"] == "Test was not found."
    assert count(world.db, models.Evaluation) == 0


PER_RUN_PARAMS_REJECTED = (
    "Per-run parameters are not supported; test defaults are set by an administrator."
)


def test_per_run_params_are_rejected(world: World, ollama_up: None) -> None:
    # DEC-23: only the admin sets a test's defaults; a run cannot override them.
    for params in ({str(world.mcq.test_id): {"repetitions": 1}}, {}, None):
        for path in ("/api/evaluations/preview", "/api/evaluations"):
            response = api_call("POST", path, payload=world.body(params=params),
                                cookie=world.alice_cookie)
            assert response.status_code == 422, (path, params)
            assert response.json()["detail"] == PER_RUN_PARAMS_REJECTED
    for model in (models.Evaluation, models.Execution, models.EvaluationLog):
        assert count(world.db, model) == 0


def test_per_run_params_are_not_in_the_api_schema(world: World) -> None:
    schema = api_call("GET", "/openapi.json").json()
    request = schema["components"]["schemas"]["EvaluationRequest"]
    assert "params" not in request["properties"]


def test_invalid_admin_parameter_override_is_rejected(world: World) -> None:
    world.mcq.param_overrides = {"temperature": 9}
    world.db.commit()
    response = api_call("POST", "/api/evaluations", payload=world.body(),
                        cookie=world.alice_cookie)
    assert response.status_code == 422
    assert "temperature" in response.json()["detail"]
    assert count(world.db, models.Evaluation) == 0


# --------------------------------------------------------------------------- preview


def test_preview_makes_no_writes(world: World, ollama_up: None) -> None:
    world.mcq.param_overrides = {"repetitions": 2}
    world.db.commit()
    response = api_call(
        "POST", "/api/evaluations/preview",
        payload=world.body(
            model_ids=[world.tiny.model_id, world.small.model_id],
            test_ids=[world.mcq.test_id, world.labels.test_id],
        ),
        cookie=world.alice_cookie,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "quick"
    tiny, small = data["models"]
    # Stored capabilities say neither model can think.
    assert tiny["available"] is True and tiny["supports_thinking"] is False
    assert small["available"] is False and small["supports_thinking"] is False
    assert "not installed" in small["warnings"][0]
    mcq, labels = data["tests"]
    assert (mcq["items_selected"], mcq["repetitions"], mcq["calls_per_model"]) == (5, 2, 10)
    # No measurements yet: the catalog's 2 s per call scaled by model size
    # (tiny:1b × 0.15, small:3b × 0.2), averaged over the two models.
    assert mcq["estimated_seconds_per_model"] == pytest.approx((3.0 + 4.0) / 2)
    # The challenge solver makes two calls per item.
    assert (labels["items_selected"], labels["repetitions"], labels["calls_per_model"]) == (2, 1, 4)
    assert data["total_calls"] == (10 + 4) * 2
    # 7 (mcq) + 2.8 (challenge) + 3 s model load per model.
    assert data["estimated_seconds"] == pytest.approx(3.0 + 4.0 + 1.2 + 1.6 + 6.0)
    # Static estimates carry a wide range (0.5x to 2.5x); model load is not scaled.
    assert mcq["estimated_seconds_low"] == pytest.approx(7.0 / 2 * 0.5, abs=0.1)
    assert mcq["estimated_seconds_high"] == pytest.approx(7.0 / 2 * 2.5, abs=0.1)
    assert data["estimated_seconds_low"] == pytest.approx(9.8 * 0.5 + 6.0)
    assert data["estimated_seconds_high"] == pytest.approx(9.8 * 2.5 + 6.0)
    # The offline worker is a flag of its own (the UI shows it with the start commands).
    assert data["worker_alive"] is False
    assert not any("worker" in warning for warning in data["warnings"])

    for model in (models.Evaluation, models.Execution, models.EvaluationLog):
        assert count(world.db, model) == 0


def test_preview_reports_a_live_worker(world: World, ollama_up: None) -> None:
    world.db.add(models.WorkerStatus(worker_id="main", pid=1,
                                     heartbeat_at=datetime.now(timezone.utc)))
    world.db.commit()
    data = api_call("POST", "/api/evaluations/preview", payload=world.body(),
                    cookie=world.alice_cookie).json()
    assert data["worker_alive"] is True


def test_preview_reports_unreachable_ollama(world: World, monkeypatch) -> None:
    def down(*, base_url, timeout=10):
        raise ollama_module.OllamaTransientError("Could not reach the Ollama server.")

    monkeypatch.setattr(ollama_module, "list_tags", down)
    response = api_call("POST", "/api/evaluations/preview", payload=world.body(),
                        cookie=world.alice_cookie)
    assert response.status_code == 200
    model = response.json()["models"][0]
    assert model["available"] is None
    assert model["supports_thinking"] is False  # from the stored capabilities
    assert model["warnings"] == [f"Ollama is not reachable at {BASE_URL}."]


def test_preview_uses_measured_latency(world: World, ollama_up: None) -> None:
    world.make_reasoning(world.tiny)
    batch = world.create()
    eval_id = batch["evaluations"][0]["eval_id"]
    for execution in world.db.scalars(
        select(models.Execution).where(models.Execution.eval_id == eval_id)
    ):
        execution.status = ExecStatus.TERMINADA
        execution.latency_ms = 500
        # tiny:1b can think: only runs with the reasoning allowance are representative.
        execution.metrics = {"reasoning_allowance": 1024}
    world.db.commit()

    response = api_call("POST", "/api/evaluations/preview", payload=world.body(),
                        cookie=world.alice_cookie)
    # Median 0.5 s per execution × 5 executions, no model-load allowance.
    assert response.json()["tests"][0]["estimated_seconds_per_model"] == 2.5
    assert response.json()["estimated_seconds"] == 2.5
    # Measured estimates carry a narrower range (0.75x to 1.5x).
    assert response.json()["estimated_seconds_low"] == pytest.approx(1.9, abs=0.05)
    assert response.json()["estimated_seconds_high"] == pytest.approx(3.75, abs=0.05)


def test_preview_calibrates_other_tests_from_the_models_measured_speed(
    world: World, ollama_up: None
) -> None:
    world.make_reasoning(world.tiny)
    batch = world.create()
    eval_id = batch["evaluations"][0]["eval_id"]
    for execution in world.db.scalars(
        select(models.Execution).where(models.Execution.eval_id == eval_id)
    ):
        execution.status = ExecStatus.TERMINADA
        execution.latency_ms = 400  # catalog says 2 s: this model is 5x faster
        execution.metrics = {"reasoning_allowance": 1024}
    world.db.commit()

    response = api_call(
        "POST", "/api/evaluations/preview",
        payload=world.body(test_ids=[world.labels.test_id]), cookie=world.alice_cookie,
    )
    # ALP-02 never ran: 2 items × 2 calls × 2 s × 0.2 (measured ratio).
    assert response.json()["tests"][0]["estimated_seconds_per_model"] == pytest.approx(1.6)


def test_preview_ignores_truncated_runs_of_thinking_models(world: World, ollama_up: None) -> None:
    world.make_reasoning(world.tiny)
    batch = world.create()
    eval_id = batch["evaluations"][0]["eval_id"]
    for execution in world.db.scalars(
        select(models.Execution).where(models.Execution.eval_id == eval_id)
    ):
        execution.status = ExecStatus.TERMINADA
        execution.latency_ms = 100  # recorded before the reasoning allowance existed
    world.db.commit()

    response = api_call("POST", "/api/evaluations/preview", payload=world.body(),
                        cookie=world.alice_cookie)
    # Static estimate instead: 5 × (2 s × 0.15 + 4 s of reasoning).
    assert response.json()["tests"][0]["estimated_seconds_per_model"] == pytest.approx(21.5)


# --------------------------------------------------------------------------- comparison rules


def fake_show(monkeypatch: pytest.MonkeyPatch, details_by_name: dict[str, dict]) -> list[str]:
    """Replace ``ollama.show``; unknown names fail like an unreachable server."""
    calls: list[str] = []

    def show(name, *, base_url, timeout=15):
        calls.append(name)
        if name not in details_by_name:
            raise ollama_module.OllamaTransientError("Could not reach the Ollama server.")
        return details_by_name[name]

    monkeypatch.setattr(ollama_module, "show", show)
    return calls


def post_both(world: World, **overrides) -> tuple[httpx.Response, httpx.Response]:
    preview = api_call("POST", "/api/evaluations/preview", payload=world.body(**overrides),
                       cookie=world.alice_cookie)
    created = api_call("POST", "/api/evaluations", payload=world.body(**overrides),
                       cookie=world.alice_cookie)
    return preview, created


def test_models_with_different_quantization_cannot_be_compared(
    world: World, ollama_up: None
) -> None:
    world.small.quantization = "Q8_0"
    world.db.commit()
    for response in post_both(world, model_ids=[world.tiny.model_id, world.small.model_id]):
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "Models compared together must use the same quantization. "
            "The selected models use different levels: Tiny (Q4_K_M), Small (Q8_0)."
        )
    assert count(world.db, models.Evaluation) == 0


def test_quantization_levels_match_ignoring_case(world: World) -> None:
    world.small.quantization = "q4_k_m"
    world.db.commit()
    data = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    assert len(data["evaluations"]) == 2


def test_reasoning_model_cannot_be_compared_with_others(world: World, ollama_up: None) -> None:
    world.make_reasoning(world.small)
    for response in post_both(world, model_ids=[world.tiny.model_id, world.small.model_id]):
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "Small is a reasoning model and cannot be compared with other models. "
            "Reasoning models are evaluated alone, not as part of comparisons: "
            "run it in a separate evaluation."
        )
    assert count(world.db, models.Evaluation) == 0


def test_two_reasoning_models_cannot_be_compared_either(world: World, ollama_up: None) -> None:
    world.make_reasoning(world.tiny)
    world.make_reasoning(world.small)
    _, created = post_both(world, model_ids=[world.tiny.model_id, world.small.model_id])
    assert created.status_code == 422
    assert created.json()["detail"].startswith(
        "Tiny and Small are reasoning models and cannot be compared with other models."
    )


def test_reasoning_model_detected_live_when_not_stored(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.small.capabilities = []
    world.db.commit()
    calls = fake_show(monkeypatch, {"small:3b": {"capabilities": ["completion", "thinking"]}})
    response = api_call(
        "POST", "/api/evaluations",
        payload=world.body(model_ids=[world.tiny.model_id, world.small.model_id]),
        cookie=world.alice_cookie,
    )
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Small is a reasoning model")
    assert calls == ["small:3b"]  # stored data is used for Tiny


def test_reasoning_model_alone_is_allowed(world: World, ollama_up: None) -> None:
    world.make_reasoning(world.small)
    preview, created = post_both(world, model_ids=[world.small.model_id])
    assert preview.status_code == 200, preview.text
    assert preview.json()["models"][0]["supports_thinking"] is True
    assert created.status_code == 201, created.text


def test_unknown_quantization_cannot_be_compared(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.small.quantization = None
    world.db.commit()
    calls = fake_show(monkeypatch, {})  # Ollama cannot fill the gap
    response = api_call(
        "POST", "/api/evaluations",
        payload=world.body(model_ids=[world.tiny.model_id, world.small.model_id]),
        cookie=world.alice_cookie,
    )
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The quantization of Small is unknown, so it cannot be compared with other models. "
        "Models compared together must use the same quantization; evaluate it separately."
    )
    assert calls == ["small:3b"]

    # Alone it is allowed, without asking Ollama.
    calls.clear()
    world.create(model_ids=[world.small.model_id])
    assert calls == []


def test_unknown_quantization_is_read_from_ollama(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.small.quantization = None
    world.db.commit()
    fake_show(monkeypatch, {"small:3b": {"details": {"quantization_level": "Q8_0"}}})
    response = api_call(
        "POST", "/api/evaluations",
        payload=world.body(model_ids=[world.tiny.model_id, world.small.model_id]),
        cookie=world.alice_cookie,
    )
    assert response.status_code == 422
    assert "Tiny (Q4_K_M), Small (Q8_0)" in response.json()["detail"]

    fake_show(monkeypatch, {"small:3b": {"details": {"quantization_level": "Q4_K_M"}}})
    world.create(model_ids=[world.tiny.model_id, world.small.model_id])


def test_unchecked_reasoning_support_cannot_be_compared(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.small.capabilities = []
    world.db.commit()
    fake_show(monkeypatch, {})
    response = api_call(
        "POST", "/api/evaluations",
        payload=world.body(model_ids=[world.tiny.model_id, world.small.model_id]),
        cookie=world.alice_cookie,
    )
    assert response.status_code == 422
    assert response.json()["detail"].startswith(
        "Could not check whether Small is a reasoning model because Ollama did not respond."
    )


# --------------------------------------------------------------------------- creation


def test_create_quick_batch_for_two_models(world: World) -> None:
    data = world.create(model_ids=[world.tiny.model_id, world.small.model_id], name=" Run 1 ")
    assert data["total_executions"] == 10
    assert [e["model_id"] for e in data["evaluations"]] == [world.tiny.model_id,
                                                            world.small.model_id]

    evaluations = world.db.scalars(select(models.Evaluation)).all()
    assert len(evaluations) == 2
    assert {e.batch_id for e in evaluations} == {data["batch_id"]}
    assert all(e.status == EvalStatus.EN_COLA and e.name == "Run 1" for e in evaluations)
    assert all(e.model_snapshot == {} for e in evaluations)
    snapshot = evaluations[0].config_snapshot
    assert snapshot["mode"] == "quick"
    assert snapshot["rate_limit_ms"] == 0
    entry = snapshot["tests"][0]
    assert entry["key"] == "ALP-01" and entry["scorer"] == "mcq_letter"
    assert entry["solver"] == "generate"
    assert entry["params"]["num_predict"] == 8 and entry["params"]["seed"] == 42
    assert len(entry["item_ids"]) == 5

    executions = world.db.scalars(select(models.Execution)).all()
    assert len(executions) == 10
    assert all(e.status == ExecStatus.PENDIENTE and e.attempts == 0 for e in executions)
    first = executions[0]
    assert first.messages[0] == {"role": "system", "content": "Answer with the letter only."}
    assert first.prompt == first.messages[-1]["content"]
    assert first.prompt.startswith("Question: Question")
    assert "A) Yes\nB) No" in first.prompt
    assert {e.item_id for e in executions} == set(entry["item_ids"])

    logs = world.db.scalars(select(models.EvaluationLog)).all()
    assert [log.event for log in logs] == ["BATCH_QUEUED"]


def test_create_full_mode_with_repetitions(world: World) -> None:
    world.labels.param_overrides = {"repetitions": 3}
    world.db.commit()
    data = world.create(mode="full", test_ids=[world.mcq.test_id, world.labels.test_id])
    assert data["total_executions"] == 12 + 4 * 3
    repeats = world.db.scalars(
        select(models.Execution.repeat_index).where(
            models.Execution.test_id == world.labels.test_id
        )
    ).all()
    assert sorted(repeats) == [0] * 4 + [1] * 4 + [2] * 4


def test_repetitions_get_distinct_seeds(world: World) -> None:
    world.labels.param_overrides = {"repetitions": 3, "seed": 100}
    world.db.commit()
    world.create(test_ids=[world.labels.test_id])
    rows = world.db.execute(
        select(models.Execution.item_id, models.Execution.repeat_index,
               models.Execution.parameters)
    ).all()
    assert rows
    for _, repeat_index, parameters in rows:
        assert parameters["seed"] == 100 + repeat_index
    snapshot = world.db.scalar(select(models.Evaluation.config_snapshot))
    assert snapshot["tests"][0]["params"]["seed"] == 100


def test_admin_repetitions_override_scales_preview_and_executions(
    world: World, ollama_up: None
) -> None:
    # Repetitions and seed set by the admin as the test's default parameters.
    world.mcq.param_overrides = {"repetitions": 3, "seed": 50}
    world.db.commit()

    preview = api_call("POST", "/api/evaluations/preview", payload=world.body(),
                       cookie=world.alice_cookie)
    assert preview.status_code == 200, preview.text
    data = preview.json()
    (mcq,) = data["tests"]
    assert (mcq["items_selected"], mcq["repetitions"], mcq["calls_per_model"]) == (5, 3, 15)
    assert data["total_calls"] == 15
    # 2 s per call × 0.15 (1b model) × 15 executions, plus 3 s model load.
    assert mcq["estimated_seconds_per_model"] == pytest.approx(4.5)
    assert data["estimated_seconds"] == pytest.approx(4.5 + 3.0)

    created = world.create()
    assert created["total_executions"] == 15
    rows = world.db.execute(
        select(models.Execution.item_id, models.Execution.repeat_index,
               models.Execution.parameters)
    ).all()
    per_item: dict[int, list[int]] = {}
    for item_id, repeat_index, parameters in rows:
        assert parameters["seed"] == 50 + repeat_index
        per_item.setdefault(item_id, []).append(repeat_index)
    assert len(per_item) == 5
    assert all(sorted(repeats) == [0, 1, 2] for repeats in per_item.values())
    snapshot = world.db.scalar(select(models.Evaluation.config_snapshot))
    assert snapshot["tests"][0]["params"]["repetitions"] == 3

    # DEC-23: a run cannot override the admin default; only the admin can change it.
    response = api_call(
        "POST", "/api/evaluations",
        payload=world.body(params={str(world.mcq.test_id): {"repetitions": 1}}),
        cookie=world.alice_cookie,
    )
    assert response.status_code == 422
    assert response.json()["detail"] == PER_RUN_PARAMS_REJECTED
    world.mcq.param_overrides = {"repetitions": 1}
    world.db.commit()
    again = world.create()
    assert again["total_executions"] == 5


def test_create_rejects_too_many_executions(world: World, monkeypatch) -> None:
    from app.routers import evaluations as router

    monkeypatch.setattr(router, "MAX_EXECUTIONS", 9)
    response = api_call("POST", "/api/evaluations",
                        payload=world.body(model_ids=[world.tiny.model_id, world.small.model_id]),
                        cookie=world.alice_cookie)
    assert response.status_code == 422
    assert response.json()["detail"] == "An evaluation can have at most 9 executions."
    assert count(world.db, models.Evaluation) == 0


# --------------------------------------------------------------------------- history & detail


def test_history_lists_batches_newest_first_and_excludes_deleted(world: World) -> None:
    first = world.create()["batch_id"]
    second = world.create(model_ids=[world.tiny.model_id, world.small.model_id])["batch_id"]
    later = datetime.now(timezone.utc) + timedelta(minutes=1)
    for evaluation in world.db.scalars(
        select(models.Evaluation).where(models.Evaluation.batch_id == second)
    ):
        evaluation.timestamp = later
    world.db.commit()

    history = api_call("GET", "/api/evaluations", cookie=world.alice_cookie).json()
    assert [batch["batch_id"] for batch in history] == [second, first]
    assert history[0]["status"] == "EN_COLA"
    assert history[0]["progress"] == {"total": 10, "done": 0, "errors": 0, "pending": 10}
    assert history[0]["tests"] == [
        {"test_id": world.mcq.test_id, "key": "ALP-01", "name": "Test ALP-01"}
    ]
    assert [m["model_name"] for m in history[0]["models"]] == ["Tiny", "Small"]

    for evaluation in world.db.scalars(
        select(models.Evaluation).where(models.Evaluation.batch_id == first)
    ):
        evaluation.is_active = False
    world.db.commit()
    history = api_call("GET", "/api/evaluations", cookie=world.alice_cookie).json()
    assert [batch["batch_id"] for batch in history] == [second]


def test_history_active_filter_returns_only_queued_or_running_batches(world: World) -> None:
    # Two models: one finished, one still queued -> the batch is still running.
    mixed = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    finished = world.create()
    deleted = world.create()
    queued = world.create()
    now = datetime.now(timezone.utc)
    set_times(world, mixed["evaluations"][0]["eval_id"], EvalStatus.TERMINADA, now, now)
    set_times(world, finished["evaluations"][0]["eval_id"], EvalStatus.TERMINADA, now, now)
    world.db.get(models.Evaluation, deleted["evaluations"][0]["eval_id"]).is_active = False
    world.db.commit()

    path = "/api/evaluations?active=true"
    active = api_call("GET", path, cookie=world.alice_cookie).json()
    assert [batch["batch_id"] for batch in active] == [queued["batch_id"], mixed["batch_id"]]
    assert [batch["status"] for batch in active] == ["EN_COLA", "EN_EJECUCION"]
    # Finished siblings stay in the batch, so its status and progress match the full list.
    full = {b["batch_id"]: b for b in api_call("GET", "/api/evaluations",
                                               cookie=world.alice_cookie).json()}
    for key in ("status", "progress", "tests"):
        assert active[1][key] == full[mixed["batch_id"]][key]
    assert [m["status"] for m in active[1]["models"]] == ["TERMINADA", "EN_COLA"]

    # Other users never see them; nothing active means an empty list.
    assert api_call("GET", path, cookie=world.bob_cookie).json() == []
    set_times(world, mixed["evaluations"][1]["eval_id"], EvalStatus.CANCELADA, now, now)
    set_times(world, queued["evaluations"][0]["eval_id"], EvalStatus.FALLIDA, now, now)
    assert api_call("GET", path, cookie=world.alice_cookie).json() == []
    assert len(api_call("GET", "/api/evaluations?active=false",
                        cookie=world.alice_cookie).json()) == 3


def mark_outcomes(world: World, eval_id: int) -> list[models.Execution]:
    executions = world.db.scalars(
        select(models.Execution).where(models.Execution.eval_id == eval_id)
        .order_by(models.Execution.exec_id)
    ).all()
    outcomes = [models.ResultOutcome.CORRECTA, models.ResultOutcome.CORRECTA,
                models.ResultOutcome.FORMATO_INVALIDO]
    for execution, outcome in zip(executions, outcomes):
        execution.status = ExecStatus.TERMINADA
        execution.response_text = "A"
        world.db.add(models.Result(eval_id=eval_id, exec_id=execution.exec_id,
                                   scorer="mcq_letter", outcome=outcome, score=1.0))
    executions[3].status = ExecStatus.ERROR
    executions[3].error_kind = "PERMANENT"
    executions[4].status = ExecStatus.OMITIDA
    world.db.commit()
    return executions


def test_detail_counts_per_evaluation_and_test(world: World) -> None:
    batch = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    first_eval = batch["evaluations"][0]["eval_id"]
    mark_outcomes(world, first_eval)
    world.db.get(models.Evaluation, first_eval).status = EvalStatus.TERMINADA
    world.db.commit()

    response = api_call("GET", f"/api/evaluations/{batch['batch_id']}", cookie=world.alice_cookie)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "EN_EJECUCION"
    assert data["worker_alive"] is False
    assert data["progress"] == {"total": 10, "done": 3, "errors": 2, "pending": 5}
    assert data["config_snapshot"]["mode"] == "quick"
    assert [e["progress"]["done"] for e in data["evaluations"]] == [3, 0]
    first_counts = next(c for c in data["counts"] if c["eval_id"] == first_eval)
    assert first_counts == {
        "eval_id": first_eval, "test_id": world.mcq.test_id, "test_key": "ALP-01",
        "CORRECTA": 2, "INCORRECTA": 0, "ABSTENCION": 0, "FORMATO_INVALIDO": 1,
        "ERROR": 1, "OMITIDA": 1, "total": 5,
    }


def test_executions_filters_and_pagination(world: World) -> None:
    batch = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    batch_id = batch["batch_id"]
    first_eval = batch["evaluations"][0]["eval_id"]
    mark_outcomes(world, first_eval)

    def page(query: str = "") -> dict:
        response = api_call("GET", f"/api/evaluations/{batch_id}/executions{query}",
                            cookie=world.alice_cookie)
        assert response.status_code == 200, response.text
        return response.json()

    everything = page()
    assert everything["total"] == 10 and len(everything["items"]) == 10
    assert page("?limit=3&offset=8")["total"] == 10
    assert len(page("?limit=3&offset=8")["items"]) == 2
    assert page(f"?eval_id={first_eval}")["total"] == 5
    assert page(f"?test_id={world.mcq.test_id}")["total"] == 10
    errors = page("?status=ERROR")
    assert errors["total"] == 1 and errors["items"][0]["error_kind"] == "PERMANENT"
    correct = page("?outcome=CORRECTA")
    assert correct["total"] == 2
    item = correct["items"][0]
    assert item["model_name"] == "Tiny" and item["test_key"] == "ALP-01"
    assert item["item_external_id"].startswith("ALP-01-")
    assert item["outcome"] == "CORRECTA" and item["score"] == 1.0
    assert item["response_text"] == "A"
    assert item["messages"][-1]["content"] == item["prompt"]
    assert api_call("GET", f"/api/evaluations/{batch_id}/executions?limit=101",
                    cookie=world.alice_cookie).status_code == 422


def test_logs_newest_first(world: World) -> None:
    batch_id = world.create()["batch_id"]
    api_call("POST", f"/api/evaluations/{batch_id}/cancel", cookie=world.alice_cookie)
    logs = api_call("GET", f"/api/evaluations/{batch_id}/logs", cookie=world.alice_cookie).json()
    assert [log["event"] for log in logs] == ["CANCEL_REQUESTED", "BATCH_QUEUED"]
    assert api_call("GET", f"/api/evaluations/{batch_id}/logs?limit=201",
                    cookie=world.alice_cookie).status_code == 422


# --------------------------------------------------------------------------- cancel & delete


def test_cancel_queued_evaluation_is_immediate(world: World) -> None:
    batch_id = world.create()["batch_id"]
    response = api_call("POST", f"/api/evaluations/{batch_id}/cancel", cookie=world.alice_cookie)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "CANCELADA"
    assert data["models"][0]["status"] == "CANCELADA"
    assert data["progress"] == {"total": 5, "done": 0, "errors": 5, "pending": 0}
    statuses = set(world.db.scalars(select(models.Execution.status)))
    assert statuses == {ExecStatus.OMITIDA}


def test_cancel_running_evaluation_requests_stop(world: World) -> None:
    batch = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    running = world.db.get(models.Evaluation, batch["evaluations"][0]["eval_id"])
    running.status = EvalStatus.EN_EJECUCION
    world.db.commit()

    response = api_call("POST", f"/api/evaluations/{batch['batch_id']}/cancel",
                        cookie=world.alice_cookie)
    data = response.json()
    assert data["status"] == "EN_EJECUCION"
    assert [m["status"] for m in data["models"]] == ["EN_EJECUCION", "CANCELADA"]
    world.db.refresh(running)
    assert running.cancel_requested is True


def test_delete_requires_a_stopped_batch(world: World) -> None:
    batch_id = world.create()["batch_id"]
    response = api_call("DELETE", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie)
    assert response.status_code == 409
    assert response.json()["detail"] == "Stop the evaluation before deleting it."

    api_call("POST", f"/api/evaluations/{batch_id}/cancel", cookie=world.alice_cookie)
    response = api_call("DELETE", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie)
    assert response.status_code == 204
    assert api_call("GET", f"/api/evaluations/{batch_id}",
                    cookie=world.alice_cookie).status_code == 404
    assert world.db.scalar(select(models.Evaluation.is_active)) is False


# --------------------------------------------------------------------------- durations


def set_times(world: World, eval_id: int, status: EvalStatus,
              started: datetime | None, finished: datetime | None) -> None:
    evaluation = world.db.get(models.Evaluation, eval_id)
    evaluation.status = status
    evaluation.started_at = started
    evaluation.finished_at = finished
    world.db.commit()


def test_durations_of_finished_failed_and_cancelled_runs(world: World) -> None:
    batch = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    batch_id = batch["batch_id"]
    tiny_eval, small_eval = (e["eval_id"] for e in batch["evaluations"])
    start = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    set_times(world, tiny_eval, EvalStatus.TERMINADA,
              start, start + timedelta(minutes=1, seconds=4, milliseconds=250))
    set_times(world, small_eval, EvalStatus.FALLIDA,
              start + timedelta(minutes=2), start + timedelta(minutes=2, seconds=12.4))

    detail = api_call("GET", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie).json()
    assert [e["duration_seconds"] for e in detail["evaluations"]] == [64.25, 12.4]
    assert [m["duration_seconds"] for m in detail["models"]] == [64.25, 12.4]
    # Wall clock from the first start to the last finish, gaps included.
    assert detail["duration_seconds"] == 132.4
    assert detail["started_at"].startswith("2026-01-01T10:00:00")
    assert detail["finished_at"].startswith("2026-01-01T10:02:12.4")

    history = api_call("GET", "/api/evaluations", cookie=world.alice_cookie).json()
    assert history[0]["duration_seconds"] == 132.4
    assert [m["duration_seconds"] for m in history[0]["models"]] == [64.25, 12.4]

    # A run cancelled mid-way counts until the moment it stopped.
    set_times(world, small_eval, EvalStatus.CANCELADA,
              start + timedelta(minutes=2), start + timedelta(minutes=2, seconds=30))
    detail = api_call("GET", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie).json()
    assert [e["duration_seconds"] for e in detail["evaluations"]] == [64.25, 30.0]
    assert detail["duration_seconds"] == 150.0


def test_durations_while_queued_and_running(world: World) -> None:
    batch = world.create(model_ids=[world.tiny.model_id, world.small.model_id])
    batch_id = batch["batch_id"]
    tiny_eval = batch["evaluations"][0]["eval_id"]

    detail = api_call("GET", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie).json()
    assert detail["duration_seconds"] is None and detail["started_at"] is None
    assert [e["duration_seconds"] for e in detail["evaluations"]] == [None, None]

    started = datetime.now(timezone.utc) - timedelta(seconds=90)
    set_times(world, tiny_eval, EvalStatus.EN_EJECUCION, started, None)
    detail = api_call("GET", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie).json()
    running, queued = detail["evaluations"]
    assert 90 <= running["duration_seconds"] < 120
    assert queued["duration_seconds"] is None
    assert 90 <= detail["duration_seconds"] < 120
    assert detail["finished_at"] is None


def test_cancelled_while_queued_has_no_duration(world: World) -> None:
    batch_id = world.create()["batch_id"]
    data = api_call("POST", f"/api/evaluations/{batch_id}/cancel",
                    cookie=world.alice_cookie).json()
    assert data["models"][0]["duration_seconds"] is None
    assert data["duration_seconds"] is None
    detail = api_call("GET", f"/api/evaluations/{batch_id}", cookie=world.alice_cookie).json()
    assert detail["evaluations"][0]["finished_at"] is not None
    assert detail["evaluations"][0]["duration_seconds"] is None


# --------------------------------------------------------------------------- worker health


def test_worker_health(world: World) -> None:
    response = api_call("GET", "/api/worker/health", cookie=world.alice_cookie)
    assert response.json() == {"alive": False, "heartbeat_at": None, "current_eval_id": None}

    status = models.WorkerStatus(worker_id="main", pid=1,
                                 heartbeat_at=datetime.now(timezone.utc), current_eval_id=7)
    world.db.add(status)
    world.db.commit()
    data = api_call("GET", "/api/worker/health", cookie=world.alice_cookie).json()
    assert data["alive"] is True and data["current_eval_id"] == 7

    status.heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=45)
    world.db.commit()
    assert api_call("GET", "/api/worker/health",
                    cookie=world.alice_cookie).json()["alive"] is False


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["EN_COLA", "EN_COLA"], "EN_COLA"),
        (["EN_EJECUCION", "EN_COLA"], "EN_EJECUCION"),
        (["TERMINADA", "EN_COLA"], "EN_EJECUCION"),
        (["CANCELADA", "EN_EJECUCION"], "EN_EJECUCION"),
        (["CANCELADA", "TERMINADA"], "CANCELADA"),
        (["FALLIDA", "FALLIDA"], "FALLIDA"),
        (["FALLIDA", "TERMINADA"], "TERMINADA"),
    ],
)
def test_batch_status_rules(statuses: list[str], expected: str) -> None:
    assert batch_status(statuses) == expected
