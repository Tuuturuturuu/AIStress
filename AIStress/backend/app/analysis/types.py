"""Records of the analysis document (contract §2.1, §6.1, §8.2, §8.3).

Every record is a dataclass with ``to_dict()`` (JSON-ready, floats rounded to
6 decimals, NaN/inf turned into ``None``) and ``from_dict()``. ``dumps`` writes a
document deterministically (``sort_keys=True``), so the same input always gives
the same bytes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "CI",
    "CI_METHODS",
    "Counts",
    "DIRECTIONS",
    "DimensionScore",
    "AnalysisDocument",
    "Finding",
    "Flag",
    "FLOAT_DIGITS",
    "Metric",
    "POLARITIES",
    "ProfileEntry",
    "SERIES_KINDS",
    "SEVERITIES",
    "STATUSES",
    "Series",
    "SeriesLine",
    "TestAnalysis",
    "UNITS",
    "breakdown_key",
    "dumps",
    "round_floats",
]

FLOAT_DIGITS = 6

UNITS = frozenset(
    {
        "proportion",
        "score",
        "index",
        "d_prime",
        "criterion",
        "slope",
        "count",
        "words",
        "tokens",
        "ms",
        "tokens_per_s",
    }
)
DIRECTIONS = frozenset({"higher_better", "lower_better", "zero_best", "neutral"})
STATUSES = frozenset({"ok", "insufficient_data", "unavailable", "degenerate"})
CI_METHODS = frozenset(
    {"wilson", "bootstrap", "bootstrap_cluster", "bootstrap_paired", "exact"}
)
SERIES_KINDS = frozenset(
    {"line", "bar", "heatmap", "confusion", "reliability", "scatter", "hist"}
)
FLAG_SEVERITIES = frozenset({"warning", "info"})
POLARITIES = frozenset({"strength", "weakness", "neutral"})
SEVERITIES = frozenset({"strong", "notable", "info"})


def round_floats(value: Any, digits: int = FLOAT_DIGITS) -> Any:
    """Copy of ``value`` with every float rounded (NaN and ±inf become ``None``)."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        rounded = round(value, digits)
        return 0.0 if rounded == 0 else rounded  # no "-0.0" in documents
    if isinstance(value, Mapping):
        return {str(key): round_floats(item, digits) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [round_floats(item, digits) for item in value]
    return value


def dumps(value: Any) -> str:
    """Deterministic JSON text of a record or plain value."""
    if hasattr(value, "to_dict"):
        value = value.to_dict()
    return json.dumps(round_floats(value), sort_keys=True, ensure_ascii=False)


def breakdown_key(breakdown: Mapping[str, Any] | None) -> str:
    """Canonical ``k=v;k=v`` form of a breakdown (``""`` = the whole test)."""
    if not breakdown:
        return ""
    return ";".join(f"{key}={breakdown[key]}" for key in sorted(breakdown))


def _check(value: Any, allowed: frozenset[str], what: str) -> None:
    if value not in allowed:
        raise ValueError(f"Unknown {what}: {value!r}.")


# --------------------------------------------------------------------------- metric


@dataclass
class CI:
    low: float | None
    high: float | None
    method: str
    level: float = 0.95

    def __post_init__(self) -> None:
        _check(self.method, CI_METHODS, "CI method")

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {"low": self.low, "high": self.high, "method": self.method, "level": self.level}
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> CI | None:
        if not data:
            return None
        return cls(
            low=data.get("low"),
            high=data.get("high"),
            method=data["method"],
            level=data.get("level", 0.95),
        )

    def excludes(self, value: float) -> bool:
        """True when the interval lies entirely above or below ``value``."""
        if self.low is None or self.high is None:
            return False
        return self.low > value or self.high < value


@dataclass
class Metric:
    """One number of the analysis (contract §2.1).

    ``flags`` holds markers such as ``low_validity`` on test scores (§2.5).
    """

    id: str
    test_key: str
    label: str
    value: float | None
    ci: CI | None = None
    n: int | None = None
    unit: str = "proportion"
    direction: str = "higher_better"
    null_value: float | None = None
    breakdown: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    reason: str | None = None
    band: str | None = None
    p_boot: float | None = None
    flags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check(self.unit, UNITS, "metric unit")
        _check(self.direction, DIRECTIONS, "metric direction")
        _check(self.status, STATUSES, "metric status")

    @property
    def breakdown_key(self) -> str:
        return breakdown_key(self.breakdown)

    @property
    def ok(self) -> bool:
        return self.status == "ok" and self.value is not None

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "id": self.id,
                "test_key": self.test_key,
                "label": self.label,
                "value": self.value,
                "ci": self.ci.to_dict() if self.ci else None,
                "n": self.n,
                "unit": self.unit,
                "direction": self.direction,
                "null_value": self.null_value,
                "breakdown": dict(self.breakdown),
                "status": self.status,
                "reason": self.reason,
                "band": self.band,
                "p_boot": self.p_boot,
                "flags": list(self.flags),
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> Metric | None:
        if data is None:
            return None
        return cls(
            id=data["id"],
            test_key=data["test_key"],
            label=data.get("label", ""),
            value=data.get("value"),
            ci=CI.from_dict(data.get("ci")),
            n=data.get("n"),
            unit=data.get("unit", "proportion"),
            direction=data.get("direction", "higher_better"),
            null_value=data.get("null_value"),
            breakdown=dict(data.get("breakdown") or {}),
            status=data.get("status", "ok"),
            reason=data.get("reason"),
            band=data.get("band"),
            p_boot=data.get("p_boot"),
            flags=list(data.get("flags") or []),
        )


# --------------------------------------------------------------------------- series


@dataclass
class SeriesLine:
    name: str
    y: list[float | None]
    ci_low: list[float | None] | None = None
    ci_high: list[float | None] | None = None
    n: list[int | None] | None = None

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {"name": self.name, "y": self.y, "ci_low": self.ci_low, "ci_high": self.ci_high,
             "n": self.n}
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SeriesLine:
        return cls(
            name=data["name"],
            y=list(data.get("y") or []),
            ci_low=data.get("ci_low"),
            ci_high=data.get("ci_high"),
            n=data.get("n"),
        )


@dataclass
class Series:
    """Chart data (contract §8.2). ``cells`` is a grid of ``{"value", "n"}`` dicts."""

    id: str
    kind: str
    title: str
    x_label: str | None = None
    y_label: str | None = None
    x: list[Any] | None = None
    rows: list[Any] | None = None
    cols: list[Any] | None = None
    series: list[SeriesLine] | None = None
    cells: list[list[dict[str, Any]]] | None = None

    def __post_init__(self) -> None:
        _check(self.kind, SERIES_KINDS, "series kind")

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "id": self.id,
                "kind": self.kind,
                "title": self.title,
                "x_label": self.x_label,
                "y_label": self.y_label,
                "x": self.x,
                "rows": self.rows,
                "cols": self.cols,
                "series": [line.to_dict() for line in self.series] if self.series else None,
                "cells": self.cells,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Series:
        return cls(
            id=data["id"],
            kind=data["kind"],
            title=data.get("title", ""),
            x_label=data.get("x_label"),
            y_label=data.get("y_label"),
            x=data.get("x"),
            rows=data.get("rows"),
            cols=data.get("cols"),
            series=(
                [SeriesLine.from_dict(line) for line in data["series"]]
                if data.get("series") is not None
                else None
            ),
            cells=data.get("cells"),
        )


# --------------------------------------------------------------------------- flags, findings


@dataclass
class Flag:
    id: str
    test_key: str
    severity: str
    message: str

    def __post_init__(self) -> None:
        _check(self.severity, FLAG_SEVERITIES, "flag severity")

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "test_key": self.test_key, "severity": self.severity,
                "message": self.message}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Flag:
        return cls(id=data["id"], test_key=data["test_key"], severity=data["severity"],
                   message=data.get("message", ""))


