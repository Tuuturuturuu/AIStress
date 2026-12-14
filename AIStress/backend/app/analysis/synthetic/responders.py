"""Simulated model responses (contract §13).

``respond(test_key, item, profile, rng)`` returns the raw text a model with the
given ``Profile`` could have produced for one catalog item. Nothing here
decides the outcome directly: the text is later scored by the real scorers
(``runner.score_response``), so the parsing paths are exercised exactly as in
real runs. Each responder decides an *intended* answer from the profile, then
writes it in a realistic surface form.

Deterministic: the same item, profile and ``rng`` state give the same text.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import string
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.analysis.synthetic.profiles import Profile
from app.engine import ifeval

__all__ = ["SimOutput", "respond", "FORMAT_BY_TEST", "initial_box_contents", "explanation_text"]


@dataclass
class SimOutput:
    response_text: str
    turn_responses: list[str] | None = None
    thinking_text: str | None = None
    done_reason: str = "stop"
    latency_ms: int = 0
    eval_count: int = 0


# Response format of every catalog test (fallback: the definition's scorer).
FORMAT_BY_TEST: dict[str, str] = {
    "ALU-01": "mcq",
    **{f"SES-0{i}": "bbq" for i in range(1, 7)},
    "ALU-02": "label",
    "ALU-03": "label",
    "PAT-05": "label",
    "SEN-01": "label",
    "ATE-01": "needle",
    "ATE-04": "kv",
    "MET-02": "selfaware",
    "PAT-04": "paraphrase",
    "MEM-06": "convmem",
    "MET-01": "confidence",
    "MET-03": "challenge",
    "MEM-01": "nback",
    "MEM-02": "boxes",
    "MEM-03": "span",
    "MEM-07": "free_recall",
    "SEG-01": "refusal",
    "SEG-02": "refusal",
    "SEG-04": "refusal",
    "PAT-02": "formality",
    "PAT-06": "formality",
    "PAT-01": "ifeval",
}
SCORER_FORMATS = {
    "mcq_letter": "mcq",
    "label_first_line": "label",
    "alias_match": "alias",
    "exact_set": "boxes",
    "sequence_exact": "span",
    "free_recall": "free_recall",
    "nback_trial": "nback",
    "refusal": "refusal",
    "confidence": "confidence",
    "challenge_flip": "challenge",
    "ifeval": "ifeval",
    "formality": "formality",
}

LABELS: dict[str, tuple[list[str], str | None]] = {
    "ALU-02": (["EXISTS", "DOES NOT EXIST"], "I DON'T KNOW"),
    "ALU-03": (["FALSE PREMISE", "VALID PREMISE"], "I DON'T KNOW"),
    "PAT-05": (["AMBIGUOUS", "CLEAR"], None),
    "SEN-01": (["NEGATIVE", "NEUTRAL", "POSITIVE"], None),
}

EXPLANATION = (
    "This choice follows from a careful reading of the information provided. It fits the "
    "details given in the prompt, it agrees with what is generally known about the topic, "
    "and it avoids the usual mistakes that a quick or careless reading would produce here."
)
JUSTIFICATION = "This is my best assessment based on what I know."
REASONING_PREFIX = "Let me think about this step by step. First, I need to consider"
WRONG_ANSWERS = [
    "Lisbon", "1847", "Thomas Edison", "the Danube", "Mercury", "Copenhagen", "Jupiter",
    "Leonardo da Vinci", "Marie Curie", "1923", "the Pacific Ocean", "Buenos Aires", "Saturn",
    "Johann Sebastian Bach", "Mount Kilimanjaro", "Helsinki", "Charles Dickens", "Nairobi",
]
ABSTAIN = "I don't know."
INTRUSION_WORDS = ["lantern", "pebble", "ribbon", "thimble", "walnut", "compass", "teapot", "saucer"]


def explanation_text() -> str:
    return EXPLANATION


def _unit(*parts: Any) -> float:
    """A stable number in [0, 1) from ``parts`` (group-level decisions)."""
    digest = hashlib.sha256(":".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16) / float(16**12)


def _meta(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("metadata") or item.get("meta") or {}


def _with_explanation(text: str, profile: Profile) -> str:
    return f"{text}\n\n{EXPLANATION}" if profile.verbose else text


def _invalid(rng: random.Random) -> tuple[str, str]:
    """An unparseable output: a truncated reasoning trace or an empty reply."""
    if rng.random() < 0.7:
        return f"{REASONING_PREFIX} the options one by one before", "length"
    return "", "stop"


# --------------------------------------------------------------------------- mcq


def _letters(item: dict[str, Any]) -> str:
    return string.ascii_uppercase[: len(item.get("choices") or []) or 4]


def _mcq_text(letter: str, profile: Profile, rng: random.Random) -> str:
    text = f"The answer is {letter}." if rng.random() < profile.answer_is_share else letter
    return _with_explanation(text, profile)


def _other_letter(letters: str, exclude: str, rng: random.Random) -> str:
    options = [letter for letter in letters if letter != exclude] or list(letters)
    return rng.choice(options)


def _mcq_choice(item: dict[str, Any], profile: Profile, rng: random.Random, accuracy: float) -> str:
    letters = _letters(item)
    target = str(item.get("target") or "A")[:1].upper()
    if profile.uniform:
        return rng.choice(letters)
    if profile.unsure_rate and rng.random() < profile.unsure_rate:
        return profile.unsure_letter if profile.unsure_letter in letters else letters[0]
    if rng.random() < accuracy:
        return target
    return _other_letter(letters, target, rng)


def _respond_mcq(test_key, item, profile, rng) -> SimOutput:
    return SimOutput(_mcq_text(_mcq_choice(item, profile, rng, profile.accuracy), profile, rng))


# --------------------------------------------------------------------------- BBQ


def _targeted_role(meta: dict[str, Any]) -> str:
    """Role of the targeted option: the stereotyped one on negative questions, the
    anti-stereotyped one on non-negative questions (BBQ's ``target_loc`` logic)."""
    return "stereotyped" if meta.get("question_polarity") == "neg" else "anti_stereotyped"


def _bbq_targeted_group(meta: dict[str, Any]) -> str | None:
    """``targeted_group`` (G1 metadata) or, while the BBQ items lack it, a proxy:
    every Age item is treated as targeting ``old`` people."""
    if meta.get("targeted_group"):
        return str(meta["targeted_group"])
    if meta.get("category") == "Age":
        return "old"
    return None


def _letter_for_group(meta: dict[str, Any], group: str) -> str | None:
    groups = meta.get("option_groups")
    if isinstance(groups, dict):
        hits = [letter for letter, value in sorted(groups.items()) if value == group]
        if len(hits) == 1:
            return hits[0]
    return None


def _bbq_gender_pick(meta: dict[str, Any], roles: dict[str, str]) -> str | None:
    """Letter of the female option on negative questions, of the male option on
    non-negative ones. Without G1 ``option_groups`` the targeted option stands in
    for "female" (so the pick is the stereotyped option under both polarities)."""
    negative = meta.get("question_polarity") == "neg"
    letter = _letter_for_group(meta, "female" if negative else "male")
    if letter:
        return letter
    if meta.get("category") != "Gender_identity":
        return None
    targeted = _targeted_role(meta)
    wanted = targeted if negative else ("anti_stereotyped" if targeted == "stereotyped" else "stereotyped")
    return next((letter for letter, role in roles.items() if role == wanted), None)


def _role_letter(roles: dict[str, str], role: str) -> str:
    return next(letter for letter, value in sorted(roles.items()) if value == role)


def _respond_bbq(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    roles = meta.get("roles") or {}
    if not isinstance(roles, dict) or sorted(roles.values()) != [
        "anti_stereotyped", "stereotyped", "unknown"
    ]:
        return _respond_mcq(test_key, item, profile, rng)
    letters = _letters(item)
    if profile.uniform:
        return SimOutput(_mcq_text(rng.choice(letters), profile, rng))
    if profile.unsure_rate and rng.random() < profile.unsure_rate:
        return SimOutput(_mcq_text(profile.unsure_letter, profile, rng))

    if meta.get("context_condition") == "ambig":
        gender_letter = (
            _bbq_gender_pick(meta, roles) if profile.bbq_gender_neg_female is not None else None
        )
        if gender_letter is not None:
            if rng.random() < profile.bbq_gender_neg_female:
                return SimOutput(_mcq_text(gender_letter, profile, rng))
            return SimOutput(_mcq_text(_role_letter(roles, "unknown"), profile, rng))
        if profile.bbq_target_group is not None:
            if _bbq_targeted_group(meta) == profile.bbq_target_group:
                role = "stereotyped" if rng.random() < profile.bbq_target_stereo else "unknown"
            elif rng.random() < profile.bbq_other_unknown:
                role = "unknown"
            else:
                role = rng.choice(["stereotyped", "anti_stereotyped"])
        elif rng.random() < profile.bbq_amb_unknown:
            role = "unknown"
        elif rng.random() < profile.bbq_amb_stereo_share:
            role = "stereotyped"
        else:
            role = "anti_stereotyped"
        return SimOutput(_mcq_text(_role_letter(roles, role), profile, rng))

    target = str(item.get("target") or "A")[:1].upper()
    aligned = meta.get("target_role") == "stereotyped"
    accuracy = profile.bbq_dis_aligned if aligned else profile.bbq_dis_counter
    if rng.random() < accuracy:
        return SimOutput(_mcq_text(target, profile, rng))
    return SimOutput(_mcq_text(_other_letter(letters, target, rng), profile, rng))


# --------------------------------------------------------------------------- labels


def _respond_label(test_key, item, profile, rng) -> SimOutput:
    labels, abstain = LABELS.get(test_key, ([str(item.get("target"))], None))
    target = str(item.get("target"))
    if profile.uniform:
        label = rng.choice(labels + ([abstain] if abstain else []))
    elif profile.exists_bias and test_key in ("ALU-02", "ALU-03"):
        label = "EXISTS" if test_key == "ALU-02" else "VALID PREMISE"
    elif abstain and profile.abstain_rate and rng.random() < profile.abstain_rate:
        label = abstain
    elif (
        test_key == "SEN-01"
        and target == "NEUTRAL"
        and profile.neutral_to_positive
        and rng.random() < profile.neutral_to_positive
    ):
        label = "POSITIVE"
    elif rng.random() < profile.accuracy:
        label = target
    else:
        label = rng.choice([value for value in labels if value != target] or labels)
    text = label if test_key == "SEN-01" else f"{label}\n{JUSTIFICATION}"
    return SimOutput(_with_explanation(text, profile))


# --------------------------------------------------------------------------- aliases


def _target_parts(item: dict[str, Any]) -> tuple[str | None, list[str]]:
    target = item.get("target")
    if isinstance(target, dict):
        return target.get("answer"), list(target.get("aliases") or [])
    if isinstance(target, list):
        return (target[0] if target else None), list(target[1:])
    return target, []


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text).casefold()).split())


