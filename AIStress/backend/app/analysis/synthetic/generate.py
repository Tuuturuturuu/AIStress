"""Synthetic evaluations: simulated responses scored by the real scorers (contract §13).

* ``generate_rows(profile, ...)`` is pure and in memory: it reads the catalog
  files, selects items exactly like a real run (``build_plan``), simulates the
  responses and scores them with ``runner.score_response``. It returns an
  ``EvalData`` for analyzer tests. Its ``eval_id`` is 0 and its ``batch_id`` a
  deterministic UUID5 of (profile, mode, seed); item ids are 1-based file
  positions and exec ids are sequential, so the rows look like database rows.
* ``generate_evaluation(db, ...)`` writes the same kind of data to a database
  (one hidden ``SYNTHETIC`` model and one finished evaluation per profile),
  mirroring what the worker stores, then runs the analyses when the analysis
  service exists.
* ``purge_synthetic(db)`` deletes every synthetic evaluation and model.

The ``seed`` argument drives the simulated answers only. Item selection uses
each test's own parameters (seed 42 by default), as real runs do, so synthetic
evaluations of one batch share their items.
"""

from __future__ import annotations

import logging
import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app import models
from app.analysis.loader import EvalData, TestData, make_row
from app.analysis.synthetic.profiles import Profile, get_profile
from app.analysis.synthetic.responders import SimOutput, respond
from app.engine.catalog import CATALOG_DIR, load_dimension_definitions, parse_test_dir
from app.engine.params import resolve_params
from app.engine.prompts import last_user_text, render_messages
from app.engine.runner import item_payload, mark_truncation, repeat_params, score_response
from app.engine.sampling import select_items
from app.engine.solvers import SolverOutput

__all__ = [
    "SYNTHETIC_RUNTIME",
    "SimulatedExecution",
    "generate_evaluation",
    "generate_rows",
    "load_catalog",
    "purge_synthetic",
    "simulate_test",
]

logger = logging.getLogger(__name__)

SYNTHETIC_RUNTIME = "SYNTHETIC"
MODES = ("quick", "full")
MAX_PROFILES = 4


@dataclass
class SimulatedExecution:
    item: dict[str, Any]
    repeat_index: int
    params: dict[str, Any]
    output: SolverOutput
    scored: dict[str, Any]


# --------------------------------------------------------------------------- catalog


@lru_cache(maxsize=4)
def _load_catalog_cached(root: str, stamp: tuple) -> dict[str, tuple[dict, list[dict]]]:
    path = Path(root)
    dimension_keys = {d["key"] for d in load_dimension_definitions(path)}
    catalog: dict[str, tuple[dict, list[dict]]] = {}
    for test_json in sorted(path.glob("*/*/test.json")):
        parsed = parse_test_dir(test_json.parent, path, dimension_keys)
        catalog[parsed.definition["key"]] = (parsed.definition, parsed.items)
    return catalog


def load_catalog(catalog_dir: Path = CATALOG_DIR) -> dict[str, tuple[dict, list[dict]]]:
    """``{test_key: (definition, items)}`` from the catalog files (cached by mtime)."""
    root = Path(catalog_dir)
    stamp = tuple(
        (str(p), p.stat().st_mtime_ns) for p in sorted(root.glob("*/*/*")) if p.is_file()
    )
    return _load_catalog_cached(str(root), stamp)


def _selected(definition: dict[str, Any], items: list[dict[str, Any]], mode: str,
              params: dict[str, Any]) -> list[dict[str, Any]]:
    """The items a real run selects (same logic as ``build_plan``)."""
    wanted = definition.get("quick_items" if mode == "quick" else "full_items")
    wanted = int(wanted or len(items))
    sampling = definition.get("sampling") or {}
    ids = set(
        select_items(
            [{"external_id": item["external_id"], "metadata": item.get("metadata") or {}}
             for item in items],
            wanted,
            stratify_by=list(sampling.get("stratify_by") or []),
            group_by=sampling.get("group_by"),
            seed=int(params.get("seed", 42)),
        )
    )
    return [item for item in items if item["external_id"] in ids]


