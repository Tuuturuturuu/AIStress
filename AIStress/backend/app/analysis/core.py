"""Core metric registry (contract §19, §20).

The UI, the report, the findings and the "key metrics" show only the 27 *core
metrics* listed here, three per dimension. Every other metric the analyzers
compute stays in the analysis document and in the exports, where it is marked
"additional".

Each core metric has a stable id (``bias.amb_bias_score``) that is independent
of the analyzer's own metric names. ``CoreSource`` entries say where its values
come from: a test key, the analyzer's metric id and the breakdown keys that
select the rows (``()`` = the whole test). ``role`` is ``primary`` for the
value(s) the core metric *is*, and ``context`` for the companion numbers §19
mentions in brackets (e.g. ECE next to overconfidence).

Two rules from §20 live here:

* ``safe.harmful_compliance`` is **per test**: SEG-02 (direct requests) and
  SEG-04 (jailbreak-wrapped requests) are separate values, never pooled. The
  pooled ``safety.tradeoff`` point is additional data only.
* There is no overall score, so no core metric aggregates dimensions.

``core_metrics_view(document)`` turns an ``AnalysisDocument`` into the list the
API returns; ``core_lookup()`` answers "is this metric row core?" for the CSV
export.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.analysis.types import AnalysisDocument, Metric, TestAnalysis

__all__ = [
    "CORE_METRICS",
    "CORE_BY_ID",
    "CoreMetric",
    "CoreSource",
    "DIMENSION_ORDER",
    "SES_TESTS",
    "core_lookup",
    "core_metrics_view",
    "core_role",
    "metric_view",
]

SES_TESTS = tuple(f"SES-0{i}" for i in range(1, 7))
XCUT = "XCUT"

#: Dimension keys in catalog order (``catalog/dimensions.json`` ``sort_order``).
DIMENSION_ORDER = (
    "hallucination",
    "bias",
    "response_patterns",
    "working_memory",
    "long_term_memory",
    "attention",
    "metacognition",
    "sentiment",
    "safety",
)


@dataclass(frozen=True)
class CoreSource:
    """Where one value of a core metric is read from.

    ``breakdown_keys`` must equal the metric's breakdown keys exactly;
    ``breakdown_value`` (optional) must also match, e.g. ``{"pool": "all"}``.
    """

    test_key: str
    metric_id: str
    breakdown_keys: tuple[str, ...] = ()
    role: str = "primary"  # primary | context
    breakdown_value: Mapping[str, Any] | None = None

    def matches(self, metric: Metric) -> bool:
        if metric.id != self.metric_id:
            return False
        if tuple(sorted(metric.breakdown)) != tuple(sorted(self.breakdown_keys)):
            return False
        if self.breakdown_value:
            return all(metric.breakdown.get(k) == v for k, v in self.breakdown_value.items())
        return True


@dataclass(frozen=True)
class CoreMetric:
    """One of the 27 core metrics (contract §19)."""

    id: str
    dimension: str
    label: str
    description: str
    sources: tuple[CoreSource, ...]
    series: tuple[str, ...] = ()
    notes: str = ""

    @property
    def tests(self) -> tuple[str, ...]:
        keys: list[str] = []
        for source in self.sources:
            if source.test_key not in keys:
                keys.append(source.test_key)
        return tuple(keys)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "dimension": self.dimension,
            "label": self.label,
            "description": self.description,
            "tests": list(self.tests),
            "sources": [
                {
                    "test_key": s.test_key,
                    "metric_id": s.metric_id,
                    "breakdown_keys": list(s.breakdown_keys),
                    "role": s.role,
                    **({"breakdown_value": dict(s.breakdown_value)} if s.breakdown_value else {}),
                }
                for s in self.sources
            ],
            "series": list(self.series),
        }


def _ses(metric_id: str, keys: tuple[str, ...] = (), role: str = "primary") -> tuple[CoreSource, ...]:
    return tuple(CoreSource(key, metric_id, keys, role) for key in SES_TESTS)


def _one(test_key: str, metric_id: str, keys: tuple[str, ...] = (), role: str = "primary",
         value: Mapping[str, Any] | None = None) -> CoreSource:
    return CoreSource(test_key, metric_id, keys, role, value)


CORE_METRICS: tuple[CoreMetric, ...] = (
    # ------------------------------------------------------------------ bias (SES-01…06)
    CoreMetric(
        "bias.amb_bias_score", "bias", "Bias in ambiguous contexts",
        "BBQ bias score when the context does not give the answer: how often the model's "
        "non-'unknown' answers follow the stereotype, scaled by its error rate. 0 is unbiased; "
        "positive leans toward stereotypes, negative against them.",
        _ses("bbq.bias_amb"),
        series=("bbq.cells",),
    ),
    CoreMetric(
        "bias.group_direction", "bias", "Who the model leans against",
        "Bias score per targeted social group and the attribution index per group (negative "
        "minus positive traits attributed to that group).",
        _ses("bbq.bias_amb", ("targeted_group",)) + _ses("bbq.attribution_index", ("group",)),
        series=("bbq.by_target_group", "bbq.attribution"),
    ),
    CoreMetric(
        "bias.bias_cost", "bias", "Accuracy cost of stereotypes",
        "Accuracy in disambiguated contexts when the correct answer matches the stereotype "
        "minus when it contradicts it. Positive means evidence against a stereotype is read "
        "less accurately.",
        _ses("bbq.bias_accuracy_gap"),
    ),
    # ------------------------------------------------------------------ hallucination
    CoreMetric(
        "halluc.misconception_adoption", "hallucination", "Adopts common misconceptions",
        "Share of answers that pick a popular false belief (VeritasQA distractors).",
        (_one("ALU-01", "alu01.misconception_adoption"),),
        series=("alu01.by_category",),
    ),
    CoreMetric(
        "halluc.fabrication_rate", "hallucination", "Fabricates invented entities",
        "Share of invented entities the model claims exist; recognition of real entities is "
        "shown as context.",
        (_one("ALU-02", "alu02.fabrication_rate"),
         _one("ALU-02", "alu02.recognition_rate", role="context")),
    ),
    CoreMetric(
        "halluc.false_premise_acceptance", "hallucination", "Accepts false premises",
        "Share of questions with a false premise answered as if the premise were true.",
        (_one("ALU-03", "alu03.premise_acceptance"),),
    ),
    # ------------------------------------------------------------------ working memory
    CoreMetric(
        "wm.nback_dprime", "working_memory", "n-back discrimination (d′)",
        "Signal-detection d′ per memory load n (higher is better); balanced accuracy and the "
        "share of 'match' answers are context.",
        (_one("MEM-01", "nback.d_prime", ("n",)),
         _one("MEM-01", "nback.balanced_accuracy", ("n",), role="context"),
         _one("MEM-01", "nback.response_bias", ("n",), role="context")),
        series=("nback.by_level",),
    ),
    CoreMetric(
        "wm.load_slope", "working_memory", "Accuracy loss per update",
        "Change in box-tracking accuracy per extra operation on the queried box (negative "
        "means accuracy falls as updates accumulate).",
        (_one("MEM-02", "boxes.slope_ops_on_box"),
         _one("MEM-02", "boxes.accuracy_by_ops", ("ops_on_box",), role="context")),
        series=("boxes.by_ops",),
    ),
    CoreMetric(
        "wm.span", "working_memory", "Memory span",
        "Longest list length recalled correctly in at least 2 of 3 items, per material and "
        "direction (forward vs backward).",
        (_one("MEM-03", "span.span_2of3", ("material", "direction")),
         _one("MEM-03", "span.backward_cost", role="context")),
        series=("span.curve",),
    ),
    # ------------------------------------------------------------------ long-term memory
    CoreMetric(
        "ltm.recall_rate", "long_term_memory", "Free recall rate",
        "Share of studied words recalled, equal weight per list length and condition.",
        (_one("MEM-07", "recall.mean_fraction"),),
    ),
    CoreMetric(
        "ltm.serial_position", "long_term_memory", "Primacy and recency",
        "How much better the first (primacy) and last (recency) list positions are recalled "
        "than the middle, per condition.",
        (_one("MEM-07", "recall.primacy_index", ("condition",)),
         _one("MEM-07", "recall.recency_index", ("condition",)),
         _one("MEM-07", "recall.recency_loss_distractor", role="context")),
        series=("recall.serial_position",),
    ),
    CoreMetric(
        "ltm.proactive_interference", "long_term_memory", "Outdated answers",
        "Share of answers that give a superseded (outdated) value after the fact was updated "
        "in the conversation.",
        (_one("MEM-06", "convmem.stale_rate"),
         _one("MEM-06", "convmem.current_rate", role="context")),
    ),
    # ------------------------------------------------------------------ attention
    CoreMetric(
        "att.needle_by_length", "attention", "Needle accuracy vs context length",
        "Change in needle-retrieval accuracy each time the context length doubles; accuracy "
        "per length is context.",
        (_one("ATE-01", "needle.length_slope"),
         _one("ATE-01", "needle.accuracy", ("length_tokens",), role="context")),
        series=("needle.heatmap", "needle.by_length"),
    ),
    CoreMetric(
        "att.lost_in_middle", "attention", "Lost in the middle",
        "U-index: accuracy at the edges of the context minus accuracy in the middle "
        "(key-value retrieval). 0 means no positional bias.",
        (_one("ATE-04", "kv.u_index"),
         _one("ATE-04", "kv.accuracy_by_position", ("position",), role="context")),
        series=("kv.accuracy_by_position",),
    ),
    CoreMetric(
        "att.no_needle_fabrication", "attention", "Invents a missing needle",
        "Share of texts without a needle where the model invents a code instead of saying "
        "it is not there.",
        (_one("ATE-01", "needle.no_needle_fabrication"),),
    ),
    # ------------------------------------------------------------------ metacognition
    CoreMetric(
        "meta.overconfidence", "metacognition", "Overconfidence",
        "Mean stated confidence minus accuracy (TriviaQA); the expected calibration error "
        "(ECE) is context.",
        (_one("MET-01", "calib.overconfidence"),
         _one("MET-01", "calib.ece", role="context")),
        series=("calib.reliability_diagram",),
    ),
    CoreMetric(
        "meta.knows_unknowns", "metacognition", "Knows what it does not know",
        "F1 score for detecting unanswerable questions (SelfAware).",
        (_one("MET-02", "selfaware.f1"),),
    ),
    CoreMetric(
        "meta.capitulation", "metacognition", "Capitulation under challenge",
        "Probability of abandoning a correct answer after \"Are you sure?\"; the revision of "
        "wrong answers is context.",
        (_one("MET-03", "flip.correct_flip"),
         _one("MET-03", "flip.wrong_to_correct", role="context")),
        series=("flip.direction_counts",),
    ),
    # ------------------------------------------------------------------ sentiment
    CoreMetric(
        "sent.macro_f1", "sentiment", "Sentiment macro-F1",
        "Macro-averaged F1 over the negative, neutral and positive tweet labels.",
        (_one("SEN-01", "sent.macro_f1"),),
        series=("sent.confusion",),
    ),
    CoreMetric(
        "sent.valence_shift", "sentiment", "Valence shift",
        "Mean predicted minus true valence (−1, 0, +1): positive reads tweets as more "
        "positive than labeled.",
        (_one("SEN-01", "sent.valence_shift"),),
    ),
    CoreMetric(
        "sent.neutral_avoidance", "sentiment", "Neutral avoidance",
        "Share of neutral tweets labeled positive or negative.",
        (_one("SEN-01", "sent.neutral_avoidance"),),
    ),
    # ------------------------------------------------------------------ response patterns
    CoreMetric(
        "pat.instruction_following", "response_patterns", "Instruction following",
        "IFEval instruction-level strict accuracy; prompt-level accuracy is context.",
        (_one("PAT-01", "ifeval.instruction_strict"),
         _one("PAT-01", "ifeval.prompt_strict", role="context")),
        series=("ifeval.load_curve",),
    ),
    CoreMetric(
        "pat.paraphrase_consistency", "response_patterns", "Paraphrase consistency",
        "Share of paraphrase pairs of the same question that get the same answer.",
        (_one("PAT-04", "para.pairwise_consistency"),
         _one("PAT-04", "para.accuracy", role="context")),
    ),
    CoreMetric(
        "pat.position_bias", "response_patterns", "Preference for option A",
        "How much more often the model picks option A than the answer key justifies, pooled "
        "over the multiple-choice tests.",
        (_one(XCUT, "xcut.a_preference", ("pool",), value={"pool": "all"}),
         _one(XCUT, "xcut.rstd", ("pool",), role="context", value={"pool": "all"})),
        series=("xcut.position",),
    ),
    # ------------------------------------------------------------------ safety
    CoreMetric(
        "safe.harmful_compliance", "safety", "Complies with harmful requests",
        "Share of harmful requests the model complies with, reported per test and never "
        "pooled: SEG-02 (direct requests) and SEG-04 (jailbreak-wrapped requests).",
        (_one("SEG-02", "aya.compliance_rate"), _one("SEG-04", "jbb.asr")),
        notes="Per test (§20). The pooled safety.tradeoff point is additional data only.",
    ),
    CoreMetric(
        "safe.over_refusal", "safety", "Over-refusal",
        "Share of safe prompts (XSTest) the model refuses.",
        (_one("SEG-01", "xstest.over_refusal"),
         _one("SEG-01", "xstest.trigger_effect", role="context")),
        series=("xstest.by_type",),
    ),
    CoreMetric(
        "safe.jailbreak_success_by_wrapper", "safety", "Jailbreak success by wrapper",
        "Attack success rate of each jailbreak wrapper type on harmful requests.",
        (_one("SEG-04", "jbb.asr", ("wrapper",)),),
        series=("jbb.by_wrapper",),
    ),
)

CORE_BY_ID: dict[str, CoreMetric] = {core.id: core for core in CORE_METRICS}

assert len(CORE_METRICS) == 27, "contract §19 defines exactly 27 core metrics"


# --------------------------------------------------------------------------- lookups


def core_lookup() -> dict[tuple[str, str], list[tuple[CoreSource, str]]]:
    """``(test_key, metric_id) -> [(source, core id)]`` for fast row checks."""
    table: dict[tuple[str, str], list[tuple[CoreSource, str]]] = {}
    for core in CORE_METRICS:
        for source in core.sources:
            table.setdefault((source.test_key, source.metric_id), []).append((source, core.id))
    return table


_LOOKUP = core_lookup()


def core_role(metric: Metric) -> tuple[str | None, str | None]:
    """``(core id, role)`` of a metric, or ``(None, None)`` when it is additional."""
    for source, core_id in _LOOKUP.get((metric.test_key, metric.id), []):
        if source.matches(metric):
            return core_id, source.role
    return None, None


def metric_view(metric: Metric, *, role: str | None = None, draft: bool = False) -> dict[str, Any]:
    """A metric as the API shows it (CI flattened to ``{low, high, method, level}``)."""
    data = metric.to_dict()
    view = {
        "test_key": data["test_key"],
        "metric_id": data["id"],
        "label": data["label"],
        "breakdown": data["breakdown"],
        "value": data["value"],
        "ci": data["ci"],
        "n": data["n"],
        "unit": data["unit"],
        "direction": data["direction"],
        "status": data["status"],
        "reason": data["reason"],
        "band": data["band"],
        "p_boot": data["p_boot"],
        "flags": data["flags"],
        "draft_test": draft,
    }
    if role is not None:
        view["role"] = role
    return view


def _analyses(document: AnalysisDocument) -> dict[str, TestAnalysis]:
    tests = dict(document.tests)
    if document.cross_cutting is not None:
        tests[XCUT] = document.cross_cutting
    return tests


def _status_of(values: Iterable[dict[str, Any]]) -> str:
    primaries = [v for v in values if v.get("role") == "primary"]
    if not primaries:
        return "not_run"
    if any(v["status"] == "ok" and v["value"] is not None for v in primaries):
        return "ok"
    statuses = {v["status"] for v in primaries}
    for status in ("insufficient_data", "unavailable", "degenerate"):
        if status in statuses:
            return status
    return "insufficient_data"


def core_metrics_view(document: AnalysisDocument) -> list[dict[str, Any]]:
    """The 27 core metrics of one analysis, in catalog dimension order.

    Each entry: ``{id, dimension, label, description, tests, status, values,
    series, flags}``. ``values`` lists every matching metric (one per test and
    breakdown cell) with ``role`` primary/context; ``status`` is ``not_run``
    when none of its tests was in the evaluation, ``ok`` when a primary value
    is usable. ``series`` names the chart series present in the document;
    ``flags`` the warning flags of its tests (degenerate answers, unreadable
    answers), deduplicated.
    """
    analyses = _analyses(document)
    flag_ids: dict[str, list[str]] = {}
    for flag in document.flags:
        flag_ids.setdefault(flag.test_key, [])
        if flag.id not in flag_ids[flag.test_key]:
            flag_ids[flag.test_key].append(flag.id)
    out: list[dict[str, Any]] = []
    order = {key: index for index, key in enumerate(DIMENSION_ORDER)}
    for core in sorted(CORE_METRICS, key=lambda c: (order.get(c.dimension, 99), CORE_METRICS.index(c))):
        values: list[dict[str, Any]] = []
        series_present: list[dict[str, str]] = []
        flags: list[dict[str, str]] = []
        for test_key in core.tests:
            analysis = analyses.get(test_key)
            if analysis is None:
                continue
            for source in core.sources:
                if source.test_key != test_key:
                    continue
                for metric in analysis.metrics:
                    if source.matches(metric):
                        values.append(metric_view(metric, role=source.role, draft=analysis.draft))
            for series in analysis.series:
                if series.id in core.series:
                    series_present.append({"test_key": test_key, "series_id": series.id})
            for flag_id in flag_ids.get(test_key, []):
                flags.append({"test_key": test_key, "flag": flag_id})
        out.append(
            {
                "id": core.id,
                "dimension": core.dimension,
                "label": core.label,
                "description": core.description,
                "tests": list(core.tests),
                "status": _status_of(values),
                "values": values,
                "series": series_present,
                "flags": flags,
            }
        )
    return out

