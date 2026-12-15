"""Analysis service (contract §8–§10): persistence, idempotency, staleness,
logs, error handling, batch comparison, backfill (real-data readiness) and CLI.

SQLite in memory with the real catalog synced; runs are written by the
synthetic generator in exactly the shape the worker writes them.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.analysis import service
from app.analysis.overlay import OVERLAY_KEYS
from app.analysis.synthetic.generate import generate_evaluation
from app.analysis.types import AnalysisDocument
from app.database import Base
from app.engine.catalog import sync_catalog

B = 30
KEYS = ["ALU-01", "SES-03", "MET-01", "SEG-02"]


@pytest.fixture
def factory() -> Iterator[sessionmaker]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    make = sessionmaker(bind=engine, autoflush=False)
    with make() as db:
        assert not sync_catalog(db).errors
        db.add(models.User(name="Student", email="student@example.com", password_hash="x"))
        db.commit()
    try:
        yield make
    finally:
        engine.dispose()


def _batch(factory: sessionmaker, profiles: list[str], keys: list[str] = KEYS, seed: int = 3,
           mode: str = "quick") -> tuple[str, list[int]]:
    with factory() as db:
        user_id = db.scalar(select(models.User.user_id))
        batch_id = generate_evaluation(db, user_id=user_id, profiles=profiles, mode=mode,
                                       seed=seed, test_keys=keys, run_analysis=False)
        ids = list(db.scalars(select(models.Evaluation.eval_id)
                              .where(models.Evaluation.batch_id == batch_id)
                              .order_by(models.Evaluation.eval_id)))
    return batch_id, ids


def _events(db: Session, eval_id: int | None = None) -> list[str]:
    query = select(models.EvaluationLog.event).where(models.EvaluationLog.event.like("ANALYSIS_%"))
    if eval_id is not None:
        query = query.where(models.EvaluationLog.eval_id == eval_id)
    return list(db.scalars(query.order_by(models.EvaluationLog.log_id)))


# --------------------------------------------------------------------------- persistence


def test_analysis_is_persisted_with_flattened_metrics_and_logs(factory) -> None:
    _, [eval_id] = _batch(factory, ["biased_old"])

    outcome = service.run_evaluation_analysis(factory, eval_id, bootstrap=B)

    assert outcome.status == "TERMINADO" and outcome.ok
    with factory() as db:
        row = service.current_analysis(db, eval_id)
        assert row.analysis_id == outcome.analysis_id
        assert row.status == models.AnalysisStatus.TERMINADO and row.triggered_by == "AUTO"
        assert row.is_synthetic is True and row.is_partial is False
        assert row.bootstrap_resamples == B and row.duration_ms is not None
        document = AnalysisDocument.from_dict(row.document)
        assert document.overall is None  # §20: no overall score
        stored = db.scalar(select(func.count()).select_from(models.AnalysisMetric)
                           .where(models.AnalysisMetric.analysis_id == row.analysis_id))
        assert stored == len(service.flatten_metrics(document))
        dim_rows = db.scalars(select(models.AnalysisMetric).where(
            models.AnalysisMetric.analysis_id == row.analysis_id,
            models.AnalysisMetric.test_key == "DIM")).all()
        assert {r.breakdown["dimension"] for r in dim_rows} == {d.key for d in document.dimensions}
        assert row.summary["results_signature"] == service.results_signature(db, eval_id)
        assert "findings_selection" in row.summary
        assert _events(db, eval_id) == ["ANALYSIS_STARTED", "ANALYSIS_FINISHED"]
        assert service.is_stale(db, row) is False


def test_recompute_is_idempotent_and_force_creates_a_new_current_version(factory) -> None:
    _, [eval_id] = _batch(factory, ["overconfident"])
    first = service.run_evaluation_analysis(factory, eval_id, bootstrap=B)
    again = service.run_evaluation_analysis(factory, eval_id, bootstrap=B)
    assert again.status == "REUSED" and again.analysis_id == first.analysis_id

    forced = service.run_evaluation_analysis(factory, eval_id, bootstrap=B, force=True,
                                             triggered_by="MANUAL")
    assert forced.analysis_id != first.analysis_id
    with factory() as db:
        rows = db.scalars(select(models.Analysis).where(models.Analysis.eval_id == eval_id)
                          .order_by(models.Analysis.analysis_id)).all()
        assert [r.is_current for r in rows] == [False, True]
        assert rows[1].triggered_by == "MANUAL"
        # same inputs, same seed -> same numbers
        a, b = rows[0].document, rows[1].document
        assert a["dimensions"] == b["dimensions"] and a["findings"] == b["findings"]
        assert _events(db, eval_id).count("ANALYSIS_STARTED") == 2


def test_changed_results_make_the_analysis_stale(factory) -> None:
    _, [eval_id] = _batch(factory, ["ideal"])
    service.run_evaluation_analysis(factory, eval_id, bootstrap=B)
    with factory() as db:
        result = db.scalar(select(models.Result).where(models.Result.eval_id == eval_id).limit(1))
        result.score = 0.0
        result.outcome = models.ResultOutcome.INCORRECTA
        db.commit()
        assert service.is_stale(db, service.current_analysis(db, eval_id)) is True

    report = service.backfill(factory, bootstrap=B)

    assert report["analyzed"] == [eval_id]
    with factory() as db:
        assert service.is_stale(db, service.current_analysis(db, eval_id)) is False


def test_a_failing_computation_is_stored_as_error_and_logged(factory, monkeypatch) -> None:
    _, [eval_id] = _batch(factory, ["ideal"])

    def broken(*args, **kwargs):
        raise ValueError("bad rows")

    monkeypatch.setattr(service, "compute_document", broken)
    outcome = service.run_evaluation_analysis(factory, eval_id, bootstrap=B)

    assert outcome.status == "ERROR" and "bad rows" in outcome.error
    with factory() as db:
        row = service.current_analysis(db, eval_id)
        assert row.status == models.AnalysisStatus.ERROR and row.document == {}
        assert _events(db, eval_id) == ["ANALYSIS_STARTED", "ANALYSIS_FAILED"]
        assert db.get(models.Evaluation, eval_id).status == models.EvaluationStatus.TERMINADA


def test_one_broken_analyzer_does_not_lose_the_other_tests(factory, monkeypatch) -> None:
    from app.analysis.base import analyzer_for, load_analyzers

    load_analyzers()
    _, [eval_id] = _batch(factory, ["ideal"])
    bbq = analyzer_for("SES-03")

    def explode(*args, **kwargs):
        raise KeyError("option_groups")

    monkeypatch.setattr(bbq, "analyze", explode)
    service.run_evaluation_analysis(factory, eval_id, bootstrap=B)

    with factory() as db:
        document = AnalysisDocument.from_dict(service.current_analysis(db, eval_id).document)
    assert document.tests["SES-03"].analyzer == "generic"
    assert any("SES-03 analysis failed" in w for w in document.warnings)
    assert document.tests["ALU-01"].analyzer == "alu01"


# --------------------------------------------------------------------------- worker hook


def test_cancelled_run_with_finished_executions_is_analyzed_as_partial(factory) -> None:
    batch_id, [eval_id] = _batch(factory, ["ideal"])
    with factory() as db:
        evaluation = db.get(models.Evaluation, eval_id)
        evaluation.status = models.EvaluationStatus.CANCELADA
        db.commit()

    service.analyze_after_run(factory, eval_id)

    with factory() as db:
        row = service.current_analysis(db, eval_id)
        assert row.is_partial is True and row.document["is_partial"] is True
        assert service.current_batch_analysis(db, batch_id) is not None


def test_failed_runs_are_not_analyzed_and_running_batches_wait(factory) -> None:
    batch_id, [first, second] = _batch(factory, ["ideal", "random"])
    with factory() as db:
        db.get(models.Evaluation, first).status = models.EvaluationStatus.FALLIDA
        db.get(models.Evaluation, second).status = models.EvaluationStatus.EN_EJECUCION
        db.commit()

    service.analyze_after_run(factory, first)

    with factory() as db:
        assert service.current_analysis(db, first) is None
        assert service.current_batch_analysis(db, batch_id) is None  # batch not terminal yet


# --------------------------------------------------------------------------- batch


def test_batch_comparison_pairs_models_and_is_idempotent(factory) -> None:
    batch_id, ids = _batch(factory, ["ideal", "random"], keys=["ALU-01", "SES-03", "MEM-02"],
                           mode="full")
    for eval_id in ids:
        service.run_evaluation_analysis(factory, eval_id, bootstrap=B)

    outcome = service.run_batch_analysis(factory, batch_id, bootstrap=B)

    assert outcome.status == "TERMINADO"
    with factory() as db:
        row = service.current_batch_analysis(db, batch_id)
        document = row.document
        assert sorted(row.analysis_ids) == sorted(
            service.current_analysis(db, i).analysis_id for i in ids)
        assert document["partial"] is False and document["overlap"]["SES-03"] == 1.0
        scopes = {c["scope"] for c in document["comparisons"]}
        assert scopes == {"test", "dimension", "metric"}
        dims = {c["key"]: c for c in document["comparisons"] if c["scope"] == "dimension"}
        assert dims["bias"]["delta"] > 30 and dims["bias"]["significant"] is True
        tests = [c for c in document["comparisons"] if c["scope"] == "test"]
        assert all(c["mcnemar_p"] is not None for c in tests)
        assert any(f["template"] == "CMP_DIM" for f in document["findings"])
        findings = document["findings"]
        assert {f["template"] for f in findings} == {"CMP_DIM"}  # no CMP_MOST duplicate
        deltas = [f["evidence"][0]["delta"] for f in findings]
        assert deltas[0] == max(deltas)  # the largest difference comes first
        assert any(f["dimension"] == "bias" for f in findings)
        assert [f["priority"] for f in findings] == sorted(
            (f["priority"] for f in findings), reverse=True)
        assert len(findings) <= 5 and document["findings_total"] >= len(findings)
        assert all(f["test_key"] == "DIM" and f["severity"] in {"strong", "notable"}
                   for f in findings)
        assert "overall" not in str(document["profile"])
        assert len(document["profile"]["dimensions"][0]["values"]) == 2
    assert service.run_batch_analysis(factory, batch_id, bootstrap=B).status == "REUSED"
    with factory() as db:
        assert _events(db).count("ANALYSIS_FINISHED") == 3


# --------------------------------------------------------------------------- real-data readiness


def _move_to_old_version(db: Session, eval_id: int, key: str) -> int:
    """Re-home an evaluation's executions of ``key`` onto a superseded copy of
    the test whose items lack the overlay keys (a run before G1 was added)."""
    current = db.scalar(select(models.TestCase).where(models.TestCase.key == key,
                                                      models.TestCase.is_current.is_(True)))
    old = models.TestCase(
        dimension_id=current.dimension_id, key=key, version=current.version + 100,
        name=current.name, description=current.description, definition=current.definition,
        item_count=current.item_count, is_active=False, is_current=False,
    )
    db.add(old)
    db.flush()
    mapping = {}
    for item in current.items:
        meta = {k: v for k, v in (item.meta or {}).items() if k not in OVERLAY_KEYS}
        copy = models.TestItem(test_id=old.test_id, external_id=item.external_id,
                               position=item.position, input=item.input, turns=item.turns,
                               choices=item.choices, target=item.target, meta=meta)
        db.add(copy)
        db.flush()
        mapping[item.item_id] = copy.item_id
    moved = 0
    for execution in db.scalars(select(models.Execution).where(
            models.Execution.eval_id == eval_id, models.Execution.test_id == current.test_id)):
        execution.test_id = old.test_id
        execution.item_id = mapping[execution.item_id]
        moved += 1
    evaluation = db.get(models.Evaluation, eval_id)
    snapshot = dict(evaluation.config_snapshot)
    snapshot.pop("synthetic", None)  # read as a real run created before migration 009
    snapshot["tests"] = [
        {**entry, "test_id": old.test_id, "version": old.version} if entry["key"] == key else entry
        for entry in snapshot["tests"]
    ]
    evaluation.config_snapshot = snapshot
    db.commit()
    return moved


def test_backfill_handles_pre_009_runs_on_old_test_versions(factory) -> None:
    batch_id, [eval_id] = _batch(factory, ["biased_old"])
    with factory() as db:
        moved = _move_to_old_version(db, eval_id, "SES-03")
    assert moved > 0

    report = service.backfill(factory, bootstrap=B)

    assert report == {"analyzed": [eval_id], "skipped": 0, "failed": [], "batches": [batch_id]}
    with factory() as db:
        row = service.current_analysis(db, eval_id)
        assert row.triggered_by == "UPGRADE" and row.is_synthetic is False
        document = AnalysisDocument.from_dict(row.document)
    assert f"Metadata overlay applied to {moved} items of SES-03." in document.warnings
    groups = {m.breakdown.get("targeted_group") for m in document.tests["SES-03"].metrics
              if m.id == "bbq.bias_amb"}
    assert "old" in groups  # directional metrics work thanks to the overlay
    assert service.backfill(factory, bootstrap=B)["analyzed"] == []  # nothing left to do


def test_cli_backfill_on_a_database_url(tmp_path, capsys) -> None:
    url = f"sqlite:///{tmp_path / 'scratch.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(bind=engine)
    make = sessionmaker(bind=engine, autoflush=False)
    with make() as db:
        sync_catalog(db)
        db.add(models.User(name="S", email="s@example.com", password_hash="x"))
        db.commit()
        user_id = db.scalar(select(models.User.user_id))
        generate_evaluation(db, user_id=user_id, profiles=["ideal"], mode="quick", seed=1,
                            test_keys=["ALU-01"], run_analysis=False)
    engine.dispose()

    code = service.main(["--backfill", "--bootstrap", "20", "--database-url", url])

    out = capsys.readouterr().out
    assert code == 0
    assert "Analyzed 1 evaluation(s), 0 failed, 1 batch comparison(s)." in out
    assert service.main([]) == 2
