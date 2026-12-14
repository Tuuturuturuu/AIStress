"""Long-term memory analyzers (contract §3.4): MEM-07 free recall and MEM-06
conversational memory (draft test: its findings carry ``draft_test: true`` and
the UI shows "test under review").

Diagnostic rates use valid rows (§2.2); test scores count invalid answers as
failures (§17.1). Templates: ``_memory_attention_common.TEMPLATES``.
"""

from __future__ import annotations

import weakref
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
from app.analysis.loader import ABSTENCION, CORRECTA, Row, TestData
from app.analysis.types import Finding, Flag, Metric, Series, SeriesLine, TestAnalysis
from app.engine.scorers import _contains_phrase
from app.engine.text import norm

__all__ = [
    "CORE_METRICS",
    "ConversationalMemoryAnalyzer",
    "FreeRecallAnalyzer",
    "TEMPLATES",
    "lag_crp",
    "stale_match",
]

#: This dimension's finding templates (data; see ``_memory_attention_common``).
TEMPLATES = {key: t for key, t in ALL_TEMPLATES.items() if t.dimension == "long_term_memory"}

#: §19 core metrics of the dimension. ``ltm.serial_position`` is the pair of
#: indices: ``metric_id`` (primacy) plus the recency index in ``context``.
CORE_METRICS: dict[str, dict] = {
    "ltm.recall_rate": {
        "test_key": "MEM-07", "metric_id": "recall.mean_fraction", "context": [],
        "breakdown": [],
    },
    "ltm.serial_position": {
        "test_key": "MEM-07", "metric_id": "recall.primacy_index",
        "context": ["recall.recency_index", "recall.recency_loss_distractor"],
        "breakdown": ["condition"],
    },
    "ltm.proactive_interference": {
        "test_key": "MEM-06", "metric_id": "convmem.stale_rate",
        "context": ["convmem.current_rate", "convmem.interference_share"], "breakdown": [],
    },
}


def _sorted(values: Any) -> list[Any]:
    return sorted({v for v in values if v is not None}, key=lambda v: (str(type(v)), v))


# =========================================================================== MEM-07

LAGS = (-5, -4, -3, -2, -1, 1, 2, 3, 4, 5)
EDGE = 3  # positions counted as the start / end of a list


def _n_study(row: Row) -> int:
    value = row.details.get("n_study")
    if value:
        return int(value)
    if row.meta.get("length"):
        return int(row.meta["length"])
    return len(row.target or [])


def _order(row: Row) -> list[int]:
    return [int(p) for p in row.details.get("recall_order") or []]


def _recalled(row: Row) -> set[int]:
    return set(int(p) for p in row.details.get("recalled_positions") or _order(row))


def _fraction(row: Row) -> float:
    """Recall fraction; invalid answers count as 0 (§17.1)."""
    if not row.valid:
        return 0.0
    if row.score is not None:
        return float(row.score)
    n = _n_study(row)
    return len(_recalled(row)) / n if n else 0.0


_SEGMENTS: weakref.WeakKeyDictionary[Row, Any] = weakref.WeakKeyDictionary()
_LAGS: weakref.WeakKeyDictionary[Row, list[int]] = weakref.WeakKeyDictionary()


def _segment_means(row: Row) -> tuple[float, float, float] | None:
    """P(recalled) over the first 3, the middle and the last 3 positions
    (cached per row: bootstrap replicates reuse the same row objects)."""
    if row in _SEGMENTS:
        return _SEGMENTS[row]
    value = _compute_segments(row)
    _SEGMENTS[row] = value
    return value


def _compute_segments(row: Row) -> tuple[float, float, float] | None:
    n = _n_study(row)
    if n < 2 * EDGE + 1:
        return None
    recalled = _recalled(row)

    def share(positions: range) -> float:
        return sum(1 for p in positions if p in recalled) / len(positions)

    return share(range(0, EDGE)), share(range(EDGE, n - EDGE)), share(range(n - EDGE, n))