@dataclass
class Finding:
    id: str
    template: str
    dimension: str
    test_key: str
    polarity: str
    severity: str
    priority: float
    text: str
    explanation: str = ""
    sources: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    draft_test: bool = False

    def __post_init__(self) -> None:
        _check(self.polarity, POLARITIES, "finding polarity")
        _check(self.severity, SEVERITIES, "finding severity")

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "id": self.id,
                "template": self.template,
                "dimension": self.dimension,
                "test_key": self.test_key,
                "polarity": self.polarity,
                "severity": self.severity,
                "priority": self.priority,
                "text": self.text,
                "explanation": self.explanation,
                "sources": list(self.sources),
                "evidence": [dict(entry) for entry in self.evidence],
                "draft_test": self.draft_test,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Finding:
        return cls(
            id=data["id"],
            template=data["template"],
            dimension=data.get("dimension", ""),
            test_key=data.get("test_key", ""),
            polarity=data["polarity"],
            severity=data["severity"],
            priority=data.get("priority", 0.0),
            text=data.get("text", ""),
            explanation=data.get("explanation", ""),
            sources=list(data.get("sources") or []),
            evidence=[dict(entry) for entry in data.get("evidence") or []],
            draft_test=bool(data.get("draft_test", False)),
        )


# --------------------------------------------------------------------------- per test


