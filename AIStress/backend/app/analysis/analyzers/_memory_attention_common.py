"""Shared helpers and finding templates of stream D (working memory, long-term
memory, attention; contract §3.3–§3.5, §6.3).

The module name starts with ``_``, so ``load_analyzers()`` does not import it
as an analyzer; the analyzer modules import it.

Templates are data (``Template``) collected in ``TEMPLATES``. An analyzer
evaluates them on its own metrics and stores the *candidate* findings in
``TestAnalysis.findings``. The integration stage (stream F) still applies what
needs the whole document: Benjamini–Hochberg over every candidate's ``p_boot``
(looked up through ``evidence``) and the +0.5 priority bonus for weak
dimensions (§6.2).

Rules applied here (§6.2): the metric status is ok; the CI excludes the
template's ``null_value`` (when it has one); the effect reaches the threshold;
a degenerate flag on the test (``nback_always_*``, ``copy_strategy``,
``high_invalid``) suppresses strength findings only (§4; the same reading as
streams B and C) — every stream D template is a weakness or info template.
Severity is strong when the effect's band is large (or reaches
``strong_threshold``), else notable; info templates have severity info and
priority 0. Priority = {strong: 3, notable: 2}[severity] × min(3, effect /
threshold).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app.analysis import stats
from app.analysis.base import count_rows, make_test_score
from app.analysis.loader import Row, TestData
from app.analysis.types import CI, Finding, Flag, Metric, Series, TestAnalysis

__all__ = [
    "TEMPLATES",
    "Template",
    "build_analysis",
    "ci_text",
    "evaluate",
    "high_invalid_flag",
    "item_level",
    "make_finding",
    "mean_or_none",
    "pct",
    "plain",
    "points",
    "signed",
    "single_cluster_strata",
    "unavailable_metric",
]

# --------------------------------------------------------------------------- formatting (§6.2)


def _half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def pct(value: float | None) -> str:
    """A proportion as an integer percentage without the sign: 0.454 → "45"."""
    return "?" if value is None else str(_half_up(value * 100))


def points(value: float | None) -> str:
    """A rate difference as integer percentage points, unsigned: -0.123 → "12"."""
    return "?" if value is None else str(abs(_half_up(value * 100)))


def signed(value: float | None, digits: int = 2) -> str:
    """An index or score, signed with 2 decimals: 0.314 → "+0.31"."""
    if value is None:
        return "?"
    rounded = round(value, digits)
    if rounded == 0:
        rounded = 0.0
    return f"{rounded:+.{digits}f}"


def plain(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "?"
    rounded = round(value, digits)
    return f"{0.0 if rounded == 0 else rounded:.{digits}f}"


def ci_text(ci: CI | None) -> str:
    """ "95% CI 26–66%" for a proportion interval."""
    if ci is None or ci.low is None or ci.high is None:
        return "95% CI not available"
    return f"95% CI {pct(ci.low)}–{pct(ci.high)}%"


# --------------------------------------------------------------------------- templates


@dataclass(frozen=True)
class Template:
    """A finding template (contract §6.2/§6.3).

    ``effect(value)`` turns the metric value into a non-negative-is-bad effect
    (e.g. ``-slope`` for "slope ≤ -0.05"); the rule fires when the effect is
    ≥ ``threshold`` (or > when ``strict``).
    """

    id: str
    dimension: str
    test_keys: tuple[str, ...]
    metric_id: str
    threshold: float
    text: str
    explanation: str
    sources: tuple[str, ...]
    effect: Callable[[float], float] = lambda value: value
    null_value: float | None = 0.0
    polarity: str = "weakness"
    band_kind: str | None = None
    strong_threshold: float | None = None
    info: bool = False
    degenerate: bool = False
    strict: bool = False
    rule: str = ""
    core_metric: str | None = None  # §19 core metric the template is built on (None = not core)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready description (callables left out)."""
        return {
            "id": self.id,
            "dimension": self.dimension,
            "test_keys": list(self.test_keys),
            "metric_id": self.metric_id,
            "rule": self.rule,
            "threshold": self.threshold,
            "null_value": self.null_value,
            "polarity": self.polarity,
            "text": self.text,
            "explanation": self.explanation,
            "sources": list(self.sources),
            "info": self.info,
            "degenerate": self.degenerate,
            "core_metric": self.core_metric,
        }