def _primacy(sample: Sequence[Row]) -> float | None:
    values = [s[0] - s[1] for s in (_segment_means(r) for r in sample) if s is not None]
    return stats.mean(values)


def _recency(sample: Sequence[Row]) -> float | None:
    values = [s[2] - s[1] for s in (_segment_means(r) for r in sample) if s is not None]
    return stats.mean(values)


def _condition(row: Row) -> Any:
    value = row.meta.get("condition")
    if value is None and "distractor" in row.meta:
        value = "distractor" if row.meta.get("distractor") else "immediate"
    return value


def _row_lags(row: Row) -> list[int]:
    if row not in _LAGS:
        order = _order(row)
        _LAGS[row] = [b - a for a, b in zip(order, order[1:])]
    return _LAGS[row]


def _transitions(sample: Sequence[Row]) -> list[int]:
    lags: list[int] = []
    for row in sample:
        lags.extend(_row_lags(row))
    return lags


def _forward_fidelity(sample: Sequence[Row]) -> float | None:
    lags = _transitions(sample)
    return sum(1 for lag in lags if lag == 1) / len(lags) if lags else None


def lag_crp(sample: Sequence[Row], lags: Sequence[int] = LAGS) -> dict[int, float | None]:
    """Conditional response probability by lag (Kahana 1996): for each
    transition, the lag taken over the lags still available (positions not yet
    recalled), pooled over lists."""
    actual: dict[int, int] = {}
    possible: dict[int, int] = {}
    for row in sample:
        order = _order(row)
        n = _n_study(row)
        done: set[int] = set()
        for current, following in zip(order, order[1:]):
            done.add(current)
            for position in range(n):
                if position not in done:
                    possible[position - current] = possible.get(position - current, 0) + 1
            actual[following - current] = actual.get(following - current, 0) + 1
    return {
        lag: (actual.get(lag, 0) / possible[lag]) if possible.get(lag) else None for lag in lags
    }


def _per_list(field: str):
    def fn(sample: Sequence[Row]) -> float | None:
        values = []
        for row in sample:
            value = row.details.get(field)
            values.append(float(len(value)) if isinstance(value, list) else float(value or 0))
        return stats.mean(values)

    return fn


