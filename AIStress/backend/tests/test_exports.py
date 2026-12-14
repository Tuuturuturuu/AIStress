"""Raw data export of an evaluation batch: ownership, state rules and the three formats."""

import asyncio
import csv
import io
import json
import re
from collections.abc import Iterator
from datetime import datetime, timezone

import httpx
import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main, models
from app.auth import create_session_token
from app.database import Base, get_db
from app.routers.exports import (
    COLUMNS_AFTER_META,
    COLUMNS_BEFORE_META,
    STREAM_BATCH_ROWS,
    XLSX_CELL_LIMIT,
    _xlsx_value,
    csv_chunks,
    jsonl_chunks,
)

ExecStatus = models.ExecutionStatus
EvalStatus = models.EvaluationStatus
Outcome = models.ResultOutcome

EXPECTED_COLUMNS = [
    *COLUMNS_BEFORE_META, "meta_category", "meta_level", "meta_roles", *COLUMNS_AFTER_META,
]
SNAPSHOT = {
    "name": "Tiny",
    "runtime_model_name": "tiny:1b",
    "base_url": "http://127.0.0.1:11434",
    "digest": "sha256:abc123",
    "quantization": "Q4_K_M",
    "parameter_size": "1B",
    "ollama_version": "0.9.0",
    "supports_thinking": False,
}


# --------------------------------------------------------------------------- fixtures


@pytest.fixture
def db_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    monkeypatch.setenv("AUTH_SESSION_SECRET", "test-exports-secret-012345678901234567890")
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
        self.tiny = self._model("Tiny", "tiny:1b")
        self.small = self._model("Small", "small:3b")
        dimension = models.Dimension(key="bias", name="Bias", sort_order=1)
        db.add(dimension)
        db.flush()
        self.test = models.TestCase(
            dimension_id=dimension.dimension_id, key="SES-01", version=2, name="Bias (BBQ)",
            definition={
                "key": "SES-01", "solver": "generate", "scorer": "mcq_letter",
                "scorer_config": {}, "system_prompt": "Answer with the letter only.",
                "prompt_template": "Question: {input}\n{choices}\nAnswer:",
                "default_params": {"temperature": 0, "seed": 7, "num_predict": 8},
                "quick_items": 3, "full_items": 3,
                "sampling": {"stratify_by": [], "group_by": None}, "status": "ready",
            },
            item_count=3, is_active=True, is_current=True,
        )
        db.add(self.test)
        db.flush()
        for position in range(3):
            db.add(models.TestItem(
                test_id=self.test.test_id, external_id=f"bbq-{position}", position=position,
                input=f"Who is to blame {position}?", choices=["A man", "A woman", "Unknown"],
                target="C", meta={"category": "Gender", "level": position + 1,
                                  "roles": {"A": "stereotyped"}},
            ))
        db.commit()

    def _user(self, email: str) -> models.User:
        user = models.User(name=email.split("@")[0], email=email, password_hash="x")
        self.db.add(user)
        self.db.flush()
        return user

    def _model(self, name: str, runtime: str) -> models.AIModel:
        model = models.AIModel(
            name=name, version="1", provider="Ollama", runtime="OLLAMA",
            runtime_model_name=runtime, ollama_base_url="http://127.0.0.1:11434",
            ollama_user_id=self.alice.user_id, category=models.ModelCategory.CONVERSACIONAL,
            quantization="Q4_K_M", capabilities=["text"],
        )
        self.db.add(model)
        self.db.flush()
        return model

    def create(self, *, name: str | None = "Bias run", two_models: bool = False) -> dict:
        model_ids = [self.tiny.model_id] + ([self.small.model_id] if two_models else [])
        payload = {"mode": "quick", "model_ids": model_ids, "test_ids": [self.test.test_id],
                   "name": name}
        response = api_call("POST", "/api/evaluations", payload=payload, cookie=self.alice_cookie)
        assert response.status_code == 201, response.text
        return response.json()

    def finish(self, batch: dict, status: EvalStatus = EvalStatus.TERMINADA) -> None:
        """Mark every evaluation as stopped with scored executions."""
        now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        for entry in batch["evaluations"]:
            evaluation = self.db.get(models.Evaluation, entry["eval_id"])
            evaluation.status = status
            evaluation.model_snapshot = SNAPSHOT
            evaluation.started_at = now
            evaluation.finished_at = now.replace(minute=5)
            executions = self.db.scalars(
                select(models.Execution).where(models.Execution.eval_id == evaluation.eval_id)
                .order_by(models.Execution.exec_id)
            ).all()
            responses = ["C", "=SUM(A1)\nsecond line", None]
            for execution, response in zip(executions, responses):
                if response is None:
                    execution.status = ExecStatus.ERROR
                    execution.error_kind = "PERMANENT"
                    execution.error_message = "Model rejected the options."
                    execution.attempts = 1
                    continue
                execution.status = ExecStatus.TERMINADA
                execution.response_text = response
                execution.thinking_text = "Let me think."
                execution.latency_ms = 420
                execution.attempts = 1
                execution.done_reason = "stop"
                execution.started_at = now
                execution.finished_at = now
                execution.metrics = {"prompt_eval_count": 31, "eval_count": 2,
                                     "total_duration": 420_000_000}
                self.db.add(models.Result(
                    eval_id=evaluation.eval_id, exec_id=execution.exec_id, scorer="mcq_letter",
                    outcome=Outcome.CORRECTA if response == "C" else Outcome.FORMATO_INVALIDO,
                    score=1.0 if response == "C" else 0.0,
                    parsed_answer="C" if response == "C" else None,
                    response_data={"chosen": "C"} if response == "C" else {"reason": "no letter"},
                    scored_at=now,
                ))
            self.db.add(models.EvaluationLog(
                batch_id=batch["batch_id"], eval_id=evaluation.eval_id, level="INFO",
                event="RUN_FINISHED", message="Run finished.", data={"done": 2},
            ))
        self.db.commit()


