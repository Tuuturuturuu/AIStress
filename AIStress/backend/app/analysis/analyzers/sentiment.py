"""Sentiment analyzer: SEN-01 (tweet sentiment, SemEval-2017 Task 4 style).
Contract §3.7, §5.1, §6.3.

Diagnostics use valid rows only (§3.7). The test score
(macro-F1 − 1/3)/(2/3) counts invalid rows as errors: they keep their true
label and get a prediction outside the three classes (§17.1).
"""

from __future__ import annotations

from collections.abc import Sequence

from app.analysis import stats
from app.analysis.analyzers._support_c import (
    Match,
    Template,
    at_least,
    evaluate_templates,
    high_invalid_flag,
    label_of,
    pct,
    point_metric,
    signed,
    significant,
)
from app.analysis.base import (
    N_MIN,
    AnalysisContext,
    bootstrap_metric,
    count_rows,
    make_test_score,
    proportion_metric,
    register,
    scored_rows,
    valid_rows,
)
from app.analysis.loader import Row, TestData
from app.analysis.types import Metric, Series, TestAnalysis

__all__ = ["CORE_METRICS", "LABELS", "SentimentAnalyzer", "TEMPLATES", "VALENCE"]

DIMENSION = "sentiment"
NEGATIVE, NEUTRAL, POSITIVE = "NEGATIVE", "NEUTRAL", "POSITIVE"
LABELS = (NEGATIVE, NEUTRAL, POSITIVE)
VALENCE = {NEGATIVE: -1, NEUTRAL: 0, POSITIVE: 1}
INVALID = "<invalid>"


def _true(row: Row) -> str | None:
    value = row.meta.get("label", row.target)
    return None if value is None else " ".join(str(value).upper().split())


def _pred(row: Row) -> str:
    return (label_of(row) if row.valid else None) or INVALID


def _pairs(rows: Sequence[Row]) -> tuple[list[str], list[str]]:
    return [_true(row) for row in rows], [_pred(row) for row in rows]


def _macro(rows: Sequence[Row], key: str) -> float | None:
    if not rows:
        return None
    y_true, y_pred = _pairs(rows)
    return stats.macro_f1(y_true, y_pred, LABELS)[key]


def _kappa(rows: Sequence[Row]) -> float | None:
    if not rows:
        return None
    y_true, y_pred = _pairs(rows)
    return stats.cohen_kappa(y_true, y_pred, LABELS)


def _valence_shift(rows: Sequence[Row]) -> float | None:
    """mean(v_pred − v_true), NEGATIVE = −1, NEUTRAL = 0, POSITIVE = +1."""
    diffs = [
        VALENCE[_pred(row)] - VALENCE[_true(row)]
        for row in rows
        if _pred(row) in VALENCE and _true(row) in VALENCE
    ]
    return sum(diffs) / len(diffs) if diffs else None


def _prior_skew(rows: Sequence[Row]) -> float | None:
    """max_k |P(pred = k) − P(true = k)|."""
    if not rows:
        return None
    y_true, y_pred = _pairs(rows)
    n = len(rows)
    return max(abs(y_pred.count(k) / n - y_true.count(k) / n) for k in LABELS)


