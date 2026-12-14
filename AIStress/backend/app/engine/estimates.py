"""Duration estimates for the evaluation preview.

Two sources, best first:

1. **Measured**: the median ``latency_ms`` of the model's finished executions.
   Per test when the model has run that test at least ``MIN_MEASURED`` times;
   otherwise the model's median *speed ratio* across every test it has run
   (measured latency ÷ the test's static estimate) applied to the static
   estimate of this test.
2. **Static**: ``estimated_seconds_per_call`` from ``test.json`` scaled by the
   model size (``parameter_size``, or the size in the Ollama tag such as
   ``qwen2.5-coder:3b``). The catalog values are deliberately conservative
   (a mid-size model on a modest machine); small models are much faster.
   Thinking models get extra time for the reasoning they write before
   answering.

Every estimate also has a range (``low``/``high``), wider for static ones.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models

__all__ = [
    "MIN_MEASURED",
    "ModelSpeed",
    "PlannedTest",
    "REFERENCE_BILLIONS",
    "estimate_test_seconds",
    "load_model_speeds",
    "model_load_seconds",
    "parse_parameter_billions",
    "reference_seconds_per_call",
    "size_factor",
    "static_seconds_per_execution",
]

#: Finished executions needed before a measured median is trusted.
MIN_MEASURED = 5
#: Recent executions per model considered for the medians.
MEASURED_SAMPLE = 2000
DEFAULT_SECONDS_PER_CALL = 2.0
#: (largest size in billions of parameters, factor applied to the catalog value).
SIZE_FACTORS: tuple[tuple[float, float], ...] = (
    (2.5, 0.15),
    (4.5, 0.2),
    (9.0, 0.35),
    (15.0, 0.6),
    (35.0, 1.0),
    (math.inf, 2.0),
)
UNKNOWN_SIZE_FACTOR = 0.35
#: Model size the catalog quotes times for when no model is chosen yet.
REFERENCE_BILLIONS = 8.0
#: Expected reasoning tokens per call for thinking models, and generation
#: speed (tokens/s) by size, used for the extra reasoning time.
EXPECTED_REASONING_TOKENS = 400
TOKENS_PER_SECOND: tuple[tuple[float, float], ...] = (
    (2.5, 100.0),
    (4.5, 70.0),
    (9.0, 40.0),
    (15.0, 25.0),
    (35.0, 12.0),
    (math.inf, 6.0),
)
UNKNOWN_TOKENS_PER_SECOND = 40.0
#: Model load before the first call (static estimates only).
LOAD_SECONDS_BY_SIZE: tuple[tuple[float, float], ...] = (
    (4.5, 3.0),
    (15.0, 8.0),
    (math.inf, 20.0),
)
#: Range around the central estimate.
MEASURED_RANGE = (0.75, 1.5)
STATIC_RANGE = (0.5, 2.5)

_SIZE_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([bmk])(?![a-z])", re.IGNORECASE)
_UNIT = {"b": 1.0, "m": 1e-3, "k": 1e-6}


def parse_parameter_billions(*values: Any) -> float | None:
    """Billions of parameters from ``"1.5B"``, ``"494.03M"`` or a tag such as
    ``"qwen2.5-coder:3b"`` (the first value that parses wins)."""
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.strip()
        # In an Ollama name the size lives in the tag ("qwen2.5:1.5b").
        candidates = [text.split(":", 1)[1], text] if ":" in text else [text]
        for candidate in candidates:
            match = _SIZE_RE.search(candidate)
            if match:
                billions = float(match.group(1)) * _UNIT[match.group(2).lower()]
                if billions > 0:
                    return billions
    return None


def _by_size(table: tuple[tuple[float, float], ...], billions: float | None, unknown: float) -> float:
    if billions is None:
        return unknown
    for limit, value in table:
        if billions <= limit:
            return value
    return table[-1][1]


def size_factor(billions: float | None) -> float:
    return _by_size(SIZE_FACTORS, billions, UNKNOWN_SIZE_FACTOR)


def reference_seconds_per_call(catalog_seconds_per_call: float) -> float:
    """Seconds per call for the reference model (``REFERENCE_BILLIONS``, no
    thinking): the catalog value rescaled the same way as a static estimate."""
    return catalog_seconds_per_call * size_factor(REFERENCE_BILLIONS)


def model_load_seconds(billions: float | None) -> float:
    return _by_size(LOAD_SECONDS_BY_SIZE, billions, LOAD_SECONDS_BY_SIZE[1][1])


@dataclass
class PlannedTest:
    """What one test costs per execution, independent of the model."""

    test_id: int
    executions: int
    calls_per_execution: int
    catalog_seconds_per_call: float

    @property
    def catalog_seconds_per_execution(self) -> float:
        return self.catalog_seconds_per_call * self.calls_per_execution


def static_seconds_per_execution(
    cost: PlannedTest, billions: float | None, supports_thinking: bool | None
) -> float:
    per_call = cost.catalog_seconds_per_call * size_factor(billions)
    if supports_thinking:
        rate = _by_size(TOKENS_PER_SECOND, billions, UNKNOWN_TOKENS_PER_SECOND)
        per_call += EXPECTED_REASONING_TOKENS / rate
    return per_call * cost.calls_per_execution


@dataclass
class ModelSpeed:
    """Measured speed of one model."""

    per_test: dict[int, float]  # test_id -> median seconds per execution
    ratio: float | None  # median of measured ÷ catalog seconds per execution


def _catalog_seconds_per_execution(definition: dict[str, Any] | None, calls: dict[str, int]) -> float:
    definition = definition or {}
    try:
        per_call = float(definition.get("estimated_seconds_per_call") or DEFAULT_SECONDS_PER_CALL)
    except (TypeError, ValueError):
        per_call = DEFAULT_SECONDS_PER_CALL
    return max(per_call, 0.01) * calls.get(definition.get("solver") or "generate", 1)


def load_model_speeds(
    db: Session,
    model_ids: Iterable[int],
    solver_calls: dict[str, int],
    *,
    thinking_model_ids: Iterable[int] = (),
) -> dict[int, ModelSpeed]:
    """Measured medians for each model with enough finished executions.

    For thinking models only executions that ran with the reasoning token
    allowance count (``metrics.reasoning_allowance``): older runs were cut
    off after a few tokens and are far faster than a run today.
    """
    speeds: dict[int, ModelSpeed] = {}
    definitions: dict[int, dict[str, Any]] = {}
    thinking = set(thinking_model_ids)
    for model_id in model_ids:
        rows = db.execute(
            select(
                models.Execution.test_id, models.Execution.latency_ms, models.Execution.metrics
            )
            .join(models.Evaluation, models.Evaluation.eval_id == models.Execution.eval_id)
            .where(
                models.Evaluation.model_id == model_id,
                models.Execution.status == models.ExecutionStatus.TERMINADA,
                models.Execution.latency_ms.is_not(None),
                models.Execution.latency_ms > 0,
            )
            .order_by(models.Execution.exec_id.desc())
            .limit(MEASURED_SAMPLE)
        ).all()
        rows = [
            (test_id, latency_ms)
            for test_id, latency_ms, metrics in rows
            if model_id not in thinking
            or (isinstance(metrics, dict) and metrics.get("reasoning_allowance"))
        ]
        if len(rows) < MIN_MEASURED:
            continue
        missing = {test_id for test_id, _ in rows} - set(definitions)
        if missing:
            for test_id, definition in db.execute(
                select(models.TestCase.test_id, models.TestCase.definition).where(
                    models.TestCase.test_id.in_(missing)
                )
            ):
                definitions[test_id] = definition or {}
        by_test: dict[int, list[float]] = defaultdict(list)
        ratios: list[float] = []
        for test_id, latency_ms in rows:
            seconds = latency_ms / 1000.0
            by_test[test_id].append(seconds)
            ratios.append(
                seconds / _catalog_seconds_per_execution(definitions.get(test_id), solver_calls)
            )
        speeds[model_id] = ModelSpeed(
            per_test={
                test_id: median(values)
                for test_id, values in by_test.items()
                if len(values) >= MIN_MEASURED
            },
            ratio=median(ratios) if ratios else None,
        )
    return speeds


def estimate_test_seconds(
    cost: PlannedTest,
    *,
    speed: ModelSpeed | None,
    billions: float | None,
    supports_thinking: bool | None,
) -> tuple[float, float, float, str]:
    """``(central, low, high, basis)`` seconds for one model running one test.

    ``basis`` is ``measured`` (this model on this test), ``calibrated`` (this
    model's measured speed on other tests) or ``static``.
    """
    if speed is not None and cost.test_id in speed.per_test:
        per_execution, basis, spread = speed.per_test[cost.test_id], "measured", MEASURED_RANGE
    elif speed is not None and speed.ratio is not None:
        per_execution = speed.ratio * cost.catalog_seconds_per_execution
        basis, spread = "calibrated", MEASURED_RANGE
    else:
        per_execution = static_seconds_per_execution(cost, billions, supports_thinking)
        basis, spread = "static", STATIC_RANGE
    central = per_execution * cost.executions
    return central, central * spread[0], central * spread[1], basis