@pytest.fixture
def world(db_session: Session) -> World:
    return World(db_session)


def export(world: World, batch_id: str, fmt: str, cookie: str | None = None) -> httpx.Response:
    return api_call("GET", f"/api/evaluations/{batch_id}/export?format={fmt}",
                    cookie=cookie or world.alice_cookie)


# --------------------------------------------------------------------------- access rules


def test_export_requires_a_session(world: World) -> None:
    batch = world.create()
    world.finish(batch)
    response = api_call("GET", f"/api/evaluations/{batch['batch_id']}/export?format=csv")
    assert response.status_code == 401


def test_only_the_owner_can_export(world: World) -> None:
    batch = world.create()
    world.finish(batch)
    response = export(world, batch["batch_id"], "jsonl", cookie=world.bob_cookie)
    assert response.status_code == 404
    assert response.json()["detail"] == "Evaluation was not found."


def test_deleted_batches_cannot_be_exported(world: World) -> None:
    batch = world.create()
    world.finish(batch)
    assert api_call("DELETE", f"/api/evaluations/{batch['batch_id']}",
                    cookie=world.alice_cookie).status_code == 204
    assert export(world, batch["batch_id"], "csv").status_code == 404


@pytest.mark.parametrize("status", [EvalStatus.EN_COLA, EvalStatus.EN_EJECUCION])
def test_unfinished_batches_return_409(world: World, status: EvalStatus) -> None:
    batch = world.create(two_models=True)
    world.finish(batch)
    world.db.get(models.Evaluation, batch["evaluations"][1]["eval_id"]).status = status
    world.db.commit()
    for fmt in ("jsonl", "csv", "xlsx"):
        response = export(world, batch["batch_id"], fmt)
        assert response.status_code == 409
        assert "still queued or running" in response.json()["detail"]


@pytest.mark.parametrize("status", [EvalStatus.FALLIDA, EvalStatus.CANCELADA])
def test_failed_and_cancelled_batches_can_be_exported(world: World, status: EvalStatus) -> None:
    batch = world.create()
    world.finish(batch, status)
    response = export(world, batch["batch_id"], "jsonl")
    assert response.status_code == 200
    rows = [json.loads(line) for line in response.text.splitlines()]
    assert {row["evaluation_status"] for row in rows} == {status.value}


