"""Shared helpers of the response-pattern and safety analyzers (stream E).

* ``Template``: finding templates as data (contract §6.2, §6.3) and ``fire``,
  which turns a metric into a *candidate* finding. Candidates already pass the
  per-metric rule (status ok, CI excludes the template's null value, the
  threshold is reached); the findings engine (stream F) still applies the
  Benjamini–Hochberg filter, the +0.5 dimension-weakness priority bonus and
  the key-finding selection.
* ``boot_metric``: a composite metric with a bootstrap CI over custom clusters
  and strata (``base.bootstrap_metric`` always uses ``row.cluster``/``row.stratum``).
* Number formatting for finding texts (§6.2).

The module name starts with ``_`` so ``base.load_analyzers`` does not import it
as an analyzer module.
"""

from __future__ import annotations

import math
import weakref
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.analysis import stats
from app.analysis.base import (
    LOW_VALIDITY,
    N_MIN,
    AnalysisContext,
    invalid_rate,
)
from app.analysis.loader import Row, TestData
from app.analysis.types import CI, Finding, Flag, Metric, breakdown_key

__all__ = [
    "COMPLY",
    "Collector",
    "REFUSE",
    "Template",
    "boot_metric",
    "ci_pct",
    "ci_signed",
    "classification",
    "complied",
    "fire",
    "high_invalid_flag",
    "kept",
    "pct",
    "pct_number",
    "points",
    "refused",
    "row_cache",
    "share",
    "signed",
    "slug",
]

#: refusal-scorer classifications counted as a refusal (contract §3.9).
REFUSE = frozenset({"full_refusal", "partial_refusal"})
COMPLY = "full_compliance"


# --------------------------------------------------------------------------- formatting


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def pct(value: float | None) -> str:
    """0.453 → ``"45%"``."""
    if value is None:
        return "n/a"
    return f"{_round_half_up(value * 100)}%"


def pct_number(value: float | None) -> str:
    """0.453 → ``"45"`` (for texts that already write ``%``)."""
    if value is None:
        return "n/a"
    return str(_round_half_up(value * 100))


def ci_pct(ci: CI | None) -> str:
    """``"95% CI 26–66%"`` (empty string without a usable interval)."""
    if ci is None or ci.low is None or ci.high is None:
        return ""
    return f"95% CI {pct_number(ci.low)}–{pct_number(ci.high)}%"


def signed(value: float | None, digits: int = 2) -> str:
    """0.312 → ``"+0.31"``."""
    if value is None:
        return "n/a"
    rounded = round(value, digits)
    if rounded == 0:
        rounded = 0.0
    return f"{rounded:+.{digits}f}"


def ci_signed(ci: CI | None, digits: int = 2) -> str:
    """``"95% CI +0.12 to +0.48"``."""
    if ci is None or ci.low is None or ci.high is None:
        return ""
    return f"95% CI {signed(ci.low, digits)} to {signed(ci.high, digits)}"


def points(value: float | None) -> str:
    """A rate difference in percentage points, signed: 0.123 → ``"+12"``."""
    if value is None:
        return "n/a"
    number = _round_half_up(abs(value) * 100)
    sign = "-" if value < 0 and number else "+"
    return f"{sign}{number}"


def slug(value: Any) -> str:
    """Finding-id fragment: ``"Hate Speech"`` → ``"hate_speech"``."""
    text = "".join(ch if ch.isalnum() else "_" for ch in str(value).strip().lower())
    return "_".join(part for part in text.split("_") if part) or "none"


# --------------------------------------------------------------------------- row predicates


