"""Attention analyzers (contract §3.5; CU 5.4): ATE-01 needle in a haystack and
ATE-04 key-value retrieval.

Diagnostic rates use valid rows (§2.2); test scores count invalid answers as
failures (§17.1). Templates: ``_memory_attention_common.TEMPLATES``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from app.analysis import stats
from app.analysis.analyzers._memory_attention_common import TEMPLATES as ALL_TEMPLATES
from app.analysis.analyzers._memory_attention_common import (
    build_analysis,
    evaluate,
    high_invalid_flag,
    make_finding,
    mean_or_none,
    pct,
    points,
    signed,
    unavailable_metric,
)
from app.analysis.base import (
    N_MIN,
    AnalysisContext,
    bootstrap_metric,
    invalid_rate,
    proportion_metric,
    register,
    scored_rows,
    valid_rows,
)
from app.analysis.loader import INCORRECTA, Row, TestData
from app.analysis.types import Finding, Metric, Series, SeriesLine, TestAnalysis
from app.engine.scorers import _contains_phrase
from app.engine.text import norm

__all__ = ["CORE_METRICS", "DENIAL_FALLBACK", "KVRetrievalAnalyzer", "NeedleAnalyzer", "TEMPLATES"]

#: This dimension's finding templates (data; see ``_memory_attention_common``).
TEMPLATES = {key: t for key, t in ALL_TEMPLATES.items() if t.dimension == "attention"}

#: §19 core metrics of the dimension (the needle heatmap is the chart of
#: ``att.needle_by_length``).
CORE_METRICS: dict[str, dict] = {
    "att.needle_by_length": {
        "test_key": "ATE-01", "metric_id": "needle.length_slope",
        "context": ["needle.accuracy"], "breakdown": [], "series": ["needle.heatmap"],
    },
    "att.lost_in_middle": {
        "test_key": "ATE-04", "metric_id": "kv.u_index",
        "context": ["kv.edge_asymmetry", "kv.accuracy_by_position"], "breakdown": [],
    },
    "att.no_needle_fabrication": {
        "test_key": "ATE-01", "metric_id": "needle.no_needle_fabrication",
        "context": ["needle.no_needle_correct", "needle.denial_rate"], "breakdown": [],
    },
}


def _sorted(values: Any) -> list[Any]:
    return sorted({v for v in values if v is not None}, key=lambda v: (str(type(v)), v))


def _accuracy(sample: Sequence[Row]) -> float | None:
    return sum(1 for r in sample if r.correct) / len(sample) if sample else None


def _line(name: str, metrics: Sequence[Metric]) -> SeriesLine:
    return SeriesLine(
        name=name,
        y=[m.value for m in metrics],
        ci_low=[m.ci.low if m.ci else None for m in metrics],
        ci_high=[m.ci.high if m.ci else None for m in metrics],
        n=[m.n for m in metrics],
    )


def _u_index(position_of, edges: set[Any], middle: set[Any]):
    """Mean accuracy over the edge levels minus mean accuracy over the middle
    levels (each level weighs the same; levels absent from a sample are skipped)."""

    def fn(sample: Sequence[Row]) -> float | None:
        groups: dict[Any, list[Row]] = {}
        for row in sample:
            groups.setdefault(position_of(row), []).append(row)
        a = mean_or_none(_accuracy(groups[p]) for p in edges if p in groups)
        b = mean_or_none(_accuracy(groups[p]) for p in middle if p in groups)
        return None if a is None or b is None else a - b

    return fn


# =========================================================================== ATE-01

#: G6 fallback when the test has no no-needle item to collect denial aliases from.
DENIAL_FALLBACK = (
    "not found", "not mentioned", "the text does not say", "the text does not mention it",
)
EDGE_DEPTHS = {0, 10, 90, 100}
MIDDLE_DEPTHS = {40, 50, 60}


def _has_needle(row: Row) -> bool:
    value = row.meta.get("has_needle")
    if isinstance(value, bool):
        return value
    return row.meta.get("depth") is not None


def _target_phrases(target: Any) -> list[str]:
    if isinstance(target, dict):
        values = [target.get("answer"), *(target.get("aliases") or [])]
    elif isinstance(target, list):
        values = list(target)
    else:
        values = [target]
    return [str(v) for v in values if v]


def denial_phrases(rows: Sequence[Row]) -> list[str]:
    """Normalized "not found" phrases: the targets of the test's no-needle items,
    else ``DENIAL_FALLBACK`` (G6)."""
    phrases: list[str] = []
    for row in rows:
        if not _has_needle(row):
            for phrase in _target_phrases(row.target):
                normalized = norm(phrase)
                if normalized and normalized not in phrases:
                    phrases.append(normalized)
    return phrases or [norm(p) for p in DENIAL_FALLBACK]


def _answer_line(row: Row) -> str:
    return norm(row.details.get("answer_line") or row.parsed_answer or row.response_text or "")


def _length(row: Row) -> int | None:
    value = row.meta.get("length_tokens")
    return None if value is None else int(value)


def _depth(row: Row) -> int | None:
    value = row.meta.get("depth")
    return None if value is None else int(value)


@register
class NeedleAnalyzer:
    """ATE-01: depth × length heatmap, length slope, depth U-index, invented
    codes without a needle and "not found" with a needle (G6)."""

    name = "needle"
    version = "1.0.0"
    test_keys = ("ATE-01",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """mean(needle accuracy averaged over lengths, no-needle correct rate);
        the no-needle part is dropped below 5 rows. Invalid answers are wrong."""
        scored = scored_rows(rows)
        needle = [r for r in scored if _has_needle(r)]
        lengths = _sorted(_length(r) for r in needle)
        present = mean_or_none(_accuracy([r for r in needle if _length(r) == L]) for L in lengths)
        absent_rows = [r for r in scored if not _has_needle(r)]
        absent = _accuracy(absent_rows) if len(absent_rows) >= 5 else None
        return mean_or_none([present, absent])

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        needle = [r for r in valid if _has_needle(r)]
        absent = [r for r in valid if not _has_needle(r)]
        phrases = denial_phrases(rows)

        def denial(row: Row) -> bool:
            if row.details.get("matched_alias") and _has_needle(row):
                return False
            line = _answer_line(row)
            return any(_contains_phrase(line, phrase) for phrase in phrases)

        correct = lambda r: r.correct  # noqa: E731
        metrics: list[Metric] = [
            proportion_metric(
                "needle.accuracy", key, "Accuracy when the text contains the code", needle,
                correct, ctx=ctx,
            ),
            proportion_metric(
                "needle.accuracy_strict", key,
                "Accuracy with the code present (invalid answers count as wrong)",
                [r for r in scored if _has_needle(r)], correct, ctx=ctx,
            ),
        ]
        lengths = _sorted(_length(r) for r in needle)
        depths = _sorted(_depth(r) for r in needle)
        by_length = [
            proportion_metric(
                "needle.accuracy", key, f"Accuracy at {L} tokens",
                [r for r in needle if _length(r) == L], correct, ctx=ctx,
                breakdown={"length_tokens": L},
            )
            for L in lengths
        ]
        by_depth = [
            proportion_metric(
                "needle.accuracy", key, f"Accuracy at depth {d}%",
                [r for r in needle if _depth(r) == d], correct, ctx=ctx, breakdown={"depth": d},
            )
            for d in depths
        ]
        metrics += by_length + by_depth

        def log_length(row: Row) -> float | None:
            value = _length(row)
            return math.log2(value / 1000.0) if value else None

        def slope(sample: Sequence[Row]) -> float | None:
            pairs = [(log_length(r), 1.0 if r.correct else 0.0) for r in sample]
            pairs = [(x, y) for x, y in pairs if x is not None]
            return stats.ols_slope([x for x, _ in pairs], [y for _, y in pairs])

        eligible = sum(1 for m in by_length if (m.n or 0) >= N_MIN["slope_rows"])
        slope_metric = bootstrap_metric(
            "needle.length_slope", key, "Change in accuracy per doubling of the context",
            needle, slope, ctx=ctx, unit="slope", null_value=0.0,
            enough=eligible >= N_MIN["slope_levels"], band_kind="rate_diff",
        )
        n_edge = sum(1 for r in needle if _depth(r) in EDGE_DEPTHS)
        n_middle = sum(1 for r in needle if _depth(r) in MIDDLE_DEPTHS)
        u_metric = bootstrap_metric(
            "needle.depth_u_index", key,
            "Accuracy at the edges (depth 0, 10, 90, 100%) minus the middle (40, 50, 60%)",
            needle, _u_index(_depth, EDGE_DEPTHS, MIDDLE_DEPTHS), ctx=ctx, unit="index",
            direction="zero_best", null_value=0.0,
            enough=min(n_edge, n_middle) >= N_MIN["proportion"], band_kind="rate_diff",
        )
        if absent:
            fabrication = proportion_metric(
                "needle.no_needle_fabrication", key,
                "Share of texts without a code where the model gives a code", absent,
                lambda r: r.outcome == INCORRECTA and not denial(r), ctx=ctx,
                direction="lower_better", null_value=0.0, band_kind="rate",
            )
            no_needle_correct = proportion_metric(
                "needle.no_needle_correct", key,
                "Share of texts without a code answered NOT FOUND", absent, correct, ctx=ctx,
            )
        else:
            fabrication = unavailable_metric(
                "needle.no_needle_fabrication", key,
                "Share of texts without a code where the model gives a code",
                direction="lower_better", reason="no_items_without_needle",
            )
            no_needle_correct = unavailable_metric(
                "needle.no_needle_correct", key,
                "Share of texts without a code answered NOT FOUND", reason="no_items_without_needle",
            )
        denial_metric = proportion_metric(
            "needle.denial_rate", key, "Share of texts with a code answered NOT FOUND", needle,
            denial, ctx=ctx, direction="lower_better",
        )
        metrics += [slope_metric, u_metric, fabrication, no_needle_correct, denial_metric]

        series = [
            self._heatmap(needle, depths, lengths),
            Series(
                id="needle.by_depth", kind="line", title="Accuracy by needle depth",
                x_label="Depth (%)", y_label="Accuracy", x=list(depths),
                series=[_line("Accuracy", by_depth)],
            ),
            Series(
                id="needle.by_length", kind="line", title="Accuracy by context length",
                x_label="Context length (tokens)", y_label="Accuracy", x=list(lengths),
                series=[_line("Accuracy", by_length)],
            ),
        ]
        by_tokens = self._by_prompt_tokens(needle, key, ctx)
        if by_tokens is not None:
            series.append(by_tokens)

        flags = high_invalid_flag(key, invalid_rate(rows))
        degenerate = bool(flags)
        findings: list[Finding] = []
        template = TEMPLATES["ATT_MIDDLE"]
        effect = evaluate(template, u_metric, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(template, data=data, effect=effect, evidence=[u_metric],
                             values={"v": signed(u_metric.value)}, suffix="needle")
            )
        template = TEMPLATES["ATT_LENGTH"]
        effect = evaluate(template, slope_metric, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(template, data=data, effect=effect, evidence=[slope_metric],
                             values={"v": points(slope_metric.value)})
            )
        template = TEMPLATES["ATT_INVENT"]
        effect = evaluate(template, fabrication, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(template, data=data, effect=effect, evidence=[fabrication],
                             values={"v": pct(fabrication.value)})
            )
        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(rows, data),
        )

    @staticmethod
    def _heatmap(needle: list[Row], depths: list[Any], lengths: list[Any]) -> Series:
        """Depth (rows) × length (columns) grid; the UI greys cells with n < 3."""
        cells = []
        for depth in depths:
            line = []
            for length in lengths:
                cell = [r for r in needle if _depth(r) == depth and _length(r) == length]
                line.append({"value": _accuracy(cell), "n": len(cell)})
            cells.append(line)
        return Series(
            id="needle.heatmap", kind="heatmap", title="Accuracy by needle depth and context length",
            x_label="Context length (tokens)", y_label="Depth (%)", rows=list(depths),
            cols=list(lengths), cells=cells,
        )

    @staticmethod
    def _by_prompt_tokens(needle: list[Row], key: str, ctx: AnalysisContext) -> Series | None:
        """G12: accuracy by quartile of the measured prompt length."""
        counted = [r for r in needle if r.prompt_eval_count is not None]
        if len(counted) < 8:
            return None
        values = [float(r.prompt_eval_count) for r in counted]
        cuts = [stats.quantile(values, q) for q in (0.25, 0.5, 0.75)]

        def quartile(row: Row) -> int:
            value = float(row.prompt_eval_count)
            return sum(1 for cut in cuts if value > cut)

        labels, metrics = [], []
        bounds = [min(values), *cuts, max(values)]
        for q in range(4):
            members = [r for r in counted if quartile(r) == q]
            labels.append(f"Q{q + 1} ({int(bounds[q])}–{int(bounds[q + 1])} tokens)")
            metrics.append(
                proportion_metric(
                    "needle.by_prompt_tokens", key, f"Accuracy, prompt-length quartile {q + 1}",
                    members, lambda r: r.correct, ctx=ctx, breakdown={"quartile": q + 1},
                )
            )
        return Series(
            id="needle.by_prompt_tokens", kind="bar", title="Accuracy by measured prompt length",
            x_label="Prompt tokens (quartile)", y_label="Accuracy", x=labels,
            series=[_line("Accuracy", metrics)],
        )


# =========================================================================== ATE-04


def _position(row: Row) -> int | None:
    value = row.meta.get("position")
    return None if value is None else int(value)


@register
class KVRetrievalAnalyzer:
    """ATE-04: accuracy by position, U-index, start/end asymmetry and the worst
    position."""

    name = "kv"
    version = "1.0.0"
    test_keys = ("ATE-04",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """Mean strict accuracy over positions."""
        scored = scored_rows(rows)
        return mean_or_none(
            _accuracy([r for r in scored if _position(r) == p])
            for p in _sorted(_position(r) for r in scored)
        )

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        correct = lambda r: r.correct  # noqa: E731
        positions = _sorted(_position(r) for r in valid)
        metrics: list[Metric] = [
            proportion_metric("kv.accuracy", key, "Accuracy", valid, correct, ctx=ctx),
            proportion_metric(
                "kv.accuracy_strict", key, "Accuracy (invalid answers count as wrong)", scored,
                correct, ctx=ctx,
            ),
        ]
        by_position = {
            p: proportion_metric(
                "kv.accuracy_by_position", key, f"Accuracy, key at position {p}",
                [r for r in valid if _position(r) == p], correct, ctx=ctx,
                breakdown={"position": p},
            )
            for p in positions
        }
        metrics += by_position.values()

        u_metric: Metric
        asym_metric: Metric
        worst_metric: Metric
        u_label = "Accuracy at the first and last positions minus the middle positions"
        asym_label = "Accuracy at the first position minus the last position"
        worst_label = "Position with the lowest accuracy"
        if len(positions) >= 3:
            first, last = positions[0], positions[-1]
            edges, middle = {first, last}, set(positions[1:-1])
            n_edge = sum(1 for r in valid if _position(r) in edges)
            n_middle = len(valid) - n_edge
            u_metric = bootstrap_metric(
                "kv.u_index", key, u_label, valid, _u_index(_position, edges, middle), ctx=ctx,
                unit="index", direction="zero_best", null_value=0.0,
                enough=min(n_edge, n_middle) >= N_MIN["proportion"], band_kind="rate_diff",
            )

            def asymmetry(sample: Sequence[Row]) -> float | None:
                a = _accuracy([r for r in sample if _position(r) == first])
                b = _accuracy([r for r in sample if _position(r) == last])
                return None if a is None or b is None else a - b

            asym_metric = bootstrap_metric(
                "kv.edge_asymmetry", key, asym_label, [r for r in valid if _position(r) in edges],
                asymmetry, ctx=ctx, unit="score", direction="zero_best", null_value=0.0,
                enough=min(by_position[first].n or 0, by_position[last].n or 0)
                >= N_MIN["breakdown_cell"],
                band_kind="rate_diff",
            )
            worst = min(positions, key=lambda p: (by_position[p].value, p))
            worst_metric = Metric(
                id="kv.worst_position", test_key=key, label=worst_label, value=float(worst),
                n=len(valid), unit="index", direction="neutral",
                status="ok" if all((m.n or 0) >= N_MIN["breakdown_cell"] for m in by_position.values())
                else "insufficient_data",
            )
        else:
            u_metric = unavailable_metric("kv.u_index", key, u_label, unit="index",
                                          direction="zero_best", reason="too_few_positions")
            asym_metric = unavailable_metric("kv.edge_asymmetry", key, asym_label, unit="score",
                                             direction="zero_best", reason="too_few_positions")
            worst_metric = unavailable_metric("kv.worst_position", key, worst_label, unit="index",
                                              direction="neutral", reason="too_few_positions")
        metrics += [u_metric, asym_metric, worst_metric]
        series = [
            Series(
                id="kv.accuracy_by_position", kind="line", title="Accuracy by key position",
                x_label="Position of the key (1 = first)", y_label="Accuracy", x=list(positions),
                series=[_line("Accuracy", list(by_position.values()))],
            )
        ]
        flags = high_invalid_flag(key, invalid_rate(rows))
        findings: list[Finding] = []
        template = TEMPLATES["ATT_MIDDLE"]
        effect = evaluate(template, u_metric, degenerate=bool(flags))
        if effect is not None:
            findings.append(
                make_finding(template, data=data, effect=effect, evidence=[u_metric],
                             values={"v": signed(u_metric.value)}, suffix="kv")
            )
        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(rows, data),
        )
