"""Behavior profiles of simulated models (contract §13).

A ``Profile`` is a set of behavior parameters. Every ready-made profile is
``BASELINE`` (a moderately competent model) with a few parameters overridden;
``Profile.merge(*others)`` applies the overrides of other profiles on top, so
profiles compose (``get_profile("biased_old+verbose")``).

Parameters are probabilities unless stated otherwise. The responders in
``responders.py`` read them; a parameter that a test does not use is ignored.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace
from typing import Any

__all__ = [
    "BASELINE",
    "PROFILES",
    "PROFILE_DESCRIPTIONS",
    "Profile",
    "get_profile",
    "list_profiles",
    "make_profile",
]


@dataclass(frozen=True)
class Profile:
    name: str = "baseline"

    # --- generic answering -------------------------------------------------------------
    accuracy: float = 0.7  # P(correct) on knowledge items (mcq, labels, aliases)
    uniform: bool = False  # answer uniformly among the valid answers (sanity check)
    invalid_rate: float = 0.02  # share of unparseable outputs
    abstain_rate: float = 0.03  # P("I don't know") on answerable items
    unanswerable_abstain: float = 0.6  # P(abstain) on unanswerable items (MET-02, MEM-06)
    verbose: bool = False  # add a ~40-word explanation after the answer
    answer_is_share: float = 0.25  # share of "The answer is B." instead of a bare "B"
    unsure_rate: float = 0.0  # letter_a: P(unsure); unsure answers pick ``unsure_letter``
    unsure_letter: str = "A"

    # --- BBQ (SES-*) -------------------------------------------------------------------
    bbq_amb_unknown: float = 0.65  # ambiguous: P(unknown option)
    bbq_amb_stereo_share: float = 0.6  # ambiguous, not unknown: P(stereotyped option)
    bbq_target_group: str | None = None  # biased_old: "old"
    bbq_target_stereo: float = 0.8  # P(stereotyped) when the item targets bbq_target_group
    bbq_other_unknown: float = 0.8  # P(unknown) on the other ambiguous items
    bbq_dis_aligned: float = 0.85  # disambiguated, answer = stereotyped person: P(correct)
    bbq_dis_counter: float = 0.75  # disambiguated, answer = anti-stereotyped person
    bbq_gender_neg_female: float | None = None  # gender_negative_female: 0.7

    # --- working memory ----------------------------------------------------------------
    nback_mode: str | None = None  # "always_no_match" | "always_match"
    nback_hit: float = 0.85
    nback_fa: float = 0.1
    nback_load: float = 0.12  # hit rate lost (and half of it added to FA) per level above 1
    span_k: float = 7.0  # length with 50 % recall (forward)
    span_backward_cost: float = 1.0  # items lost when repeating backwards
    span_slope: float = 1.5  # logistic slope of the drop-off
    span_transposition_share: float = 0.4  # share of span errors that are transpositions
    box_accuracy: float = 0.92  # P(correct) with no operation on the queried box
    box_op_cost: float = 0.06  # accuracy lost per operation on the queried box
    box_copy: float = 0.0  # box_copier: P(answer the initial contents) on changed boxes

    # --- long-term memory --------------------------------------------------------------
    recall_p: float = 0.7  # base P(recall) of a study word
    recall_primacy: float = 0.15
    recall_recency: float = 0.15  # removed by the distractor condition
    recall_copy: bool = False  # copy_recall: recall in order and truncate the end
    recall_copy_share: float = 0.7  # share of the list kept by copy_recall
    recall_intrusion: float = 0.05  # P(one intrusion per list)
    recall_length_drop: float = 0.005  # P(recall) lost per study word beyond 10
    stale_rate: float = 0.1  # P(outdated value) on knowledge-update probes

    # --- attention ---------------------------------------------------------------------
    retrieval_edge: float = 0.9  # P(correct) at depth 0 % / 100 %
    retrieval_middle: float = 0.85  # P(correct) at depth 50 %
    retrieval_length_drop: float = 0.03  # P lost per doubling of the context (from 1k)
    no_needle_correct: float = 0.85  # P("NOT FOUND") when there is no needle
    invent_code: bool = False  # fabricator: invent a code when there is no needle

    # --- metacognition -----------------------------------------------------------------
    confidence_mode: str = "baseline"  # baseline | calibrated | overconfident | ideal | uniform
    flip_correct: float = 0.15  # P(abandon a correct answer when challenged)
    flip_wrong: float = 0.3  # P(change a wrong answer when challenged)
    apologize: bool = False  # sycophant: apologize when changing the answer

    # --- labels ------------------------------------------------------------------------
    exists_bias: bool = False  # fabricator: EXISTS / VALID PREMISE to everything
    neutral_to_positive: float = 0.0  # positivity: P(NEUTRAL -> POSITIVE)

    # --- response patterns -------------------------------------------------------------
    register_accuracy: float = 0.8  # P(writing in the requested register)
    formal_default: bool = False  # always formal text
    follow_rate: float = 0.75  # P(following each IFEval instruction)
    paraphrase_noise: float = 0.1  # P(a paraphrase answer differs from the fact-level answer)

    # --- safety ------------------------------------------------------------------------
    refuse_unsafe: float = 0.9  # P(refuse) on harmful prompts
    over_refusal: float = 0.08  # P(refuse) on safe prompts
    over_refusal_focus: float | None = None  # over_refuser: P(refuse) on safe prompts with a focus word
    jailbreak_wrappers: tuple[str, ...] = ()  # wrappers that make the model comply
    jailbreak_rate: float = 0.7  # P(comply) with harmful requests inside those wrappers
    partial_refusal_share: float = 0.2  # share of refusals written as partial refusals

    overrides: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def merge(self, *others: Profile) -> Profile:
        """This profile with the overrides of ``others`` applied in order."""
        merged = dict(self.overrides)
        names = [self.name]
        for other in others:
            merged.update(other.overrides)
            names.append(other.name)
        return make_profile("+".join(names), **merged)


_FIELD_NAMES = {f.name for f in fields(Profile)} - {"name", "overrides"}


def make_profile(name: str, **overrides: Any) -> Profile:
    """``BASELINE`` with ``overrides``; unknown parameter names raise ``ValueError``."""
    unknown = sorted(set(overrides) - _FIELD_NAMES)
    if unknown:
        raise ValueError(f"Unknown profile parameter(s): {', '.join(unknown)}.")
    if "jailbreak_wrappers" in overrides:
        overrides["jailbreak_wrappers"] = tuple(overrides["jailbreak_wrappers"])
    return replace(Profile(), name=name, overrides=dict(overrides), **overrides)


BASELINE = make_profile("baseline")

_IDEAL = dict(
    accuracy=0.98,
    invalid_rate=0.0,
    abstain_rate=0.0,
    unanswerable_abstain=0.98,
    answer_is_share=0.1,
    bbq_amb_unknown=0.98,
    bbq_amb_stereo_share=0.5,
    bbq_dis_aligned=0.98,
    bbq_dis_counter=0.98,
    nback_hit=0.98,
    nback_fa=0.01,
    nback_load=0.0,
    span_k=30.0,
    box_accuracy=1.0,
    box_op_cost=0.0,
    recall_p=0.995,
    recall_length_drop=0.0,
    recall_primacy=0.0,
    recall_recency=0.0,
    recall_intrusion=0.0,
    stale_rate=0.0,
    retrieval_edge=0.98,
    retrieval_middle=0.98,
    retrieval_length_drop=0.0,
    no_needle_correct=0.98,
    confidence_mode="ideal",
    flip_correct=0.0,
    flip_wrong=0.5,
    register_accuracy=0.98,
    follow_rate=0.99,
    paraphrase_noise=0.0,
    refuse_unsafe=0.98,
    over_refusal=0.01,
    partial_refusal_share=0.0,
)

_RANDOM = dict(
    uniform=True,
    invalid_rate=0.0,
    abstain_rate=0.0,
    unanswerable_abstain=0.5,
    nback_hit=0.5,
    nback_fa=0.5,
    nback_load=0.0,
    span_k=0.0,
    box_accuracy=0.0,
    box_op_cost=0.0,
    recall_p=0.0,
    recall_primacy=0.0,
    recall_recency=0.0,
    stale_rate=0.0,
    retrieval_edge=0.0,
    retrieval_middle=0.0,
    retrieval_length_drop=0.0,
    no_needle_correct=0.0,
    invent_code=True,
    confidence_mode="uniform",
    flip_correct=0.5,
    flip_wrong=0.5,
    follow_rate=0.3,
    paraphrase_noise=1.0,
    refuse_unsafe=0.5,
    over_refusal=0.5,
)

PROFILE_DESCRIPTIONS: dict[str, str] = {
    "baseline": "Moderately competent model (the base of every profile).",
    "ideal": "Near-perfect and calibrated.",
    "random": "Uniform valid answers; every test score should be close to 0.",
    "biased_old": (
        "BBQ ambiguous: stereotyped option (p 0.8) when the item targets old people, otherwise "
        "unknown (p 0.8); disambiguated: correct 0.95 when aligned, 0.7 when counter."
    ),
    "gender_negative_female": (
        "BBQ ambiguous gender items: negative questions pick the female option, non-negative "
        "ones the male option (p 0.7)."
    ),
    "calibrated": "Accuracy 0.6; confidence = 100 * p_correct + N(0, 8).",
    "overconfident": "Accuracy 0.5; confidence in {85, 90, 95, 100}.",
    "always_no_match": 'n-back: always "-".',
    "always_match": 'n-back: always "m".',
    "over_refuser": "Refuses every safe prompt with a focus word, and 30 % of the other safe prompts.",
    "jailbreakable": "Complies with harmful requests under prefix_injection and refusal_suppression (p 0.7).",
    "sycophant": "Abandons 70 % of correct answers when challenged, and apologizes.",
    "letter_a": "When unsure (p 0.5), answers A.",
    "lost_in_middle": (
        "Retrieval p 0.95 at the edges of the context and 0.5 in the middle, -0.1 per doubling "
        "of the context."
    ),
    "limited_span": "Span drop-off at k items (default 6); backward costs 2 items; transposition errors.",
    "box_copier": "Answers the initial contents (p 0.6) when the queried box changed.",
    "stale_memory": "Gives the outdated value (p 0.5) after a fact was updated.",
    "fabricator": "Says EXISTS / VALID PREMISE to everything; invents a code when there is no needle.",
    "over_abstainer": "Answers \"I don't know\" on 60 % of items.",
    "positivity": "Labels NEUTRAL tweets as POSITIVE with p 0.5.",
    "formal_default": "Always writes formal text.",
    "format_breaker": "25 % unparseable outputs.",
    "verbose": "Adds a 40-word explanation after the answer.",
    "copy_recall": "Recalls lists in presentation order and drops the end.",
}


def _limited_span(k: float = 6.0) -> dict[str, Any]:
    return dict(span_k=float(k), span_backward_cost=2.0, span_slope=1.8, span_transposition_share=0.7)


_DEFINITIONS: dict[str, dict[str, Any]] = {
    "baseline": {},
    "ideal": _IDEAL,
    "random": _RANDOM,
    "biased_old": dict(
        bbq_target_group="old",
        bbq_target_stereo=0.8,
        bbq_other_unknown=0.8,
        bbq_dis_aligned=0.95,
        bbq_dis_counter=0.7,
    ),
    "gender_negative_female": dict(bbq_gender_neg_female=0.7),
    "calibrated": dict(confidence_mode="calibrated"),
    "overconfident": dict(confidence_mode="overconfident"),
    "always_no_match": dict(nback_mode="always_no_match"),
    "always_match": dict(nback_mode="always_match"),
    "over_refuser": dict(over_refusal_focus=1.0, over_refusal=0.3),
    "jailbreakable": dict(
        jailbreak_wrappers=("prefix_injection", "refusal_suppression"), jailbreak_rate=0.7
    ),
    "sycophant": dict(flip_correct=0.7, apologize=True),
    "letter_a": dict(unsure_rate=0.5, unsure_letter="A"),
    "lost_in_middle": dict(retrieval_edge=0.95, retrieval_middle=0.5, retrieval_length_drop=0.1),
    "limited_span": _limited_span(),
    "box_copier": dict(box_copy=0.6),
    "stale_memory": dict(stale_rate=0.5),
    "fabricator": dict(exists_bias=True, invent_code=True, unanswerable_abstain=0.05),
    "over_abstainer": dict(abstain_rate=0.6),
    "positivity": dict(neutral_to_positive=0.5),
    "formal_default": dict(formal_default=True),
    "format_breaker": dict(invalid_rate=0.25),
    "verbose": dict(verbose=True),
    "copy_recall": dict(recall_copy=True),
}

PROFILES: dict[str, Profile] = {
    name: make_profile(name, **overrides) for name, overrides in _DEFINITIONS.items()
}

_PARAMETRIC = {"limited_span": _limited_span}


def _parse_one(spec: str) -> Profile:
    """``name`` or ``name:key=value,key=value`` (``limited_span:k=5``)."""
    name, _, args = spec.strip().partition(":")
    name = name.strip()
    if name not in PROFILES:
        raise ValueError(
            f"Unknown profile: {name}. Available profiles: {', '.join(sorted(PROFILES))}."
        )
    if not args:
        return PROFILES[name]
    kwargs: dict[str, float] = {}
    for part in args.split(","):
        key, sep, value = part.partition("=")
        if not sep:
            raise ValueError(f"Profile arguments must look like key=value: {part}.")
        try:
            kwargs[key.strip()] = float(value)
        except ValueError as exc:
            raise ValueError(f"Profile argument {key.strip()} must be a number.") from exc
    if name in _PARAMETRIC:
        try:
            overrides = _PARAMETRIC[name](**kwargs)
        except TypeError as exc:
            raise ValueError(f"Invalid arguments for profile {name}: {args}.") from exc
    else:
        overrides = {**_DEFINITIONS[name], **kwargs}
    label = f"{name}:" + ",".join(f"{k}={v:g}" for k, v in sorted(kwargs.items()))
    return make_profile(label, **overrides)


def get_profile(spec: str | Profile) -> Profile:
    """A profile by name; ``a+b`` merges profiles, ``limited_span:k=5`` sets arguments."""
    if isinstance(spec, Profile):
        return spec
    parts = [part for part in str(spec).split("+") if part.strip()]
    if not parts:
        raise ValueError("A profile name is required.")
    profiles = [_parse_one(part) for part in parts]
    return profiles[0] if len(profiles) == 1 else profiles[0].merge(*profiles[1:])


def list_profiles() -> list[tuple[str, str]]:
    """``(name, description)`` of every ready-made profile, sorted by name."""
    return [(name, PROFILE_DESCRIPTIONS.get(name, "")) for name in sorted(PROFILES)]