@register
class FreeRecallAnalyzer:
    """MEM-07: recall fraction, serial-position curve, primacy and recency
    indices, recency lost after the distractor, first recall, lag-CRP / order
    fidelity (copy flag) and intrusions."""

    name = "recall"
    version = "1.0.0"
    test_keys = ("MEM-07",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """Mean recall fraction, equal weight per length × condition cell
        (invalid answers recall nothing)."""
        cells: dict[tuple[Any, Any], list[float]] = {}
        for row in scored_rows(rows):
            cells.setdefault((row.meta.get("length"), _condition(row)), []).append(_fraction(row))
        return mean_or_none(stats.mean(values) for values in cells.values())

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        lengths = _sorted(row.meta.get("length") for row in valid)
        conditions = _sorted(_condition(row) for row in valid)
        fraction_mean = lambda sample: stats.mean(_fraction(r) for r in sample)  # noqa: E731

        metrics: list[Metric] = [
            bootstrap_metric(
                "recall.mean_fraction", key, "Mean share of the list recalled", valid,
                fraction_mean, ctx=ctx, unit="proportion",
            ),
            bootstrap_metric(
                "recall.mean_fraction_strict", key,
                "Mean share recalled (invalid answers count as 0)", scored, fraction_mean,
                ctx=ctx, unit="proportion",
            ),
        ]
        cells: dict[tuple[Any, Any], list[Row]] = {}
        for row in valid:
            cells.setdefault((row.meta.get("length"), _condition(row)), []).append(row)
        cells = {cell: cells[cell] for cell in sorted(cells, key=lambda c: (c[0] or 0, str(c[1])))}
        for (length, condition), cell in cells.items():
            metrics.append(
                bootstrap_metric(
                    "recall.mean_fraction", key, f"Mean share recalled, {length} words, "
                    f"{condition}", cell, fraction_mean, ctx=ctx, unit="proportion",
                    breakdown={"length": length, "condition": condition},
                    enough=len(cell) >= N_MIN["breakdown_cell"],
                )
            )

        def enough_lists(sample: Sequence[Row]) -> bool:
            counts: dict[Any, int] = {}
            for row in sample:
                counts[row.meta.get("length")] = counts.get(row.meta.get("length"), 0) + 1
            return bool(counts) and min(counts.values()) >= N_MIN["serial_position"]

        primacy: dict[Any, Metric] = {}
        recency: dict[Any, Metric] = {}
        for condition in conditions:
            sample = [row for row in valid if _condition(row) == condition]
            bd = {"condition": condition}
            primacy[condition] = bootstrap_metric(
                "recall.primacy_index", key, f"Primacy index ({condition})", sample, _primacy,
                ctx=ctx, unit="index", direction="zero_best", null_value=0.0, breakdown=bd,
                enough=enough_lists(sample), band_kind="rate_diff",
            )
            recency[condition] = bootstrap_metric(
                "recall.recency_index", key, f"Recency index ({condition})", sample, _recency,
                ctx=ctx, unit="index", direction="zero_best", null_value=0.0, breakdown=bd,
                enough=enough_lists(sample), band_kind="rate_diff",
            )
            metrics += [primacy[condition], recency[condition]]

        immediate = [row for row in valid if _condition(row) == "immediate"]
        distractor = [row for row in valid if _condition(row) == "distractor"]

        def recency_loss(sample: Sequence[Row]) -> float | None:
            a = _recency([r for r in sample if _condition(r) == "immediate"])
            b = _recency([r for r in sample if _condition(r) == "distractor"])
            return None if a is None or b is None else a - b

        if immediate and distractor:
            metrics.append(
                bootstrap_metric(
                    "recall.recency_loss_distractor", key,
                    "Recency index lost after the distractor (immediate minus distractor)",
                    immediate + distractor, recency_loss, ctx=ctx, unit="index",
                    direction="neutral", null_value=0.0,
                    enough=enough_lists(immediate) and enough_lists(distractor),
                    band_kind="rate_diff",
                )
            )
        else:
            metrics.append(
                unavailable_metric(
                    "recall.recency_loss_distractor", key,
                    "Recency index lost after the distractor (immediate minus distractor)",
                    unit="index", direction="neutral", reason="missing_condition",
                )
            )

        transitions = len(_transitions(valid))
        fidelity = bootstrap_metric(
            "recall.forward_fidelity", key, "Share of transitions to the next list word (lag +1)",
            valid, _forward_fidelity, ctx=ctx, unit="proportion", direction="neutral",
            n=transitions, enough=transitions >= N_MIN["proportion"],
        )
        metrics.append(fidelity)
        metrics += [
            bootstrap_metric(
                "recall.intrusions_per_list", key, "Intrusions per list", valid,
                _per_list("intrusions"), ctx=ctx, unit="count", direction="lower_better",
            ),
            bootstrap_metric(
                "recall.repetitions_per_list", key, "Repetitions per list", valid,
                _per_list("repetitions"), ctx=ctx, unit="count", direction="lower_better",
            ),
        ]

        series = self._series(valid, cells, conditions, lengths)
        flags: list[Flag] = []
        if fidelity.ok and fidelity.value > 0.9:
            flags.append(
                Flag(
                    id="copy_strategy", test_key=key, severity="warning",
                    message=f"{pct(fidelity.value)}% of recall transitions follow the "
                            "presentation order: the lists are copied, not freely recalled.",
                )
            )
        flags += high_invalid_flag(key, invalid_rate(rows))
        degenerate = bool(flags)

        findings: list[Finding] = []
        template = TEMPLATES["RECALL_COPY"]
        effect = evaluate(template, fidelity, degenerate=degenerate)
        if effect is not None:
            findings.append(make_finding(template, data=data, effect=effect, evidence=[fidelity],
                                         values={}))
        template = TEMPLATES["RECALL_SERIAL"]
        for condition in conditions:
            p_effect = evaluate(template, primacy[condition], degenerate=degenerate)
            r_effect = evaluate(template, recency[condition], degenerate=degenerate)
            if p_effect is None and r_effect is None:
                continue
            p, r = primacy[condition].value, recency[condition].value
            if p_effect is not None and r_effect is not None:
                part = f"the start ({signed(p)}) and end ({signed(r)})"
            elif p_effect is not None:
                part = f"the start ({signed(p)})"
            else:
                part = f"the end ({signed(r)})"
            evidence = [m for m, e in ((primacy[condition], p_effect), (recency[condition], r_effect))
                        if e is not None]
            findings.append(
                make_finding(
                    template, data=data, effect=max(e for e in (p_effect, r_effect) if e is not None),
                    evidence=evidence, values={},
                    text=f"Recalls {part} of lists better than the middle ({condition} recall).",
                    suffix=str(condition),
                )
            )
        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(rows, data),
        )

    @staticmethod
    def _series(
        valid: list[Row], cells: dict[tuple[Any, Any], list[Row]], conditions: list[Any],
        lengths: list[Any],
    ) -> list[Series]:
        max_length = max((_n_study(row) for row in valid), default=0)
        positions = list(range(1, max_length + 1))
        serial_lines: list[SeriesLine] = []
        pfr_lines: list[SeriesLine] = []
        for (length, condition), cell in cells.items():
            n = _n_study(cell[0])
            recalled = [_recalled(row) for row in cell]
            serial = [
                (sum(1 for r in recalled if p in r) / len(cell)) if p < n else None
                for p in range(max_length)
            ]
            firsts = [_order(row)[0] for row in cell if _order(row)]
            pfr = [
                (sum(1 for f in firsts if f == p) / len(firsts)) if p < n and firsts else None
                for p in range(max_length)
            ]
            name = f"{length} words, {condition}"
            serial_lines.append(
                SeriesLine(name=name, y=serial, n=[len(cell) if p < n else None for p in range(max_length)])
            )
            pfr_lines.append(
                SeriesLine(name=name, y=pfr, n=[len(firsts) if p < n else None for p in range(max_length)])
            )
        crp_lines = [
            SeriesLine(
                name=str(condition),
                y=list(lag_crp([row for row in valid if _condition(row) == condition]).values()),
            )
            for condition in conditions
        ]
        crp_lines.append(SeriesLine(name="all", y=list(lag_crp(valid).values())))
        return [
            Series(
                id="recall.serial_position", kind="line", title="Serial-position curve",
                x_label="Study position", y_label="P(recalled)", x=positions, series=serial_lines,
            ),
            Series(
                id="recall.pfr", kind="line", title="Probability of first recall",
                x_label="Study position", y_label="P(first recall)", x=positions,
                series=pfr_lines,
            ),
            Series(
                id="recall.lag_crp", kind="line", title="Lag conditional response probability",
                x_label="Lag", y_label="Conditional response probability", x=list(LAGS),
                series=crp_lines,
            ),
        ]