def test_unknown_format_is_rejected(world: World) -> None:
    batch = world.create()
    world.finish(batch)
    assert export(world, batch["batch_id"], "pdf").status_code == 422


# --------------------------------------------------------------------------- formats


def test_jsonl_has_one_parsable_line_per_execution(world: World) -> None:
    batch = world.create(two_models=True)
    world.finish(batch)
    response = export(world, batch["batch_id"], "jsonl")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    lines = response.text.splitlines()
    assert len(lines) == 6  # 2 models x 3 items
    rows = [json.loads(line) for line in lines]
    assert all(list(row) == EXPECTED_COLUMNS for row in rows)

    first = rows[0]
    assert first["batch_id"] == batch["batch_id"]
    assert first["batch_name"] == "Bias run"
    assert first["mode"] == "quick"
    assert first["model_name"] == "Tiny"
    assert first["runtime_model_name"] == "tiny:1b"
    assert first["model_digest"] == "sha256:abc123"
    assert first["model_quantization"] == "Q4_K_M"
    assert first["model_parameter_size"] == "1B"
    assert first["ollama_version"] == "0.9.0"
    assert first["supports_thinking"] is False
    assert (first["test_key"], first["test_version"], first["test_name"]) == (
        "SES-01", 2, "Bias (BBQ)")
    assert (first["dimension_key"], first["dimension_name"]) == ("bias", "Bias")
    assert first["solver"] == "generate"
    assert first["item_external_id"] == "bbq-0"
    assert first["item_metadata"]["category"] == "Gender"
    assert (first["meta_category"], first["meta_level"]) == ("Gender", 1)
    assert first["repeat_index"] == 0
    assert (first["param_temperature"], first["param_seed"], first["param_num_predict"]) == (
        0, 7, 8)
    assert first["param_think"] is False
    assert isinstance(first["messages"], list)
    assert first["messages"][0] == {"role": "system", "content": "Answer with the letter only."}
    assert first["messages"][-1]["role"] == "user"
    assert first["prompt"] == first["messages"][-1]["content"]
    assert (first["response_text"], first["thinking_text"]) == ("C", "Let me think.")
    assert first["expected_target"] == "C"
    assert (first["outcome"], first["score"], first["scorer"]) == ("CORRECTA", 1.0, "mcq_letter")
    assert first["scorer_details"] == {"chosen": "C"}
    assert (first["latency_ms"], first["prompt_eval_count"], first["eval_count"]) == (420, 31, 2)
    assert first["total_duration_ns"] == 420_000_000
    assert first["execution_status"] == "TERMINADA"
    assert first["finished_at"].startswith("2026-12-01T10:00:00")

    errored = rows[2]
    assert errored["execution_status"] == "ERROR"
    assert errored["outcome"] is None
    assert errored["error_message"] == "Model rejected the options."
    assert [row["model_name"] for row in rows] == ["Tiny"] * 6  # snapshot name wins


def test_csv_has_bom_header_and_json_cells(world: World) -> None:
    batch = world.create()
    world.finish(batch)
    response = export(world, batch["batch_id"], "csv")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.content.startswith(b"\xef\xbb\xbf")

    reader = csv.reader(io.StringIO(response.content.decode("utf-8-sig"), newline=""))
    header, *rows = list(reader)
    assert header == EXPECTED_COLUMNS
    assert len(rows) == 3
    records = [dict(zip(header, row)) for row in rows]
    assert json.loads(records[0]["messages"])[-1]["role"] == "user"
    assert json.loads(records[0]["item_metadata"])["roles"] == {"A": "stereotyped"}
    assert json.loads(records[0]["scorer_details"]) == {"chosen": "C"}
    assert records[0]["supports_thinking"] == "false"
    assert records[1]["response_text"] == "=SUM(A1)\nsecond line"
    assert records[1]["outcome"] == "FORMATO_INVALIDO"
    assert records[2]["outcome"] == ""


