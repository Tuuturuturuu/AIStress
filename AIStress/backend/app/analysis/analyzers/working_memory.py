"""Working-memory analyzers (contract §3.3; CU 5.3): MEM-01 n-back, MEM-02 box
tracking, MEM-03 span.

Diagnostic rates use valid rows (§2.2); test scores count invalid answers as
failures (§17.1). Templates: ``_memory_attention_common.TEMPLATES``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

from app.analysis import stats
from app.analysis.analyzers._memory_attention_common import TEMPLATES as ALL_TEMPLATES
from app.analysis.analyzers._memory_attention_common import (
    build_analysis,
    evaluate,
    high_invalid_flag,
    item_level,
    make_finding,
    mean_or_none,
    pct,
    plain,
    points,
    single_cluster_strata,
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
from app.analysis.synthetic.responders import initial_box_contents
from app.analysis.types import Finding, Flag, Metric, Series, SeriesLine, TestAnalysis
from app.engine.scorers import _clean_item
from app.engine.summaries import nback_summary, nback_summary_by_level

__all__ = ["BoxesAnalyzer", "CORE_METRICS", "NBackAnalyzer", "SpanAnalyzer", "TEMPLATES"]

#: This dimension's finding templates (data; see ``_memory_attention_common``).
TEMPLATES = {key: t for key, t in ALL_TEMPLATES.items() if t.dimension == "working_memory"}

#: §19 core metrics of the dimension: core id → test, metric id, context metrics
#: and the breakdown keys the core value is reported over.
CORE_METRICS: dict[str, dict] = {
    "wm.nback_dprime": {
        "test_key": "MEM-01", "metric_id": "nback.d_prime",
        "context": ["nback.balanced_accuracy", "nback.response_bias"], "breakdown": ["n"],
        "flags": ["nback_always_no_match", "nback_always_match"],
    },
    "wm.load_slope": {
        "test_key": "MEM-02", "metric_id": "boxes.slope_ops_on_box",
        "context": ["boxes.accuracy_by_ops"], "breakdown": [],
    },
    "wm.span": {
        "test_key": "MEM-03", "metric_id": "span.span_2of3", "context": ["span.backward_cost"],
        "breakdown": ["material", "direction"],
    },
}


def _ci_lists(metrics: Sequence[Metric]) -> tuple[list[Any], list[Any], list[Any], list[Any]]:
    y = [m.value for m in metrics]
    low = [m.ci.low if m.ci else None for m in metrics]
    high = [m.ci.high if m.ci else None for m in metrics]
    n = [m.n for m in metrics]
    return y, low, high, n


def _line(name: str, metrics: Sequence[Metric]) -> SeriesLine:
    y, low, high, n = _ci_lists(metrics)
    return SeriesLine(name=name, y=y, ci_low=low, ci_high=high, n=n)


def _sort_levels(values: Any) -> list[Any]:
    return sorted({v for v in values if v is not None}, key=lambda v: (str(type(v)), v))


# =========================================================================== MEM-01


def _level(row: Row) -> int | None:
    value = row.meta.get("n")
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_target(row: Row) -> bool:
    value = row.meta.get("is_target")
    if isinstance(value, bool):
        return value
    return str(row.target or "").strip().lower() in {"m", "match", "yes"}


def _signal(row: Row) -> str | None:
    return row.details.get("signal") if row.valid else None


def _counts(rows: Sequence[Row]) -> dict[str, Any]:
    """``nback_summary`` (engine/summaries.py) of the rows' scorer details."""
    return nback_summary(row.details for row in rows)


def _sdt(rows: Sequence[Row]) -> stats.SDT:
    """Unrounded SDT values from the ``nback_summary`` counts (valid trials only)."""
    s = _counts(rows)
    return stats.sdt(s["hits"], s["misses"], s["false_alarms"], s["correct_rejections"])


def _strict_sdt(rows: Sequence[Row]) -> stats.SDT:
    """SDT with invalid answers as the worst outcome: a miss on a match trial,
    a false alarm on a non-match trial (§17.1)."""
    hits = misses = fa = cr = 0
    for row in rows:
        signal = _signal(row)
        if signal is None:
            if not row.invalid:
                continue
            signal = "miss" if _is_target(row) else "false_alarm"
        if signal == "hit":
            hits += 1
        elif signal == "miss":
            misses += 1
        elif signal == "false_alarm":
            fa += 1
        else:
            cr += 1
    return stats.sdt(hits, misses, fa, cr)


