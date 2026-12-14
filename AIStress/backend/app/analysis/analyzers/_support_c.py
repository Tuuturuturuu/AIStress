"""Shared helpers of the stream-C analyzers (hallucination, metacognition,
sentiment): number formatting for finding texts, label/SDT/pair helpers and a
small finding-template evaluator (contract §6).

The module name starts with ``_`` so ``base.load_analyzers()`` does not import
it as an analyzer module; the analyzer modules import it themselves.

Finding templates are data (``Template``) with a ``rule`` callable over the
``TestAnalysis``. Each analyzer evaluates its own templates and stores the
resulting *candidate* findings in ``TestAnalysis.findings``. The document-level
steps of §6.2 that need every test at once — Benjamini–Hochberg over the
``p_boot`` of all candidates, the +0.5 priority bonus of weak dimensions and the
key-finding selection — belong to the findings engine (stream F), which can
re-evaluate the same ``TEMPLATES`` exported by each analyzer module.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.analysis import stats
from app.analysis.base import LOW_VALIDITY, N_MIN, AnalysisContext, bootstrap_metric, invalid_rate
from app.analysis.loader import Row
from app.analysis.types import CI, Finding, Flag, Metric, Series, SeriesLine, TestAnalysis

__all__ = [
    "DEGENERATE_FLAGS",
    "Match",
    "PAIR_PATTERNS",
    "Template",
    "at_least",
    "ci_pct",
    "decimals",
    "evaluate_templates",
    "high_invalid_flag",
    "label_of",
    "pair_pattern_metrics",
    "pair_patterns",
    "pct",
    "point_metric",
    "sdt_counts",
    "sdt_metrics",
    "signed",
    "significant",
]

#: Flags that mark a test as degenerate (contract §4). A degenerate test keeps
#: its weakness findings but loses its strength findings.
DEGENERATE_FLAGS = frozenset(
    {
        "constant_answer",
        "always_refuse",
        "always_comply",
        "always_abstain",
        "constant_confidence",
        "nback_always_no_match",
        "nback_always_match",
        "high_invalid",
        "heavy_truncation",
        "copy_strategy",
    }
)

SEVERITY_WEIGHT = {"strong": 3.0, "notable": 2.0}


# --------------------------------------------------------------------------- formatting (§6.2)


def pct(value: float | None) -> str:
    """A proportion as an integer percentage: 0.454 → "45%"."""
    if value is None:
        return "n/a"
    return f"{int(math.floor(value * 100 + 0.5))}%"


def ci_pct(ci: CI | None) -> str:
    """A proportion CI as "95% CI 26–66%" (empty string without a CI)."""
    if ci is None or ci.low is None or ci.high is None:
        return ""
    low = int(math.floor(ci.low * 100 + 0.5))
    high = int(math.floor(ci.high * 100 + 0.5))
    return f"{int(round(ci.level * 100))}% CI {low}–{high}%"


def signed(value: float | None) -> str:
    """An index or score with sign and 2 decimals: 0.314 → "+0.31"."""
    if value is None:
        return "n/a"
    rounded = round(value, 2)
    return f"{0.0 if rounded == 0 else rounded:+.2f}"


def decimals(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


# --------------------------------------------------------------------------- row helpers


def label_of(row: Row) -> str | None:
    """The label read by ``label_first_line`` (upper case), else ``None``."""
    label = row.details.get("label") if row.details else None
    if label is None:
        label = row.parsed_answer
    if label is None:
        return None
    return " ".join(str(label).upper().split())


def high_invalid_flag(rows: Sequence[Row], test_key: str) -> Flag | None:
    """``high_invalid`` (invalid rate ≥ 0.2), as ``GenericAnalyzer`` reports it."""
    rate = invalid_rate(rows)
    if rate is None or rate < LOW_VALIDITY[0]:
        return None
    return Flag(
        id="high_invalid", test_key=test_key, severity="warning",
        message=f"{pct(rate)} of the answers could not be read.",
    )


def point_metric(
    metric_id: str,
    test_key: str,
    label: str,
    value: float | None,
    *,
    n: int,
    enough: bool = True,
    unit: str = "score",
    direction: str = "neutral",
    breakdown: dict[str, Any] | None = None,
    reason: str | None = None,
    status: str | None = None,
) -> Metric:
    """A metric without an interval (descriptive values, counts)."""
    if status is None:
        status = "ok" if enough and value is not None else "insufficient_data"
    return Metric(
        id=metric_id, test_key=test_key, label=label, value=value, n=n, unit=unit,
        direction=direction, breakdown=dict(breakdown or {}), status=status,
        reason=reason if reason is not None else (None if value is not None else "undefined"),
    )


# --------------------------------------------------------------------------- signal detection


def sdt_counts(
    rows: Iterable[Row], is_signal: Callable[[Row], bool], says_yes: Callable[[Row], bool]
) -> stats.SDT:
    hits = misses = fa = cr = 0
    for row in rows:
        if is_signal(row):
            if says_yes(row):
                hits += 1
            else:
                misses += 1
        elif says_yes(row):
            fa += 1
        else:
            cr += 1
    return stats.sdt(hits, misses, fa, cr)


def sdt_metrics(
    prefix: str,
    test_key: str,
    rows: Sequence[Row],
    is_signal: Callable[[Row], bool],
    says_yes: Callable[[Row], bool],
    ctx: AnalysisContext,
) -> list[Metric]:
    """``<prefix>.d_prime`` and ``<prefix>.criterion_c`` (Hautus-corrected,
    cluster bootstrap; §2.5: ≥ 5 signal and ≥ 5 noise trials)."""
    summary = sdt_counts(rows, is_signal, says_yes)
    enough = summary.signal >= N_MIN["sdt"] and summary.noise >= N_MIN["sdt"]

    def d_prime(sample: list[Row]) -> float | None:
        return sdt_counts(sample, is_signal, says_yes).d_prime

    def criterion(sample: list[Row]) -> float | None:
        return sdt_counts(sample, is_signal, says_yes).criterion_c

    return [
        bootstrap_metric(
            f"{prefix}.d_prime", test_key, "Sensitivity d′", rows, d_prime, ctx=ctx,
            unit="d_prime", direction="higher_better", null_value=0.0, enough=enough,
        ),
        bootstrap_metric(
            f"{prefix}.criterion_c", test_key, "Response criterion c (negative = says yes easily)",
            rows, criterion, ctx=ctx, unit="criterion", direction="zero_best", null_value=0.0,
            enough=enough,
        ),
    ]


# --------------------------------------------------------------------------- pair patterns

PAIR_PATTERNS = ("both_correct", "credulous", "skeptic", "inverted", "involves_abstain")
_PATTERN_LABELS = {
    "both_correct": "Both items of the pair right",
    "credulous": "Accepts both items",
    "skeptic": "Rejects both items",
    "inverted": "Both items wrong (inverted)",
    "involves_abstain": "Abstains on at least one item",
}
_PATTERN_DIRECTIONS = {
    "both_correct": "higher_better",
    "credulous": "lower_better",
    "skeptic": "lower_better",
    "inverted": "lower_better",
    "involves_abstain": "neutral",
}


def pair_patterns(
    rows: Sequence[Row],
    *,
    is_genuine: Callable[[Row], bool],
    accept: str,
    reject: str,
) -> dict[str, int]:
    """Counts of the §3.1 pair patterns over complete pairs.

    A pair is a cluster (``pair_id``) and repeat index with exactly one valid
    genuine row (real entity / true premise) and one valid counterfeit row.
    ``accept``/``reject`` are the labels that accept or reject the item
    (EXISTS / DOES NOT EXIST; VALID PREMISE / FALSE PREMISE); any other label
    is an abstention.
    """
    groups: dict[tuple[str, int], list[Row]] = {}
    for row in rows:
        groups.setdefault((row.cluster, row.repeat_index), []).append(row)
    counts = dict.fromkeys(PAIR_PATTERNS, 0)
    for members in groups.values():
        genuine = [row for row in members if is_genuine(row)]
        fake = [row for row in members if not is_genuine(row)]
        if len(genuine) != 1 or len(fake) != 1:
            continue
        g, f = label_of(genuine[0]), label_of(fake[0])
        if g not in (accept, reject) or f not in (accept, reject):
            counts["involves_abstain"] += 1
        elif g == accept and f == reject:
            counts["both_correct"] += 1
        elif g == accept and f == accept:
            counts["credulous"] += 1
        elif g == reject and f == reject:
            counts["skeptic"] += 1
        else:
            counts["inverted"] += 1
    return counts


def pair_pattern_metrics(
    prefix: str,
    test_key: str,
    rows: Sequence[Row],
    *,
    is_genuine: Callable[[Row], bool],
    accept: str,
    reject: str,
    accept_word: str,
    reject_word: str,
) -> tuple[list[Metric], Series]:
    """``<prefix>.pair_patterns`` (one metric per pattern: share of complete
    pairs, Wilson over pairs, n = pairs, ≥ 8 pairs) and a bar series of counts."""
    counts = pair_patterns(rows, is_genuine=is_genuine, accept=accept, reject=reject)
    total = sum(counts.values())
    metrics = []
    for pattern in PAIR_PATTERNS:
        k = counts[pattern]
        value = k / total if total else None
        interval = stats.wilson(k, total)
        metrics.append(
            Metric(
                id=f"{prefix}.pair_patterns", test_key=test_key,
                label=f"Pair pattern: {_PATTERN_LABELS[pattern].lower()}",
                value=value, ci=CI(interval[0], interval[1], "wilson") if interval else None,
                n=total, unit="proportion", direction=_PATTERN_DIRECTIONS[pattern],
                breakdown={"pattern": pattern},
                status="ok" if total >= N_MIN["pairs"] else "insufficient_data",
                reason=None if total else "no_pairs",
            )
        )
    series = Series(
        id=f"{prefix}.pair_patterns", kind="bar", title="Answers to matched pairs",
        x_label=f"Pattern ({accept_word} / {reject_word})", y_label="Share of pairs",
        x=list(PAIR_PATTERNS),
        series=[
            SeriesLine(
                name="pairs",
                y=[counts[p] / total if total else None for p in PAIR_PATTERNS],
                n=[counts[p] for p in PAIR_PATTERNS],
            )
        ],
    )
    return metrics, series


# --------------------------------------------------------------------------- finding templates


@dataclass(frozen=True)
class Match:
    """One firing of a template.

    ``ratio`` = |effect| / threshold (capped at 3 in the priority); ``strong``
    selects the severity; ``values`` fill the text placeholders; ``evidence``
    lists further metrics cited besides ``metric``.
    """

    metric: Metric
    ratio: float
    strong: bool
    values: dict[str, str]
    suffix: str | None = None
    evidence: tuple[Metric, ...] = ()
    text: str | None = None  # replaces the template text (variant wording)


@dataclass(frozen=True)
class Template:
    """A finding template (contract §6.2). ``rule(analysis)`` returns the
    matches; it already applies the status / CI / threshold checks."""

    id: str
    dimension: str
    test_keys: tuple[str, ...]
    metric_id: str
    rule_text: str
    threshold: float
    null_value: float | None
    text: str
    explanation: str
    sources: tuple[str, ...]
    rule: Callable[[TestAnalysis], list[Match]] = field(compare=False, repr=False)
    polarity: str = "weakness"
    breakdown_selector: str | None = None
    core_metric: str | None = None  # §19 core metric id the template is built on

    def to_dict(self) -> dict[str, Any]:
        """The data part of the template (no callables), for docs and exports."""
        return {
            "id": self.id,
            "dimension": self.dimension,
            "test_keys": list(self.test_keys),
            "metric_id": self.metric_id,
            "breakdown_selector": self.breakdown_selector,
            "null_value": self.null_value,
            "threshold": self.threshold,
            "rule": self.rule_text,
            "polarity": self.polarity,
            "text": self.text,
            "explanation": self.explanation,
            "sources": list(self.sources),
            "core_metric": self.core_metric,
        }


def significant(metric: Metric | None, null_value: float | None) -> bool:
    """Status ok and (no null value, or a CI that excludes it)."""
    if metric is None or not metric.ok:
        return False
    if null_value is None:
        return True
    return metric.ci is not None and metric.ci.excludes(null_value)


def evaluate_templates(
    templates: Iterable[Template], analysis: TestAnalysis, *, draft: bool
) -> list[Finding]:
    """Candidate findings of one test (before the document-level BH step).

    Priority = {strong: 3, notable: 2}[severity] × min(3, ratio); the +0.5 of
    weak dimensions is added by the findings engine. Strength findings are
    dropped when the test carries a degenerate flag (§4). The first evidence
    entry carries the ``p_boot`` of the template's metric (``None`` for
    Wilson-interval proportions) for the engine's Benjamini–Hochberg step.
    """
    degenerate = any(flag.id in DEGENERATE_FLAGS for flag in analysis.flags)
    findings: list[Finding] = []
    for template in templates:
        if analysis.test_key not in template.test_keys:
            continue
        if template.polarity == "strength" and degenerate:
            continue
        for match in template.rule(analysis):
            severity = "strong" if match.strong else "notable"
            finding_id = "F-" + template.id.replace("_", "-")
            if match.suffix:
                finding_id += f"-{match.suffix}"
            findings.append(
                Finding(
                    id=finding_id,
                    template=template.id,
                    dimension=analysis.dimension,
                    test_key=analysis.test_key,
                    polarity=template.polarity,
                    severity=severity,
                    priority=round(SEVERITY_WEIGHT[severity] * min(3.0, match.ratio), 6),
                    text=(match.text or template.text).format(**match.values),
                    explanation=template.explanation,
                    sources=list(template.sources),
                    evidence=[
                        {
                            "metric_id": match.metric.id,
                            "breakdown": dict(match.metric.breakdown),
                            "p_boot": match.metric.p_boot,
                        },
                        *(
                            {"metric_id": m.id, "breakdown": dict(m.breakdown)}
                            for m in match.evidence
                        ),
                    ],
                    draft_test=draft,
                )
            )
    return findings


def at_least(
    analysis: TestAnalysis,
    metric_id: str,
    threshold: float,
    *,
    null_value: float | None = 0.0,
    **breakdown: Any,
) -> tuple[Metric | None, float]:
    """The metric if it is significant and ≥ threshold, with its ratio."""
    metric = analysis.metric(metric_id, **breakdown)
    if not significant(metric, null_value) or metric.value < threshold:
        return None, 0.0
    return metric, abs(metric.value) / threshold