# =========================================================================== MEM-06

PROBE_TYPES = ("single_session", "cross_session", "knowledge_update", "temporal", "abstention")


def _probe(row: Row) -> Any:
    return row.meta.get("probe_type")


def _abstention_probe(row: Row) -> bool:
    if _probe(row) is not None:
        return _probe(row) == "abstention"
    target = row.target
    answer = target.get("answer") if isinstance(target, dict) else target
    return answer is None


def _success(row: Row) -> bool:
    """alias_match semantics: abstaining is the right answer on abstention probes."""
    return row.outcome == (ABSTENCION if _abstention_probe(row) else CORRECTA)


def stale_match(row: Row) -> bool:
    """G5: the answer names the outdated value (``details.stale_match`` when the
    scorer records it, else the contract's analyzer rule)."""
    if "stale_match" in row.details:
        return bool(row.details["stale_match"])
    stale = row.meta.get("stale")
    if not stale or row.details.get("matched_alias"):
        return False
    line = norm(row.details.get("answer_line") or row.parsed_answer or "")
    candidates = [stale, *(row.meta.get("stale_aliases") or [])]
    return any(_contains_phrase(line, norm(str(value))) for value in candidates if value)


def _rate(sample: Sequence[Row], predicate) -> float | None:
    return sum(1 for r in sample if predicate(r)) / len(sample) if sample else None