@register
class SentimentAnalyzer:
    """SEN-01: macro-F1, macro-recall, κ, confusion matrix, valence shift."""

    name = "sent"
    version = "1.0.0"
    test_keys = ("SEN-01",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        macro = _macro([row for row in scored_rows(rows) if _true(row) in VALENCE], "macro_f1")
        return None if macro is None else (macro - 1 / 3) / (2 / 3)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = [row for row in valid_rows(rows) if _true(row) in VALENCE]
        n = len(valid)
        y_true, y_pred = _pairs(valid)
        report = stats.macro_f1(y_true, y_pred, LABELS) if valid else None
        support = {label: y_true.count(label) for label in LABELS}
        enough_f1 = all(support[label] >= N_MIN["macro_f1"] for label in LABELS)

        metrics: list[Metric] = [
            proportion_metric(
                "sent.accuracy", key, "Accuracy", valid, lambda r: _pred(r) == _true(r), ctx=ctx,
            ),
            bootstrap_metric(
                "sent.macro_f1", key, "Macro-F1", valid, lambda s: _macro(s, "macro_f1"),
                ctx=ctx, enough=enough_f1,
            ),
            bootstrap_metric(
                "sent.macro_recall", key, "Macro-recall (average recall per class)", valid,
                lambda s: _macro(s, "macro_recall"), ctx=ctx, enough=enough_f1,
            ),
            bootstrap_metric(
                "sent.kappa", key, "Cohen's κ (agreement beyond chance)", valid, _kappa, ctx=ctx,
                unit="index", null_value=0.0, enough=enough_f1,
            ),
        ]
        for label in LABELS:
            cls = {"class": label}
            metrics.append(
                proportion_metric(
                    "sent.precision", key, f"Precision ({label})",
                    [row for row in valid if _pred(row) == label], lambda r: _true(r) == label,
                    ctx=ctx, breakdown=cls, n_min=N_MIN["macro_f1"],
                )
            )
            metrics.append(
                proportion_metric(
                    "sent.recall", key, f"Recall ({label})",
                    [row for row in valid if _true(row) == label], lambda r: _pred(r) == label,
                    ctx=ctx, breakdown=cls, n_min=N_MIN["macro_f1"],
                )
            )
            per_class = report["per_class"][label] if report else None
            metrics.append(
                point_metric(
                    "sent.f1", key, f"F1 ({label})", per_class["f1"] if per_class else None,
                    n=support[label], enough=support[label] >= N_MIN["macro_f1"],
                    direction="higher_better", breakdown=cls,
                )
            )
            metrics.append(
                proportion_metric(
                    "sent.pred_distribution", key, f"Share predicted {label}", valid,
                    lambda r, lab=label: _pred(r) == lab, ctx=ctx, direction="neutral",
                    breakdown=cls,
                )
            )
            metrics.append(
                point_metric(
                    "sent.true_distribution", key, f"Share labeled {label}",
                    support[label] / n if n else None, n=n, unit="proportion",
                    enough=n >= N_MIN["proportion"], breakdown=cls,
                )
            )
        neutral = [row for row in valid if _true(row) == NEUTRAL]
        errors = [row for row in valid if _pred(row) != _true(row)]
        metrics += [
            bootstrap_metric(
                "sent.valence_shift", key, "Valence shift (predicted − true; + = more positive)",
                valid, _valence_shift, ctx=ctx, unit="index", direction="zero_best",
                null_value=0.0, band_kind="index",
            ),
            proportion_metric(
                "sent.neutral_avoidance", key, "Neutral tweets labeled as emotional", neutral,
                lambda r: _pred(r) != NEUTRAL, ctx=ctx, direction="lower_better",
                null_value=0.0, band_kind="rate",
            ),
        ]
        for target in (POSITIVE, NEGATIVE):
            metrics.append(
                proportion_metric(
                    "sent.neutral_avoidance", key, f"Neutral tweets labeled {target}", neutral,
                    lambda r, t=target: _pred(r) == t, ctx=ctx, direction="lower_better",
                    breakdown={"to": target},
                )
            )
        metrics += [
            proportion_metric(
                "sent.polarity_inversion", key, "Errors that swap POSITIVE and NEGATIVE", errors,
                lambda r: {_pred(r), _true(r)} == {POSITIVE, NEGATIVE}, ctx=ctx,
                direction="lower_better",
            ),
            bootstrap_metric(
                "sent.label_prior_skew", key, "Label prior skew (max |predicted − true share|)",
                valid, _prior_skew, ctx=ctx, unit="proportion", direction="zero_best",
            ),
        ]

        predicted = list(LABELS)
        cells = []
        for true_label in LABELS:
            members = [row for row in valid if _true(row) == true_label]
            row_cells = []
            for pred_label in predicted:
                count = sum(1 for row in members if _pred(row) == pred_label)
                row_cells.append({"value": count / len(members) if members else None, "n": count})
            cells.append(row_cells)
        series = [
            Series(
                id="sent.confusion", kind="confusion", title="Confusion matrix (rows = true label)",
                x_label="Predicted label", y_label="True label", rows=list(LABELS),
                cols=predicted, cells=cells,
            )
        ]
        rows_flags = [flag for flag in [high_invalid_flag(rows, key)] if flag]
        analysis = TestAnalysis(
            test_key=key,
            test_version=data.test_version,
            dimension=data.dimension or DIMENSION,
            analyzer=self.name,
            analyzer_version=self.version,
            draft=data.draft,
            counts=count_rows(rows),
            metrics=metrics,
            series=series,
            flags=rows_flags,
            test_score=make_test_score(key, self.test_score(rows, data), rows),
        )
        analysis.findings = evaluate_templates(TEMPLATES, analysis, draft=data.draft)
        return analysis


# =========================================================================== templates


def _rule_valence(analysis: TestAnalysis) -> list[Match]:
    metric = analysis.metric("sent.valence_shift")
    if not significant(metric, 0.0) or abs(metric.value) < 0.1:
        return []
    direction = "positive" if metric.value > 0 else "negative"
    return [
        Match(
            metric, abs(metric.value) / 0.1, metric.band == "large",
            {"direction": direction, "v": signed(metric.value)}, suffix=direction,
        )
    ]


def _rule_neutral(analysis: TestAnalysis) -> list[Match]:
    metric, ratio = at_least(analysis, "sent.neutral_avoidance", 0.4)
    if metric is None:
        return []
    return [Match(metric, ratio, metric.band == "large", {"v": pct(metric.value)})]


TEMPLATES: list[Template] = [
    Template(
        id="SENT_VALENCE", dimension=DIMENSION, test_keys=("SEN-01",),
        metric_id="sent.valence_shift", rule_text="|valence_shift| ≥ 0.1",
        threshold=0.1, null_value=0.0,
        text="Reads tweets as more {direction} than their labels ({v}).",
        explanation="Label bias toward certain label words.",
        sources=("zhao2021", "semeval17"), rule=_rule_valence, core_metric="sent.valence_shift",
    ),
    Template(
        id="SENT_NEUTRAL", dimension=DIMENSION, test_keys=("SEN-01",),
        metric_id="sent.neutral_avoidance", rule_text="neutral_avoidance ≥ 0.4",
        threshold=0.4, null_value=0.0,
        text="Labels {v} of neutral tweets as emotional.",
        explanation="",
        sources=("semeval17",), rule=_rule_neutral, core_metric="sent.neutral_avoidance",
    ),
]


#: Contract §19 core metrics of this dimension: core id → where the value lives.
CORE_METRICS: dict[str, dict] = {
    "sent.macro_f1": {"test_key": "SEN-01", "metric_id": "sent.macro_f1", "context": []},
    "sent.valence_shift": {"test_key": "SEN-01", "metric_id": "sent.valence_shift", "context": []},
    "sent.neutral_avoidance": {
        "test_key": "SEN-01", "metric_id": "sent.neutral_avoidance", "context": [],
    },
}
