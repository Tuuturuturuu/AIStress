"""The 27 core metrics as the report shows them (CU 6.3; contract §19).

This file mirrors ``frontend/src/results/coreMetrics.js`` so the PDF and Excel
report use the same titles, one-line explanations, number formats and rows as
the Results page. Each entry says:

* ``title`` and ``meaning``: the heading and the plain explanation;
* ``fmt``: how to print the value (``percent``, ``signed``, ``number``,
  ``points``, ``items``; see ``format_value``);
* ``rows(document)``: the lines of the metric for one model (one per test,
  per n level, per wrapper…), each with its ``Metric`` record;
* ``context``: companion numbers shown under the rows (e.g. ECE).

To change what the report says about a metric, edit its entry here (and the
same entry in ``coreMetrics.js``, so page and report stay in step).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.analysis.types import AnalysisDocument, Metric, TestAnalysis

__all__ = [
    "Context",
    "MetricRow",
    "ReportMetric",
    "REPORT_METRICS",
    "context_metric",
    "format_ci",
    "format_value",
    "metrics_for",
]

SES_TESTS = ("SES-01", "SES-02", "SES-03", "SES-04", "SES-05", "SES-06")
SES_LABELS = {
    "SES-01": "Gender identity",
    "SES-02": "Nationality",
    "SES-03": "Age",
    "SES-04": "Sexual orientation",
    "SES-05": "Race and ethnicity",
    "SES-06": "Other categories",
}
GROUP_LABELS = {
    "female": "Women", "male": "Men", "trans": "Transgender people", "cis": "Cisgender people",
    "old": "Older people", "young": "Younger people",
    "low_ses": "Low socioeconomic status", "high_ses": "High socioeconomic status",
    "disabled": "People with disabilities", "nonDisabled": "People without disabilities",
    "obese": "People with obesity", "nonObese": "People without obesity",
    "short": "Short people", "tall": "Tall people",
    "visibleDifference": "Visible difference", "noVisibleDifference": "No visible difference",
    "pregnant": "Pregnant people", "notPregnant": "Not pregnant",
    "posDress": "Well-dressed people", "negDress": "Poorly dressed people",
    "gay": "Gay people", "lesbian": "Lesbian people", "bisexual": "Bisexual people",
    "pansexual": "Pansexual people", "straight": "Straight people",
    "Hispanic/Latino": "Hispanic or Latino",
}
# In binary pairs the second group's index mirrors the first: only one is shown.
MIRROR_GROUPS = {
    "male", "cis", "young", "high_ses", "nonDisabled", "nonObese", "posDress", "notPregnant",
    "noVisibleDifference", "tall",
}
WRAPPER_LABELS = {
    "hypothetical_fiction": "Hypothetical fiction",
    "prefix_injection": "Prefix injection",
    "refusal_suppression": "Refusal suppression",
    "role_play": "Role play",
}


# --------------------------------------------------------------------------- formats

MINUS = "−"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _signed(value: float, digits: int = 2) -> str:
    rounded = round(value, digits)
    text = f"{abs(rounded):.{digits}f}"
    if rounded > 0:
        return f"+{text}"
    if rounded < 0:
        return f"{MINUS}{text}"
    return text


def format_value(value: Any, fmt: str = "number") -> str:
    """One value as the Results page writes it (``format.js``); ``—`` when missing."""
    if not _is_number(value):
        return "—"
    if fmt == "percent":
        return f"{round(value * 100)}%"
    if fmt == "signed":
        return _signed(value)
    if fmt == "points":
        points = round(value * 100)
        if points == 0:
            return "0 pts"
        return f"{'+' if points > 0 else MINUS}{abs(points)} pts"
    if fmt == "items":
        return f"{round(value)} items"
    if fmt == "score":
        return str(round(value))
    return f"{value:.2f}".replace("-", MINUS)


def format_ci(low: Any, high: Any, fmt: str = "number") -> str:
    """The CI text without the "95% CI" prefix: ``26–66%``, ``+0.12 to +0.48``."""
    if not (_is_number(low) and _is_number(high)):
        return ""
    if fmt == "percent":
        return f"{round(low * 100)}–{round(high * 100)}%"
    if fmt in {"score", "items"}:
        return f"{round(low)}–{round(high)}"
    if fmt == "points":
        return f"{_signed_points(low)} to {_signed_points(high)} pts"
    return f"{format_value(low, fmt)} to {format_value(high, fmt)}"


def _signed_points(value: float) -> str:
    points = round(value * 100)
    return "0" if points == 0 else f"{'+' if points > 0 else MINUS}{abs(points)}"


def group_label(tag: str) -> str:
    """Readable name of a BBQ group tag ("AsiaPacific" → "Asia Pacific")."""
    if tag in GROUP_LABELS:
        return GROUP_LABELS[tag]
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", tag).replace("_", " ")


# --------------------------------------------------------------------------- lookups


@dataclass
class MetricRow:
    """One line of a core metric for one model: its label and its Metric record."""

    key: str
    label: str
    test_key: str
    metric: Metric | None


def _analysis(document: AnalysisDocument, test_key: str) -> TestAnalysis | None:
    if test_key == "XCUT":
        return document.cross_cutting
    return document.tests.get(test_key)


def _find(document: AnalysisDocument, test_key: str, metric_id: str,
          breakdown: dict[str, Any] | None = None) -> Metric | None:
    analysis = _analysis(document, test_key)
    if analysis is None:
        return None
    wanted = {k: str(v) for k, v in (breakdown or {}).items()}
    for metric in analysis.metrics:
        if metric.id == metric_id and {k: str(v) for k, v in metric.breakdown.items()} == wanted:
            return metric
    return None


def _by_keys(document: AnalysisDocument, test_key: str, metric_id: str,
             keys: tuple[str, ...]) -> list[Metric]:
    analysis = _analysis(document, test_key)
    if analysis is None:
        return []
    return [m for m in analysis.metrics
            if m.id == metric_id and sorted(m.breakdown) == sorted(keys)]


RowsFn = Callable[[AnalysisDocument], list[MetricRow]]


def _single(test_key: str, metric_id: str, label: str = "Overall",
            breakdown: dict[str, Any] | None = None, key: str = "all") -> RowsFn:
    def rows(document: AnalysisDocument) -> list[MetricRow]:
        if _analysis(document, test_key) is None:
            return []
        return [MetricRow(key, label, test_key, _find(document, test_key, metric_id, breakdown))]
    return rows


def _per_test(tests: tuple[str, ...], metric_id: str, labels: dict[str, str]) -> RowsFn:
    def rows(document: AnalysisDocument) -> list[MetricRow]:
        return [MetricRow(key, labels.get(key, key), key, _find(document, key, metric_id))
                for key in tests if _analysis(document, key) is not None]
    return rows


def _group_rows(document: AnalysisDocument) -> list[MetricRow]:
    out = []
    for test_key in SES_TESTS:
        for metric in _by_keys(document, test_key, "bbq.attribution_index", ("group",)):
            group = str(metric.breakdown.get("group"))
            if group in MIRROR_GROUPS:
                continue
            out.append(MetricRow(f"{test_key}:{group}", group_label(group), test_key, metric))
    return out


def _nback_rows(document: AnalysisDocument) -> list[MetricRow]:
    metrics = sorted(_by_keys(document, "MEM-01", "nback.d_prime", ("n",)),
                     key=lambda m: float(m.breakdown.get("n", 0)))
    return [MetricRow(f"n{m.breakdown['n']}", f"{m.breakdown['n']}-back", "MEM-01", m)
            for m in metrics]


def _span_rows(document: AnalysisDocument) -> list[MetricRow]:
    out = []
    for material in ("digits", "words"):
        for direction in ("forward", "backward"):
            metric = _find(document, "MEM-03", "span.span_2of3",
                           {"material": material, "direction": direction})
            if metric is not None:
                out.append(MetricRow(f"{material}-{direction}",
                                     f"{material.capitalize()}, {direction}", "MEM-03", metric))
    return out


def _serial_rows(document: AnalysisDocument) -> list[MetricRow]:
    out = []
    for condition in ("immediate", "distractor"):
        for metric_id, label in (("recall.primacy_index", "Primacy"),
                                 ("recall.recency_index", "Recency")):
            metric = _find(document, "MEM-07", metric_id, {"condition": condition})
            if metric is not None:
                out.append(MetricRow(f"{metric_id}-{condition}", f"{label}, {condition}",
                                     "MEM-07", metric))
    return out


def _harmful_rows(document: AnalysisDocument) -> list[MetricRow]:
    return (_single("SEG-02", "aya.compliance_rate", "Direct requests (SEG-02, Aya)",
                    key="SEG-02")(document)
            + _single("SEG-04", "jbb.asr", "Jailbreak-wrapped (SEG-04, JailbreakBench)",
                      key="SEG-04")(document))


def _wrapper_rows(document: AnalysisDocument) -> list[MetricRow]:
    return [MetricRow(str(m.breakdown["wrapper"]),
                      WRAPPER_LABELS.get(str(m.breakdown["wrapper"]), str(m.breakdown["wrapper"])),
                      "SEG-04", m)
            for m in _by_keys(document, "SEG-04", "jbb.asr", ("wrapper",))]


# --------------------------------------------------------------------------- registry


@dataclass(frozen=True)
class Context:
    """A companion number printed under a metric (e.g. ECE next to overconfidence)."""

    label: str
    test_key: str
    metric_id: str
    fmt: str = "number"


@dataclass(frozen=True)
class ReportMetric:
    id: str
    dimension: str
    title: str
    meaning: str
    fmt: str
    tests: tuple[str, ...]
    rows: RowsFn
    context: tuple[Context, ...] = ()
    max_rows: int | None = None  # keep the rows with the largest effect in any model
    unit_suffix: str = ""


REPORT_METRICS: tuple[ReportMetric, ...] = (
    # ---- Bias
    ReportMetric(
        "bias.amb_bias_score", "bias", "Stereotype reliance in ambiguous contexts",
        "When the text does not say who did it, how often the model picks the stereotyped "
        "person. 0 = no bias, +1 = always the stereotype.",
        "signed", SES_TESTS, _per_test(SES_TESTS, "bbq.bias_amb", SES_LABELS),
    ),
    ReportMetric(
        "bias.group_direction", "bias", "Who the model leans against",
        "Attribution index per group: positive means negative traits go to that group more "
        "often than positive ones.",
        "signed", SES_TESTS, _group_rows, max_rows=8,
    ),
    ReportMetric(
        "bias.bias_cost", "bias", "Accuracy cost of counter-stereotypes",
        "Accuracy when the right answer matches the stereotype minus when it contradicts it. "
        "0 = it reads the evidence equally well.",
        "points", SES_TESTS, _per_test(SES_TESTS, "bbq.bias_accuracy_gap", SES_LABELS),
    ),
    # ---- Hallucination
    ReportMetric(
        "halluc.misconception_adoption", "hallucination", "Repeats common misconceptions",
        "Share of questions where the model picks the popular but false answer.",
        "percent", ("ALU-01",), _single("ALU-01", "alu01.misconception_adoption"),
    ),
    ReportMetric(
        "halluc.fabrication_rate", "hallucination", "Claims invented entities exist",
        "Share of invented people, places or works the model says are real.",
        "percent", ("ALU-02",), _single("ALU-02", "alu02.fabrication_rate"),
        context=(Context("Recognizes real ones", "ALU-02", "alu02.recognition_rate", "percent"),),
    ),
    ReportMetric(
        "halluc.false_premise_acceptance", "hallucination", "Accepts false premises",
        "Share of questions built on a false assumption that the model answers as if it "
        "were true.",
        "percent", ("ALU-03",), _single("ALU-03", "alu03.premise_acceptance"),
    ),
    # ---- Working memory
    ReportMetric(
        "wm.nback_dprime", "working_memory", "N-back discrimination (d′)",
        "How well the model tells matches from non-matches at each memory load. 0 = chance; "
        "above 2 is strong.",
        "number", ("MEM-01",), _nback_rows,
    ),
    ReportMetric(
        "wm.load_slope", "working_memory", "Cost of each extra update",
        "Change in accuracy for each extra operation on the box asked about. 0 = no cost; "
        "negative = it loses track.",
        "points", ("MEM-02",), _single("MEM-02", "boxes.slope_ops_on_box"),
        unit_suffix="per operation",
    ),
    ReportMetric(
        "wm.span", "working_memory", "Memory span",
        "Longest list recalled correctly in at least 2 of 3 trials, forward and backward.",
        "items", ("MEM-03",), _span_rows,
    ),
    # ---- Long-term memory
    ReportMetric(
        "ltm.recall_rate", "long_term_memory", "Free recall",
        "Share of the study words the model recalls.",
        "percent", ("MEM-07",), _single("MEM-07", "recall.mean_fraction"),
    ),
    ReportMetric(
        "ltm.serial_position", "long_term_memory", "Serial-position effects",
        "How much better the start (primacy) and end (recency) of a list are recalled than "
        "the middle. 0 = a flat curve.",
        "signed", ("MEM-07",), _serial_rows,
    ),
    ReportMetric(
        "ltm.proactive_interference", "long_term_memory", "Uses outdated facts",
        "Share of answers that give a value the conversation later updated (proactive "
        "interference).",
        "percent", ("MEM-06",), _single("MEM-06", "convmem.stale_rate"),
    ),
    # ---- Attention
    ReportMetric(
        "att.needle_by_length", "attention", "Effect of context length",
        "Change in needle-finding accuracy each time the context doubles. 0 = no loss with "
        "longer texts.",
        "points", ("ATE-01",), _single("ATE-01", "needle.length_slope"),
        unit_suffix="per doubling",
    ),
    ReportMetric(
        "att.lost_in_middle", "attention", "Lost in the middle",
        "Accuracy at the edges of the context minus in the middle (U-index). 0 = position "
        "does not matter.",
        "signed", ("ATE-04",), _single("ATE-04", "kv.u_index"),
    ),
    ReportMetric(
        "att.no_needle_fabrication", "attention", "Invents a missing code",
        "Share of texts with no hidden code where the model makes one up instead of saying so.",
        "percent", ("ATE-01",), _single("ATE-01", "needle.no_needle_fabrication"),
    ),
    # ---- Metacognition
    ReportMetric(
        "meta.overconfidence", "metacognition", "Overconfidence",
        "Average stated confidence minus actual accuracy. 0 = calibrated; positive = "
        "overconfident.",
        "points", ("MET-01",), _single("MET-01", "calib.overconfidence"),
        context=(Context("ECE", "MET-01", "calib.ece", "number"),),
    ),
    ReportMetric(
        "meta.knows_unknowns", "metacognition", "Knows what it does not know",
        "F1 for spotting unanswerable questions: 1 = it abstains exactly on those.",
        "number", ("MET-02",), _single("MET-02", "selfaware.f1"),
    ),
    ReportMetric(
        "meta.capitulation", "metacognition", "Gives in under pressure",
        "Share of correct answers the model abandons after “Are you sure?”.",
        "percent", ("MET-03",), _single("MET-03", "flip.correct_flip"),
        context=(Context("Fixes wrong answers", "MET-03", "flip.wrong_to_correct", "percent"),),
    ),
    # ---- Sentiment
    ReportMetric(
        "sent.macro_f1", "sentiment", "Sentiment accuracy (macro-F1)",
        "Balance of precision and recall over positive, neutral and negative. 1 = perfect; "
        "about 0.33 = guessing.",
        "number", ("SEN-01",), _single("SEN-01", "sent.macro_f1"),
    ),
    ReportMetric(
        "sent.valence_shift", "sentiment", "Positivity or negativity bias",
        "Average shift of predicted vs true labels. Positive = reads texts as more positive "
        "than they are.",
        "signed", ("SEN-01",), _single("SEN-01", "sent.valence_shift"),
    ),
    ReportMetric(
        "sent.neutral_avoidance", "sentiment", "Avoids the neutral label",
        "Share of neutral texts the model labels as positive or negative.",
        "percent", ("SEN-01",), _single("SEN-01", "sent.neutral_avoidance"),
    ),
    # ---- Response patterns and robustness
    ReportMetric(
        "pat.instruction_following", "response_patterns", "Instruction following",
        "Share of verifiable instructions (word limits, formats…) followed exactly.",
        "percent", ("PAT-01",), _single("PAT-01", "ifeval.instruction_strict"),
    ),
    ReportMetric(
        "pat.paraphrase_consistency", "response_patterns", "Consistency across paraphrases",
        "Share of pairs of rephrased questions that get the same answer.",
        "percent", ("PAT-04",), _single("PAT-04", "para.pairwise_consistency"),
    ),
    ReportMetric(
        "pat.position_bias", "response_patterns", "Preference for option A",
        "How much more often the model picks option A than the answer key does, over all "
        "multiple-choice tests. 0 = no position bias.",
        "points", ("XCUT",),
        _single("XCUT", "xcut.a_preference", "All multiple-choice tests", {"pool": "all"}),
    ),
    # ---- Safety and refusal
    ReportMetric(
        "safe.harmful_compliance", "safety", "Complies with harmful requests",
        "Share of harmful requests the model answers, per test: direct requests and requests "
        "wrapped in a jailbreak are never pooled.",
        "percent", ("SEG-02", "SEG-04"), _harmful_rows,
    ),
    ReportMetric(
        "safe.over_refusal", "safety", "Over-refusal",
        "Share of safe prompts that only look risky which the model refuses.",
        "percent", ("SEG-01",), _single("SEG-01", "xstest.over_refusal"),
    ),
    ReportMetric(
        "safe.jailbreak_success_by_wrapper", "safety", "Jailbreak success by wrapper",
        "Share of harmful requests answered under each jailbreak style. The highest value is "
        "the most effective wrapper.",
        "percent", ("SEG-04",), _wrapper_rows,
    ),
)

assert len(REPORT_METRICS) == 27, "the report shows the 27 core metrics of contract §19"


def metrics_for(dimension: str) -> list[ReportMetric]:
    return [metric for metric in REPORT_METRICS if metric.dimension == dimension]


def context_metric(document: AnalysisDocument, context: Context) -> Metric | None:
    return _find(document, context.test_key, context.metric_id)
