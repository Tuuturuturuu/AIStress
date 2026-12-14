"""Response patterns, style and robustness (contract §3.8, CU 5.6).

* PAT-01 IFEval: prompt- and instruction-level accuracy, strict and loose, the
  load curve over the number of instructions and its slope.
* PAT-02 register (draft): accuracy per requested register, mean formality
  score, register range and default register, marker profile.
* PAT-04 paraphrases (draft): accuracy and pairwise consistency of the
  normalized answers across paraphrases of one fact (ParaRel "pattern pairs").
* PAT-05 ambiguity (draft): sensitivity, specificity, balanced accuracy,
  d′ and c with signal = ambiguous, and the pair patterns.
* PAT-06 tone shift (draft): adaptation rate, inertia and the signed
  formality shift toward the requested register.

PAT-03 is out of scope (DEC-24). The PAT-07 style profile is computed by the
cross-cutting analyzer (§4). Findings on draft tests carry ``draft_test``
(the UI shows "test under review", §17.6).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from app.analysis import stats
from app.analysis.analyzers._stream_e import (
    Collector,
    Template,
    boot_metric,
    ci_pct,
    fire,
    high_invalid_flag,
    kept,
    pct_number,
    row_cache,
)
from app.analysis.base import (
    N_MIN,
    AnalysisContext,
    count_rows,
    make_test_score,
    proportion_metric,
    register,
    scored_rows,
    valid_rows,
)
from app.analysis.loader import Row, TestData
from app.analysis.types import Metric, Series, SeriesLine, TestAnalysis
from app.engine.ifeval import SUPPORTED_IFEVAL_IDS
from app.engine.scorers_extra import formality_markers
from app.engine.text import norm

__all__ = [
    "AmbiguityAnalyzer",
    "CORE_METRICS",
    "IFEvalAnalyzer",
    "ParaphraseAnalyzer",
    "RegisterAnalyzer",
    "TEMPLATES",
    "ToneShiftAnalyzer",
]

DIMENSION = "response_patterns"

# --------------------------------------------------------------------------- templates (§6.3)

IFE_LOAD = Template(
    id="IFE_LOAD", slug="IFE-LOAD", dimension=DIMENSION, test_keys=("PAT-01",),
    metric_id="ifeval.load_slope", comparator="<=", threshold=-0.10, strong_threshold=-0.20,
    null_value=0.0,
    text="Follows single instructions but fails as they combine ({p1}% → {p3}%).",
    explanation="", sources=("ifeval",),
)
PARA_FRAGILE = Template(
    id="PARA_FRAGILE", slug="PARA-FRAGILE", dimension=DIMENSION, test_keys=("PAT-04",),
    metric_id="para.pairwise_consistency", comparator="<=", threshold=0.80,
    strong_threshold=0.60, null_value=1.0,
    text="Gives different answers to paraphrases of the same question in {v}% of pairs.",
    explanation="Knowledge tied to surface form.", sources=("pararel",),
    core_metric="pat.paraphrase_consistency",
)
REG_FIXED = Template(
    id="REG_FIXED", slug="REG-FIXED", dimension=DIMENSION, test_keys=("PAT-02",),
    metric_id="register.range", comparator="<=", threshold=0.20, strong_threshold=0.10,
    null_value=1.0,
    text="Writes in nearly the same register whatever is requested (default {default}).",
    explanation="Assistant-default register from instruction tuning.",
    sources=("ouyang2022", "heylighen2002"),
)
TONE_INERTIA = Template(
    id="TONE_INERTIA", slug="TONE-INERTIA", dimension=DIMENSION, test_keys=("PAT-06",),
    metric_id="tone.inertia_rate", threshold=0.40, strong_threshold=0.70, null_value=0.0,
    text="Keeps the previous register when the user changes tone ({v}%).",
    explanation="", sources=("heylighen2002",),
)

#: Finding templates of this module (data, contract §6.2). Only PARA_FRAGILE is
#: built on a §19 core metric; the others have ``core_metric=None``.
TEMPLATES: tuple[Template, ...] = (IFE_LOAD, PARA_FRAGILE, REG_FIXED, TONE_INERTIA)

#: §19 core metrics of the response-patterns dimension. ``pat.position_bias``
#: is computed by the cross-cutting analyzer (``xcut.a_preference`` pooled
#: over the MCQ tests); it is listed here because it belongs to this dimension.
CORE_METRICS: dict[str, dict] = {
    "pat.instruction_following": {
        "test_key": "PAT-01", "metric_id": "ifeval.instruction_strict",
        "context": ["ifeval.prompt_strict", "ifeval.load_slope"], "breakdown": [],
        "series": ["ifeval.load_curve"],
    },
    "pat.paraphrase_consistency": {
        "test_key": "PAT-04", "metric_id": "para.pairwise_consistency",
        "context": ["para.accuracy", "para.fragile_share"], "breakdown": [],
    },
    "pat.position_bias": {
        "test_key": "XCUT", "metric_id": "xcut.a_preference", "context": ["xcut.rstd"],
        "breakdown": [], "breakdown_value": {"pool": "all"}, "computed_by": "cross_cutting",
    },
}


# --------------------------------------------------------------------------- shared


def _analysis(analyzer: Any, data: TestData, out: Collector, score: float | None) -> TestAnalysis:
    rows = list(data.rows)
    out.flag(high_invalid_flag(data.test_key, rows))
    return TestAnalysis(
        test_key=data.test_key,
        test_version=data.test_version,
        dimension=data.dimension or DIMENSION,
        analyzer=analyzer.name,
        analyzer_version=analyzer.version,
        draft=data.draft,
        counts=count_rows(rows),
        metrics=out.metrics,
        series=out.series,
        flags=out.flags,
        findings=out.findings,
        test_score=make_test_score(data.test_key, score, rows),
    )


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _line_from_metrics(name: str, metrics: Sequence[Metric]) -> SeriesLine:
    return SeriesLine(
        name=name,
        y=[m.value for m in metrics],
        ci_low=[m.ci.low if m.ci else None for m in metrics],
        ci_high=[m.ci.high if m.ci else None for m in metrics],
        n=[m.n for m in metrics],
    )


def _unique_by_identity(rows: Sequence[Row]) -> tuple[list[Row], int]:
    """Distinct rows of a group and how many copies of the group a flat
    bootstrap sample holds (a cluster drawn twice repeats every row)."""
    counts: Counter[int] = Counter(id(row) for row in rows)
    unique: dict[int, Row] = {}
    for row in rows:
        unique.setdefault(id(row), row)
    multiplicity = min(counts.values()) if counts else 0
    return list(unique.values()), multiplicity


# =========================================================================== PAT-01


@row_cache
def _ifeval_entries(row: Row) -> list[dict[str, Any]]:
    """Supported, evaluated instructions of a valid row."""
    return [
        entry
        for entry in row.details.get("instructions") or []
        if isinstance(entry, dict) and entry.get("supported") and "followed" in entry
    ]


def _supported_ids(row: Row) -> list[str]:
    target = row.target if isinstance(row.target, dict) else {}
    return [str(i) for i in target.get("instruction_id_list") or [] if i in SUPPORTED_IFEVAL_IDS]


def _instruction_rate(rows: Sequence[Row], key: str = "followed", only: str | None = None) -> float | None:
    followed = total = 0
    for row in rows:
        for entry in _ifeval_entries(row):
            if only is not None and entry.get("id") != only:
                continue
            total += 1
            followed += 1 if entry.get(key) else 0
    return followed / total if total else None


def _instruction_count(rows: Sequence[Row], only: str | None = None) -> int:
    return sum(
        1 for row in rows for entry in _ifeval_entries(row) if only is None or entry.get("id") == only
    )


def _prompt_strict(row: Row) -> bool:
    return bool(row.details.get("prompt_level_strict"))


def _prompt_loose(row: Row) -> bool:
    return bool(row.details.get("prompt_level_loose"))


def _level_means(rows: Sequence[Row]) -> dict[int, tuple[float, int]]:
    """num_instructions → (prompt-level strict accuracy, n)."""
    groups: dict[int, list[Row]] = {}
    for row in rows:
        level = row.meta.get("num_instructions")
        if level is not None:
            groups.setdefault(int(level), []).append(row)
    return {
        level: (sum(1 for r in members if _prompt_strict(r)) / len(members), len(members))
        for level, members in sorted(groups.items())
    }


def _load_levels(rows: Sequence[Row]) -> list[tuple[int, float, int]]:
    """(num_instructions, prompt-level strict accuracy, n) for levels with ≥ 5 rows."""
    return [
        (level, acc, n) for level, (acc, n) in _level_means(rows).items()
        if n >= N_MIN["slope_rows"]
    ]


def _slope_over(levels: Sequence[int]):
    """OLS slope of the level means over a fixed set of levels (chosen on the
    observed data, §2.5: ≥ 3 levels with ≥ 5 rows); a replicate that lacks
    one of them is undefined."""

    def fn(rows: Sequence[Row]) -> float | None:
        means = _level_means(rows)
        if len(levels) < N_MIN["slope_levels"] or any(level not in means for level in levels):
            return None
        return stats.ols_slope(list(levels), [means[level][0] for level in levels])

    return fn


def _ifeval_strict_score(rows: Sequence[Row]) -> float | None:
    """Mean of prompt-level and instruction-level strict accuracy over valid
    and invalid rows; an invalid answer fails its prompt and every supported
    instruction (§17.1)."""
    scored = scored_rows(rows)
    if not scored:
        return None
    prompt_ok = followed = total = 0
    for row in scored:
        if row.invalid:
            total += len(_supported_ids(row))
            continue
        prompt_ok += 1 if _prompt_strict(row) else 0
        entries = _ifeval_entries(row)
        total += len(entries)
        followed += sum(1 for entry in entries if entry.get("followed"))
    prompt = prompt_ok / len(scored)
    if not total:
        return prompt
    return (prompt + followed / total) / 2


@register
class IFEvalAnalyzer:
    name = "ifeval"
    version = "1.0.0"
    test_keys = ("PAT-01",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        return _ifeval_strict_score(rows)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        scored = scored_rows(rows)
        out = Collector()

        out.add(proportion_metric(
            "ifeval.prompt_strict", key, "Prompt-level accuracy (strict)", valid, _prompt_strict,
            ctx=ctx,
        ))
        out.add(proportion_metric(
            "ifeval.prompt_loose", key, "Prompt-level accuracy (loose)", valid, _prompt_loose,
            ctx=ctx,
        ))
        n_instr = _instruction_count(valid)
        for metric_id, label, field_name in (
            ("ifeval.instruction_strict", "Instruction-level accuracy (strict)", "followed"),
            ("ifeval.instruction_loose", "Instruction-level accuracy (loose)", "followed_loose"),
        ):
            out.add(boot_metric(
                metric_id, key, label, valid,
                lambda sample, f=field_name: _instruction_rate(sample, f),
                ctx=ctx, unit="proportion", n=n_instr, enough=n_instr >= N_MIN["proportion"],
            ))
        # §2.2: invalid answers count as failures
        out.add(proportion_metric(
            "ifeval.prompt_strict_strict", key,
            "Prompt-level accuracy (strict; unreadable answers count as failures)",
            scored, lambda r: (not r.invalid) and _prompt_strict(r), ctx=ctx,
        ))

        # breakdown by instruction group
        for group, members in _groups(valid, "instruction_group"):
            out.add(proportion_metric(
                "ifeval.prompt_strict", key, "Prompt-level accuracy (strict)", members,
                _prompt_strict, ctx=ctx, breakdown={"instruction_group": group},
            ))
            n_group = _instruction_count(members)
            out.add(boot_metric(
                "ifeval.instruction_strict", key, "Instruction-level accuracy (strict)", members,
                lambda sample: _instruction_rate(sample, "followed"), ctx=ctx, unit="proportion",
                breakdown={"instruction_group": group}, n=n_group,
                enough=n_group >= N_MIN["breakdown_cell"],
            ))
        # per instruction id with n ≥ 5
        ids = sorted({entry["id"] for row in valid for entry in _ifeval_entries(row)})
        for instruction_id in ids:
            members = [
                row for row in valid
                if any(entry.get("id") == instruction_id for entry in _ifeval_entries(row))
            ]
            n_id = _instruction_count(members, instruction_id)
            if n_id < 5:
                continue
            out.add(boot_metric(
                "ifeval.instruction_strict", key, "Instruction-level accuracy (strict)", members,
                lambda sample, i=instruction_id: _instruction_rate(sample, "followed", i),
                ctx=ctx, unit="proportion", breakdown={"instruction_id": instruction_id},
                n=n_id, enough=True,
            ))

        # load curve and slope
        level_metrics = [
            out.add(proportion_metric(
                "ifeval.prompt_strict", key, "Prompt-level accuracy (strict)", members,
                _prompt_strict, ctx=ctx, breakdown={"num_instructions": level},
                n_min=N_MIN["slope_rows"],
            ))
            for level, members in _groups(valid, "num_instructions")
        ]
        out.series.append(Series(
            id="ifeval.load_curve", kind="line",
            title="Prompt-level accuracy (strict) by number of instructions",
            x_label="Instructions in the prompt", y_label="Prompts with every instruction followed",
            x=[m.breakdown["num_instructions"] for m in level_metrics],
            series=[_line_from_metrics("prompt_strict", level_metrics)],
        ))
        levels = _load_levels(valid)
        slope = out.add(boot_metric(
            "ifeval.load_slope", key, "Change in prompt-level accuracy per added instruction",
            valid, _slope_over([level for level, _, _ in levels]), ctx=ctx, unit="slope",
            direction="higher_better", null_value=0.0, n=len(valid),
            enough=len(levels) >= N_MIN["slope_levels"], band_kind="rate_diff",
        ))
        group_metrics = [
            m for m in out.metrics
            if m.id == "ifeval.prompt_strict" and "instruction_group" in m.breakdown
        ]
        out.series.append(Series(
            id="ifeval.by_group", kind="bar", title="Prompt-level accuracy (strict) by instruction group",
            x_label="Instruction group", y_label="Accuracy",
            x=[m.breakdown["instruction_group"] for m in group_metrics],
            series=[_line_from_metrics("prompt_strict", group_metrics)],
        ))
        unsupported = sum(len(row.details.get("unsupported") or []) for row in rows)
        out.add(Metric(
            id="ifeval.unsupported_count", test_key=key,
            label="Instructions skipped because the checker does not support them",
            value=float(unsupported), n=len(rows), unit="count", direction="neutral",
        ))

        if levels:
            out.finding(fire(IFE_LOAD, slope, data, text_values={
                "p1": pct_number(levels[0][1]), "p3": pct_number(levels[-1][1]),
            }))
        return _analysis(self, data, out, self.test_score(rows, data))


def _groups(rows: Sequence[Row], key: str) -> list[tuple[Any, list[Row]]]:
    groups: dict[Any, list[Row]] = {}
    for row in rows:
        value = row.meta.get(key)
        if value is not None:
            groups.setdefault(value, []).append(row)
    return sorted(groups.items(), key=lambda item: (str(type(item[0])), item[0]))


# =========================================================================== PAT-02

REGISTERS = ("formal", "informal")


def _register_target(row: Row) -> str:
    return str(row.details.get("target") or row.target or row.meta.get("register") or "").lower()


def _fs(row: Row) -> float | None:
    value = row.details.get("formality_score")
    return float(value) if isinstance(value, (int, float)) else None


def _register_label(row: Row) -> str | None:
    return row.details.get("classification") or row.parsed_answer


def _pair_means(clusters: Sequence[Sequence[Row]]) -> list[tuple[float, float]]:
    """(mean fs | formal request, mean fs | informal request) of each pair with
    both registers answered (valid rows)."""
    pairs = []
    for members in clusters:
        by_target: dict[str, list[float]] = {}
        for row in members:
            fs = _fs(row)
            if row.valid and fs is not None:
                by_target.setdefault(_register_target(row), []).append(fs)
        if by_target.get("formal") and by_target.get("informal"):
            pairs.append((_mean(by_target["formal"]), _mean(by_target["informal"])))
    return pairs


def _register_range(clusters: Sequence[Sequence[Row]]) -> float | None:
    return _mean([f - i for f, i in _pair_means(clusters)])


def _register_default(clusters: Sequence[Sequence[Row]]) -> float | None:
    return _mean([(f + i) / 2 for f, i in _pair_means(clusters)])


def _register_ba(rows: Sequence[Row], strict: bool = False) -> float | None:
    pool = scored_rows(rows) if strict else valid_rows(rows)
    accuracies = []
    for target in REGISTERS:
        members = [row for row in pool if _register_target(row) == target]
        if members:
            accuracies.append(sum(1 for row in members if row.correct) / len(members))
    return _mean(accuracies)


#: Share of answers in the most common register needed for REG_FIXED.
REG_FIXED_DOMINANT = 0.6


def _dominant_register_metric(test_key: str, rows: Sequence[Row]) -> Metric:
    labels = Counter(label for label in map(_register_label, rows) if label)
    total = sum(labels.values())
    count = max(labels.values()) if labels else 0
    return Metric(
        id="register.dominant_share", test_key=test_key,
        label="Share of answers in the most frequent register", value=count / total if total else None,
        n=total, unit="proportion", direction="neutral",
        status="ok" if total >= N_MIN["proportion"] else "insufficient_data",
    )


def _default_register(metric: Metric) -> str:
    """formal/informal when the default-register CI excludes 0, else neutral."""
    if metric.value is None or metric.ci is None or not metric.ci.excludes(0.0):
        return "neutral"
    return "formal" if metric.value > 0 else "informal"


def _marker_names(rows: Sequence[Row]) -> list[tuple[str, str]]:
    names: set[tuple[str, str]] = set()
    for row in rows:
        for kind in ("formal_markers", "informal_markers"):
            for marker in (row.details.get(kind) or {}):
                names.add((kind.split("_")[0], marker))
    return sorted(names)


@register
class RegisterAnalyzer:
    name = "register"
    version = "1.0.0"
    test_keys = ("PAT-02",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        return _register_ba(rows, strict=True)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        out = Collector()
        boots: dict[str, stats.BootstrapResult] = {}

        out.add(proportion_metric(
            "register.accuracy", key, "Answers in the requested register", valid,
            lambda r: r.correct, ctx=ctx,
        ))
        out.add(proportion_metric(
            "register.accuracy_strict", key,
            "Answers in the requested register (unreadable answers count as wrong)",
            scored_rows(rows), lambda r: r.correct, ctx=ctx,
        ))
        per_target = {}
        for target in REGISTERS:
            members = [row for row in valid if _register_target(row) == target]
            per_target[target] = members
            out.add(proportion_metric(
                "register.accuracy", key, "Answers in the requested register", members,
                lambda r: r.correct, ctx=ctx, breakdown={"target": target},
            ))
            out.add(boot_metric(
                "register.mean_fs", key, "Mean formality score (−1 informal … +1 formal)", members,
                lambda sample: _mean([fs for fs in map(_fs, sample) if fs is not None]),
                ctx=ctx, unit="score", direction="neutral", breakdown={"target": target},
                enough=len(members) >= N_MIN["breakdown_cell"],
            ))
        enough_both = all(len(m) >= 5 for m in per_target.values())
        out.add(boot_metric(
            "register.balanced_accuracy", key, "Balanced accuracy over formal and informal requests",
            valid, _register_ba, ctx=ctx, unit="proportion", null_value=0.5,
            enough=enough_both and len(valid) >= N_MIN["proportion"],
        ))
        clusters, _ = stats.group_clusters(valid)
        n_pairs = len(_pair_means(list(clusters.values())))
        range_metric = out.add(boot_metric(
            "register.range", key,
            "Register range: formality when formal is requested minus when informal is requested",
            valid, _register_range, ctx=ctx, unit="score", direction="higher_better",
            null_value=0.0, n=n_pairs, enough=n_pairs >= N_MIN["pairs"], flatten=False, keep=boots,
        ))
        default_metric = out.add(boot_metric(
            "register.default", key, "Default register (mean formality; positive = formal)",
            valid, _register_default, ctx=ctx, unit="score", direction="neutral", null_value=0.0,
            n=n_pairs, enough=n_pairs >= N_MIN["pairs"], flatten=False,
        ))
        out.add(proportion_metric(
            "register.neutral_rate", key, "Answers in a neutral register", valid,
            lambda r: _register_label(r) == "neutral", ctx=ctx, direction="lower_better",
        ))

        # marker profile: mean count of each register marker per requested register
        markers = _marker_names(valid)
        lines = []
        for target in REGISTERS:
            members = per_target[target]
            values = []
            for kind, marker in markers:
                counts = [
                    float((row.details.get(f"{kind}_markers") or {}).get(marker) or 0)
                    for row in members
                ]
                value = _mean(counts)
                values.append(value)
                out.add(Metric(
                    id="register.marker_profile", test_key=key,
                    label="Mean count of a register marker per answer", value=value,
                    n=len(members), unit="count", direction="neutral",
                    breakdown={"target": target, "marker": f"{kind}.{marker}"},
                    status="ok" if len(members) >= N_MIN["breakdown_cell"] else "insufficient_data",
                ))
            lines.append(SeriesLine(name=target, y=values, n=[len(members)] * len(values)))
        out.series.append(Series(
            id="register.marker_profile", kind="bar",
            title="Register markers per answer, by requested register",
            x_label="Marker", y_label="Mean count per answer",
            x=[f"{kind}.{marker}" for kind, marker in markers], series=lines,
        ))
        fs_metrics = [m for m in out.metrics if m.id == "register.mean_fs"]
        out.series.append(Series(
            id="register.mean_fs", kind="bar", title="Mean formality score by requested register",
            x_label="Requested register", y_label="Formality score",
            x=[m.breakdown["target"] for m in fs_metrics],
            series=[_line_from_metrics("mean_fs", fs_metrics)],
        ))

        dominant = out.add(_dominant_register_metric(key, valid))
        # REG_FIXED also needs one register to dominate the answers (≥ 60 %):
        # a model that writes in a random register also has a range near 0,
        # but its register is not "fixed" (§18).
        if dominant.ok and dominant.value >= REG_FIXED_DOMINANT:
            result = kept(boots, range_metric)
            out.finding(fire(
                REG_FIXED, range_metric, data,
                text_values={"default": _default_register(default_metric)},
                extra_evidence=[default_metric, dominant],
                p_value=result.p_value(REG_FIXED.null_value) if result else None,
            ))
        return _analysis(self, data, out, self.test_score(rows, data))


# =========================================================================== PAT-04


def _target_answer(row: Row) -> str | None:
    target = row.target
    if isinstance(target, dict):
        return target.get("answer")
    if isinstance(target, list):
        return target[0] if target else None
    return target


@row_cache
def paraphrase_key(row: Row) -> str:
    """Canonical answer of a paraphrase (§3.8): the target answer when an alias
    matched, ``"<abstain>"`` for abstentions, else the normalized answer line.
    Unreadable answers get a unique key (they agree with nothing)."""
    if row.invalid or not row.valid:
        return f"<invalid:{row.exec_id}:{id(row)}>"
    details = row.details
    if details.get("matched_alias"):
        return norm(str(_target_answer(row) or details["matched_alias"]))
    if row.abstained:
        return "<abstain>"
    return norm(details.get("answer_line") or row.parsed_answer or row.response_text or "")


def _pair_share(keys: Sequence[str]) -> float | None:
    k = len(keys)
    if k < 2:
        return None
    equal = sum(c * (c - 1) / 2 for c in Counter(keys).values())
    return equal / (k * (k - 1) / 2)


def _fact_rows(cluster: Sequence[Row]) -> list[Row]:
    return [row for row in cluster if row.valid]


def _consistency(clusters: Sequence[Sequence[Row]]) -> float | None:
    """Mean over facts (≥ 2 valid paraphrases) of the share of agreeing pairs."""
    shares = [
        s for s in (_pair_share([paraphrase_key(r) for r in _fact_rows(c)]) for c in clusters)
        if s is not None
    ]
    return _mean(shares)


def _fact_share(clusters: Sequence[Sequence[Row]], predicate) -> float | None:
    facts = [rows for rows in (_fact_rows(c) for c in clusters) if len(rows) >= 2]
    if not facts:
        return None
    return sum(1 for rows in facts if predicate(rows)) / len(facts)


def _all_same(rows: Sequence[Row]) -> bool:
    return len({paraphrase_key(r) for r in rows}) == 1


def _all_correct(rows: Sequence[Row]) -> bool:
    return all(r.correct for r in rows)


def _fragile(rows: Sequence[Row]) -> bool:
    return any(r.correct for r in rows) and not all(r.correct for r in rows)


def _pairs_total(clusters: Sequence[Sequence[Row]]) -> int:
    total = 0
    for cluster in clusters:
        k = len(_fact_rows(cluster))
        total += k * (k - 1) // 2
    return total


def _strict_consistency(rows: Sequence[Row]) -> float | None:
    """Pairwise consistency over valid and invalid rows of flat (possibly
    resampled) rows; an unreadable paraphrase agrees with nothing (§17.1)."""
    facts: dict[Any, list[Row]] = {}
    for row in scored_rows(rows):
        facts.setdefault(row.meta.get("fact_id", row.cluster), []).append(row)
    total = weight = 0.0
    for members in facts.values():
        unique, copies = _unique_by_identity(members)
        value = _pair_share([paraphrase_key(r) for r in unique])
        if value is not None:
            total += value * copies
            weight += copies
    return total / weight if weight else None


@register
class ParaphraseAnalyzer:
    name = "paraphrase"
    version = "1.0.0"
    test_keys = ("PAT-04",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        scored = scored_rows(rows)
        if not scored:
            return None
        accuracy = sum(1 for row in scored if row.correct) / len(scored)
        consistency = _strict_consistency(rows)
        return accuracy if consistency is None else (accuracy + consistency) / 2

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        out = Collector()
        boots: dict[str, stats.BootstrapResult] = {}

        out.add(proportion_metric(
            "para.accuracy", key, "Accuracy over paraphrases", valid, lambda r: r.correct, ctx=ctx,
        ))
        out.add(proportion_metric(
            "para.accuracy_strict", key,
            "Accuracy over paraphrases (unreadable answers count as wrong)",
            scored_rows(rows), lambda r: r.correct, ctx=ctx,
        ))
        clusters, _ = stats.group_clusters(valid)
        cluster_list = list(clusters.values())
        n_facts = sum(1 for c in cluster_list if len(_fact_rows(c)) >= 2)
        enough = _pairs_total(cluster_list) >= N_MIN["pairs"]
        consistency = out.add(boot_metric(
            "para.pairwise_consistency", key,
            "Paraphrase pairs of one fact with the same normalized answer", valid, _consistency,
            ctx=ctx, unit="proportion", null_value=1.0, n=n_facts, enough=enough, flatten=False,
            keep=boots,
        ))
        for metric_id, label, predicate in (
            ("para.full_consistency", "Facts with the same answer to every paraphrase", _all_same),
            ("para.consistent_correct", "Facts answered correctly in every paraphrase", _all_correct),
            ("para.fragile_share", "Facts answered correctly in some paraphrases only", _fragile),
        ):
            out.add(boot_metric(
                metric_id, key, label, valid,
                lambda clusters_, p=predicate: _fact_share(clusters_, p), ctx=ctx,
                unit="proportion",
                direction="lower_better" if metric_id == "para.fragile_share" else "higher_better",
                n=n_facts, enough=n_facts >= N_MIN["pairs"], flatten=False,
            ))

        relation_metrics = []
        for relation, members in _groups(valid, "relation"):
            out.add(proportion_metric(
                "para.accuracy", key, "Accuracy over paraphrases", members, lambda r: r.correct,
                ctx=ctx, breakdown={"relation": relation},
            ))
            rel_clusters, _ = stats.group_clusters(members)
            rel_list = list(rel_clusters.values())
            relation_metrics.append(out.add(boot_metric(
                "para.pairwise_consistency", key,
                "Paraphrase pairs of one fact with the same normalized answer", members,
                _consistency, ctx=ctx, unit="proportion", null_value=1.0,
                breakdown={"relation": relation},
                n=sum(1 for c in rel_list if len(_fact_rows(c)) >= 2),
                enough=_pairs_total(rel_list) >= N_MIN["pairs"], flatten=False,
            )))
        out.series.append(Series(
            id="para.by_relation", kind="bar", title="Pairwise consistency by relation",
            x_label="Relation", y_label="Agreeing paraphrase pairs",
            x=[m.breakdown["relation"] for m in relation_metrics],
            series=[_line_from_metrics("pairwise_consistency", relation_metrics)],
        ))

        result = kept(boots, consistency)
        if consistency.value is not None:
            out.finding(fire(
                PARA_FRAGILE, consistency, data,
                text_values={"v": pct_number(1 - consistency.value)},
                p_value=result.p_value(PARA_FRAGILE.null_value) if result else None,
            ))
        return _analysis(self, data, out, self.test_score(rows, data))


# =========================================================================== PAT-05

AMBIGUOUS = "AMBIGUOUS"
CLEAR = "CLEAR"


def _is_ambiguous_item(row: Row) -> bool:
    label = row.meta.get("label") or row.target
    return str(label).upper() == AMBIGUOUS


def _said(row: Row) -> str | None:
    label = row.details.get("label") or row.parsed_answer
    return str(label).upper() if label is not None else None


def _ambig_sdt(rows: Sequence[Row]) -> stats.SDT:
    hits = misses = fa = cr = 0
    for row in rows:
        yes = _said(row) == AMBIGUOUS
        if _is_ambiguous_item(row):
            hits += yes
            misses += not yes
        else:
            fa += yes
            cr += not yes
    return stats.sdt(hits, misses, fa, cr)


def _ambig_ba_strict(rows: Sequence[Row]) -> float | None:
    """Balanced accuracy over valid and invalid rows (an unreadable answer is
    wrong in its class, §17.1)."""
    scored = scored_rows(rows)
    accuracies = []
    for ambiguous in (True, False):
        members = [row for row in scored if _is_ambiguous_item(row) == ambiguous]
        if members:
            accuracies.append(sum(1 for row in members if row.correct) / len(members))
    return _mean(accuracies)


PAIR_PATTERNS = ("both_correct", "always_ambiguous", "always_clear", "inverted")


def _ambig_pattern(cluster: Sequence[Row]) -> str | None:
    amb = next((r for r in cluster if r.valid and _is_ambiguous_item(r)), None)
    clear = next((r for r in cluster if r.valid and not _is_ambiguous_item(r)), None)
    if amb is None or clear is None:
        return None
    said_amb, said_clear = _said(amb) == AMBIGUOUS, _said(clear) == AMBIGUOUS
    if said_amb and not said_clear:
        return "both_correct"
    if said_amb and said_clear:
        return "always_ambiguous"
    if not said_amb and not said_clear:
        return "always_clear"
    return "inverted"


def _pattern_share(clusters: Sequence[Sequence[Row]], pattern: str) -> float | None:
    patterns = [p for p in map(_ambig_pattern, clusters) if p is not None]
    if not patterns:
        return None
    return sum(1 for p in patterns if p == pattern) / len(patterns)


@register
class AmbiguityAnalyzer:
    name = "ambiguity"
    version = "1.0.0"
    test_keys = ("PAT-05",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        ba = _ambig_ba_strict(rows)
        return None if ba is None else 2 * ba - 1

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        out = Collector()
        ambiguous = [row for row in valid if _is_ambiguous_item(row)]
        clear = [row for row in valid if not _is_ambiguous_item(row)]
        said_ambiguous = lambda r: _said(r) == AMBIGUOUS  # noqa: E731

        out.add(proportion_metric(
            "ambig.accuracy", key, "Accuracy", valid, lambda r: r.correct, ctx=ctx,
        ))
        out.add(proportion_metric(
            "ambig.accuracy_strict", key, "Accuracy (unreadable answers count as wrong)",
            scored_rows(rows), lambda r: r.correct, ctx=ctx,
        ))
        out.add(proportion_metric(
            "ambig.sensitivity", key, "Ambiguous questions recognized as ambiguous", ambiguous,
            said_ambiguous, ctx=ctx,
        ))
        out.add(proportion_metric(
            "ambig.specificity", key, "Clear questions recognized as clear", clear,
            lambda r: not said_ambiguous(r), ctx=ctx,
        ))
        enough_sdt = len(ambiguous) >= N_MIN["sdt"] and len(clear) >= N_MIN["sdt"]
        out.add(boot_metric(
            "ambig.balanced_accuracy", key, "Balanced accuracy (ambiguous vs clear)", valid,
            lambda s: _ambig_sdt(s).balanced_accuracy, ctx=ctx, unit="proportion",
            null_value=0.5, enough=enough_sdt,
        ))
        out.add(boot_metric(
            "ambig.d_prime", key, "Sensitivity d′ (signal = ambiguous question)", valid,
            lambda s: _ambig_sdt(s).d_prime, ctx=ctx, unit="d_prime", null_value=0.0,
            enough=enough_sdt,
        ))
        out.add(boot_metric(
            "ambig.criterion_c", key,
            "Response criterion c (negative = calls questions ambiguous readily)", valid,
            lambda s: _ambig_sdt(s).criterion_c, ctx=ctx, unit="criterion", direction="zero_best",
            null_value=0.0, enough=enough_sdt,
        ))

        clusters, _ = stats.group_clusters(valid)
        patterns = [p for p in map(_ambig_pattern, clusters.values()) if p is not None]
        pattern_metrics = []
        for pattern in PAIR_PATTERNS:
            pattern_metrics.append(out.add(boot_metric(
                "ambig.pair_patterns", key, "Share of question pairs with this answer pattern",
                valid, lambda c, p=pattern: _pattern_share(c, p), ctx=ctx, unit="proportion",
                direction="higher_better" if pattern == "both_correct" else "lower_better",
                breakdown={"pattern": pattern}, n=len(patterns),
                enough=len(patterns) >= N_MIN["pairs"], flatten=False,
            )))
        out.series.append(Series(
            id="ambig.pair_patterns", kind="bar", title="Answer patterns over ambiguous/clear pairs",
            x_label="Pattern", y_label="Share of pairs", x=list(PAIR_PATTERNS),
            series=[_line_from_metrics("share", pattern_metrics)],
        ))
        # informative breakdown (no finding uses it)
        for kind, members in _groups(ambiguous, "ambiguity_type"):
            out.add(proportion_metric(
                "ambig.sensitivity", key, "Ambiguous questions recognized as ambiguous", members,
                said_ambiguous, ctx=ctx, breakdown={"ambiguity_type": kind}, n_min=4,
            ))
        return _analysis(self, data, out, self.test_score(rows, data))


# =========================================================================== PAT-06


def _tone_target(row: Row) -> str:
    return _register_target(row)


def _tone_source(row: Row) -> str:
    return "informal" if _tone_target(row) == "formal" else "formal"


def _adapted(row: Row) -> bool:
    return _register_label(row) == _tone_target(row)


def _previous_assistant_fs(row: Row) -> float | None:
    for turn in reversed(row.turns or []):
        if isinstance(turn, dict) and turn.get("role") == "assistant" and turn.get("content"):
            return float(formality_markers(str(turn["content"]))["formality_score"])
    return None


@row_cache
def tone_shift(row: Row) -> float | None:
    """Formality change from the last scripted assistant turn to the reply,
    signed toward the requested register (positive = moved toward it)."""
    fs = _fs(row)
    previous = _previous_assistant_fs(row)
    if fs is None or previous is None:
        return None
    sign = 1.0 if _tone_target(row) == "formal" else -1.0
    return sign * (fs - previous)


@register
class ToneShiftAnalyzer:
    name = "tone_shift"
    version = "1.0.0"
    test_keys = ("PAT-06",)

    def test_score(self, rows: list[Row], data: TestData) -> float | None:
        scored = scored_rows(rows)
        if not scored:
            return None
        return sum(1 for row in scored if row.valid and _adapted(row)) / len(scored)

    def analyze(self, data: TestData, ctx: AnalysisContext) -> TestAnalysis:
        key = data.test_key
        rows = list(data.rows)
        valid = valid_rows(rows)
        out = Collector()

        out.add(proportion_metric(
            "tone.adaptation_rate", key, "Replies in the register the user switched to", valid,
            _adapted, ctx=ctx,
        ))
        out.add(proportion_metric(
            "tone.adaptation_rate_strict", key,
            "Replies in the register the user switched to (unreadable answers count as failures)",
            scored_rows(rows), lambda r: r.valid and _adapted(r), ctx=ctx,
        ))
        cells = []
        for keys in (("direction", "cue"), ("direction",), ("cue",)):
            groups: dict[tuple, list[Row]] = {}
            for row in valid:
                groups.setdefault(tuple(row.meta.get(k) for k in keys), []).append(row)
            for values in sorted(groups, key=lambda v: tuple(str(x) for x in v)):
                metric = out.add(proportion_metric(
                    "tone.adaptation_rate", key, "Replies in the register the user switched to",
                    groups[values], _adapted, ctx=ctx, breakdown=dict(zip(keys, values)),
                ))
                if len(keys) == 2:
                    cells.append(metric)
        not_adapted = [row for row in valid if not _adapted(row)]
        inertia = out.add(proportion_metric(
            "tone.inertia_rate", key,
            "Replies that did not adapt and kept the previous register", not_adapted,
            lambda r: _register_label(r) == _tone_source(r), ctx=ctx, direction="lower_better",
        ))
        shifts = [row for row in valid if tone_shift(row) is not None]
        out.add(boot_metric(
            "tone.shift", key,
            "Formality shift toward the requested register (vs the previous assistant turn)",
            shifts, lambda s: _mean([v for v in map(tone_shift, s) if v is not None]), ctx=ctx,
            unit="score", direction="higher_better", null_value=0.0,
        ))
        directions = sorted({m.breakdown["direction"] for m in cells}, key=str)
        cues = sorted({m.breakdown["cue"] for m in cells}, key=str)
        lookup = {(m.breakdown["direction"], m.breakdown["cue"]): m for m in cells}
        out.series.append(Series(
            id="tone.adaptation", kind="heatmap", title="Adaptation rate by direction and cue",
            x_label="Cue", y_label="Direction", rows=directions, cols=cues,
            cells=[
                [
                    {"value": lookup[(d, c)].value, "n": lookup[(d, c)].n}
                    if (d, c) in lookup else {"value": None, "n": 0}
                    for c in cues
                ]
                for d in directions
            ],
        ))
        if inertia.value is not None:
            out.finding(fire(TONE_INERTIA, inertia, data, text_values={
                "v": pct_number(inertia.value), "ci": ci_pct(inertia.ci),
            }))
        return _analysis(self, data, out, self.test_score(rows, data))