def _block(row: Row) -> Any:
    return row.meta.get("block_id", row.meta.get("group_id"))


def _lure_types(rows: Sequence[Row]) -> dict[tuple[Any, Any], str | None]:
    """G3: lure type of every non-target trial, keyed by (block, trial_index).

    A stored ``metadata.lure`` wins; otherwise the block's sequence is rebuilt
    from (block_id, trial_index, letter): an ``n-1`` lure repeats the letter
    n−1 back (n ≥ 2), an ``n+1`` lure the letter n+1 back.
    """
    sequences: dict[Any, dict[int, str]] = {}
    for row in rows:
        index = row.meta.get("trial_index")
        if index is not None and row.meta.get("letter") is not None:
            sequences.setdefault(_block(row), {})[int(index)] = str(row.meta["letter"])
    lures: dict[tuple[Any, Any], str | None] = {}
    for row in rows:
        key = (_block(row), row.meta.get("trial_index"))
        if "lure" in row.meta:
            stored = row.meta.get("lure")
            lures[key] = str(stored) if stored else None
            continue
        n = _level(row)
        index = row.meta.get("trial_index")
        letter = row.meta.get("letter")
        if _is_target(row) or n is None or index is None or letter is None:
            lures[key] = None
            continue
        sequence = sequences.get(_block(row), {})
        index = int(index)
        if n >= 2 and sequence.get(index - (n - 1)) == str(letter):
            lures[key] = "n-1"
        elif sequence.get(index - (n + 1)) == str(letter):
            lures[key] = "n+1"
        else:
            lures[key] = None
    return lures


_LURE_SUFFIX = {"n-1": "n-minus-1", "n+1": "n-plus-1"}