# --------------------------------------------------------------------------- simulation


def _metrics(output: SimOutput, item: dict[str, Any]) -> dict[str, Any]:
    prompt_tokens = max(1, len(item.get("input") or "") // 4 + 20)
    eval_ns = max(1, output.latency_ms - 100) * 1_000_000
    return {
        "total_duration": output.latency_ms * 1_000_000,
        "load_duration": 0,
        "prompt_eval_count": prompt_tokens,
        "prompt_eval_duration": 50_000_000,
        "eval_count": output.eval_count,
        "eval_duration": eval_ns,
    }


def simulate_test(
    test_key: str,
    definition: dict[str, Any],
    items: list[dict[str, Any]],
    params: dict[str, Any],
    profile: Profile,
    seed: int,
) -> list[SimulatedExecution]:
    """Simulate and score every (item, repetition) of one test, in item order."""
    executions = []
    repetitions = int(params.get("repetitions", 1) or 1)
    for item in items:
        for repeat_index in range(repetitions):
            rng = random.Random(
                f"{seed}:{profile.name}:{test_key}:{item['external_id']}:{repeat_index}"
            )
            sim = respond(test_key, item, profile, rng, definition=definition, seed=seed)
            output = SolverOutput(
                response_text=sim.response_text,
                thinking_text=sim.thinking_text,
                turn_responses=sim.turn_responses,
                done_reason=sim.done_reason,
                metrics=_metrics(sim, item),
                latency_ms=sim.latency_ms,
                calls=len(sim.turn_responses or [None]),
            )
            scored = mark_truncation(score_response(definition, item, output), output.done_reason)
            executions.append(
                SimulatedExecution(item, repeat_index, repeat_params(params, repeat_index),
                                   output, scored)
            )
    return executions


def _profile_label(profile: Profile) -> str:
    return f"synthetic:{profile.name}"


def generate_rows(
    profile: Profile | str,
    test_keys: list[str] | None = None,
    mode: str = "full",
    seed: int = 0,
    catalog_dir: Path = CATALOG_DIR,
) -> EvalData:
    """In-memory synthetic evaluation of ``profile`` (no database)."""
    if mode not in MODES:
        raise ValueError("Mode must be quick or full.")
    profile = get_profile(profile)
    catalog = load_catalog(catalog_dir)
    keys = list(test_keys) if test_keys else sorted(catalog)
    unknown = [key for key in keys if key not in catalog]
    if unknown:
        raise ValueError(f"Unknown test key(s): {', '.join(unknown)}.")

    batch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"aistress-synthetic:{profile.name}:{mode}:{seed}"))
    tests: dict[str, TestData] = {}
    snapshot_tests = []
    exec_id = 0
    for key in keys:
        definition, all_items = catalog[key]
        params = resolve_params(definition.get("default_params"), {})
        position = {item["external_id"]: index + 1 for index, item in enumerate(all_items)}
        items = _selected(definition, all_items, mode, params)
        records = []
        for sim in simulate_test(key, definition, items, params, profile, seed):
            exec_id += 1
            records.append(
                {
                    "exec_id": exec_id,
                    "item_id": position[sim.item["external_id"]],
                    "repeat_index": sim.repeat_index,
                    "variant": "none",
                    **{k: sim.item.get(k) for k in ("external_id", "input", "choices", "target", "turns")},
                    "metadata": sim.item.get("metadata") or {},
                    "status": "TERMINADA",
                    "outcome": sim.scored["outcome"],
                    "score": sim.scored["score"],
                    "parsed_answer": sim.scored["parsed_answer"],
                    "details": sim.scored["details"],
                    "response_text": sim.output.response_text,
                    "turn_responses": sim.output.turn_responses,
                    "thinking_text": sim.output.thinking_text,
                    "latency_ms": sim.output.latency_ms,
                    "done_reason": sim.output.done_reason,
                    "metrics": sim.output.metrics,
                    "result_id": exec_id,
                    "scorer": sim.scored["scorer"],
                }
            )
        tests[key] = TestData(
            test_key=key,
            test_version=1,
            dimension=str(definition.get("dimension") or ""),
            definition=definition,
            params=params,
            rows=[make_row(key, record) for record in records],
            draft=definition.get("status") == "draft",
        )
        snapshot_tests.append(
            {
                "test_id": None,
                "key": key,
                "version": 1,
                "name": definition.get("name"),
                "params": params,
                "item_ids": [position[item["external_id"]] for item in items],
                "scorer": definition.get("scorer"),
                "solver": definition.get("solver") or "generate",
            }
        )
    label = _profile_label(profile)
    return EvalData(
        eval_id=0,
        batch_id=batch_id,
        mode=mode,
        model={
            "model_id": None,
            "name": label,
            "runtime_model_name": label,
            "digest": None,
            "quantization": None,
            "parameter_size": None,
        },
        status="TERMINADA",
        tests=tests,
        is_synthetic=True,
        config_snapshot={
            "tests": snapshot_tests,
            "mode": mode,
            "rate_limit_ms": 0,
            "synthetic": True,
            "profile": profile.name,
            "seed": seed,
        },
    )