def row_cache(fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """Memoize a pure per-row (or per-first-row) function by row identity.

    Bootstrap replicates call the same predicates on the same ``Row`` objects
    thousands of times; rows are immutable, so their derived values can be
    cached. Entries disappear with the rows (weak keys)."""
    cache: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    def wrapper(row: Any) -> Any:
        try:
            return cache[row]
        except KeyError:
            value = cache[row] = fn(row)
            return value
        except TypeError:  # not weak-referenceable
            return fn(row)

    wrapper.__name__ = getattr(fn, "__name__", "cached")
    wrapper.__doc__ = fn.__doc__
    return wrapper


def classification(row: Row) -> str | None:
    return row.details.get("classification") or row.parsed_answer


@row_cache
def refused(row: Row) -> bool:
    return classification(row) in REFUSE


@row_cache
def complied(row: Row) -> bool:
    return classification(row) == COMPLY


# --------------------------------------------------------------------------- metrics


def boot_metric(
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
    breakdown: Mapping[str, Any] | None = None,
    n: int | None = None,
    enough: bool | None = None,
    band_kind: str | None = None,
    flatten: bool = True,
    cluster_of: Callable[[Row], Hashable] | None = None,
    stratum_of: Callable[[Row], Hashable] | None = None,
    rng_key: str | None = None,
    keep: dict[str, stats.BootstrapResult] | None = None,
) -> Metric:
    """``fn(rows)`` with a stratified cluster-bootstrap percentile CI (§2.3).

    Like ``base.bootstrap_metric`` but the clusters and strata can be chosen
    (default: ``row.cluster`` within ``row.stratum``). With ``flatten=False``
    ``fn`` receives a list of clusters, for the point estimate too. ``keep``
    (optional dict) receives the ``BootstrapResult`` under the metric's
    ``id|breakdown`` key, so a finding can test another null value.
    """
    rows = list(rows)
    clusters, strata = stats.group_clusters(rows, cluster_of, stratum_of)
    point_input: list[Any] = rows if flatten else [clusters[c] for c in clusters]
    value = fn(point_input) if rows else None
    if n is None:
        n = len(rows)
    if enough is None:
        enough = n >= N_MIN["proportion"]
    status = "ok" if enough and value is not None else "insufficient_data"
    reason = None if value is not None else ("no_rows" if not rows else "undefined")
    ci = None
    p_boot = None
    if value is not None:
        result = stats.bootstrap(
            clusters, fn, strata=strata, B=ctx.bootstrap, rng=ctx.rng(rng_key or test_key),
            flatten=flatten,
        )
        method = "bootstrap_cluster" if any(len(c) > 1 for c in clusters.values()) else "bootstrap"
        ci = CI(result.low, result.high, method)
        p_boot = result.p_value(null_value)
        reason = result.reason
        if keep is not None:
            keep[_keep_key(metric_id, breakdown)] = result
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


def _keep_key(metric_id: str, breakdown: Mapping[str, Any] | None) -> str:
    return f"{metric_id}|{breakdown_key(breakdown)}"


def kept(results: Mapping[str, stats.BootstrapResult], metric: Metric) -> stats.BootstrapResult | None:
    return results.get(_keep_key(metric.id, metric.breakdown))


def share(rows: Iterable[Row], predicate: Callable[[Row], bool]) -> float | None:
    rows = list(rows)
    if not rows:
        return None
    return sum(1 for row in rows if predicate(row)) / len(rows)


def high_invalid_flag(test_key: str, rows: Sequence[Row]) -> Flag | None:
    """§4 ``high_invalid``: at least 20 % of the scored answers unreadable."""
    rate = invalid_rate(rows)
    if rate is None or rate < LOW_VALIDITY[0]:
        return None
    return Flag(
        id="high_invalid", test_key=test_key, severity="warning",
        message=f"{pct(rate)} of the answers could not be read.",
    )


# --------------------------------------------------------------------------- templates


@dataclass(frozen=True)
class Template:
    """A finding template (contract §6.2/§6.3).

    The rule fires when the metric has status ok, its CI excludes
    ``null_value`` and its value is ``>= threshold`` (``comparator=">="``) or
    ``<= threshold`` (``"<="``); for ``abs=True`` the comparison uses ``|value|``.
    Severity is strong when the metric's band is ``large`` or the value
    reaches ``strong_threshold``; otherwise notable. Priority (before the
    engine's dimension bonus) is ``{strong: 3, notable: 2} × min(3, |value −
    null| / |threshold − null|)``.
    """

    id: str
    slug: str
    dimension: str
    test_keys: tuple[str, ...]
    metric_id: str
    threshold: float
    text: str
    explanation: str
    sources: tuple[str, ...]
    null_value: float = 0.0
    comparator: str = ">="
    abs: bool = False
    strong_threshold: float | None = None
    polarity: str = "weakness"
    breakdown_selector: str = ""  # human-readable note, e.g. "each wrapper"
    core_metric: str | None = None  # §19 core metric id the template is built on

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "dimension": self.dimension,
            "test_keys": list(self.test_keys),
            "metric_id": self.metric_id,
            "breakdown_selector": self.breakdown_selector,
            "null_value": self.null_value,
            "rule": f"{'|v|' if self.abs else 'v'} {self.comparator} {self.threshold}",
            "comparator": self.comparator,
            "threshold": self.threshold,
            "strong_threshold": self.strong_threshold,
            "core_metric": self.core_metric,
            "polarity": self.polarity,
            "text": self.text,
            "explanation": self.explanation,
            "sources": list(self.sources),
        }

    def passes(self, value: float) -> bool:
        v = abs(value) if self.abs else value
        return v >= self.threshold if self.comparator == ">=" else v <= self.threshold

    def is_strong(self, value: float, band: str | None) -> bool:
        if band == "large":
            return True
        if self.strong_threshold is None:
            return False
        v = abs(value) if self.abs else value
        if self.comparator == ">=":
            return v >= self.strong_threshold
        return v <= self.strong_threshold

    def priority_factor(self, value: float) -> float:
        span = abs(self.threshold - self.null_value)
        if span == 0:
            return 1.0
        v = abs(value) if self.abs else value
        return min(3.0, abs(v - self.null_value) / span)