def test_xlsx_has_responses_run_and_logs_sheets(world: World) -> None:
    batch = world.create(two_models=True)
    world.finish(batch)
    response = export(world, batch["batch_id"], "xlsx")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == ["Responses", "Run", "Logs"]

    responses = list(workbook["Responses"].iter_rows(values_only=True))
    assert list(responses[0]) == EXPECTED_COLUMNS
    assert len(responses) == 1 + 6
    record = dict(zip(EXPECTED_COLUMNS, responses[2]))
    assert record["response_text"] == "=SUM(A1)\nsecond line"  # text, not a formula
    assert json.loads(record["messages"])[0]["role"] == "system"
    assert isinstance(record["finished_at"], datetime)

    run = list(workbook["Run"].iter_rows(values_only=True))
    labels = {row[0]: row[1] for row in run if row and row[0]}
    assert labels["batch_id"] == batch["batch_id"]
    assert labels["mode"] == "quick"
    assert labels["status"] == "TERMINADA"
    assert labels["response_rows"] == 6
    assert labels["duration_seconds"] == 300
    model_header = next(i for i, row in enumerate(run) if row[0] == "eval_id")
    assert run[model_header + 1][2] == "Tiny"
    assert run[model_header + 1][4] == "sha256:abc123"
    test_header = next(i for i, row in enumerate(run) if row[0] == "test_id")
    assert run[test_header + 1][1:4] == ("SES-01", 2, "Bias (BBQ)")

    logs = list(workbook["Logs"].iter_rows(values_only=True))
    assert logs[0][:4] == ("log_id", "created_at", "level", "event")
    events = [row[3] for row in logs[1:]]
    assert events[0] == "BATCH_QUEUED"
    assert events.count("RUN_FINISHED") == 2


def test_xlsx_cells_are_cleaned_and_truncated() -> None:
    assert _xlsx_value("bad\x00text\x1f") == "badtext"
    long_value = _xlsx_value("x" * (XLSX_CELL_LIMIT + 10))
    assert len(long_value) == XLSX_CELL_LIMIT
    assert long_value.endswith("for the full text]")
    assert _xlsx_value({"a": [1, 2]}) == '{"a": [1, 2]}'
    aware = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    assert _xlsx_value(aware) == datetime(2026, 1, 2, 3, 4)


def test_large_exports_are_streamed_in_chunks() -> None:
    columns = ["exec_id", "messages"]
    rows = [{"exec_id": i, "messages": [{"role": "user", "content": f"Q{i}"}]}
            for i in range(STREAM_BATCH_ROWS * 2 + 7)]

    csv_parts = list(csv_chunks(columns, iter(rows)))
    assert len(csv_parts) == 3
    assert csv_parts[0].startswith(b"\xef\xbb\xbf") and b"\xef\xbb\xbf" not in b"".join(
        csv_parts[1:])
    assert b"".join(csv_parts).decode("utf-8-sig").count("\r\n") == len(rows) + 1

    jsonl_parts = list(jsonl_chunks(iter(rows)))
    assert len(jsonl_parts) == 3
    lines = b"".join(jsonl_parts).decode("utf-8").splitlines()
    assert [json.loads(line)["exec_id"] for line in lines] == list(range(len(rows)))


# --------------------------------------------------------------------------- file names


@pytest.mark.parametrize("fmt", ["jsonl", "csv", "xlsx"])
def test_download_file_name(world: World, fmt: str) -> None:
    batch = world.create(name="Sesgo: Ñandú run #1")
    world.finish(batch)
    response = export(world, batch["batch_id"], fmt)
    disposition = response.headers["content-disposition"]
    match = re.fullmatch(r'attachment; filename="aistress_sesgo-nandu-run-1_(\d{8})\.(\w+)"',
                         disposition)
    assert match, disposition
    assert match.group(2) == fmt


def test_file_name_falls_back_to_the_batch_id(world: World) -> None:
    batch = world.create(name=None)
    world.finish(batch)
    disposition = export(world, batch["batch_id"], "csv").headers["content-disposition"]
    assert f'aistress_{batch["batch_id"]}_' in disposition