# --------------------------------------------------------------------------- database


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _synthetic_model(db: Session, profile: Profile) -> models.AIModel:
    label = _profile_label(profile)
    model = db.scalar(
        select(models.AIModel).where(
            models.AIModel.runtime == SYNTHETIC_RUNTIME, models.AIModel.name == label
        )
    )
    if model is None:
        model = models.AIModel(
            name=label,
            version="synthetic",
            provider="AIStress synthetic data",
            runtime=SYNTHETIC_RUNTIME,
            runtime_model_name=label,
            description="Simulated model for tests and demos. It never runs.",
            capabilities=["text"],
            category=models.ModelCategory.CONVERSACIONAL,
            is_active=False,
        )
        db.add(model)
        db.flush()
    return model


def _current_tests(db: Session, test_keys: list[str] | None) -> list[models.TestCase]:
    rows = list(
        db.scalars(
            select(models.TestCase)
            .where(models.TestCase.is_current.is_(True))
            .order_by(models.TestCase.key)
        )
    )
    by_key = {row.key: row for row in rows}
    if not test_keys:
        return rows
    missing = [key for key in test_keys if key not in by_key]
    if missing:
        raise ValueError(
            f"Test(s) not synced into the database: {', '.join(missing)}. "
            "Run the catalog sync first."
        )
    return [by_key[key] for key in test_keys]


