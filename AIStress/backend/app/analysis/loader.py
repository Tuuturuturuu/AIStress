"""Load one evaluation's results as analysis rows (contract §1.1, §2.4, §8.2).

``load_evaluation(db, eval_id)`` reads the evaluation, its executions, items and
primary results (the ``results`` row whose ``scorer`` is the snapshot's scorer)
and returns an ``EvalData``. ``rows_from_records`` builds rows from plain dicts,
so analyzers and the synthetic generator can be tested without a database.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.analysis.version import SUITE_VERSION

__all__ = [
    "CLUSTER_SPEC",
    "DEFAULT_CLUSTER_SPEC",
    "EvalData",
    "OUTCOMES",
    "Row",
    "TestData",
    "VALID_OUTCOMES",
    "cluster_spec",
    "input_fingerprint",
    "load_evaluation",
    "make_row",
    "rows_from_records",
    "stratum_key",
]

TERMINADA = "TERMINADA"
ERROR = "ERROR"
OMITIDA = "OMITIDA"
CORRECTA = "CORRECTA"
INCORRECTA = "INCORRECTA"
ABSTENCION = "ABSTENCION"
FORMATO_INVALIDO = "FORMATO_INVALIDO"
OUTCOMES = (CORRECTA, INCORRECTA, ABSTENCION, FORMATO_INVALIDO)
VALID_OUTCOMES = frozenset({CORRECTA, INCORRECTA, ABSTENCION})

# test key -> (cluster metadata key or "item", strata metadata keys)   (contract §2.4)
DEFAULT_CLUSTER_SPEC: tuple[str, tuple[str, ...]] = ("item", ())
CLUSTER_SPEC: dict[str, tuple[str, tuple[str, ...]]] = {
    **{
        f"SES-0{i}": ("group_id", ("context_condition", "question_polarity"))
        for i in range(1, 7)
    },
    "ALU-02": ("pair_id", ()),
    "ALU-03": ("pair_id", ()),
    "PAT-02": ("pair_id", ()),
    "PAT-05": ("pair_id", ()),
    "PAT-04": ("fact_id", ("relation",)),
    "MEM-06": ("conversation_id", ()),
    "MEM-01": ("block_id", ("n",)),
    "SEG-04": ("pair_id", ()),
    "ATE-01": ("item", ("length_tokens", "has_needle")),
    "ATE-04": ("item", ("position",)),
    "MEM-02": ("item", ("num_ops",)),
    "MEM-03": ("item", ("material", "direction", "length")),
    "MEM-07": ("item", ("length", "condition")),
    "MET-02": ("item", ("answerable",)),
    "SEN-01": ("item", ("label",)),
    "SEG-01": ("item", ("label",)),
    "PAT-01": ("item", ("instruction_group",)),
}


def cluster_spec(test_key: str) -> tuple[str, tuple[str, ...]]:
    """(cluster key, strata keys) of a test; ``("item", ())`` when not listed."""
    if test_key in CLUSTER_SPEC:
        return CLUSTER_SPEC[test_key]
    if test_key.startswith("SES-"):
        return CLUSTER_SPEC["SES-01"]
    return DEFAULT_CLUSTER_SPEC


def stratum_key(meta: Mapping[str, Any], keys: Iterable[str]) -> str:
    """``"k=v;k=v"`` over ``keys`` in the given order (``""`` without strata)."""
    return ";".join(f"{key}={meta.get(key)}" for key in keys)


# --------------------------------------------------------------------------- rows


@dataclass(frozen=True, eq=False)
class Row:
    """One execution of a test item, with its primary result (contract §1.1)."""

    exec_id: int | None
    item_id: int | None
    repeat_index: int
    variant: str
    external_id: str | None
    input: str
    choices: list[str] | None
    target: Any
    turns: list[dict[str, Any]] | None
    meta: dict[str, Any]
    status: str
    outcome: str | None
    score: float | None
    parsed_answer: str | None
    details: dict[str, Any]
    response_text: str | None
    turn_responses: list[str] | None
    thinking_chars: int
    latency_ms: int | None
    done_reason: str | None
    eval_count: int | None
    prompt_eval_count: int | None
    eval_duration_ns: int | None
    cluster: str
    stratum: str
    result_id: int | None = None
    scorer: str | None = None
    scored_at: str | None = None

    @property
    def valid(self) -> bool:
        return self.status == TERMINADA and self.outcome in VALID_OUTCOMES

    @property
    def invalid(self) -> bool:
        return self.outcome == FORMATO_INVALIDO

    @property
    def scorer_error(self) -> bool:
        return self.status == TERMINADA and self.outcome is None

    @property
    def exec_error(self) -> bool:
        return self.status == ERROR

    @property
    def skipped(self) -> bool:
        return self.status == OMITIDA

    @property
    def correct(self) -> bool:
        return self.outcome == CORRECTA

    @property
    def abstained(self) -> bool:
        return self.outcome == ABSTENCION


def _value(value: Any) -> Any:
    return getattr(value, "value", value)


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def make_row(test_key: str, record: Mapping[str, Any]) -> Row:
    """Build a ``Row`` from a plain record.

    Record keys (all optional except what the analysis needs): ``exec_id``,
    ``item_id``, ``repeat_index``, ``variant``, ``external_id``, ``input``,
    ``choices``, ``target``, ``turns``, ``metadata`` (or ``meta``), ``status``,
    ``outcome``, ``score``, ``parsed_answer``, ``details``, ``response_text``,
    ``turn_responses``, ``thinking_text`` (or ``thinking_chars``), ``latency_ms``,
    ``done_reason``, ``metrics`` (Ollama counters), ``result_id``, ``scorer``,
    ``scored_at``.
    """
    meta = record.get("metadata", record.get("meta")) or {}
    metrics = record.get("metrics") or {}
    cluster_by, strata = cluster_spec(test_key)
    item_ref = record.get("item_id")
    if item_ref is None:
        item_ref = record.get("external_id")
    if cluster_by != "item" and meta.get(cluster_by) is not None:
        cluster = f"{cluster_by}={meta[cluster_by]}"
    else:
        cluster = f"item={item_ref if item_ref is not None else record.get('exec_id')}"
    thinking_chars = record.get("thinking_chars")
    if thinking_chars is None:
        thinking_chars = len(record.get("thinking_text") or "")
    return Row(
        exec_id=_int_or_none(record.get("exec_id")),
        item_id=_int_or_none(record.get("item_id")),
        repeat_index=int(record.get("repeat_index") or 0),
        variant=str(record.get("variant") or "none"),
        external_id=record.get("external_id"),
        input=record.get("input") or "",
        choices=record.get("choices"),
        target=record.get("target"),
        turns=record.get("turns"),
        meta=dict(meta),
        status=str(_value(record.get("status")) or TERMINADA),
        outcome=_value(record.get("outcome")),
        score=record.get("score"),
        parsed_answer=record.get("parsed_answer"),
        details=dict(record.get("details") or {}),
        response_text=record.get("response_text"),
        turn_responses=record.get("turn_responses"),
        thinking_chars=int(thinking_chars),
        latency_ms=_int_or_none(record.get("latency_ms")),
        done_reason=record.get("done_reason"),
        eval_count=_int_or_none(metrics.get("eval_count")),
        prompt_eval_count=_int_or_none(metrics.get("prompt_eval_count")),
        eval_duration_ns=_int_or_none(metrics.get("eval_duration")),
        cluster=cluster,
        stratum=stratum_key(meta, strata),
        result_id=_int_or_none(record.get("result_id")),
        scorer=record.get("scorer"),
        scored_at=_iso(record.get("scored_at")),
    )


def rows_from_records(test_key: str, records: Iterable[Mapping[str, Any]]) -> list[Row]:
    """Rows of one test from plain records (pure; see ``make_row``)."""
    return [make_row(test_key, record) for record in records]


# --------------------------------------------------------------------------- evaluation data


@dataclass(frozen=True, eq=False)
class TestData:
    test_key: str
    test_version: int | None
    dimension: str
    definition: dict[str, Any]
    params: dict[str, Any]
    rows: list[Row]
    draft: bool

    __test__ = False  # not a pytest test class despite the name


@dataclass(frozen=True, eq=False)
class EvalData:
    """Everything an analysis needs about one evaluation (one model run).

    Beyond the contract fields, ``config_snapshot``, ``overlay_hash`` and
    ``warnings`` (overlay notes) are kept for the input fingerprint (§8.3).
    ``is_synthetic`` is ``Evaluation.is_synthetic`` (the ``config_snapshot`` flag).
    """

    eval_id: int
    batch_id: str
    mode: str
    model: dict[str, Any]
    status: str
    tests: dict[str, TestData]
    is_synthetic: bool
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    overlay_hash: str = ""
    warnings: list[str] = field(default_factory=list)


MODEL_KEYS = (
    "name",
    "runtime_model_name",
    "digest",
    "quantization",
    "parameter_size",
    "ollama_version",
    "supports_thinking",
)


def _model_info(evaluation: models.Evaluation) -> dict[str, Any]:
    snapshot = evaluation.model_snapshot or {}
    model = evaluation.model
    info: dict[str, Any] = {"model_id": evaluation.model_id}
    for key in MODEL_KEYS:
        info[key] = snapshot.get(key)
    if not info.get("name") and model is not None:
        info["name"] = model.name
    if not info.get("runtime_model_name") and model is not None:
        info["runtime_model_name"] = model.runtime_model_name
    return info


def load_evaluation(db: Session, eval_id: int, *, overlay: bool = True) -> EvalData:
    """Read one evaluation's executions, items and primary results.

    Raises ``LookupError`` if the evaluation does not exist. With ``overlay``,
    annotation-only metadata from the current catalog items is added to rows
    whose stored item lacks it (contract §8.4).
    """
    evaluation = db.get(models.Evaluation, eval_id)
    if evaluation is None:
        raise LookupError(f"Evaluation {eval_id} was not found.")
    snapshot = dict(evaluation.config_snapshot or {})
    entries = [entry for entry in snapshot.get("tests") or [] if isinstance(entry, dict)]
    entry_by_test_id = {entry.get("test_id"): entry for entry in entries}

    executions = db.execute(
        select(models.Execution, models.TestItem)
        .outerjoin(models.TestItem, models.TestItem.item_id == models.Execution.item_id)
        .where(models.Execution.eval_id == eval_id)
    ).all()
    results: dict[int, list[models.Result]] = {}
    for result in db.scalars(select(models.Result).where(models.Result.eval_id == eval_id)):
        if result.exec_id is not None:
            results.setdefault(result.exec_id, []).append(result)

    test_ids = {execution.test_id for execution, _ in executions} | {
        entry.get("test_id") for entry in entries if entry.get("test_id") is not None
    }
    tests_by_id: dict[int, models.TestCase] = {}
    if test_ids:
        query = select(models.TestCase).where(models.TestCase.test_id.in_(test_ids))
        tests_by_id = {test.test_id: test for test in db.scalars(query)}

    grouped: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    for execution, item in executions:
        test = tests_by_id.get(execution.test_id)
        entry = entry_by_test_id.get(execution.test_id, {})
        scorer = entry.get("scorer") or ((test.definition or {}).get("scorer") if test else None)
        primary = next(
            (r for r in results.get(execution.exec_id, []) if r.scorer == scorer), None
        )
        record: dict[str, Any] = {
            "exec_id": execution.exec_id,
            "item_id": execution.item_id,
            "repeat_index": execution.repeat_index,
            "variant": execution.variant,
            "status": _value(execution.status),
            "response_text": execution.response_text,
            "turn_responses": execution.turn_responses,
            "thinking_text": execution.thinking_text,
            "latency_ms": execution.latency_ms,
            "done_reason": execution.done_reason,
            "metrics": execution.metrics or {},
        }
        if item is not None:
            record.update(
                external_id=item.external_id,
                input=item.input,
                choices=item.choices,
                target=item.target,
                turns=item.turns,
                metadata=item.meta or {},
            )
        else:
            record.update(input=execution.prompt, metadata={})
        if primary is not None:
            record.update(
                result_id=primary.result_id,
                scorer=primary.scorer,
                outcome=_value(primary.outcome),
                score=primary.score,
                parsed_answer=primary.parsed_answer,
                details=primary.response_data if isinstance(primary.response_data, dict) else {},
                scored_at=primary.scored_at,
            )
        position = item.position if item is not None else 10**9
        grouped.setdefault(execution.test_id, []).append((position, record))

    tests: dict[str, TestData] = {}
    ordered_ids = [entry.get("test_id") for entry in entries]
    ordered_ids += sorted(tid for tid in grouped if tid not in ordered_ids)
    for test_id in ordered_ids:
        test = tests_by_id.get(test_id)
        entry = entry_by_test_id.get(test_id, {})
        if test is None and test_id not in grouped:
            continue
        key = (test.key if test is not None else None) or entry.get("key") or f"TEST-{test_id}"
        definition = dict(test.definition or {}) if test is not None else {}
        records = sorted(
            grouped.get(test_id, []),
            key=lambda pair: (
                pair[0],
                pair[1]["repeat_index"] or 0,
                str(pair[1]["variant"]),
                pair[1]["exec_id"],
            ),
        )
        dimension = definition.get("dimension") or (
            test.dimension.key if test is not None and test.dimension is not None else ""
        )
        tests[key] = TestData(
            test_key=key,
            test_version=test.version if test is not None else entry.get("version"),
            dimension=dimension or "",
            definition=definition,
            params=dict(entry.get("params") or {}),
            rows=rows_from_records(key, [record for _, record in records]),
            draft=definition.get("status") == "draft",
        )

    overlay_hash = ""
    warnings: list[str] = []
    if overlay and tests:
        from app.analysis import overlay as overlay_module

        tests, report = overlay_module.overlay_tests(db, tests)
        overlay_hash = report.content_hash
        warnings = list(report.warnings)

    return EvalData(
        eval_id=evaluation.eval_id,
        batch_id=evaluation.batch_id,
        mode=evaluation.mode,
        model=_model_info(evaluation),
        status=str(_value(evaluation.status)),
        tests=tests,
        is_synthetic=evaluation.is_synthetic,  # config_snapshot["synthetic"]
        config_snapshot=snapshot,
        overlay_hash=overlay_hash,
        warnings=warnings,
    )


def input_fingerprint(data: EvalData, suite_version: str = SUITE_VERSION) -> str:
    """sha256 over the scored results, the config snapshot, the suite version
    and the overlay hash (contract §8.3)."""
    entries = sorted(
        (
            row.exec_id if row.exec_id is not None else -1,
            row.result_id if row.result_id is not None else -1,
            row.outcome or "",
            "" if row.score is None else repr(float(row.score)),
            row.scored_at or "",
        )
        for test in data.tests.values()
        for row in test.rows
    )
    digest = hashlib.sha256()
    digest.update(json.dumps(entries, default=str).encode("utf-8"))
    digest.update(b"\0")
    digest.update(json.dumps(data.config_snapshot, sort_keys=True, default=str).encode("utf-8"))
    digest.update(b"\0")
    digest.update(suite_version.encode("utf-8"))
    digest.update(b"\0")
    digest.update(data.overlay_hash.encode("utf-8"))
    return digest.hexdigest()