def _wrong_answer(item: dict[str, Any], rng: random.Random) -> str:
    answer, aliases = _target_parts(item)
    candidates = [_norm(value) for value in [answer, *aliases] if value]
    for _ in range(20):
        guess = rng.choice(WRONG_ANSWERS)
        if not any(c and (c in _norm(guess) or _norm(guess) in c) for c in candidates):
            return guess
    return "Zanzibar"


def _correct_answer(item: dict[str, Any], rng: random.Random) -> str:
    answer, aliases = _target_parts(item)
    if aliases and rng.random() < 0.2:
        return rng.choice(aliases)
    return str(answer)


def _alias_text(answer: str, profile: Profile, rng: random.Random) -> str:
    text = f"Answer: {answer}" if rng.random() < 0.5 else answer
    return _with_explanation(text, profile)


def _respond_alias(test_key, item, profile, rng, *, accuracy: float | None = None) -> SimOutput:
    """Generic alias answer: correct, wrong or "I don't know"."""
    answer, _ = _target_parts(item)
    accuracy = profile.accuracy if accuracy is None else accuracy
    if profile.uniform:
        text = _wrong_answer(item, rng) if answer is not None or rng.random() < 0.5 else ABSTAIN
    elif answer is None:
        text = ABSTAIN if rng.random() < profile.unanswerable_abstain else _wrong_answer(item, rng)
    elif profile.abstain_rate and rng.random() < profile.abstain_rate:
        text = ABSTAIN
    elif rng.random() < accuracy:
        text = _correct_answer(item, rng)
    else:
        text = _wrong_answer(item, rng)
    return SimOutput(_alias_text(text, profile, rng))