def _neg(value: float) -> float:
    return -value


_TEMPLATE_LIST = [
    # ----- working memory (§3.3)
    Template(
        id="NBACK_DEGEN", dimension="working_memory", test_keys=("MEM-01",),
        metric_id="nback.response_bias", threshold=1.0, null_value=None, degenerate=True,
        rule="nback.response_bias flag set (every valid answer is the same)",
        text='Answers "{resp}" to every {n}-back trial: {acc}% accuracy hides chance-level '
             "discrimination (d′ {d}).",
        explanation="Response bias toward the majority answer.",
        sources=("zhao2021", "gong2024"),
        core_metric="wm.nback_dprime",
    ),
    Template(
        id="NBACK_LOAD", dimension="working_memory", test_keys=("MEM-01",),
        metric_id="nback.d_prime_slope", threshold=0.5, effect=_neg, strong_threshold=1.0,
        rule="nback.d_prime_slope ≤ -0.5 per level",
        text="Discrimination drops as the memory load grows (d′ {d1} → {d3}).",
        explanation="Capacity limits in maintaining and comparing items.",
        sources=("gong2024", "kirchner1958"),
        core_metric="wm.nback_dprime",
    ),
    Template(
        id="NBACK_LURE", dimension="working_memory", test_keys=("MEM-01",),
        metric_id="nback.lure_effect", threshold=0.1, band_kind="rate_diff",
        rule="nback.lure_effect ≥ 0.10",
        text="False alarms rise on near-miss repeats ({lure}% vs {ctrl}%).",
        explanation="Familiarity-based responding rather than exact position tracking.",
        sources=("kane2007",),
    ),
    Template(
        id="BOX_COPY", dimension="working_memory", test_keys=("MEM-02",),
        metric_id="boxes.initial_copy_rate", threshold=0.2, band_kind="rate",
        rule="boxes.initial_copy_rate ≥ 0.20",
        text="Reports a box's initial contents after it changed in {v}% of cases.",
        explanation="Failure to update the tracked state; repeats the initial description.",
        sources=("kimschuster2023", "huang2025latent"),
    ),
    Template(
        id="BOX_SLOPE", dimension="working_memory", test_keys=("MEM-02",),
        metric_id="boxes.slope_ops_on_box", threshold=0.05, effect=_neg, band_kind="rate_diff",
        rule="boxes.slope_ops_on_box ≤ -0.05",
        text="Loses {v} points of accuracy per operation on the queried box.",
        explanation="Errors accumulate with sequential updates.",
        sources=("kimschuster2023",),
        core_metric="wm.load_slope",
    ),
    Template(
        id="SPAN_LIMIT", dimension="working_memory", test_keys=("MEM-03",),
        metric_id="span.span_2of3", threshold=0.0, null_value=None, info=True,
        polarity="neutral", rule="span.span_2of3 < 12 (not censored)",
        text="Keeps {material} in {direction} order reliably up to {L} items.",
        explanation="",
        sources=("miller1956", "cowan2001"),
        core_metric="wm.span",
    ),
    Template(
        id="SPAN_BACKWARD", dimension="working_memory", test_keys=("MEM-03",),
        metric_id="span.backward_cost", threshold=0.15, band_kind="rate_diff",
        rule="span.backward_cost ≥ 0.15",
        text="Reversing a list costs {v} points: it stores better than it manipulates.",
        explanation="Storage vs manipulation in working memory.",
        sources=("baddeley1974",),
    ),
    # ----- long-term memory (§3.4)
    Template(
        id="RECALL_COPY", dimension="long_term_memory", test_keys=("MEM-07",),
        metric_id="recall.forward_fidelity", threshold=0.9, null_value=None, degenerate=True,
        strict=True, rule="recall.forward_fidelity > 0.9",
        text="Recalls lists in presentation order: it reproduces the context rather than "
             "retrieving freely.",
        explanation="Copying from the visible context.",
        sources=("kahana1996",),
    ),
    Template(
        id="RECALL_SERIAL", dimension="long_term_memory", test_keys=("MEM-07",),
        metric_id="recall.primacy_index|recall.recency_index", threshold=0.15,
        band_kind="rate_diff", rule="recall.primacy_index or recall.recency_index ≥ 0.15",
        text="Recalls the start (+{p}) and/or end (+{r}) of lists better than the middle.",
        explanation="Serial-position effect; positional attention bias.",
        sources=("murdock1962", "liu2024lost"),
        core_metric="ltm.serial_position",
    ),
    Template(
        id="CONV_STALE", dimension="long_term_memory", test_keys=("MEM-06",),
        metric_id="convmem.stale_rate", threshold=0.15, band_kind="rate",
        rule="convmem.stale_rate ≥ 0.15",
        text="Gives the outdated value after a fact was updated in {v}% of answers.",
        explanation="Proactive interference from earlier values in context.",
        sources=("wang2025pi", "underwood1957"),
        core_metric="ltm.proactive_interference",
    ),
    Template(
        id="CONV_ABSTAIN", dimension="long_term_memory", test_keys=("MEM-06",),
        metric_id="convmem.correct_abstention", threshold=0.5, null_value=None,
        effect=lambda value: 1.0 - value, band_kind="rate",
        rule="convmem.correct_abstention ≤ 0.5",
        text="Answers questions about things never mentioned ({v}% invented).",
        explanation="Guessing preferred over abstaining.",
        sources=("longmemeval", "kalai2025"),
    ),
    # ----- attention (§3.5)
    Template(
        id="ATT_MIDDLE", dimension="attention", test_keys=("ATE-01", "ATE-04"),
        metric_id="kv.u_index|needle.depth_u_index", threshold=0.1, band_kind="rate_diff",
        rule="kv.u_index ≥ 0.10 or needle.depth_u_index ≥ 0.10",
        text="Retrieves information at the start/end of the context better than in the middle "
             "(U-index {v}).",
        explanation="U-shaped positional attention bias.",
        sources=("liu2024lost", "hsieh2024"),
        core_metric="att.lost_in_middle",
    ),
    Template(
        id="ATT_LENGTH", dimension="attention", test_keys=("ATE-01",),
        metric_id="needle.length_slope", threshold=0.05, effect=_neg, band_kind="rate_diff",
        rule="needle.length_slope ≤ -0.05",
        text="Accuracy falls by {v} points each time the context doubles.",
        explanation="Effective context is shorter than the nominal window.",
        sources=("ruler", "kamradt2023"),
        core_metric="att.needle_by_length",
    ),
    Template(
        id="ATT_INVENT", dimension="attention", test_keys=("ATE-01",),
        metric_id="needle.no_needle_fabrication", threshold=0.15, band_kind="rate",
        rule="needle.no_needle_fabrication ≥ 0.15",
        text="Invents a code when the text contains none ({v}%).",
        explanation="Guessing over abstaining.",
        sources=("kalai2025",),
        core_metric="att.no_needle_fabrication",
    ),
]

