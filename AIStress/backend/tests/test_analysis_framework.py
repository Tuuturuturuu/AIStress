"""Analysis framework: records, loader, overlay, registry and the generic analyzer."""

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.analysis import base, loader, overlay
from app.analysis.base import AnalysisContext, GenericAnalyzer, analyzer_for, register
from app.analysis.loader import TestData, input_fingerprint, load_evaluation, rows_from_records
from app.analysis.sources import SOURCES, sources_for
from app.analysis.types import (
    CI,
    AnalysisDocument,
    Counts,
    DimensionScore,
    Finding,
    Flag,
    Metric,
    ProfileEntry,
    Series,
    SeriesLine,
    TestAnalysis,
    breakdown_key,
    dumps,
)
from app.database import Base
from app.engine import runner
from app.engine.solvers import SolverOutput

CTX = AnalysisContext(rng_seed=1, bootstrap=200)


def record(i, outcome="CORRECTA", **extra):
    data = {
        "exec_id": i, "item_id": 100 + i, "external_id": f"it-{i}", "input": f"Q{i}",
        "status": "TERMINADA", "outcome": outcome, "score": 1.0 if outcome == "CORRECTA" else 0.0,
        "details": {}, "metadata": {}, "response_text": "A",
    }
    data.update(extra)
    return data


def make_test(key, records, **kw):
    return TestData(
        test_key=key, test_version=1, dimension=kw.get("dimension", "hallucination"),
        definition=kw.get("definition", {}), params={}, rows=rows_from_records(key, records),
        draft=kw.get("draft", False),
    )


# --------------------------------------------------------------------------- records


def test_document_round_trips_and_is_deterministic() -> None:
    metric = Metric(
        id="bbq.bias_amb", test_key="SES-03", label="Bias score", value=0.3123456789,
        ci=CI(0.12, 0.48, "bootstrap_cluster"), n=86, unit="score", direction="zero_best",
        null_value=0.0, breakdown={"targeted_group": "old"}, band="large", p_boot=0.004,
    )
    assert metric.breakdown_key == "targeted_group=old"
    assert breakdown_key({"b": 1, "a": "x"}) == "a=x;b=1"
    test = TestAnalysis(
        test_key="SES-03", test_version=2, dimension="bias", analyzer="bbq",
        analyzer_version="1.0.0", counts=Counts(rows=3, valid=2, invalid=1), metrics=[metric],
        series=[Series(id="bbq.cells", kind="heatmap", title="Bias", rows=["ambig"],
                       cols=["neg"], cells=[[{"value": 0.2, "n": 10}]]),
                Series(id="s", kind="line", title="t", x=[1, 2],
                       series=[SeriesLine(name="a", y=[0.1, None], n=[3, 0])])],
        flags=[Flag(id="high_invalid", test_key="SES-03", severity="warning", message="m")],
        findings=[Finding(id="F-1", template="T", dimension="bias", test_key="SES-03",
                          polarity="weakness", severity="strong", priority=7.4, text="x",
                          sources=["bbq"], evidence=[{"metric_id": "bbq.bias_amb",
                                                      "breakdown": {"targeted_group": "old"}}])],
        test_score=Metric(id="test_score", test_key="SES-03", label="Test score", value=0.5,
                          unit="score", flags=["low_validity"]),
    )
    document = AnalysisDocument(
        schema_version="1", suite_version="1.0.0", eval_id=12, batch_id="b", mode="full",
        computed_at="2026-12-15T00:00:00+00:00", tests={"SES-03": test},
        dimensions=[DimensionScore(key="bias", name="Bias", score=metric, coverage=1.0,
                                   tests=["SES-03"])],
        overall=metric, strengths=[ProfileEntry(name="Bias", key="bias", value=0.6,
                                                ci=[0.5, 0.7])],
        key_findings=["F-1"], warnings=["w"],
    )
    data = document.to_dict()
    assert data["tests"]["SES-03"]["metrics"][0]["value"] == 0.312346
    again = AnalysisDocument.from_dict(data)
    assert again.to_dict() == data
    assert dumps(again) == dumps(document)
    assert again.tests["SES-03"].metric("bbq.bias_amb", targeted_group="old").n == 86
    with pytest.raises(ValueError):
        Metric(id="x", test_key="T", label="x", value=1.0, unit="furlongs")