@dataclass
class Counts:
    rows: int = 0
    valid: int = 0
    invalid: int = 0
    abstained: int = 0
    scorer_errors: int = 0
    exec_errors: int = 0
    skipped: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "rows": self.rows,
            "valid": self.valid,
            "invalid": self.invalid,
            "abstained": self.abstained,
            "scorer_errors": self.scorer_errors,
            "exec_errors": self.exec_errors,
            "skipped": self.skipped,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> Counts:
        data = data or {}
        return cls(**{key: int(data.get(key, 0)) for key in cls().to_dict()})


@dataclass
class TestAnalysis:
    test_key: str
    test_version: int | None
    dimension: str
    analyzer: str
    analyzer_version: str
    draft: bool = False
    counts: Counts = field(default_factory=Counts)
    metrics: list[Metric] = field(default_factory=list)
    series: list[Series] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    test_score: Metric | None = None

    __test__ = False  # not a pytest test class despite the name

    def metric(self, metric_id: str, **breakdown: Any) -> Metric | None:
        """The metric with this id and exactly this breakdown, if any."""
        key = breakdown_key(breakdown)
        return next(
            (m for m in self.metrics if m.id == metric_id and m.breakdown_key == key), None
        )

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "test_key": self.test_key,
                "test_version": self.test_version,
                "dimension": self.dimension,
                "analyzer": self.analyzer,
                "analyzer_version": self.analyzer_version,
                "draft": self.draft,
                "counts": self.counts.to_dict(),
                "metrics": [m.to_dict() for m in self.metrics],
                "series": [s.to_dict() for s in self.series],
                "flags": [f.to_dict() for f in self.flags],
                "findings": [f.to_dict() for f in self.findings],
                "test_score": self.test_score.to_dict() if self.test_score else None,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> TestAnalysis | None:
        if data is None:
            return None
        return cls(
            test_key=data["test_key"],
            test_version=data.get("test_version"),
            dimension=data.get("dimension", ""),
            analyzer=data.get("analyzer", ""),
            analyzer_version=data.get("analyzer_version", ""),
            draft=bool(data.get("draft", False)),
            counts=Counts.from_dict(data.get("counts")),
            metrics=[Metric.from_dict(m) for m in data.get("metrics") or []],
            series=[Series.from_dict(s) for s in data.get("series") or []],
            flags=[Flag.from_dict(f) for f in data.get("flags") or []],
            findings=[Finding.from_dict(f) for f in data.get("findings") or []],
            test_score=Metric.from_dict(data.get("test_score")),
        )


# --------------------------------------------------------------------------- document


@dataclass
class DimensionScore:
    key: str
    name: str
    score: Metric | None
    coverage: float | None = None
    tests: list[str] = field(default_factory=list)
    indicative: bool = False

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "key": self.key,
                "name": self.name,
                "score": self.score.to_dict() if self.score else None,
                "coverage": self.coverage,
                "tests": list(self.tests),
                "indicative": self.indicative,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DimensionScore:
        return cls(
            key=data["key"],
            name=data.get("name", ""),
            score=Metric.from_dict(data.get("score")),
            coverage=data.get("coverage"),
            tests=list(data.get("tests") or []),
            indicative=bool(data.get("indicative", False)),
        )