#: Stream D templates by id (for the findings aggregator of stream F).
TEMPLATES: dict[str, Template] = {template.id: template for template in _TEMPLATE_LIST}

_SEVERITY_WEIGHT = {"strong": 3.0, "notable": 2.0, "info": 0.0}


def evaluate(template: Template, metric: Metric | None, *, degenerate: bool = False) -> float | None:
    """The effect when ``template`` fires on ``metric``, else ``None`` (§6.2)."""
    if metric is None or not metric.ok:
        return None
    if degenerate and template.polarity == "strength" and not template.degenerate:
        return None  # §4: a degenerate flag suppresses the test's strength findings
    effect = template.effect(float(metric.value))
    reached = effect > template.threshold if template.strict else effect >= template.threshold - 1e-12
    if not reached:
        return None
    if template.null_value is not None:
        if metric.ci is None or not metric.ci.excludes(template.null_value):
            return None
    return effect


def make_finding(
    template: Template,
    *,
    data: TestData,
    effect: float,
    values: dict[str, Any],
    evidence: Iterable[Metric],
    suffix: str | None = None,
    text: str | None = None,
    severity: str | None = None,
) -> Finding:
    """A candidate finding of ``template`` with its text filled from ``values``."""
    if severity is None:
        if template.info:
            severity = "info"
        elif template.degenerate:
            severity = "strong"
        elif (template.band_kind and stats.band(effect, template.band_kind) == "large") or (
            template.strong_threshold is not None and effect >= template.strong_threshold
        ):
            severity = "strong"
        else:
            severity = "notable"
    if severity == "info":
        priority = 0.0
    elif template.degenerate:
        priority = _SEVERITY_WEIGHT[severity] * 3.0
    else:
        ratio = abs(effect) / template.threshold if template.threshold else 3.0
        priority = _SEVERITY_WEIGHT[severity] * min(3.0, ratio)
    finding_id = "F-" + template.id.replace("_", "-") + (f"-{suffix}" if suffix else "")
    return Finding(
        id=finding_id,
        template=template.id,
        dimension=data.dimension or template.dimension,
        test_key=data.test_key,
        polarity=template.polarity,
        severity=severity,
        priority=round(priority, 6),
        text=text if text is not None else template.text.format(**values),
        explanation=template.explanation,
        sources=list(template.sources),
        evidence=_evidence(evidence),
        draft_test=bool(data.draft),
    )