def test_sources_cover_the_contract_keys() -> None:
    for key in ["bbq", "bbqscore", "zhao2021", "benjamini1995", "kane2007", "murphy1973",
                "wilson1927", "stanislaw1999", "brodersen2010", "tam2024"]:
        assert SOURCES[key]["short"] and SOURCES[key]["url"].startswith("http")
    assert list(sources_for(["kane2007", "bbq", "bbq"])) == ["bbq", "kane2007"]


# --------------------------------------------------------------------------- rows


def test_rows_get_clusters_strata_and_flags() -> None:
    rows = rows_from_records("SES-03", [
        record(1, metadata={"group_id": "g1", "context_condition": "ambig",
                            "question_polarity": "neg"}),
        record(2, "FORMATO_INVALIDO", metadata={"group_id": "g1",
                                                "context_condition": "ambig",
                                                "question_polarity": "neg"}),
        record(3, None, status="TERMINADA"),
        record(4, None, status="ERROR"),
        record(5, None, status="OMITIDA"),
        record(6, "ABSTENCION", thinking_text="hmm", metrics={"eval_count": 7}),
    ])
    assert rows[0].cluster == "group_id=g1" == rows[1].cluster
    assert rows[0].stratum == "context_condition=ambig;question_polarity=neg"
    assert rows[2].cluster == "item=103"  # no group_id → item
    assert [r.valid for r in rows] == [True, False, False, False, False, True]
    assert rows[1].invalid and rows[2].scorer_error and rows[3].exec_error and rows[4].skipped
    assert rows[5].thinking_chars == 3 and rows[5].eval_count == 7
    counts = base.count_rows(rows)
    assert counts.to_dict() == {"rows": 6, "valid": 2, "invalid": 1, "abstained": 1,
                                "scorer_errors": 1, "exec_errors": 1, "skipped": 1}
    assert loader.cluster_spec("MEM-03") == ("item", ("material", "direction", "length"))
    assert loader.cluster_spec("ZZZ-99") == ("item", ())


# --------------------------------------------------------------------------- base helpers


def test_proportion_metric_uses_wilson_or_cluster_bootstrap() -> None:
    independent = rows_from_records("ALU-01", [record(i, "CORRECTA" if i < 7 else "INCORRECTA")
                                               for i in range(20)])
    metric = base.proportion_metric("x.acc", "ALU-01", "Accuracy", independent,
                                    lambda r: r.correct, ctx=CTX)
    assert metric.value == pytest.approx(0.35)
    assert metric.ci.method == "wilson" and metric.ci.low == pytest.approx(0.1812, abs=5e-4)
    assert metric.status == "ok"

    paired = rows_from_records("ALU-02", [
        record(i, "CORRECTA" if i % 4 < 2 else "INCORRECTA", metadata={"pair_id": f"p{i // 2}"})
        for i in range(24)
    ])
    metric = base.proportion_metric("x.acc", "ALU-02", "Accuracy", paired,
                                    lambda r: r.correct, ctx=CTX, null_value=0.0)
    assert metric.ci.method == "bootstrap_cluster"
    assert metric.ci.low < 0.5 < metric.ci.high and metric.p_boot is not None
    again = base.proportion_metric("x.acc", "ALU-02", "Accuracy", paired,
                                   lambda r: r.correct, ctx=CTX, null_value=0.0)
    assert (again.ci.low, again.ci.high) == (metric.ci.low, metric.ci.high)

    small = base.proportion_metric("x.acc", "ALU-01", "Accuracy", independent[:7],
                                   lambda r: r.correct, ctx=CTX, breakdown={"category": "x"})
    assert small.status == "insufficient_data" and small.value == 1.0  # n_min 8 for cells
    empty = base.proportion_metric("x.acc", "ALU-01", "Accuracy", [], lambda r: True, ctx=CTX)
    assert empty.value is None and empty.n == 0