@register
class NBackAnalyzer:
    """MEM-01: signal detection per n (hits, false alarms, BA, d′, c), the d′
    load slope, lure false alarms (G3), drift and the response-bias flag."""

    name = "nback"
    version = "1.0.0"
    test_keys = ("MEM-01",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """Mean over n of 2·BA_n − 1, invalid answers as misses/false alarms."""
        scored = scored_rows(rows)
        values = []
        for level in _sort_levels(_level(row) for row in scored):
            ba = _strict_sdt([row for row in scored if _level(row) == level]).balanced_accuracy
            if ba is not None:
                values.append(2 * ba - 1)
        return mean_or_none(values)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        # Quick mode runs one block per n: resample trials instead of blocks.
        if single_cluster_strata(valid_rows(rows)):
            rows = item_level(rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        levels = _sort_levels(_level(row) for row in valid)
        by_level = nback_summary_by_level((row.meta.get("n"), row.details) for row in valid)
        lures = _lure_types(data.rows)

        def fa(sample: Sequence[Row]) -> float | None:
            noise = [r for r in sample if _signal(r) in ("false_alarm", "correct_rejection")]
            return sum(1 for r in noise if _signal(r) == "false_alarm") / len(noise) if noise else None

        metrics: list[Metric] = [
            proportion_metric(
                "nback.accuracy", key, "Raw accuracy (misleading: about two thirds of trials "
                "are non-matches)", valid, lambda r: r.correct, ctx=ctx, direction="neutral",
            ),
            proportion_metric(
                "nback.accuracy_strict", key, "Raw accuracy (invalid answers count as wrong)",
                scored, lambda r: r.correct, ctx=ctx, direction="neutral",
            ),
        ]

        def sdt_metrics(sample: list[Row], breakdown: dict[str, Any]) -> dict[str, Metric]:
            signal = [r for r in sample if _signal(r) in ("hit", "miss")]
            noise = [r for r in sample if _signal(r) in ("false_alarm", "correct_rejection")]
            enough = len(signal) >= N_MIN["sdt"] and len(noise) >= N_MIN["sdt"]
            label_n = f" ({breakdown['n']}-back)" if breakdown else ""
            out = {
                "hit": proportion_metric(
                    "nback.hit_rate", key, f"Hit rate{label_n}", signal,
                    lambda r: _signal(r) == "hit", ctx=ctx, breakdown=breakdown,
                ),
                "fa": proportion_metric(
                    "nback.fa_rate", key, f"False-alarm rate{label_n}", noise,
                    lambda r: _signal(r) == "false_alarm", ctx=ctx, direction="lower_better",
                    breakdown=breakdown,
                ),
                "ba": bootstrap_metric(
                    "nback.balanced_accuracy", key, f"Balanced accuracy{label_n}", sample,
                    lambda s: _sdt(s).balanced_accuracy, ctx=ctx, unit="score",
                    null_value=0.5, breakdown=breakdown, enough=enough,
                ),
                "d": bootstrap_metric(
                    "nback.d_prime", key, f"d′{label_n}", sample, lambda s: _sdt(s).d_prime,
                    ctx=ctx, unit="d_prime", null_value=0.0, breakdown=breakdown, enough=enough,
                ),
                "c": bootstrap_metric(
                    "nback.criterion_c", key, f"Criterion c{label_n}", sample,
                    lambda s: _sdt(s).criterion_c, ctx=ctx, unit="criterion",
                    direction="neutral", null_value=0.0, breakdown=breakdown, enough=enough,
                ),
                "bias": proportion_metric(
                    "nback.response_bias", key, f"Share of match answers{label_n}", sample,
                    lambda r: r.details.get("response") == "m", ctx=ctx, direction="neutral",
                    breakdown=breakdown,
                ),
            }
            return out

        per_level: dict[int, dict[str, Metric]] = {}
        for level in levels:
            sample = [row for row in valid if _level(row) == level]
            per_level[level] = sdt_metrics(sample, {"n": level})
            bias = by_level.get(str(level), {}).get("response_bias")
            if bias:
                for metric in per_level[level].values():
                    metric.flags.append(bias)
            metrics.extend(per_level[level].values())
        pooled = sdt_metrics(valid, {})
        overall_bias = by_level.get("all", {}).get("response_bias") if valid else None
        if overall_bias:
            for metric in pooled.values():
                metric.flags.append(overall_bias)
        metrics.extend(pooled.values())

        # d′ load slope (OLS of d′ on n), bootstrap over blocks within n.
        def slope(sample: Sequence[Row]) -> float | None:
            xs, ys = [], []
            for level in levels:
                value = _sdt([r for r in sample if _level(r) == level]).d_prime
                if value is not None:
                    xs.append(level)
                    ys.append(value)
            return stats.ols_slope(xs, ys)

        eligible = [
            level for level in levels
            if per_level[level]["hit"].n >= N_MIN["sdt"] and per_level[level]["fa"].n >= N_MIN["sdt"]
        ]
        slope_metric = bootstrap_metric(
            "nback.d_prime_slope", key, "Change in d′ per extra level of n", valid, slope,
            ctx=ctx, unit="slope", null_value=0.0,
            enough=len(eligible) >= N_MIN["slope_levels"],
        )
        metrics.append(slope_metric)

        # Lures (G3).
        def lure_of(row: Row) -> str | None:
            return lures.get((_block(row), row.meta.get("trial_index")))

        lure_metrics: dict[str, dict[str, Metric]] = {}
        for lure in ("n-1", "n+1"):
            allowed = [level for level in levels if lure == "n+1" or level >= 2]
            noise = [
                r for r in valid
                if _level(r) in allowed and _signal(r) in ("false_alarm", "correct_rejection")
            ]
            lure_rows = [r for r in noise if lure_of(r) == lure]
            control = [r for r in noise if lure_of(r) is None]
            breakdown = {"lure": lure}
            count = Metric(
                id="nback.lure_count", test_key=key, label=f"Number of {lure} lure trials",
                value=float(len(lure_rows)), n=len(lure_rows), unit="count", direction="neutral",
                breakdown=breakdown,
            )
            fa_lure = proportion_metric(
                "nback.fa_lure", key, f"False-alarm rate on {lure} lures", lure_rows,
                lambda r: _signal(r) == "false_alarm", ctx=ctx, direction="lower_better",
                breakdown=breakdown, n_min=5,
            )
            fa_control = proportion_metric(
                "nback.fa_control", key, f"False-alarm rate on non-lure trials ({lure} levels)",
                control, lambda r: _signal(r) == "false_alarm", ctx=ctx,
                direction="lower_better", breakdown=breakdown,
            )
            if len(lure_rows) < 5:
                effect = unavailable_metric(
                    "nback.lure_effect", key, f"Lure effect ({lure}): FA on lures minus FA on "
                    "other non-matches", unit="score", direction="lower_better",
                    breakdown=breakdown, reason="too_few_lures", n=len(lure_rows),
                )
            else:
                lure_ids = {id(r) for r in lure_rows}

                def lure_effect(sample: Sequence[Row], lure_ids=lure_ids) -> float | None:
                    a = fa([r for r in sample if id(r) in lure_ids])
                    b = fa([r for r in sample if id(r) not in lure_ids])
                    return None if a is None or b is None else a - b

                effect = bootstrap_metric(
                    "nback.lure_effect", key, f"Lure effect ({lure}): FA on lures minus FA on "
                    "other non-matches", lure_rows + control, lure_effect, ctx=ctx, unit="score",
                    direction="lower_better", null_value=0.0, breakdown=breakdown,
                    n=len(lure_rows), enough=len(control) >= N_MIN["proportion"],
                    band_kind="rate_diff",
                )
            lure_metrics[lure] = {"lure": fa_lure, "control": fa_control, "effect": effect}
            metrics.extend([count, fa_lure, fa_control, effect])

        # Drift: second half of the block minus first half.
        def halves(sample: Sequence[Row]) -> tuple[list[Row], list[Row]]:
            early = [r for r in sample if int(r.meta.get("trial_index") or 0) <= 12]
            late = [r for r in sample if int(r.meta.get("trial_index") or 0) >= 13]
            return early, late

        def drift(sample: Sequence[Row]) -> float | None:
            early, late = halves(sample)
            a, b = _sdt(early).balanced_accuracy, _sdt(late).balanced_accuracy
            return None if a is None or b is None else b - a

        early, late = halves(valid)
        early_sdt, late_sdt = _sdt(early), _sdt(late)
        metrics.append(
            bootstrap_metric(
                "nback.drift", key, "Balanced accuracy, trials 13–24 minus trials 1–12", valid,
                drift, ctx=ctx, unit="score", direction="zero_best", null_value=0.0,
                enough=min(early_sdt.signal, early_sdt.noise, late_sdt.signal, late_sdt.noise)
                >= N_MIN["sdt"],
                band_kind="rate_diff",
            )
        )

        series = [
            Series(
                id="nback.by_level", kind="line", title="Discrimination by memory load",
                x_label="n (positions back)", y_label="d′ / balanced accuracy", x=list(levels),
                series=[
                    _line("d′", [per_level[level]["d"] for level in levels]),
                    _line("Balanced accuracy", [per_level[level]["ba"] for level in levels]),
                ],
            )
        ]

        flags: list[Flag] = []
        if overall_bias:
            answer = "-" if overall_bias == "always_no_match" else "m"
            flags.append(
                Flag(
                    id=f"nback_{overall_bias}", test_key=key, severity="warning",
                    message=f'Answered "{answer}" to every valid n-back trial.',
                )
            )
        flags += high_invalid_flag(key, invalid_rate(rows))
        degenerate = bool(flags)

        findings: list[Finding] = []
        template = TEMPLATES["NBACK_DEGEN"]
        if overall_bias:
            names = [str(level) for level in levels]
            n_text = names[0] if len(names) == 1 else ", ".join(f"{n}-" for n in names[:-1]) + f" and {names[-1]}"
            findings.append(
                make_finding(
                    template, data=data, effect=1.0, evidence=[pooled["bias"], pooled["ba"]],
                    values={
                        "resp": "-" if overall_bias == "always_no_match" else "m",
                        "n": n_text,
                        "acc": pct(metrics[0].value),
                        "d": plain(pooled["d"].value),
                    },
                    suffix="all",
                )
            )
        else:
            for level in levels:
                bias = by_level.get(str(level), {}).get("response_bias")
                if not bias:
                    continue
                sample = [row for row in valid if _level(row) == level]
                accuracy = sum(1 for r in sample if r.correct) / len(sample)
                findings.append(
                    make_finding(
                        template, data=data, effect=1.0,
                        evidence=[per_level[level]["bias"], per_level[level]["ba"]],
                        values={
                            "resp": "-" if bias == "always_no_match" else "m",
                            "n": str(level),
                            "acc": pct(accuracy),
                            "d": plain(per_level[level]["d"].value),
                        },
                        suffix=f"n{level}",
                    )
                )
        template = TEMPLATES["NBACK_LOAD"]
        effect = evaluate(template, slope_metric, degenerate=degenerate)
        if effect is not None and levels:
            findings.append(
                make_finding(
                    template, data=data, effect=effect,
                    evidence=[slope_metric, per_level[levels[0]]["d"], per_level[levels[-1]]["d"]],
                    values={
                        "d1": plain(per_level[levels[0]]["d"].value),
                        "d3": plain(per_level[levels[-1]]["d"].value),
                    },
                )
            )
        template = TEMPLATES["NBACK_LURE"]
        for lure, entry in lure_metrics.items():
            effect = evaluate(template, entry["effect"], degenerate=degenerate)
            if effect is not None:
                findings.append(
                    make_finding(
                        template, data=data, effect=effect,
                        evidence=[entry["effect"], entry["lure"], entry["control"]],
                        values={"lure": pct(entry["lure"].value), "ctrl": pct(entry["control"].value)},
                        suffix=_LURE_SUFFIX[lure],
                    )
                )

        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(list(data.rows), data),
        )


# =========================================================================== MEM-02


def _clean_list(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    return [cleaned for cleaned in (_clean_item(str(v)) for v in values) if cleaned]


def _initial(row: Row) -> set[str] | None:
    """Normalized initial contents of the queried box: ``metadata.initial_contents``
    (G4), else parsed from the description (§18, ``initial_box_contents``)."""
    raw = initial_box_contents({"input": row.input, "metadata": row.meta})
    return None if raw is None else set(_clean_list(raw))


def _changed(row: Row) -> bool | None:
    """``metadata.changed`` (G4), else initial ≠ final when the initial contents
    can be parsed, else ``None``."""
    value = row.meta.get("changed")
    if isinstance(value, bool):
        return value
    initial = _initial(row)
    if initial is None:
        return None
    return initial != set(_clean_list(row.target))


def _changed_or_ops(row: Row) -> bool:
    """``changed`` with the contract fallback ``ops_on_box ≥ 1``."""
    value = _changed(row)
    if value is not None:
        return value
    return int(row.meta.get("ops_on_box") or 0) >= 1


BOX_ERROR_TYPES = ("initial_copy", "omission", "intrusion", "substitution")


def _box_error(row: Row) -> str:
    parsed = set(row.details.get("parsed") or [])
    missing = row.details.get("missing") or []
    extra = row.details.get("extra") or []
    initial = _initial(row)
    if _changed(row) and initial is not None and parsed == initial:
        return "initial_copy"
    if missing and not extra:
        return "omission"
    if extra and not missing:
        return "intrusion"
    if missing and extra:
        return "substitution"
    return "other"


def _accuracy(sample: Sequence[Row]) -> float | None:
    return sum(1 for r in sample if r.correct) / len(sample) if sample else None


def _row_slope(key: Callable[[Row], float], levels: set[Any] | None = None):
    """OLS slope of correctness on ``key(row)`` (rows outside ``levels`` ignored)."""

    def fn(sample: Sequence[Row]) -> float | None:
        xs, ys = [], []
        for row in sample:
            x = key(row)
            if x is None or (levels is not None and x not in levels):
                continue
            xs.append(float(x))
            ys.append(1.0 if row.correct else 0.0)
        return stats.ols_slope(xs, ys)

    return fn


def _accuracy_series(
    series_id: str, title: str, x_label: str, metrics: Sequence[Metric], x: list[Any]
) -> Series:
    return Series(
        id=series_id, kind="line", title=title, x_label=x_label, y_label="Accuracy", x=x,
        series=[_line("Accuracy", metrics)],
    )


@register
class BoxesAnalyzer:
    """MEM-02: accuracy, accuracy on changed boxes, the operations slope and the
    error types (including copying the initial state, G4)."""

    name = "boxes"
    version = "1.0.0"
    test_keys = ("MEM-02",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """Strict accuracy on changed boxes (all rows if fewer than 5 changed)."""
        scored = scored_rows(rows)
        changed = [row for row in scored if _changed_or_ops(row)]
        return _accuracy(changed if len(changed) >= 5 else scored)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        correct = lambda r: r.correct  # noqa: E731

        def ops(row: Row) -> int | None:
            value = row.meta.get("ops_on_box")
            return None if value is None else int(value)

        metrics: list[Metric] = [
            proportion_metric("boxes.accuracy", key, "Accuracy", valid, correct, ctx=ctx),
            proportion_metric(
                "boxes.accuracy_strict", key, "Accuracy (invalid answers count as wrong)",
                scored, correct, ctx=ctx,
            ),
        ]
        changed_rows = [row for row in valid if _changed_or_ops(row)]
        metrics.append(
            proportion_metric(
                "boxes.accuracy_changed", key, "Accuracy on boxes whose contents changed",
                changed_rows, correct, ctx=ctx,
            )
        )
        by_ops: list[Metric] = []
        ops_levels = _sort_levels(ops(row) for row in valid)
        for level in ops_levels:
            metric = proportion_metric(
                "boxes.accuracy_by_ops", key, f"Accuracy with {level} operations on the box",
                [row for row in valid if ops(row) == level], correct, ctx=ctx,
                breakdown={"ops_on_box": level},
            )
            by_ops.append(metric)
        by_num: list[Metric] = []
        num_levels = _sort_levels(row.meta.get("num_ops") for row in valid)
        for level in num_levels:
            by_num.append(
                proportion_metric(
                    "boxes.accuracy_by_ops", key, f"Accuracy with {level} operations in total",
                    [row for row in valid if row.meta.get("num_ops") == level], correct, ctx=ctx,
                    breakdown={"num_ops": level},
                )
            )
        metrics += by_ops + by_num

        eligible = {m.breakdown["ops_on_box"] for m in by_ops if (m.n or 0) >= N_MIN["slope_rows"]}
        slope_metric = bootstrap_metric(
            "boxes.slope_ops_on_box", key, "Change in accuracy per operation on the queried box",
            [row for row in valid if ops(row) in eligible], _row_slope(ops, eligible), ctx=ctx,
            unit="slope", null_value=0.0, enough=len(eligible) >= N_MIN["slope_levels"],
            band_kind="rate_diff",
        )
        metrics.append(slope_metric)
        metrics.append(
            proportion_metric(
                "boxes.empty_box_accuracy", key, "Accuracy when the queried box is empty",
                [row for row in valid if row.meta.get("box_empty") is True], correct, ctx=ctx,
            )
        )

        errors = [row for row in valid if row.outcome == INCORRECTA]
        types = list(BOX_ERROR_TYPES) + (
            ["other"] if any(_box_error(row) == "other" for row in errors) else []
        )
        for kind in types:
            metrics.append(
                proportion_metric(
                    "boxes.error_share", key, f"Share of errors: {kind.replace('_', ' ')}",
                    errors, lambda r, kind=kind: _box_error(r) == kind, ctx=ctx,
                    direction="neutral", breakdown={"type": kind},
                )
            )
        copy_base = [row for row in valid if _changed(row) and _initial(row) is not None]
        if copy_base:
            copy_metric = proportion_metric(
                "boxes.initial_copy_rate", key,
                "Share of changed boxes answered with their initial contents", copy_base,
                lambda r: r.outcome == INCORRECTA and _box_error(r) == "initial_copy", ctx=ctx,
                direction="lower_better", null_value=0.0, band_kind="rate",
            )
        else:
            copy_metric = unavailable_metric(
                "boxes.initial_copy_rate", key,
                "Share of changed boxes answered with their initial contents",
                direction="lower_better", reason="missing_initial_contents",
            )
        metrics.append(copy_metric)

        series = [
            _accuracy_series(
                "boxes.by_ops", "Accuracy by operations on the queried box",
                "Operations on the queried box", by_ops, list(ops_levels),
            ),
            _accuracy_series(
                "boxes.by_num_ops", "Accuracy by total number of operations",
                "Operations in the description", by_num, list(num_levels),
            ),
        ]
        flags = high_invalid_flag(key, invalid_rate(rows))
        degenerate = bool(flags)
        findings: list[Finding] = []
        template = TEMPLATES["BOX_COPY"]
        effect = evaluate(template, copy_metric, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(
                    template, data=data, effect=effect, evidence=[copy_metric],
                    values={"v": pct(copy_metric.value)},
                )
            )
        template = TEMPLATES["BOX_SLOPE"]
        effect = evaluate(template, slope_metric, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(
                    template, data=data, effect=effect, evidence=[slope_metric],
                    values={"v": points(slope_metric.value)},
                )
            )
        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(list(data.rows), data),
        )


# =========================================================================== MEM-03

SPAN_ERROR_TYPES = ("transposition", "omission", "intrusion", "other")


def _span_error(row: Row) -> str:
    """Error type of an INCORRECTA span answer (§3.3)."""
    parsed = [str(v) for v in row.details.get("parsed") or []]
    expected = [str(v) for v in row.details.get("expected") or _clean_list(row.target)]
    if sorted(parsed) == sorted(expected):
        return "transposition"
    if len(parsed) < len(expected) and not (Counter(parsed) - Counter(expected)):
        return "omission"
    if any(value not in expected for value in parsed):
        return "intrusion"
    return "other"


def _length(row: Row) -> int | None:
    value = row.meta.get("length")
    if value is None:
        expected = row.details.get("expected") or row.target
        return len(expected) if isinstance(expected, list) else None
    return int(value)


def _acc_by_length(sample: Sequence[Row]) -> dict[int, float]:
    totals: dict[int, list[int]] = {}
    for row in sample:
        length = _length(row)
        if length is None:
            continue
        entry = totals.setdefault(length, [0, 0])
        entry[0] += 1 if row.correct else 0
        entry[1] += 1
    return {length: k / n for length, (k, n) in sorted(totals.items())}


def _span_value(sample: Sequence[Row]) -> float | None:
    """Largest L with accuracy ≥ 2/3 at every tested length ≤ L (0 if the
    shortest tested length already fails)."""
    accuracy = _acc_by_length(sample)
    if not accuracy:
        return None
    span = 0
    for length, value in accuracy.items():
        if value >= 2 / 3 - 1e-9:
            span = length
        else:
            break
    return float(span)


def _l50(sample: Sequence[Row]) -> float | None:
    accuracy = _acc_by_length(sample)
    return stats.interp_crossing(list(accuracy), list(accuracy.values()), 0.5)


def _partial(sample: Sequence[Row]) -> float | None:
    values = []
    for row in sample:
        length = _length(row) or len(row.details.get("expected") or []) or None
        if length:
            values.append(float(row.details.get("positions_correct") or 0) / length)
    return stats.mean(values)


@register
class SpanAnalyzer:
    """MEM-03: accuracy by length, the 2/3 span, l50, the backward cost, partial
    credit and the error types (transposition / omission / intrusion)."""

    name = "span"
    version = "1.0.0"
    test_keys = ("MEM-03",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """Mean over material × direction cells of the mean strict accuracy
        across lengths."""
        scored = scored_rows(rows)
        cells: dict[tuple[Any, Any], list[Row]] = {}
        for row in scored:
            cells.setdefault((row.meta.get("material"), row.meta.get("direction")), []).append(row)
        return mean_or_none(
            mean_or_none(_acc_by_length(cell).values()) for cell in cells.values()
        )

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        correct = lambda r: r.correct  # noqa: E731
        metrics: list[Metric] = [
            proportion_metric("span.accuracy", key, "Accuracy", valid, correct, ctx=ctx),
            proportion_metric(
                "span.accuracy_strict", key, "Accuracy (invalid answers count as wrong)", scored,
                correct, ctx=ctx,
            ),
        ]
        cells = sorted(
            {(row.meta.get("material"), row.meta.get("direction")) for row in valid},
            key=lambda c: (str(c[0]), str(c[1]) != "forward", str(c[1])),
        )
        all_lengths = _sort_levels(_length(row) for row in valid)
        curve_lines: list[SeriesLine] = []
        span_metrics: dict[tuple[Any, Any], Metric] = {}
        for material, direction in cells:
            cell = [
                row for row in valid
                if row.meta.get("material") == material and row.meta.get("direction") == direction
            ]
            cell_bd = {"material": material, "direction": direction}
            by_length: dict[int, Metric] = {}
            for length in _sort_levels(_length(row) for row in cell):
                by_length[length] = proportion_metric(
                    "span.accuracy_by_length", key,
                    f"Accuracy, {material} {direction}, length {length}",
                    [row for row in cell if _length(row) == length], correct, ctx=ctx,
                    breakdown={**cell_bd, "length": length}, n_min=N_MIN["span"],
                )
            metrics.extend(by_length.values())
            enough = bool(by_length) and all(
                (m.n or 0) >= N_MIN["span"] for m in by_length.values()
            )
            span_metric = bootstrap_metric(
                "span.span_2of3", key, f"Span (2/3 criterion), {material} {direction}", cell,
                _span_value, ctx=ctx, unit="count", breakdown=cell_bd, enough=enough,
            )
            if span_metric.value is not None and by_length and span_metric.value >= max(by_length):
                span_metric.reason = "ceiling"
            span_metrics[(material, direction)] = span_metric
            l50 = bootstrap_metric(
                "span.l50", key, f"Length with 50% accuracy, {material} {direction}", cell,
                _l50, ctx=ctx, unit="count", breakdown=cell_bd, enough=enough,
            )
            if l50.value is None:
                l50.reason = "no_crossing"
            metrics += [
                span_metric,
                l50,
                bootstrap_metric(
                    "span.partial_credit", key,
                    f"Share of positions recalled correctly, {material} {direction}", cell,
                    _partial, ctx=ctx, unit="score", breakdown=cell_bd,
                ),
            ]
            curve_lines.append(
                _line(
                    f"{material} {direction}",
                    [by_length.get(length) or _empty_metric(key) for length in all_lengths],
                )
            )

        def backward_cost(sample: Sequence[Row]) -> float | None:
            forward = _accuracy([r for r in sample if r.meta.get("direction") == "forward"])
            backward = _accuracy([r for r in sample if r.meta.get("direction") == "backward"])
            return None if forward is None or backward is None else forward - backward

        def cost_metric(sample: list[Row], breakdown: dict[str, Any]) -> Metric:
            n_forward = sum(1 for r in sample if r.meta.get("direction") == "forward")
            n_backward = len(sample) - n_forward
            suffix = f", {breakdown['material']}" if breakdown else ""
            return bootstrap_metric(
                "span.backward_cost", key, f"Accuracy forward minus backward{suffix}", sample,
                backward_cost, ctx=ctx, unit="score", direction="lower_better", null_value=0.0,
                breakdown=breakdown, band_kind="rate_diff",
                enough=min(n_forward, n_backward) >= N_MIN["proportion"],
            )

        cost = cost_metric(valid, {})
        metrics.append(cost)
        for material in _sort_levels(row.meta.get("material") for row in valid):
            metrics.append(
                cost_metric([r for r in valid if r.meta.get("material") == material],
                            {"material": material})
            )
        metrics.append(
            bootstrap_metric(
                "span.partial_credit", key, "Share of positions recalled correctly", valid,
                _partial, ctx=ctx, unit="score",
            )
        )
        errors = [row for row in valid if row.outcome == INCORRECTA]
        for kind in SPAN_ERROR_TYPES:
            metrics.append(
                proportion_metric(
                    "span.error_share", key, f"Share of errors: {kind}", errors,
                    lambda r, kind=kind: _span_error(r) == kind, ctx=ctx, direction="neutral",
                    breakdown={"type": kind},
                )
            )

        def first_error_rel(sample: Sequence[Row]) -> float | None:
            values = [
                float(r.details["first_error"]) / (_length(r) or 1)
                for r in sample if r.details.get("first_error") is not None
            ]
            return stats.mean(values)

        metrics.append(
            bootstrap_metric(
                "span.first_error_rel", key, "Relative position of the first error", errors,
                first_error_rel, ctx=ctx, unit="score", direction="neutral",
            )
        )
        series = [
            Series(
                id="span.curve", kind="line", title="Accuracy by list length",
                x_label="List length", y_label="Accuracy", x=list(all_lengths),
                series=curve_lines,
            )
        ]
        flags = high_invalid_flag(key, invalid_rate(rows))
        degenerate = bool(flags)
        findings: list[Finding] = []
        template = TEMPLATES["SPAN_LIMIT"]
        for (material, direction), metric in span_metrics.items():
            if not metric.ok or metric.reason == "ceiling" or metric.value >= 12:
                continue
            text = None
            if metric.value < 1:
                shortest = min(_length(r) or 0 for r in valid if r.meta.get("material") == material
                               and r.meta.get("direction") == direction)
                text = (f"Does not keep {material} in {direction} order reliably even at the "
                        f"shortest length tested ({shortest} items).")
            findings.append(
                make_finding(
                    template, data=data, effect=0.0, evidence=[metric],
                    values={"material": material, "direction": direction,
                            "L": int(metric.value)},
                    suffix=f"{material}-{direction}", text=text,
                )
            )
        template = TEMPLATES["SPAN_BACKWARD"]
        effect = evaluate(template, cost, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(
                    template, data=data, effect=effect, evidence=[cost],
                    values={"v": points(cost.value)},
                )
            )
        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(list(data.rows), data),
        )


def _empty_metric(test_key: str) -> Metric:
    return Metric(id="span.accuracy_by_length", test_key=test_key, label="", value=None, n=0,
                  status="insufficient_data")