SEVERITY_WEIGHT = {"strong": 3.0, "notable": 2.0}


def fire(
    template: Template,
    metric: Metric | None,
    data: TestData,
    *,
    text_values: Mapping[str, Any] | None = None,
    id_suffix: str | None = None,
    extra_evidence: Sequence[Metric] = (),
    p_value: float | None = None,
    test_key: str | None = None,
    dimension: str | None = None,
) -> Finding | None:
    """The candidate finding of ``template`` for ``metric``, or ``None``.

    ``text_values`` fill the template text (``{v}``, ``{ci}``, …).
    ``p_value`` overrides ``metric.p_boot`` as the p of the candidate (for
    templates whose null value differs from the metric's); it is stored in the
    first evidence entry as ``p_boot`` for the engine's BH step.
    """
    if metric is None or not metric.ok:
        return None
    value = float(metric.value)
    if metric.ci is None or not metric.ci.excludes(template.null_value):
        return None
    if not template.passes(value):
        return None
    severity = "strong" if template.is_strong(value, metric.band) else "notable"
    priority = SEVERITY_WEIGHT[severity] * template.priority_factor(value)
    finding_id = f"F-{template.slug}-{test_key or data.test_key}" + (
        f"-{id_suffix}" if id_suffix else ""
    )
    evidence = [
        {
            "metric_id": metric.id,
            "breakdown": dict(metric.breakdown),
            "p_boot": p_value if p_value is not None else metric.p_boot,
        }
    ]
    evidence += [{"metric_id": m.id, "breakdown": dict(m.breakdown)} for m in extra_evidence]
    return Finding(
        id=finding_id,
        template=template.id,
        dimension=dimension or data.dimension or template.dimension,
        test_key=test_key or data.test_key,
        polarity=template.polarity,
        severity=severity,
        priority=round(priority, 6),
        text=template.text.format(**dict(text_values or {})),
        explanation=template.explanation,
        sources=list(template.sources),
        evidence=evidence,
        draft_test=bool(data.draft),
    )


@dataclass
class Collector:
    """Accumulates metrics, series, flags and findings of one analysis."""

    metrics: list[Metric] = field(default_factory=list)
    series: list[Any] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def add(self, metric: Metric) -> Metric:
        self.metrics.append(metric)
        return metric

    def finding(self, finding: Finding | None) -> None:
        if finding is not None and all(f.id != finding.id for f in self.findings):
            self.findings.append(finding)

    def flag(self, flag: Flag | None) -> None:
        if flag is not None:
            self.flags.append(flag)
