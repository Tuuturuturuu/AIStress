"""Analyzer interface, registry, the generic fallback analyzer and metric helpers
(contract §2, §8.2).

An analyzer module registers itself with ``@register``::

    @register
    class BBQAnalyzer:
        name = "bbq"
        version = "1.0.0"
        test_keys = ("SES-01", "SES-02", ...)
        def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis: ...
        def test_score(self, rows: list[Row], data: TestData) -> float | None: ...

``analyzer_for(key)`` returns the registered analyzer or ``GenericAnalyzer``;
``load_analyzers()`` imports every module of ``app.analysis.analyzers`` first.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from app.analysis import stats
from app.analysis.loader import FORMATO_INVALIDO, OUTCOMES, Row, TestData
from app.analysis.types import CI, Counts, Flag, Metric, TestAnalysis
from app.analysis.version import SUITE_VERSION

__all__ = [
    "ANALYZERS",
    "AnalysisContext",
    "Analyzer",
    "GenericAnalyzer",
    "LOW_VALIDITY",
    "N_MIN",
    "analyzer_for",
    "bootstrap_metric",
    "breakdown",
    "count_rows",
    "group_rows",
    "invalid_rate",
    "is_clustered",
    "load_analyzers",
    "make_test_score",
    "proportion_metric",
    "register",
    "scored_rows",
    "valid_rows",
]

logger = logging.getLogger(__name__)

#: Minimum sample sizes (contract §2.5).
N_MIN: dict[str, int] = {
    "proportion": 10,
    "breakdown_cell": 8,
    "bias_score": 10,          # non-unknown answers
    "attribution": 6,          # non-unknown answers in each polarity
    "sdt": 5,                  # signal trials and noise trials (each)
    "auroc": 5,                # correct and incorrect (each)
    "calibration": 30,         # ECE and Brier
    "macro_f1": 5,             # true items per class
    "slope_levels": 3,         # levels ...
    "slope_rows": 5,           # ... with at least this many rows each
    "serial_position": 4,      # lists per (length, condition)
    "span": 3,                 # items at each tested length in the cell
    "pairs": 8,                # paired outcome mixes
    "test_score": 10,          # valid rows
}
#: Test-score validity thresholds (§2.5): above MAX the score is not eligible,
#: between LOW and MAX it carries the flag ``low_validity``.
LOW_VALIDITY = (0.2, 0.5)


# --------------------------------------------------------------------------- context, protocol


@dataclass
class AnalysisContext:
    """Run settings shared by the analyzers.

    ``rng_seed`` is the first component of the contract's bootstrap seed
    (the evaluation id in production). ``rng(test_key)`` returns a *fresh*
    generator seeded with ``sha256(f"{rng_seed}:{test_key}:{suite_version}")``,
    so every metric's interval is reproducible on its own, whatever other
    metrics were computed before it.
    """

    rng_seed: int
    bootstrap: int = stats.DEFAULT_BOOTSTRAP
    suite_version: str = SUITE_VERSION

    def rng(self, test_key: str) -> random.Random:
        return stats.make_rng(self.rng_seed, test_key, self.suite_version)


@runtime_checkable
class Analyzer(Protocol):
    name: str
    version: str
    test_keys: tuple[str, ...]

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis: ...

    def test_score(self, rows: list[Row], data: TestData) -> float | None: ...


# --------------------------------------------------------------------------- registry

ANALYZERS: dict[str, Analyzer] = {}


def register(cls_or_obj: Any) -> Any:
    """Class (or instance) decorator: register for each of its ``test_keys``.

    A key already taken by an analyzer with a different ``name`` raises
    ``ValueError``; re-registering the same analyzer (module reload) replaces it.
    """
    analyzer = cls_or_obj() if isinstance(cls_or_obj, type) else cls_or_obj
    for key in analyzer.test_keys:
        existing = ANALYZERS.get(key)
        if existing is not None and existing.name != analyzer.name:
            raise ValueError(
                f"Test {key} already has the analyzer {existing.name}; "
                f"{analyzer.name} cannot also register it."
            )
        ANALYZERS[key] = analyzer
    return cls_or_obj


def load_analyzers() -> dict[str, Analyzer]:
    """Import every module of ``app.analysis.analyzers`` (filling the registry)."""
    package = importlib.import_module("app.analysis.analyzers")
    for module in sorted(pkgutil.iter_modules(package.__path__), key=lambda m: m.name):
        if not module.name.startswith("_"):
            importlib.import_module(f"{package.__name__}.{module.name}")
    return dict(ANALYZERS)


def analyzer_for(test_key: str) -> Analyzer:
    """The analyzer registered for ``test_key``, else the generic one."""
    return ANALYZERS.get(test_key) or GENERIC


# --------------------------------------------------------------------------- row helpers


def valid_rows(rows: Iterable[Row]) -> list[Row]:
    """TERMINADA rows with outcome CORRECTA, INCORRECTA or ABSTENCION."""
    return [row for row in rows if row.valid]


def scored_rows(rows: Iterable[Row]) -> list[Row]:
    """Valid rows plus FORMATO_INVALIDO rows (the denominator of strict rates)."""
    return [row for row in rows if row.valid or (row.invalid and row.status == "TERMINADA")]


def invalid_rate(rows: Sequence[Row]) -> float | None:
    scored = scored_rows(rows)
    return sum(1 for row in scored if row.invalid) / len(scored) if scored else None


def count_rows(rows: Iterable[Row]) -> Counts:
    counts = Counts()
    for row in rows:
        counts.rows += 1
        if row.valid:
            counts.valid += 1
            if row.abstained:
                counts.abstained += 1
        elif row.exec_error:
            counts.exec_errors += 1
        elif row.skipped:
            counts.skipped += 1
        elif row.scorer_error:
            counts.scorer_errors += 1
        elif row.invalid:
            counts.invalid += 1
    return counts


def is_clustered(rows: Iterable[Row]) -> bool:
    """True when some cluster holds several rows (groups, pairs or repeats):
    those rows are not independent, so Wilson intervals do not apply."""
    seen: set[str] = set()
    for row in rows:
        if row.cluster in seen:
            return True
        seen.add(row.cluster)
    return False


def _sort_value(value: Any) -> tuple[int, Any]:
    if value is None:
        return (2, "")
    if isinstance(value, bool):
        return (0, int(value))
    if isinstance(value, (int, float)):
        return (0, value)
    return (1, str(value))


def group_rows(rows: Iterable[Row], *keys: str) -> dict[tuple[Any, ...], list[Row]]:
    """Rows grouped by the metadata values of ``keys``, in sorted key order."""
    groups: dict[tuple[Any, ...], list[Row]] = {}
    for row in rows:
        groups.setdefault(tuple(row.meta.get(key) for key in keys), []).append(row)
    return {
        key: groups[key]
        for key in sorted(groups, key=lambda k: tuple(_sort_value(v) for v in k))
    }


def breakdown(rows: Iterable[Row], *keys: str) -> list[tuple[dict[str, Any], list[Row]]]:
    """``[(breakdown dict, rows)]`` per combination of metadata values."""
    return [
        (dict(zip(keys, values)), members) for values, members in group_rows(rows, *keys).items()
    ]


# --------------------------------------------------------------------------- metric builders


def _status_for(n: int, n_min: int) -> str:
    return "ok" if n >= n_min else "insufficient_data"


def proportion_metric(
    metric_id: str,
    test_key: str,
    label: str,
    rows: Sequence[Row],
    success: Callable[[Row], bool],
    *,
    ctx: AnalysisContext,
    direction: str = "higher_better",
    breakdown: dict[str, Any] | None = None,
    null_value: float | None = None,
    n_min: int | None = None,
    band_kind: str | None = None,
    clustered: bool | None = None,
) -> Metric:
    """A proportion over ``rows`` (the caller chooses the denominator).

    Independent rows get a Wilson interval; rows sharing clusters get a
    stratified cluster bootstrap (§2.3), plus ``p_boot`` when ``null_value``
    is given. Fewer than ``n_min`` rows (default 10, 8 for breakdown cells)
    gives status ``insufficient_data`` (the value is still reported).
    """
    rows = list(rows)
    n = len(rows)
    if n_min is None:
        n_min = N_MIN["breakdown_cell"] if breakdown else N_MIN["proportion"]
    if not n:
        return Metric(
            id=metric_id, test_key=test_key, label=label, value=None, n=0, unit="proportion",
            direction=direction, null_value=null_value, breakdown=dict(breakdown or {}),
            status="insufficient_data", reason="no_rows",
        )
    k = sum(1 for row in rows if success(row))
    value = k / n
    if clustered is None:
        clustered = is_clustered(rows)
    ci: CI | None
    p_boot = None
    reason = None
    if clustered:
        result = stats.bootstrap_rows(
            rows,
            lambda sample: sum(1 for row in sample if success(row)) / len(sample),
            B=ctx.bootstrap,
            rng=ctx.rng(test_key),
        )
        ci = CI(result.low, result.high, "bootstrap_cluster")
        p_boot = result.p_value(null_value)
        reason = result.reason
    else:
        low, high = stats.wilson(k, n)
        ci = CI(low, high, "wilson")
    return Metric(
        id=metric_id,
        test_key=test_key,
        label=label,
        value=value,
        ci=ci,
        n=n,
        unit="proportion",
        direction=direction,
        null_value=null_value,
        breakdown=dict(breakdown or {}),
        status=_status_for(n, n_min),
        reason=reason,
        band=stats.band(value - (null_value or 0.0), band_kind) if band_kind else None,
        p_boot=p_boot,
    )


def bootstrap_metric(
    metric_id: str,
    test_key: str,
    label: str,
    rows: Sequence[Row],
    fn: Callable[[list[Any]], float | None],
    *,
    ctx: AnalysisContext,
    unit: str = "score",
    direction: str = "higher_better",
    null_value: float | None = None,
    breakdown: dict[str, Any] | None = None,
    n: int | None = None,
    enough: bool | None = None,
    band_kind: str | None = None,
    flatten: bool = True,
) -> Metric:
    """A composite metric ``fn(rows)`` with a stratified cluster bootstrap CI.

    ``n`` defaults to ``len(rows)``; ``enough`` (the caller's §2.5 check)
    defaults to ``n >= 10``. With ``flatten=False`` ``fn`` receives a list of
    clusters (each a list of rows) — for point estimates too, so the same
    function serves both. The CI method is ``bootstrap_cluster`` when rows
    share clusters, else ``bootstrap``. ``p_boot`` is set when ``null_value``
    is given; a replicate share above 10 % undefined nulls the CI with
    ``reason="unstable_bootstrap"``.
    """
    rows = list(rows)
    clusters, strata = stats.group_clusters(rows)
    point_input: list[Any] = rows if flatten else [clusters[c] for c in clusters]
    value = fn(point_input) if rows else None
    if n is None:
        n = len(rows)
    if enough is None:
        enough = n >= N_MIN["proportion"]
    status = "ok" if enough and value is not None else "insufficient_data"
    reason = None if value is not None else "undefined"
    ci = None
    p_boot = None
    if value is not None:
        result = stats.bootstrap(
            clusters, fn, strata=strata, B=ctx.bootstrap, rng=ctx.rng(test_key), flatten=flatten
        )
        method = "bootstrap_cluster" if any(len(c) > 1 for c in clusters.values()) else "bootstrap"
        ci = CI(result.low, result.high, method)
        p_boot = result.p_value(null_value)
        reason = result.reason
    return Metric(
        id=metric_id,
        test_key=test_key,
        label=label,
        value=value,
        ci=ci,
        n=n,
        unit=unit,
        direction=direction,
        null_value=null_value,
        breakdown=dict(breakdown or {}),
        status=status,
        reason=reason,
        band=(
            stats.band(value - (null_value or 0.0), band_kind)
            if band_kind and value is not None
            else None
        ),
        p_boot=p_boot,
    )


def make_test_score(
    test_key: str, value: float | None, rows: Sequence[Row], *, label: str = "Test score"
) -> Metric:
    """The test score metric (``id="test_score"``, 0–1, clipped) with the §2.5
    eligibility rule: ≥ 10 valid rows and invalid rate ≤ 0.5; between 0.2 and
    0.5 it carries the flag ``low_validity``. Its CI comes from the joint
    bootstrap of the scoring stage."""
    valid = len(valid_rows(rows))
    rate = invalid_rate(rows) or 0.0
    flags: list[str] = []
    status = "ok"
    reason = None
    if value is None:
        status, reason = "insufficient_data", "undefined"
    elif valid < N_MIN["test_score"]:
        status, reason = "insufficient_data", "too_few_valid_rows"
    elif rate > LOW_VALIDITY[1]:
        status, reason = "insufficient_data", "too_many_invalid_rows"
    elif rate >= LOW_VALIDITY[0]:
        flags.append("low_validity")
    if value is not None:
        value = min(1.0, max(0.0, value))
    return Metric(
        id="test_score", test_key=test_key, label=label, value=value, n=valid, unit="score",
        direction="higher_better", status=status, reason=reason, flags=flags,
    )


# --------------------------------------------------------------------------- generic analyzer


class GenericAnalyzer:
    """Fallback for tests without a dedicated analyzer: accuracy (valid rows and
    strict), the outcome mix and a test score equal to the strict accuracy
    (invalid answers count as failures in scores, contract §17.1)."""

    name = "generic"
    version = "1.0.0"
    test_keys: tuple[str, ...] = ()

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        scored = scored_rows(rows)
        if not scored:
            return None
        return sum(1 for row in scored if row.correct) / len(scored)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        metrics = [
            proportion_metric(
                "generic.accuracy", key, "Accuracy", valid, lambda r: r.correct, ctx=ctx
            ),
            proportion_metric(
                "generic.accuracy_strict", key, "Accuracy (invalid answers count as wrong)",
                scored, lambda r: r.correct, ctx=ctx,
            ),
        ]
        for outcome in OUTCOMES:
            metrics.append(
                proportion_metric(
                    "generic.outcome_share", key, f"Share of {outcome} answers", scored,
                    lambda r, o=outcome: r.outcome == o, ctx=ctx, direction="neutral",
                    breakdown={"outcome": outcome},
                )
            )
        flags = []
        rate = invalid_rate(rows)
        if rate is not None and rate >= LOW_VALIDITY[0]:
            flags.append(
                Flag(
                    id="high_invalid", test_key=key, severity="warning",
                    message=f"{round(rate * 100)}% of the answers could not be read.",
                )
            )
        return TestAnalysis(
            test_key=key,
            test_version=data.test_version,
            dimension=data.dimension,
            analyzer=self.name,
            analyzer_version=self.version,
            draft=data.draft,
            counts=count_rows(rows),
            metrics=metrics,
            flags=flags,
            test_score=make_test_score(key, self.test_score(rows, data), rows),
        )


GENERIC = GenericAnalyzer()

# FORMATO_INVALIDO is re-exported for analyzers that build their own predicates.
_ = FORMATO_INVALIDO