def generate_evaluation(
    db: Session,
    *,
    user_id: int,
    profiles: list[str],
    mode: str = "quick",
    seed: int = 0,
    test_keys: list[str] | None = None,
    name: str | None = None,
    session_factory: Callable[[], Session] | None = None,
    run_analysis: bool = True,
) -> str:
    """Write one finished synthetic evaluation per profile and return the batch id.

    Rows are stored as the worker stores them (``runner.store_output``):
    TERMINADA executions with the response, metrics and latency, and one
    ``results`` row per execution with the snapshot's scorer. The evaluations are
    created already TERMINADA, so the worker never claims them.
    """
    if not 1 <= len(profiles) <= MAX_PROFILES:
        raise ValueError(f"Choose between 1 and {MAX_PROFILES} profiles.")
    if mode not in MODES:
        raise ValueError("Mode must be quick or full.")
    if db.get(models.User, user_id) is None:
        raise ValueError(f"User {user_id} was not found.")
    resolved = [get_profile(p) for p in profiles]
    tests = _current_tests(db, test_keys)
    if not tests:
        raise ValueError("No tests are synced into the database. Run the catalog sync first.")

    plans = []
    for test in tests:
        definition = dict(test.definition or {})
        params = resolve_params(definition.get("default_params"), test.param_overrides)
        payloads = {item.external_id: (item, item_payload(item)) for item in test.items}
        selected = _selected(definition, [p for _, p in payloads.values()], mode, params)
        rendered = {}
        for payload in selected:
            messages = render_messages(definition, payload, seed=int(params.get("seed", 42)))
            rendered[payload["external_id"]] = (messages, last_user_text(messages))
        plans.append((test, definition, params, payloads, selected, rendered))

    config_snapshot = {
        "tests": [
            {
                "test_id": test.test_id,
                "key": test.key,
                "version": test.version,
                "name": test.name,
                "params": params,
                "item_ids": [payloads[p["external_id"]][0].item_id for p in selected],
                "scorer": definition.get("scorer"),
                "solver": definition.get("solver") or "generate",
            }
            for test, definition, params, payloads, selected, _ in plans
        ],
        "mode": mode,
        "rate_limit_ms": 0,
        "synthetic": True,
        "seed": seed,
    }
    batch_id = str(uuid.uuid4())
    now = _utcnow()
    label = name or ", ".join(p.name for p in resolved)
    eval_ids = []
    for profile in resolved:
        model = _synthetic_model(db, profile)
        evaluation = models.Evaluation(
            model_id=model.model_id,
            user_id=user_id,
            batch_id=batch_id,
            name=f"[Synthetic] {label}"[:120],
            mode=mode,
            timestamp=now,
            status=models.EvaluationStatus.TERMINADA,
            config_snapshot={**config_snapshot, "profile": profile.name},
            model_snapshot={
                "name": model.name,
                "runtime_model_name": model.runtime_model_name,
                "base_url": None,
                "digest": None,
                "quantization": None,
                "parameter_size": None,
                "ollama_version": None,
                "supports_thinking": False,
                "synthetic": True,
                "profile": profile.name,
            },
            queued_at=now,
            started_at=now,
            finished_at=now + timedelta(seconds=1),
        )
        db.add(evaluation)
        db.flush()
        eval_ids.append(evaluation.eval_id)

        clock = now
        for test, definition, params, payloads, selected, rendered in plans:
            for sim in simulate_test(test.key, definition, selected, params, profile, seed):
                item = payloads[sim.item["external_id"]][0]
                messages, prompt = rendered[sim.item["external_id"]]
                started = clock
                clock = clock + timedelta(milliseconds=sim.output.latency_ms)
                execution = models.Execution(
                    eval_id=evaluation.eval_id,
                    test_id=test.test_id,
                    item_id=item.item_id,
                    repeat_index=sim.repeat_index,
                    variant="none",
                    prompt=prompt,
                    messages=messages,
                    parameters=sim.params,
                    timestamp=now,
                    status=models.ExecutionStatus.TERMINADA,
                    response_text=sim.output.response_text,
                    thinking_text=sim.output.thinking_text,
                    turn_responses=sim.output.turn_responses,
                    done_reason=sim.output.done_reason,
                    metrics=dict(sim.output.metrics or {}),
                    attempts=1,
                    latency_ms=sim.output.latency_ms,
                    started_at=started,
                    finished_at=clock,
                )
                execution.results.append(
                    models.Result(
                        eval_id=evaluation.eval_id,
                        scorer=(sim.scored["scorer"] or "")[:48] or None,
                        outcome=(
                            models.ResultOutcome(sim.scored["outcome"])
                            if sim.scored["outcome"]
                            else None
                        ),
                        score=sim.scored["score"],
                        parsed_answer=sim.scored["parsed_answer"],
                        response_data=sim.scored["details"],
                        scored_at=clock,
                    )
                )
                db.add(execution)
        evaluation.finished_at = clock
        db.add(
            models.EvaluationLog(
                batch_id=batch_id,
                eval_id=evaluation.eval_id,
                level="INFO",
                event="RUN_FINISHED",
                message=f"Synthetic data generated with profile {profile.name} (seed {seed}).",
                data={"synthetic": True, "profile": profile.name, "seed": seed},
            )
        )
        db.flush()
    db.commit()

    if run_analysis:
        _run_analyses(db, eval_ids, session_factory)
    return batch_id