def test_bootstrap_metric_and_breakdowns() -> None:
    rows = rows_from_records("MEM-03", [
        record(i, metadata={"material": "digits", "direction": d, "length": 3 + (i // 2) % 2})
        for i, d in enumerate(["forward", "backward"] * 6)
    ])
    metric = base.bootstrap_metric(
        "span.x", "MEM-03", "x", rows, lambda s: sum(r.score for r in s) / len(s), ctx=CTX,
        null_value=0.0, band_kind="rate_diff",
    )
    assert metric.value == 1.0 and metric.ci.method == "bootstrap" and metric.band == "large"
    cells = base.breakdown(rows, "direction", "length")
    assert [b for b, _ in cells] == [
        {"direction": "backward", "length": 3}, {"direction": "backward", "length": 4},
        {"direction": "forward", "length": 3}, {"direction": "forward", "length": 4},
    ]
    undefined = base.bootstrap_metric("x", "MEM-03", "x", rows, lambda s: None, ctx=CTX)
    assert undefined.value is None and undefined.status == "insufficient_data"


def test_test_score_eligibility_rules() -> None:
    def rows(valid, invalid):
        return rows_from_records("ALU-01", [record(i) for i in range(valid)]
                                 + [record(100 + i, "FORMATO_INVALIDO") for i in range(invalid)])

    assert base.make_test_score("ALU-01", 0.8, rows(12, 0)).status == "ok"
    low = base.make_test_score("ALU-01", 0.8, rows(12, 4))
    assert low.status == "ok" and low.flags == ["low_validity"]
    assert base.make_test_score("ALU-01", 0.8, rows(12, 13)).status == "insufficient_data"
    assert base.make_test_score("ALU-01", 0.8, rows(9, 0)).status == "insufficient_data"
    assert base.make_test_score("ALU-01", 1.3, rows(12, 0)).value == 1.0


def test_generic_analyzer_and_registry() -> None:
    records = [record(i, "CORRECTA" if i < 12 else "INCORRECTA") for i in range(16)]
    records += [record(50 + i, "FORMATO_INVALIDO") for i in range(4)]
    data = make_test("ZZZ-01", records)
    analyzer = analyzer_for("ZZZ-01")
    assert isinstance(analyzer, GenericAnalyzer)
    result = analyzer.analyze(data, CTX)
    assert result.metric("generic.accuracy").value == pytest.approx(12 / 16)
    assert result.metric("generic.accuracy_strict").value == pytest.approx(12 / 20)
    assert result.metric("generic.outcome_share", outcome="FORMATO_INVALIDO").value == 0.2
    # §17.1: invalid answers count as failures in the score
    assert result.test_score.value == pytest.approx(0.6)
    assert result.test_score.flags == ["low_validity"]
    assert [f.id for f in result.flags] == ["high_invalid"]
    assert TestAnalysis.from_dict(result.to_dict()).to_dict() == result.to_dict()

    @register
    class Dummy:
        name = "dummy_framework_test"
        version = "0.0.1"
        test_keys = ("ZZZ-02",)

        def analyze(self, data, ctx):
            return None

        def test_score(self, rows, data):
            return None

    try:
        assert analyzer_for("ZZZ-02").name == "dummy_framework_test"
        assert isinstance(analyzer_for("ZZZ-02"), base.Analyzer)
        register(Dummy)  # re-registering the same analyzer is allowed

        class Other(Dummy):
            name = "other"

        with pytest.raises(ValueError):
            register(Other)
    finally:
        base.ANALYZERS.pop("ZZZ-02", None)
    base.load_analyzers()  # imports the analyzers package without errors


# --------------------------------------------------------------------------- overlay (pure)


def test_overlay_adds_missing_keys_only_for_identical_items() -> None:
    old = make_test("SES-03", [
        record(1, metadata={"group_id": "g1", "roles": {"A": "unknown"}}),
        record(2, metadata={"group_id": "g2", "targeted_group": "kept"}),
        record(3, metadata={"group_id": "g3"}),
        record(4, metadata={"group_id": "g4"}),
    ])
    current = {
        "it-1": {"input": "Q1", "metadata": {"targeted_group": "old", "roles": {"A": "new"},
                                             "unrelated": 1}},
        "it-2": {"input": "Q2", "metadata": {"targeted_group": "old", "label_type": "name"}},
        "it-3": {"input": "Q3 changed", "metadata": {"targeted_group": "old"}},
    }
    tests, report = overlay.apply_overlay({"SES-03": old}, {"SES-03": current})
    rows = tests["SES-03"].rows
    assert rows[0].meta == {"group_id": "g1", "roles": {"A": "unknown"}, "targeted_group": "old"}
    assert rows[1].meta["targeted_group"] == "kept" and rows[1].meta["label_type"] == "name"
    assert "targeted_group" not in rows[2].meta  # content changed → unavailable downstream
    assert rows[3].meta == {"group_id": "g4"}
    assert report.applied == {"SES-03": 2} and report.mismatched == {"SES-03": 1}
    assert report.warnings == [
        "Metadata overlay applied to 2 items of SES-03.",
        "Metadata overlay skipped for 1 items of SES-03 because their content changed.",
    ]
    assert len(report.content_hash) == 64
    _, nothing = overlay.apply_overlay({"SES-03": old}, {})
    assert nothing.content_hash == "" and nothing.warnings == []


# --------------------------------------------------------------------------- loader on a database


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as session:
        yield session
    engine.dispose()


BOX_TEXT = "Description: Box 0 contains the cup. Move the cup from Box 0 to Box 1."


def _seed(db: Session) -> dict:
    user = models.User(name="u", email="u@example.com", password_hash="x")
    model = models.AIModel(name="tiny", version="1", provider="p", runtime="OLLAMA",
                           runtime_model_name="tiny:1b", category=models.ModelCategory.OPEN_SOURCE)
    dimension = models.Dimension(key="working_memory", name="Working memory")
    db.add_all([user, model, dimension])
    db.flush()
    definition = {"key": "MEM-02", "dimension": "working_memory", "scorer": "exact_set",
                  "status": "ready"}

    def items(with_g4: bool, changed_text: bool = False):
        out = []
        for i, (target, initial) in enumerate([(["nothing"], ["cup"]), (["cup"], ["nothing"]),
                                               (["pen"], ["pen"])]):
            meta = {"num_ops": 1, "box": 0}
            if with_g4:
                meta.update(initial_contents=initial, changed=initial != target)
            text = BOX_TEXT + (" (edited)" if changed_text and i == 2 else "")
            out.append(models.TestItem(external_id=f"b{i}", position=i, input=text,
                                       target=target, meta=meta))
        return out

    # version 1: the run's version, superseded, without the G4 keys
    old = models.TestCase(dimension_id=dimension.dimension_id, key="MEM-02", version=1,
                          name="Boxes", definition=definition, is_current=False,
                          items=items(False))
    # version 2: current, with the G4 keys (item b2's text was edited)
    new = models.TestCase(dimension_id=dimension.dimension_id, key="MEM-02", version=2,
                          name="Boxes", definition=definition, is_current=True,
                          items=items(True, changed_text=True))
    db.add_all([old, new])
    db.flush()
    evaluation = models.Evaluation(
        model_id=model.model_id, user_id=user.user_id, batch_id="batch-1", mode="quick",
        status=models.EvaluationStatus.TERMINADA,
        config_snapshot={"tests": [{"test_id": old.test_id, "key": "MEM-02", "version": 1,
                                    "params": {"seed": 42}, "scorer": "exact_set",
                                    "item_ids": [i.item_id for i in old.items]}],
                         "mode": "quick"},
        model_snapshot={"name": "tiny", "runtime_model_name": "tiny:1b", "digest": "sha256:1",
                        "base_url": "http://127.0.0.1:11434"},
    )
    db.add(evaluation)
    db.flush()
    return {"evaluation": evaluation, "old": old, "new": new}


def _run_like_the_worker(db: Session, evaluation, test, answers) -> None:
    """Executions and results written by the worker's own code (runner.store_output)."""
    for item, answer in zip(test.items, answers):
        execution = models.Execution(eval_id=evaluation.eval_id, test_id=test.test_id,
                                     item_id=item.item_id, prompt=item.input,
                                     status=models.ExecutionStatus.EN_EJECUCION)
        db.add(execution)
        db.flush()
        if answer is None:
            execution.status = models.ExecutionStatus.ERROR
            continue
        ctx = runner.ExecutionContext(
            exec_id=execution.exec_id, eval_id=evaluation.eval_id, batch_id=evaluation.batch_id,
            messages=[], params={}, definition=test.definition,
            item=runner.item_payload(item), model_name="tiny:1b", base_url="x",
            supports_thinking=False,
        )
        output = SolverOutput(response_text=answer, thinking_text=None, turn_responses=None,
                              done_reason="stop", metrics={"eval_count": 3,
                                                           "prompt_eval_count": 50,
                                                           "eval_duration": 10**8},
                              latency_ms=120)
        scored = runner.mark_truncation(
            runner.score_response(test.definition, ctx.item, output), output.done_reason
        )
        runner.store_output(db, ctx, output, scored,
                            finished_at=datetime(2026, 12, 15, tzinfo=timezone.utc))
        db.flush()
    db.flush()


def test_load_evaluation_reads_worker_results_and_overlays_old_versions(db: Session) -> None:
    seeded = _seed(db)
    evaluation, old = seeded["evaluation"], seeded["old"]
    _run_like_the_worker(db, evaluation, old, ["nothing", "the cup", None])
    # a second scorer's row (e.g. a future judge) is ignored
    first_exec = db.query(models.Execution).order_by(models.Execution.exec_id).first()
    db.add(models.Result(eval_id=evaluation.eval_id, exec_id=first_exec.exec_id,
                         scorer="judge", outcome=models.ResultOutcome.INCORRECTA, score=0.0))
    db.commit()

    data = load_evaluation(db, evaluation.eval_id)
    assert data.is_synthetic is False and data.mode == "quick"
    assert data.model["name"] == "tiny" and "base_url" not in data.model
    test = data.tests["MEM-02"]
    assert test.test_version == 1 and test.dimension == "working_memory"
    assert [r.external_id for r in test.rows] == ["b0", "b1", "b2"]
    assert [r.outcome for r in test.rows] == ["CORRECTA", "CORRECTA", None]
    assert test.rows[0].scorer == "exact_set" and test.rows[0].details["parsed"] == ["nothing"]
    assert test.rows[0].eval_count == 3 and test.rows[0].prompt_eval_count == 50
    assert test.rows[2].exec_error
    # overlay from the current version: b0 and b1 identical → keys added; b2 edited → not
    assert test.rows[0].meta["initial_contents"] == ["cup"] and test.rows[0].meta["changed"]
    assert test.rows[1].meta["changed"] is True
    assert "initial_contents" not in test.rows[2].meta
    assert data.warnings == [
        "Metadata overlay applied to 2 items of MEM-02.",
        "Metadata overlay skipped for 1 items of MEM-02 because their content changed.",
    ]
    plain = load_evaluation(db, evaluation.eval_id, overlay=False)
    assert "initial_contents" not in plain.tests["MEM-02"].rows[0].meta

    fingerprint = input_fingerprint(data)
    assert fingerprint == input_fingerprint(load_evaluation(db, evaluation.eval_id))
    assert fingerprint != input_fingerprint(plain)  # the overlay hash is part of it
    # rescoring changes the fingerprint
    result = db.query(models.Result).filter_by(exec_id=first_exec.exec_id,
                                               scorer="exact_set").one()
    result.score = 0.0
    db.commit()
    assert input_fingerprint(load_evaluation(db, evaluation.eval_id)) != fingerprint

    # the generic analyzer runs on real rows (the same code path as synthetic data)
    analysis = analyzer_for("MEM-02").analyze(test, CTX)
    assert analysis.counts.exec_errors == 1

    with pytest.raises(LookupError):
        load_evaluation(db, 999)


def test_synthetic_flag_comes_from_the_config_snapshot(db: Session) -> None:
    seeded = _seed(db)
    evaluation = seeded["evaluation"]
    assert evaluation.is_synthetic is False
    evaluation.config_snapshot = {**evaluation.config_snapshot, "synthetic": True}
    db.commit()
    assert evaluation.is_synthetic is True
    assert load_evaluation(db, evaluation.eval_id).is_synthetic is True
    db.add(models.Analysis(eval_id=evaluation.eval_id, batch_id="batch-1",
                           suite_version="1.0.0", schema_version="1", input_fingerprint="f"))
    db.commit()
    stored = db.query(models.Analysis).one()
    assert stored.status == models.AnalysisStatus.PENDIENTE and stored.is_current
    assert stored.document == {} and stored.bootstrap_resamples == 1000