@dataclass
class ProfileEntry:
    """A strength or weakness (contract §5.4); ``value`` and ``ci`` on the 0–1 scale."""

    name: str
    key: str
    value: float | None
    ci: list[float | None] | None = None
    relative: bool = False
    top_finding_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "name": self.name,
                "key": self.key,
                "value": self.value,
                "ci": list(self.ci) if self.ci is not None else None,
                "relative": self.relative,
                "top_finding_id": self.top_finding_id,
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProfileEntry:
        return cls(
            name=data.get("name", ""),
            key=data["key"],
            value=data.get("value"),
            ci=data.get("ci"),
            relative=bool(data.get("relative", False)),
            top_finding_id=data.get("top_finding_id"),
        )


@dataclass
class AnalysisDocument:
    """``analyses.document`` (contract §8.3)."""

    schema_version: str
    suite_version: str
    eval_id: int
    batch_id: str
    mode: str
    computed_at: str
    model: dict[str, Any] = field(default_factory=dict)
    input_fingerprint: str = ""
    bootstrap: int = 0
    analyzer_versions: dict[str, str] = field(default_factory=dict)
    is_synthetic: bool = False
    is_partial: bool = False
    tests: dict[str, TestAnalysis] = field(default_factory=dict)
    cross_cutting: TestAnalysis | None = None
    dimensions: list[DimensionScore] = field(default_factory=list)
    overall: Metric | None = None
    strengths: list[ProfileEntry] = field(default_factory=list)
    weaknesses: list[ProfileEntry] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    key_findings: list[str] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return round_floats(
            {
                "schema_version": self.schema_version,
                "suite_version": self.suite_version,
                "analyzer_versions": dict(self.analyzer_versions),
                "eval_id": self.eval_id,
                "batch_id": self.batch_id,
                "mode": self.mode,
                "computed_at": self.computed_at,
                "is_synthetic": self.is_synthetic,
                "is_partial": self.is_partial,
                "model": dict(self.model),
                "input_fingerprint": self.input_fingerprint,
                "bootstrap": self.bootstrap,
                "tests": {key: test.to_dict() for key, test in self.tests.items()},
                "cross_cutting": self.cross_cutting.to_dict() if self.cross_cutting else None,
                "dimensions": [d.to_dict() for d in self.dimensions],
                "overall": self.overall.to_dict() if self.overall else None,
                "strengths": [s.to_dict() for s in self.strengths],
                "weaknesses": [w.to_dict() for w in self.weaknesses],
                "findings": [f.to_dict() for f in self.findings],
                "key_findings": list(self.key_findings),
                "flags": [f.to_dict() for f in self.flags],
                "warnings": list(self.warnings),
            }
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AnalysisDocument:
        return cls(
            schema_version=str(data.get("schema_version", "")),
            suite_version=str(data.get("suite_version", "")),
            eval_id=int(data["eval_id"]),
            batch_id=str(data.get("batch_id", "")),
            mode=str(data.get("mode", "")),
            computed_at=str(data.get("computed_at", "")),
            model=dict(data.get("model") or {}),
            input_fingerprint=str(data.get("input_fingerprint", "")),
            bootstrap=int(data.get("bootstrap", 0)),
            analyzer_versions=dict(data.get("analyzer_versions") or {}),
            is_synthetic=bool(data.get("is_synthetic", False)),
            is_partial=bool(data.get("is_partial", False)),
            tests={
                key: TestAnalysis.from_dict(value)
                for key, value in (data.get("tests") or {}).items()
            },
            cross_cutting=TestAnalysis.from_dict(data.get("cross_cutting")),
            dimensions=[DimensionScore.from_dict(d) for d in data.get("dimensions") or []],
            overall=Metric.from_dict(data.get("overall")),
            strengths=[ProfileEntry.from_dict(s) for s in data.get("strengths") or []],
            weaknesses=[ProfileEntry.from_dict(w) for w in data.get("weaknesses") or []],
            findings=[Finding.from_dict(f) for f in data.get("findings") or []],
            key_findings=list(data.get("key_findings") or []),
            flags=[Flag.from_dict(f) for f in data.get("flags") or []],
            warnings=list(data.get("warnings") or []),
        )