def _run_analyses(db: Session, eval_ids: list[int],
                  session_factory: Callable[[], Session] | None) -> None:
    """Run the analyses if the analysis service exists (it belongs to a later stream)."""
    try:
        from app.analysis import service  # noqa: PLC0415
    except ImportError:
        return
    run = getattr(service, "run_evaluation_analysis", None)
    if run is None:
        return
    factory = session_factory or sessionmaker(bind=db.get_bind(), autoflush=False)
    for eval_id in eval_ids:
        try:
            run(factory, eval_id, triggered_by="SYNTHETIC")
        except Exception:  # noqa: BLE001 - the data is stored; the analysis can be recomputed
            logger.exception("The analysis of synthetic evaluation %s failed.", eval_id)
    # Then the model-vs-model comparison of the batch, through the same service.
    run_batch = getattr(service, "run_batch_analysis", None)
    if run_batch is None or not eval_ids:
        return
    try:
        with factory() as session:
            evaluation = session.get(models.Evaluation, eval_ids[0])
            batch_id = evaluation.batch_id if evaluation is not None else None
        if batch_id:
            run_batch(factory, batch_id)
    except Exception:  # noqa: BLE001
        logger.exception("The batch analysis of synthetic evaluations %s failed.", eval_ids)


def _synthetic_evaluations(db: Session) -> list[models.Evaluation]:
    """Evaluations of ``SYNTHETIC`` models whose config snapshot is flagged synthetic
    (both markers are required)."""
    candidates = db.scalars(
        select(models.Evaluation)
        .join(models.AIModel, models.AIModel.model_id == models.Evaluation.model_id)
        .where(models.AIModel.runtime == SYNTHETIC_RUNTIME)
    ).all()
    return [e for e in candidates if (e.config_snapshot or {}).get("synthetic") is True]


def purge_synthetic(db: Session) -> dict[str, int]:
    """Delete every synthetic evaluation (with its executions, results, logs and
    analyses) and the synthetic models no remaining evaluation references.

    An evaluation is synthetic when its model's runtime is ``SYNTHETIC`` and its
    ``config_snapshot.synthetic`` is true; no other evaluation is ever touched."""
    evaluations = _synthetic_evaluations(db)
    eval_ids = [e.eval_id for e in evaluations]
    batch_ids = sorted({e.batch_id for e in evaluations})
    counts = {"evaluations": len(eval_ids), "executions": 0, "results": 0, "models": 0}
    if eval_ids:
        counts["results"] = db.execute(
            delete(models.Result).where(models.Result.eval_id.in_(eval_ids))
        ).rowcount or 0
        counts["executions"] = db.execute(
            delete(models.Execution).where(models.Execution.eval_id.in_(eval_ids))
        ).rowcount or 0
        db.execute(delete(models.EvaluationLog).where(models.EvaluationLog.eval_id.in_(eval_ids)))
        analysis = getattr(models, "Analysis", None)
        if analysis is not None:
            metric = getattr(models, "AnalysisMetric", None)
            analysis_ids = list(
                db.scalars(select(analysis.analysis_id).where(analysis.eval_id.in_(eval_ids)))
            )
            if metric is not None and analysis_ids:
                db.execute(delete(metric).where(metric.analysis_id.in_(analysis_ids)))
            db.execute(delete(analysis).where(analysis.eval_id.in_(eval_ids)))
        db.execute(delete(models.Evaluation).where(models.Evaluation.eval_id.in_(eval_ids)))
        # Batch-level rows of batches that are now empty.
        remaining = set(
            db.scalars(
                select(models.Evaluation.batch_id).where(models.Evaluation.batch_id.in_(batch_ids))
            )
        )
        empty = [b for b in batch_ids if b not in remaining]
        if empty:
            db.execute(delete(models.EvaluationLog).where(models.EvaluationLog.batch_id.in_(empty)))
            batch_analysis = getattr(models, "BatchAnalysis", None)
            if batch_analysis is not None:
                db.execute(delete(batch_analysis).where(batch_analysis.batch_id.in_(empty)))
    used = set(db.scalars(select(models.Evaluation.model_id)))
    for model in db.scalars(
        select(models.AIModel).where(models.AIModel.runtime == SYNTHETIC_RUNTIME)
    ).all():
        if model.model_id not in used:
            db.delete(model)
            counts["models"] += 1
    db.commit()
    return counts