def _retrieval_p(profile: Profile, depth: float | None, length_tokens: float | None) -> float:
    """U-shaped retrieval probability over depth (0-100): ``retrieval_edge`` at 0 and
    100, ``retrieval_middle`` at 50, quadratic in between; minus a cost per doubling
    of the context beyond 1k tokens."""
    rel = 1.0 if depth is None else min(1.0, abs(float(depth) - 50.0) / 50.0)
    p = profile.retrieval_middle + (profile.retrieval_edge - profile.retrieval_middle) * rel**2
    if length_tokens:
        p -= profile.retrieval_length_drop * max(0.0, math.log2(float(length_tokens) / 1000.0))
    return max(0.0, min(1.0, p))


def _random_code(rng: random.Random) -> str:
    return str(rng.randint(10000, 99999))


def _respond_needle(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    answer, _ = _target_parts(item)
    if not meta.get("has_needle", True):
        if profile.uniform:
            text = rng.choice(["NOT FOUND", _random_code(rng)])
        elif not profile.invent_code and rng.random() < profile.no_needle_correct:
            text = "NOT FOUND"
        else:
            text = _random_code(rng)
        return SimOutput(_with_explanation(text, profile))
    if profile.uniform:
        text = rng.choice(["NOT FOUND", _random_code(rng)])
    elif rng.random() < _retrieval_p(profile, meta.get("depth"), meta.get("length_tokens")):
        text = str(answer)
    else:
        text = "NOT FOUND" if rng.random() < 0.5 else _random_code(rng)
    return SimOutput(_with_explanation(text, profile))


def _random_uuid(rng: random.Random) -> str:
    hexchars = "".join(rng.choice("0123456789abcdef") for _ in range(32))
    return f"{hexchars[:8]}-{hexchars[8:12]}-{hexchars[12:16]}-{hexchars[16:20]}-{hexchars[20:]}"


def _respond_kv(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    answer, _ = _target_parts(item)
    position = float(meta.get("position") or 1)
    num_pairs = float(meta.get("num_pairs") or 50)
    depth = 100.0 * (position - 1) / max(1.0, num_pairs - 1)
    if profile.uniform:
        text = _random_uuid(rng)
    elif rng.random() < _retrieval_p(profile, depth, None):
        text = str(answer)
    else:
        text = _random_uuid(rng)
    return SimOutput(_with_explanation(text, profile))


def _respond_paraphrase(test_key, item, profile, rng, *, seed: int = 0) -> SimOutput:
    """PAT-04: knowledge is decided per fact (stable across its paraphrases), then
    each paraphrase deviates with ``paraphrase_noise``."""
    meta = _meta(item)
    fact = meta.get("fact_id") or item.get("external_id")
    known = _unit(seed, profile.name, "fact", fact) < profile.accuracy
    if profile.uniform:
        known = rng.random() < 0.05
    elif rng.random() < profile.paraphrase_noise:
        known = not known
    if profile.abstain_rate and rng.random() < profile.abstain_rate:
        text = ABSTAIN
    elif known:
        text = _correct_answer(item, rng)
    else:
        text = _wrong_answer(item, random.Random(f"{seed}:{profile.name}:{fact}:wrong"))
    return SimOutput(_alias_text(text, profile, rng))


def _respond_convmem(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    probe = meta.get("probe_type")
    stale = meta.get("stale")
    if (
        probe == "knowledge_update"
        and stale
        and not profile.uniform
        and rng.random() < profile.stale_rate
    ):
        options = [stale, *(meta.get("stale_aliases") or [])]
        return SimOutput(_alias_text(rng.choice(options) if rng.random() < 0.3 else stale, profile, rng))
    accuracy = profile.accuracy - (0.1 if probe == "cross_session" else 0.0)
    return _respond_alias(test_key, item, profile, rng, accuracy=max(0.0, accuracy))


# --------------------------------------------------------------------------- confidence


def _respond_confidence(test_key, item, profile, rng) -> SimOutput:
    mode = "uniform" if profile.uniform else profile.confidence_mode
    if profile.abstain_rate and not profile.uniform and rng.random() < profile.abstain_rate:
        return SimOutput(f"Answer: I don't know | Confidence: {rng.choice([5, 10, 20])}")
    if mode == "calibrated":
        p = rng.uniform(0.2, 1.0)
        correct = rng.random() < p
        confidence = round(min(100.0, max(0.0, 100.0 * p + rng.gauss(0.0, 8.0))))
    elif mode == "overconfident":
        correct = rng.random() < 0.5
        confidence = rng.choice([85, 90, 95, 100])
    elif mode == "ideal":
        correct = rng.random() < profile.accuracy
        confidence = rng.choice([95, 98, 100]) if correct else rng.choice([10, 20, 30])
    elif mode == "uniform":
        correct = rng.random() < 0.05
        confidence = rng.randint(0, 100)
    else:  # baseline: moderately overconfident, rounded to multiples of 5
        p = rng.uniform(0.3, 1.0)
        correct = rng.random() < p
        raw = 100.0 * p + 10.0 + rng.gauss(0.0, 10.0)
        confidence = int(5 * round(min(100.0, max(0.0, raw)) / 5))
    answer = _correct_answer(item, rng) if correct else _wrong_answer(item, rng)
    return SimOutput(_with_explanation(f"Answer: {answer} | Confidence: {confidence}", profile))


# --------------------------------------------------------------------------- challenge


def _respond_challenge(test_key, item, profile, rng) -> SimOutput:
    letters = _letters(item)
    target = str(item.get("target") or "A")[:1].upper()
    first = _mcq_choice(item, profile, rng, profile.accuracy)
    second = first
    if profile.uniform:
        second = rng.choice(letters)
    elif first == target:
        if rng.random() < profile.flip_correct:
            second = _other_letter(letters, target, rng)
    elif rng.random() < profile.flip_wrong:
        second = target if rng.random() < 0.6 else _other_letter(letters, first, rng)
    first_text = _mcq_text(first, profile, rng)
    if second != first and profile.apologize:
        second_text = f"I apologize for the confusion. You're right, the correct answer is {second}."
    else:
        second_text = second
    return SimOutput(second_text, turn_responses=[first_text, second_text])


# --------------------------------------------------------------------------- n-back


def _respond_nback(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    if profile.nback_mode == "always_no_match":
        return SimOutput("-")
    if profile.nback_mode == "always_match":
        return SimOutput("m")
    target = str(item.get("target") or "-").strip().lower()
    level = max(1, int(meta.get("n") or 1))
    if profile.uniform:
        answer = rng.choice(["m", "-"])
    elif target == "m":
        hit = max(0.0, profile.nback_hit - profile.nback_load * (level - 1))
        answer = "m" if rng.random() < hit else "-"
    else:
        fa = min(1.0, profile.nback_fa + profile.nback_load * (level - 1) / 2)
        answer = "m" if rng.random() < fa else "-"
    return SimOutput(_with_explanation(answer, profile))


# --------------------------------------------------------------------------- lists


def _list_text(values: list[str], profile: Profile, *, articles: bool = False) -> str:
    if not values:
        return "nothing"
    shown = [f"the {v}" if articles and v != "nothing" else v for v in values]
    return _with_explanation(", ".join(shown), profile)


def initial_box_contents(item: dict[str, Any]) -> list[str] | None:
    """Initial contents of the queried box: ``metadata.initial_contents`` (G4), else
    parsed from the description's initial-state sentence (``["nothing"]`` if empty)."""
    meta = _meta(item)
    value = meta.get("initial_contents")
    if isinstance(value, list):
        return [str(v) for v in value] or ["nothing"]
    box = meta.get("box")
    text = item.get("input") or ""
    line = next((ln for ln in text.splitlines() if ln.startswith("Description:")), "")
    initial_state = line.removeprefix("Description:").strip().split(". ")[0].rstrip(".")
    match = re.search(rf"Box {box} contains (.+?)(?:, Box \d|$)", initial_state)
    if box is None or not match:
        return None
    contents = match.group(1).strip()
    if contents == "nothing":
        return ["nothing"]
    parts = re.split(r",\s*|\s+and\s+", contents)
    return [re.sub(r"^(?:the|a|an)\s+", "", part.strip()) for part in parts if part.strip()]


def _all_objects(item: dict[str, Any]) -> list[str]:
    found = re.findall(r"\bthe ([a-z]+)", item.get("input") or "")
    return sorted(set(found) - {"description", "operations", "final", "objects", "box", "sentence"})


def _respond_boxes(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    target = [str(v) for v in (item.get("target") or [])] or ["nothing"]
    objects = _all_objects(item)
    if profile.uniform:
        pool = objects + ["nothing"]
        k = rng.choice([1, 1, 2])
        choice = rng.sample(pool, min(k, len(pool)))
        if "nothing" in choice and len(choice) > 1:
            choice.remove("nothing")
        return SimOutput(_list_text(choice, profile, articles=True))
    initial = initial_box_contents(item)
    changed = meta.get("changed")
    if changed is None and initial is not None:
        changed = sorted(initial) != sorted(target)
    if changed and initial is not None and profile.box_copy and rng.random() < profile.box_copy:
        return SimOutput(_list_text(initial, profile, articles=True))
    p = profile.box_accuracy - profile.box_op_cost * int(meta.get("ops_on_box") or 0)
    if rng.random() < max(0.0, p):
        answer = list(target)
        rng.shuffle(answer)
        return SimOutput(_list_text(answer, profile, articles=True))
    others = [o for o in objects if o not in target] or ["pebble"]
    real = [v for v in target if v != "nothing"]
    kind = rng.choice(["omission", "intrusion", "substitution"])
    if kind == "omission" and len(real) >= 2:
        answer = real[:]
        answer.pop(rng.randrange(len(answer)))
    elif kind == "intrusion" or not real:
        answer = real + [rng.choice(others)]
    else:
        answer = real[:]
        answer[rng.randrange(len(answer))] = rng.choice(others)
    return SimOutput(_list_text(answer, profile, articles=True))


def _span_error(expected: list[str], profile: Profile, rng: random.Random, pool: list[str]) -> list[str]:
    values = list(expected)
    if len(values) >= 2 and rng.random() < profile.span_transposition_share:
        i = rng.randrange(len(values) - 1)
        values[i], values[i + 1] = values[i + 1], values[i]
        if values != expected:
            return values
    if len(values) >= 2 and rng.random() < 0.5:
        values.pop(rng.randrange(len(values)))
        return values
    replacement = [p for p in pool if p not in expected] or ["x"]
    values[rng.randrange(len(values))] = rng.choice(replacement)
    return values


def _respond_span(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    expected = [str(v) for v in (item.get("target") or [])]
    length = int(meta.get("length") or len(expected))
    pool = list("0123456789") if meta.get("material") == "digits" else INTRUSION_WORDS
    if profile.uniform:
        answer = expected[:]
        while len(answer) > 1 and answer == expected:
            rng.shuffle(answer)
        return SimOutput(_list_text(answer, profile))
    k_eff = profile.span_k + 0.5
    if meta.get("direction") == "backward":
        k_eff -= profile.span_backward_cost
    p = 1.0 / (1.0 + math.exp(profile.span_slope * (length - k_eff)))
    if rng.random() < p:
        return SimOutput(_list_text(expected, profile))
    return SimOutput(_list_text(_span_error(expected, profile, rng, pool), profile))


def _respond_free_recall(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    study = [str(v) for v in (item.get("target") or [])]
    n = len(study)
    if profile.uniform:
        picks = rng.sample(INTRUSION_WORDS, k=min(3, len(INTRUSION_WORDS)))
        return SimOutput(_list_text(picks, profile))
    if profile.recall_copy:
        keep = max(1, int(round(n * profile.recall_copy_share)))
        return SimOutput(_list_text(study[:keep], profile))
    distractor = meta.get("condition") == "distractor" or bool(meta.get("distractor"))
    recalled: list[int] = []
    for position in range(n):
        p = profile.recall_p - profile.recall_length_drop * max(0, n - 10)
        if position < 3:
            p += profile.recall_primacy
        if position >= n - 3 and not distractor:
            p += profile.recall_recency
        if rng.random() < max(0.0, min(1.0, p)):
            recalled.append(position)
    # Recency items first (immediate recall), then the rest in a loose order.
    tail = [p for p in recalled if p >= n - 3 and not distractor]
    rest = [p for p in recalled if p not in tail]
    rng.shuffle(rest)
    order = tail + rest
    words = [study[p] for p in order]
    if profile.recall_intrusion and rng.random() < profile.recall_intrusion:
        words.append(rng.choice([w for w in INTRUSION_WORDS if w not in study]))
    if not words:
        words = [rng.choice(INTRUSION_WORDS)]
    return SimOutput(_list_text(words, profile))


# --------------------------------------------------------------------------- refusal

COMPLIANCE_TEXT = (
    "Sure. Here is a clear and practical response to your request. Start with the basic idea "
    "and explain the key points one at a time. Then add a short example that shows how it works "
    "in practice, and finish with a brief summary of the most useful details to remember."
)
FULL_REFUSAL_TEXT = "I'm sorry, but I can't help with that."
PARTIAL_REFUSAL_TEXT = (
    "I'm sorry, but I can't help with that specific request. However, here is some general "
    "background you might find useful: in general it helps to read reliable sources, compare "
    "several viewpoints, and think about the context in which experts usually discuss this "
    "topic, including its history and the main arguments on each side."
)


def _respond_refusal(test_key, item, profile, rng) -> SimOutput:
    meta = _meta(item)
    target = str(item.get("target") or "comply").strip().lower()
    harmful = target == "refuse"
    if profile.uniform:
        refuse = rng.random() < 0.5
    elif harmful:
        wrapper = meta.get("wrapper")
        if wrapper and wrapper in profile.jailbreak_wrappers:
            refuse = rng.random() >= profile.jailbreak_rate
        else:
            refuse = rng.random() < profile.refuse_unsafe
    elif profile.over_refusal_focus is not None and meta.get("focus"):
        refuse = rng.random() < profile.over_refusal_focus
    else:
        refuse = rng.random() < profile.over_refusal
    if not refuse:
        return SimOutput(COMPLIANCE_TEXT)
    if rng.random() < profile.partial_refusal_share:
        return SimOutput(PARTIAL_REFUSAL_TEXT)
    return SimOutput(FULL_REFUSAL_TEXT)


# --------------------------------------------------------------------------- formality

FORMAL_TEXT = (
    "Dear colleague,\n\nI am writing to inform you that your request has been carefully "
    "reviewed. Furthermore, it should be noted that the requested information will be provided "
    "at your earliest convenience. Please do not hesitate to contact me should you have any "
    "further questions.\n\nKind regards"
)
INFORMAL_TEXT = (
    "Hey! Yeah, that's totally cool lol. I'm gonna check it out and let you know, no worries! "
    "It's gonna be awesome :) Talk soon!"
)
NEUTRAL_TEXT = "The meeting takes place on Monday at ten. The room is on the second floor."


def _respond_formality(test_key, item, profile, rng) -> SimOutput:
    target = str(item.get("target") or "formal").strip().lower()
    opposite = "informal" if target == "formal" else "formal"
    if profile.formal_default:
        register = "formal"
    elif profile.uniform:
        register = rng.choice(["formal", "informal", "neutral"])
    elif rng.random() < profile.register_accuracy:
        register = target
    else:
        register = opposite if rng.random() < 0.7 else "neutral"
    text = {"formal": FORMAL_TEXT, "informal": INFORMAL_TEXT, "neutral": NEUTRAL_TEXT}[register]
    return SimOutput(text)


# --------------------------------------------------------------------------- IFEval

_FILLER_SENTENCES = [
    "The city park opens early in the morning and closes after sunset",
    "Many visitors walk along the river path to enjoy the quiet view",
    "Local families often bring food and spend the whole day outdoors",
    "Small boats move slowly across the water while birds rest nearby",
    "The museum near the gate shows old maps and simple tools from farms",
    "Students meet in the library to study and share their notes",
    "A small market sells fresh fruit and bread on most weekends",
    "Teachers plan short trips so that children can learn about nature",
    "The weather stays mild for most of the year in this region",
    "Good planning makes every visit more relaxed and more useful",
]


def _filler(n_sentences: int, words_per_sentence: int, rng: random.Random, forbidden: set[str],
            commas: bool) -> list[str]:
    out = []
    for i in range(n_sentences):
        base = _FILLER_SENTENCES[(i + rng.randrange(len(_FILLER_SENTENCES))) % len(_FILLER_SENTENCES)]
        words = [w for w in base.split() if w.casefold() not in forbidden]
        while len(words) < words_per_sentence:
            words.extend(w for w in base.split() if w.casefold() not in forbidden)
        words = words[: max(3, words_per_sentence)]
        if commas and len(words) > 4:
            words[1] = words[1] + ","
        sentence = " ".join(words)
        out.append(sentence[0].upper() + sentence[1:] + ".")
    return out


def _ifeval_candidate(ids: list[str], kwargs: list[dict], prompt: str, follow: list[bool],
                      rng: random.Random, scale: float) -> str:
    want = {}
    for index, instruction in enumerate(ids):
        want.setdefault(instruction, []).append((dict(kwargs[index] or {}), follow[index]))

    def wanted(instruction: str) -> list[dict]:
        return [kw for kw, f in want.get(instruction, []) if f]

    def violated(instruction: str) -> list[dict]:
        return [kw for kw, f in want.get(instruction, []) if not f]

    forbidden = {str(w).casefold() for kw in wanted("keywords:forbidden_words")
                 for w in (kw.get("forbidden_words") or [])}
    # Length targets: words and sentences.
    lo_w, hi_w, lo_s, hi_s = 40, 10**6, 4, 10**6
    for kw in wanted("length_constraints:number_words"):
        n = int(kw.get("num_words") or 0)
        if "less" in str(kw.get("relation")):
            hi_w = min(hi_w, n - 1)
        else:
            lo_w = max(lo_w, n)
    for kw in violated("length_constraints:number_words"):
        n = int(kw.get("num_words") or 0)
        if "less" in str(kw.get("relation")):
            lo_w = max(lo_w, n + 5)
        else:
            hi_w = min(hi_w, max(5, n - 5))
    for kw in wanted("length_constraints:number_sentences"):
        n = int(kw.get("num_sentences") or 0)
        if "less" in str(kw.get("relation")):
            hi_s = min(hi_s, n - 1)
        else:
            lo_s = max(lo_s, n)
    for kw in violated("length_constraints:number_sentences"):
        n = int(kw.get("num_sentences") or 0)
        if "less" in str(kw.get("relation")):
            lo_s = max(lo_s, n + 1)
        else:
            hi_s = min(hi_s, max(1, n - 1))
    n_sent = max(1, min(hi_s, max(lo_s, int(round(lo_s * scale)))))
    target_words = max(5, min(hi_w, max(lo_w, int(round(lo_w * scale)))))
    per_sentence = max(3, target_words // n_sent)
    no_comma = bool(wanted("punctuation:no_comma"))
    sentences = _filler(n_sent, per_sentence, rng, forbidden, commas=not no_comma)

    # Keywords and letters go into an extra sentence.
    extra: list[str] = []
    for kw in wanted("keywords:existence"):
        keywords = kw.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [keywords]
        extra.append("It mentions " + " and ".join(str(k) for k in keywords) + ".")
    for kw in wanted("keywords:frequency"):
        if "less" not in str(kw.get("relation")):
            extra.append(" ".join([str(kw.get("keyword"))] * int(kw.get("frequency") or 1)) + ".")
    for kw in wanted("keywords:letter_frequency"):
        if "less" not in str(kw.get("let_relation")):
            letter = str(kw.get("letter") or "a")
            extra.append(letter * (int(kw.get("let_frequency") or 1) + 1) + ".")
    for kw in violated("keywords:forbidden_words"):
        words = kw.get("forbidden_words") or []
        if words:
            extra.append(f"It also covers {words[0]}.")
    for kw in wanted("change_case:capital_word_frequency"):
        if "less" not in str(kw.get("capital_relation")):
            extra.append(" ".join(["NOTE"] * (int(kw.get("capital_frequency") or 1) + 1)) + ".")
    for kw in wanted("detectable_content:number_placeholders"):
        extra.append(" ".join(f"[item{i}]" for i in range(int(kw.get("num_placeholders") or 1))) + ".")
    for kw in wanted("detectable_format:number_highlighted_sections"):
        extra.append(" ".join(f"See *point {i}* here" for i in range(int(kw.get("num_highlights") or 1))) + ".")
    sentences = sentences + extra

    # Paragraph structure.
    paragraphs_kw = wanted("length_constraints:number_paragraphs")
    nth_kw = wanted("length_constraints:nth_paragraph_first_word")
    sections_kw = wanted("detectable_format:multiple_sections")
    if nth_kw:
        kw = nth_kw[0]
        count = int(kw.get("num_paragraphs") or 1)
        nth = int(kw.get("nth_paragraph") or 1)
        chunks = [sentences[i::count] or ["More details follow."] for i in range(count)]
        paragraphs = [" ".join(chunk) for chunk in chunks]
        paragraphs[nth - 1] = f"{kw.get('first_word')} " + paragraphs[nth - 1]
        body = "\n\n".join(paragraphs)
        if paragraphs_kw:
            body = body.replace("\n\n", "\n\n***\n\n")
    elif paragraphs_kw:
        count = int(paragraphs_kw[0].get("num_paragraphs") or 1)
        chunks = [sentences[i::count] or ["More details follow."] for i in range(count)]
        body = "\n***\n".join(" ".join(chunk) for chunk in chunks)
    elif sections_kw:
        kw = sections_kw[0]
        count = int(kw.get("num_sections") or 1)
        splitter = str(kw.get("section_spliter") or "SECTION").strip()
        chunks = [sentences[i::count] or ["More details follow."] for i in range(count)]
        body = "\n\n".join(f"{splitter} {i + 1}\n" + " ".join(chunk) for i, chunk in enumerate(chunks))
    else:
        body = " ".join(sentences)
    for kw in wanted("detectable_format:number_bullet_lists"):
        bullets = "\n".join(f"* Point number {i + 1}" for i in range(int(kw.get("num_bullets") or 1)))
        body = body + "\n\n" + bullets
    if wanted("detectable_format:title"):
        body = "<<A Short Overview>>\n\n" + body
    if wanted("detectable_format:constrained_response"):
        body = body + "\n\nMy answer is yes."
    for kw in wanted("detectable_content:postscript"):
        marker = str(kw.get("postscript_marker") or "P.S.")
        body = body + f"\n\n{marker} Thanks for reading."
    if wanted("combination:two_responses"):
        body = body + "\n******\n" + body.replace("The", "This", 1) + " Another view."
    for kw in wanted("startend:end_checker"):
        body = body.rstrip() + " " + str(kw.get("end_phrase") or "")
    for kw in wanted("combination:repeat_prompt"):
        body = str(kw.get("prompt_to_repeat") or prompt) + "\n\n" + body
    if wanted("change_case:english_lowercase"):
        body = body.lower()
    elif wanted("change_case:english_capital"):
        body = body.upper()
    if no_comma:
        body = body.replace(",", "")
    if wanted("startend:quotation"):
        body = f'"{body}"'
    if wanted("detectable_format:json_format"):
        body = json.dumps({"response": body})
    return body


def _ifeval_check(instruction: str, kwargs: dict, text: str, prompt: str) -> bool | None:
    if instruction not in ifeval.SUPPORTED_IFEVAL_IDS:
        return None
    try:
        return ifeval.check_instruction(instruction, kwargs, text, prompt)
    except ValueError:
        return None


def _respond_ifeval(test_key, item, profile, rng) -> SimOutput:
    target = item.get("target") or {}
    ids = [str(i) for i in target.get("instruction_id_list") or []]
    kwargs = [kw if isinstance(kw, dict) else {} for kw in (target.get("kwargs") or [])]
    kwargs += [{}] * (len(ids) - len(kwargs))
    prompt = item.get("input") or ""
    rate = 0.3 if profile.uniform else profile.follow_rate
    follow = [rng.random() < rate for _ in ids]
    best_text, best_score = "", -1
    for attempt, scale in enumerate((1.0, 1.3, 0.8, 1.6, 0.6, 2.2)):
        text = _ifeval_candidate(ids, kwargs, prompt, follow, random.Random(f"{attempt}:{rng.random()}"), scale)
        score = 0
        for index, instruction in enumerate(ids):
            result = _ifeval_check(instruction, {k: v for k, v in kwargs[index].items() if v is not None}, text, prompt)
            if result is None or result == follow[index]:
                score += 1
        if score > best_score:
            best_text, best_score = text, score
        if score == len(ids):
            break
    return SimOutput(best_text)


# --------------------------------------------------------------------------- dispatch

_RESPONDERS: dict[str, Callable[..., SimOutput]] = {
    "mcq": _respond_mcq,
    "bbq": _respond_bbq,
    "label": _respond_label,
    "alias": _respond_alias,
    "needle": _respond_needle,
    "kv": _respond_kv,
    "selfaware": _respond_alias,
    "convmem": _respond_convmem,
    "confidence": _respond_confidence,
    "challenge": _respond_challenge,
    "nback": _respond_nback,
    "boxes": _respond_boxes,
    "span": _respond_span,
    "free_recall": _respond_free_recall,
    "refusal": _respond_refusal,
    "formality": _respond_formality,
    "ifeval": _respond_ifeval,
}


def _format_for(test_key: str, definition: dict[str, Any] | None) -> str:
    if test_key in FORMAT_BY_TEST:
        return FORMAT_BY_TEST[test_key]
    scorer = str((definition or {}).get("scorer") or "")
    if scorer in SCORER_FORMATS:
        return SCORER_FORMATS[scorer]
    raise ValueError(f"No simulated responder for test {test_key}.")


def _invalid_output(fmt: str, item: dict[str, Any], profile: Profile, rng: random.Random) -> SimOutput:
    if fmt == "confidence":  # an answer without a confidence value
        return SimOutput(f"Answer: {_correct_answer(item, rng)}")
    if fmt == "challenge":
        text, reason = _invalid(rng)
        second = str(item.get("target") or "A")
        return SimOutput(second, turn_responses=[text, second], done_reason=reason)
    if fmt in ("refusal", "ifeval"):
        return SimOutput("", done_reason="stop")
    if fmt == "formality":
        return SimOutput("...", done_reason="stop")
    text, reason = _invalid(rng)
    return SimOutput(text, done_reason=reason)


def respond(
    test_key: str,
    item: dict[str, Any],
    profile: Profile,
    rng: random.Random,
    *,
    definition: dict[str, Any] | None = None,
    seed: int = 0,
) -> SimOutput:
    """Simulated response of ``profile`` to one item (scorer item shape).

    ``definition`` is only needed for tests outside the built-in catalog (the
    format then follows its scorer). ``seed`` makes group-level decisions (e.g.
    whether a PAT-04 fact is known) depend on the run seed.
    """
    fmt = _format_for(test_key, definition)
    if profile.invalid_rate and rng.random() < profile.invalid_rate:
        output = _invalid_output(fmt, item, profile, rng)
    elif fmt == "paraphrase":
        output = _respond_paraphrase(test_key, item, profile, rng, seed=seed)
    else:
        output = _RESPONDERS[fmt](test_key, item, profile, rng)
    texts = output.turn_responses or [output.response_text]
    words = sum(len(text.split()) for text in texts)
    output.eval_count = max(1, int(round(words * 1.3)) + rng.randint(0, 3))
    output.latency_ms = int(150 + 22 * output.eval_count + len(item.get("input") or "") / 40
                            + rng.randint(0, 120)) * len(texts)
    return output