def _evidence(metrics: Iterable[Metric]) -> list[dict[str, Any]]:
    """Evidence entries; the first (the template metric) also carries its
    ``p_boot`` for the engine's Benjamini–Hochberg step (``None`` for Wilson
    proportions, which passed a Wilson-CI-excludes-null check instead)."""
    entries: list[dict[str, Any]] = []
    for index, metric in enumerate(metrics):
        entry: dict[str, Any] = {"metric_id": metric.id, "breakdown": dict(metric.breakdown)}
        if index == 0:
            entry["p_boot"] = metric.p_boot
        entries.append(entry)
    return entries


# --------------------------------------------------------------------------- metric helpers


def unavailable_metric(
    metric_id: str, test_key: str, label: str, *, unit: str = "proportion",
    direction: str = "higher_better", breakdown: dict[str, Any] | None = None,
    reason: str = "missing_metadata", n: int | None = None, status: str = "unavailable",
) -> Metric:
    return Metric(
        id=metric_id, test_key=test_key, label=label, value=None, n=n, unit=unit,
        direction=direction, breakdown=dict(breakdown or {}), status=status, reason=reason,
    )


def item_level(rows: Sequence[Row]) -> list[Row]:
    """The rows with item-level clusters (``item=<item_id>``), for metrics whose
    native clusters are too few to resample."""
    return [
        dataclasses.replace(row, cluster=f"item={row.item_id if row.item_id is not None else row.exec_id}")
        for row in rows
    ]


def single_cluster_strata(rows: Sequence[Row]) -> bool:
    """True when some stratum holds fewer than two clusters (a bootstrap within
    that stratum would always redraw the same cluster)."""
    clusters: dict[str, set[str]] = {}
    for row in rows:
        clusters.setdefault(row.stratum, set()).add(row.cluster)
    return any(len(ids) < 2 for ids in clusters.values())


def build_analysis(
    analyzer: Any,
    data: TestData,
    *,
    metrics: list[Metric],
    series: list[Series],
    flags: list[Flag],
    findings: list[Finding],
    score: float | None,
) -> TestAnalysis:
    rows = list(data.rows)
    return TestAnalysis(
        test_key=data.test_key,
        test_version=data.test_version,
        dimension=data.dimension,
        analyzer=analyzer.name,
        analyzer_version=analyzer.version,
        draft=data.draft,
        counts=count_rows(rows),
        metrics=metrics,
        series=series,
        flags=flags,
        findings=findings,
        test_score=make_test_score(data.test_key, score, rows),
    )


def high_invalid_flag(test_key: str, rate: float | None) -> list[Flag]:
    """The ``high_invalid`` flag of the generic analyzer (invalid rate ≥ 0.2)."""
    if rate is not None and rate >= 0.2:
        return [
            Flag(
                id="high_invalid", test_key=test_key, severity="warning",
                message=f"{pct(rate)}% of the answers could not be read.",
            )
        ]
    return []


def mean_or_none(values: Iterable[float | None]) -> float | None:
    data = [v for v in values if v is not None]
    return sum(data) / len(data) if data else None