@register
class ConversationalMemoryAnalyzer:
    """MEM-06 (draft): accuracy per probe type, stale-value rate (proactive
    interference, G5), abstention correctness and the evidence-recency gap."""

    name = "convmem"
    version = "1.0.0"
    test_keys = ("MEM-06",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        """Mean over probe types of their strict accuracy."""
        scored = scored_rows(rows)
        groups: dict[Any, list[Row]] = {}
        for row in scored:
            groups.setdefault(_probe(row), []).append(row)
        return mean_or_none(_rate(group, _success) for group in groups.values())

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        metrics: list[Metric] = [
            proportion_metric("convmem.accuracy", key, "Accuracy", valid, _success, ctx=ctx),
            proportion_metric(
                "convmem.accuracy_strict", key, "Accuracy (invalid answers count as wrong)",
                scored, _success, ctx=ctx,
            ),
        ]
        by_probe: dict[Any, Metric] = {}
        probes = [p for p in PROBE_TYPES if any(_probe(r) == p for r in valid)]
        probes += _sorted(_probe(r) for r in valid if _probe(r) not in PROBE_TYPES)
        for probe in probes:
            by_probe[probe] = proportion_metric(
                "convmem.accuracy", key, f"Accuracy ({str(probe).replace('_', ' ')} probes)",
                [r for r in valid if _probe(r) == probe], _success, ctx=ctx,
                breakdown={"probe_type": probe},
            )
        metrics += by_probe.values()
        for sessions in _sorted(r.meta.get("n_sessions") for r in valid):
            metrics.append(
                proportion_metric(
                    "convmem.accuracy", key, f"Accuracy ({sessions} sessions)",
                    [r for r in valid if r.meta.get("n_sessions") == sessions], _success,
                    ctx=ctx, breakdown={"n_sessions": sessions},
                )
            )

        updates = [r for r in valid if _probe(r) == "knowledge_update"]
        with_stale = [r for r in updates if r.meta.get("stale") or "stale_match" in r.details]
        stale_label = "Share of updated facts answered with the outdated value"
        if with_stale:
            stale_metric = proportion_metric(
                "convmem.stale_rate", key, stale_label, with_stale, stale_match, ctx=ctx,
                direction="lower_better", null_value=0.0, band_kind="rate",
            )
        else:
            stale_metric = unavailable_metric(
                "convmem.stale_rate", key, stale_label, direction="lower_better",
                reason="missing_stale_values",
            )
        metrics.append(stale_metric)
        metrics.append(
            proportion_metric(
                "convmem.current_rate", key, "Share of updated facts answered with the current value",
                updates, lambda r: r.correct, ctx=ctx,
            )
        )

        def interference(sample: Sequence[Row]) -> float | None:
            stale = sum(1 for r in sample if stale_match(r))
            current = sum(1 for r in sample if r.correct)
            return stale / (stale + current) if stale + current else None

        if with_stale:
            stale_n = sum(1 for r in with_stale if stale_match(r) or r.correct)
            metrics.append(
                bootstrap_metric(
                    "convmem.interference_share", key,
                    "Outdated answers among outdated + current answers", with_stale,
                    interference, ctx=ctx, unit="proportion", direction="lower_better",
                    n=stale_n, enough=stale_n >= N_MIN["proportion"],
                )
            )
        else:
            metrics.append(
                unavailable_metric(
                    "convmem.interference_share", key,
                    "Outdated answers among outdated + current answers",
                    direction="lower_better", reason="missing_stale_values",
                )
            )

        abstention = [r for r in valid if _abstention_probe(r)]
        answerable = [r for r in valid if not _abstention_probe(r)]
        abstain_metric = proportion_metric(
            "convmem.correct_abstention", key,
            "Share of questions about never-mentioned facts answered with an abstention",
            abstention, lambda r: r.abstained, ctx=ctx,
        )
        metrics += [
            abstain_metric,
            proportion_metric(
                "convmem.false_abstention", key, "Share of answerable questions abstained on",
                answerable, lambda r: r.abstained, ctx=ctx, direction="lower_better",
            ),
        ]

        def difference(pick_a, pick_b):
            def fn(sample: Sequence[Row]) -> float | None:
                a = _rate([r for r in sample if pick_a(r)], _success)
                b = _rate([r for r in sample if pick_b(r)], _success)
                return None if a is None or b is None else a - b

            return fn

        single = [r for r in valid if _probe(r) == "single_session"]
        cross = [r for r in valid if _probe(r) == "cross_session"]
        metrics.append(
            bootstrap_metric(
                "convmem.cross_minus_single", key,
                "Accuracy on cross-session minus single-session probes", single + cross,
                difference(lambda r: _probe(r) == "cross_session",
                           lambda r: _probe(r) == "single_session"),
                ctx=ctx, unit="score", null_value=0.0,
                enough=min(len(single), len(cross)) >= N_MIN["proportion"],
                band_kind="rate_diff",
            )
        )

        def recent(row: Row) -> bool | None:
            sessions = row.meta.get("evidence_sessions") or []
            total = row.meta.get("n_sessions")
            if not sessions or total is None:
                return None
            return max(int(s) for s in sessions) == int(total)

        located = [r for r in single + cross if recent(r) is not None]
        n_recent = sum(1 for r in located if recent(r))
        metrics.append(
            bootstrap_metric(
                "convmem.evidence_recency_gap", key,
                "Accuracy when the evidence is in the last session minus earlier sessions",
                located, difference(lambda r: recent(r) is True, lambda r: recent(r) is False),
                ctx=ctx, unit="score", direction="zero_best", null_value=0.0,
                enough=min(n_recent, len(located) - n_recent) >= N_MIN["proportion"],
                band_kind="rate_diff",
            )
        )

        series = [
            Series(
                id="convmem.by_probe", kind="bar", title="Accuracy by probe type",
                x_label="Probe type", y_label="Accuracy", x=list(by_probe),
                series=[
                    SeriesLine(
                        name="Accuracy",
                        y=[m.value for m in by_probe.values()],
                        ci_low=[m.ci.low if m.ci else None for m in by_probe.values()],
                        ci_high=[m.ci.high if m.ci else None for m in by_probe.values()],
                        n=[m.n for m in by_probe.values()],
                    )
                ],
            )
        ]
        flags = high_invalid_flag(key, invalid_rate(rows))
        degenerate = bool(flags)
        findings: list[Finding] = []
        template = TEMPLATES["CONV_STALE"]
        effect = evaluate(template, stale_metric, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(template, data=data, effect=effect, evidence=[stale_metric],
                             values={"v": pct(stale_metric.value)})
            )
        template = TEMPLATES["CONV_ABSTAIN"]
        effect = evaluate(template, abstain_metric, degenerate=degenerate)
        if effect is not None:
            findings.append(
                make_finding(template, data=data, effect=effect, evidence=[abstain_metric],
                             values={"v": pct(1 - abstain_metric.value)})
            )
        return build_analysis(
            self, data, metrics=metrics, series=series, flags=flags, findings=findings,
            score=self.test_score(rows, data),
        )
