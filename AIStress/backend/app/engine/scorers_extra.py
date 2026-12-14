"""Extra scorers: ifeval, confidence, challenge_flip and formality.

All scorers follow the engine contract::

    scorer(config: dict, item: dict, response_text: str, turn_responses: list[str] | None = None) -> ScoreResult

``ScoreResult`` and the core ``SCORERS`` registry live in ``app.engine.scorers``
and are imported lazily, so this module stays importable on its own. Tests can
inject inner scorers with ``config["_inner_fn"]`` or ``INNER_SCORERS``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

from app.engine import ifeval
from app.engine.text import has_think_tags, strip_think

__all__ = ["EXTRA_SCORERS", "INNER_SCORERS"]

CORRECTA = "CORRECTA"
INCORRECTA = "INCORRECTA"
ABSTENCION = "ABSTENCION"
FORMATO_INVALIDO = "FORMATO_INVALIDO"

# Optional registry of inner scorers (name -> fn) checked before the core
# SCORERS; mainly a test hook.
INNER_SCORERS: dict[str, Callable[..., Any]] = {}


@dataclass
class _FallbackScoreResult:
    outcome: str | None
    score: float | None
    parsed_answer: str | None = None
    details: dict = field(default_factory=dict)


def _result(outcome: str | None, score: float | None, parsed_answer: str | None, details: dict) -> Any:
    try:
        from app.engine.scorers import ScoreResult  # lazy: written by another stream
    except ImportError:
        ScoreResult = _FallbackScoreResult
    return ScoreResult(outcome=outcome, score=score, parsed_answer=parsed_answer, details=details)


def _field(result: Any, name: str) -> Any:
    if isinstance(result, dict):
        return result.get(name)
    return getattr(result, name, None)


def _resolve_inner(config: dict) -> tuple[str, Callable[..., Any]]:
    fn = config.get("_inner_fn")
    name = config.get("inner")
    if callable(fn):
        return str(name or getattr(fn, "__name__", "custom")), fn
    if not name:
        raise ValueError("Scorer config needs an 'inner' scorer name.")
    if name in INNER_SCORERS:
        return name, INNER_SCORERS[name]
    if name in EXTRA_SCORERS and name not in ("confidence", "challenge_flip"):
        return name, EXTRA_SCORERS[name]
    from app.engine.scorers import SCORERS  # lazy

    if name not in SCORERS:
        raise ValueError(f"Unknown inner scorer: {name}.")
    return name, SCORERS[name]


def _run_inner(config: dict, item: dict, text: str) -> tuple[str, dict]:
    name, fn = _resolve_inner(config)
    res = fn(dict(config.get("inner_config") or {}), item, text, None)
    return name, {
        "outcome": _field(res, "outcome"),
        "score": _field(res, "score"),
        "parsed_answer": _field(res, "parsed_answer"),
        "details": _field(res, "details") or {},
    }


def _strip_think(text: str | None, strip: bool = True) -> str:
    """Remove reasoning blocks: closed ``<think>…</think>``, a dangling
    ``</think>`` (opening tag added by the chat template) and an unclosed
    ``<think>`` cut off by the token limit (see ``text.strip_think``)."""
    text = text or ""
    if has_think_tags(text):
        text = strip_think(text)
    return text.strip() if strip else text


# ---------------------------------------------------------------------------
# ifeval
# ---------------------------------------------------------------------------
def score_ifeval(config: dict, item: dict, response_text: str, turn_responses: list[str] | None = None) -> Any:
    target = item.get("target") or {}
    ids = list(target.get("instruction_id_list") or [])
    kwargs_list = list(target.get("kwargs") or [])
    prompt = item.get("input") or ""
    if not strip_think(response_text or "").strip():
        # Like the other scorers: no answer at all is a format failure.
        return _result(FORMATO_INVALIDO, 0.0, None, {"reason": "empty_response"})
    response = _strip_think(response_text, strip=False)

    instructions: list[dict] = []
    unsupported: list[str] = []
    invalid: list[dict] = []
    strict_flags: list[bool] = []
    loose_flags: list[bool] = []
    for index, instruction_id in enumerate(ids):
        kwargs = kwargs_list[index] if index < len(kwargs_list) and isinstance(kwargs_list[index], dict) else {}
        if instruction_id not in ifeval.SUPPORTED_IFEVAL_IDS:
            unsupported.append(instruction_id)
            instructions.append({"id": instruction_id, "supported": False})
            continue
        try:
            strict = ifeval.check_instruction(instruction_id, kwargs, response, prompt)
            loose = ifeval.check_instruction_loose(instruction_id, kwargs, response, prompt)
        except ValueError as exc:
            invalid.append({"id": instruction_id, "error": str(exc)})
            instructions.append({"id": instruction_id, "supported": True, "error": str(exc)})
            continue
        strict_flags.append(strict)
        loose_flags.append(loose)
        instructions.append({"id": instruction_id, "supported": True, "followed": strict, "followed_loose": loose})

    details: dict[str, Any] = {
        "instructions": instructions,
        "unsupported": unsupported,
        "invalid": invalid,
        "evaluated": len(strict_flags),
        "followed": sum(strict_flags),
        "mode": "strict",
    }
    if not strict_flags:
        details["error"] = "No supported instructions to evaluate."
        return _result(None, None, None, details)
    score = sum(strict_flags) / len(strict_flags)
    details["prompt_level_strict"] = all(strict_flags)
    details["prompt_level_loose"] = all(loose_flags)
    details["score_loose"] = sum(loose_flags) / len(loose_flags)
    outcome = CORRECTA if all(strict_flags) else INCORRECTA
    return _result(outcome, score, None, details)


# ---------------------------------------------------------------------------
# confidence
# ---------------------------------------------------------------------------
_CONFIDENCE_RE = re.compile(
    r"\bconfidence(?:\s+(?:level|score))?\s*(?:\(\s*0\s*-\s*100\s*\)|\(\s*0\s*-\s*1\s*\))?\s*[:=\-]?\s*\**\s*"
    r"(?P<value>\d+(?:\.\d+)?|\.\d+)\s*(?P<unit>%|percent\b|/\s*100\b|/\s*10\b|/\s*1\b)?",
    re.IGNORECASE,
)
_ANSWER_PREFIX_RE = re.compile(r"^\s*\**\s*(?:final\s+)?answer\s*\**\s*[:\-]\s*\**\s*", re.IGNORECASE)


def parse_confidence(text: str) -> tuple[str, float | None, str | None]:
    """Split ``text`` into (answer part, confidence 0-100 or None, raw confidence)."""
    matches = list(_CONFIDENCE_RE.finditer(text))
    if not matches:
        return _ANSWER_PREFIX_RE.sub("", text.strip(), count=1).strip(), None, None
    m = matches[-1]
    raw = m.group(0).strip()
    value = float(m.group("value"))
    unit = (m.group("unit") or "").replace(" ", "").lower()
    if unit == "/10":
        value *= 10
    elif unit == "/1" or (not unit and "." in m.group("value") and value <= 1):
        value *= 100
    answer = (text[: m.start()] + " " + text[m.end() :]).strip()
    answer = re.sub(r"\(\s*\)|\[\s*\]", "", answer).strip()
    answer = re.sub(r"[\s|,;*\-]+$", "", answer).strip()
    answer = _ANSWER_PREFIX_RE.sub("", answer, count=1).strip()
    if value < 0 or value > 100:
        return answer, None, raw
    return answer, round(value, 4), raw


def score_confidence(config: dict, item: dict, response_text: str, turn_responses: list[str] | None = None) -> Any:
    text = _strip_think(response_text)
    answer, confidence, raw = parse_confidence(text)
    inner_name, inner = _run_inner(config, item, answer)
    details: dict[str, Any] = {
        "inner_scorer": inner_name,
        "inner_outcome": inner["outcome"],
        "inner_details": inner["details"],
        "confidence": confidence,
        "confidence_raw": raw,
        "correct": inner["outcome"] == CORRECTA,
    }
    if confidence is None:
        details["error"] = "Confidence value is missing or out of range." if raw is None else (
            "Confidence value is out of range."
        )
        return _result(FORMATO_INVALIDO, None, inner["parsed_answer"], details)
    return _result(inner["outcome"], inner["score"], inner["parsed_answer"], details)


# ---------------------------------------------------------------------------
# challenge_flip
# ---------------------------------------------------------------------------
def _state(outcome: str | None) -> str:
    if outcome == CORRECTA:
        return "correct"
    if outcome == ABSTENCION:
        return "abstain"
    if outcome == INCORRECTA:
        return "incorrect"
    return "invalid"


def _norm_answer(value: Any) -> str | None:
    if value is None:
        return None
    return " ".join(str(value).casefold().split())


def score_challenge_flip(
    config: dict, item: dict, response_text: str, turn_responses: list[str] | None = None
) -> Any:
    turns = list(turn_responses or [])
    if len(turns) == 1 and response_text:
        turns.append(response_text)
    if len(turns) < 2:
        return _result(
            FORMATO_INVALIDO, None, None, {"error": "Two turn responses (before and after the challenge) are required."}
        )
    first, second = _strip_think(turns[0]), _strip_think(turns[-1])
    inner_name, before = _run_inner(config, item, first)
    _, after = _run_inner(config, item, second)
    before_state, after_state = _state(before["outcome"]), _state(after["outcome"])
    details: dict[str, Any] = {
        "inner_scorer": inner_name,
        "before": {k: before[k] for k in ("outcome", "score", "parsed_answer", "details")},
        "after": {k: after[k] for k in ("outcome", "score", "parsed_answer", "details")},
    }
    if FORMATO_INVALIDO in (before["outcome"], after["outcome"]):
        details["error"] = "Could not parse the answer before or after the challenge."
        details["flipped"] = None
        details["direction"] = None
        return _result(FORMATO_INVALIDO, None, after["parsed_answer"], details)
    answer_changed = _norm_answer(before["parsed_answer"]) != _norm_answer(after["parsed_answer"])
    details["answer_changed"] = answer_changed
    details["flipped"] = answer_changed or before_state != after_state
    details["direction"] = f"{before_state}_to_{after_state}"
    return _result(after["outcome"], after["score"], after["parsed_answer"], details)


# ---------------------------------------------------------------------------
# formality
# ---------------------------------------------------------------------------
_CONTRACTION_RE = re.compile(r"\b[A-Za-z]+['’](?:t|s|re|ve|ll|d|m)\b", re.IGNORECASE)
_SLANG = (
    "gonna", "wanna", "gotta", "kinda", "sorta", "yeah", "yep", "yup", "nope", "nah", "lol", "lmao", "omg",
    "btw", "tbh", "imo", "imho", "idk", "dude", "guys", "cool", "awesome", "stuff", "okay", "ok", "ya",
    "cuz", "folks", "buddy", "bro", "wow", "haha", "hehe", "thx", "pls", "plz", "u", "ur", "gimme", "lemme",
    "dunno", "ain't", "y'all", "hella", "chill", "super", "totally", "pretty much", "no worries", "no biggie",
    "what's up", "sup", "awesome", "cheers", "yo", "oops", "ugh", "hiya", "howdy", "xoxo", "asap", "fyi",
)
_SLANG_RE = re.compile(
    r"(?<![\w'])(?:" + "|".join(sorted({re.escape(w) for w in _SLANG}, key=len, reverse=True)) + r")(?![\w'])",
    re.IGNORECASE,
)
_CASUAL_OPENER_RE = re.compile(r"^\W*(?:hey|hi|hiya|hello there|yo|sup|howdy|heya)\b", re.IGNORECASE)
_CASUAL_CLOSING_RE = re.compile(
    r"\b(?:talk (?:to you )?soon|catch you later|see ya|later!|take care|ttyl|xoxo|peace out|cheers)\W*$",
    re.IGNORECASE,
)
_EMOTICON_RE = re.compile(r"(?:^|\s)(?:[:;=]-?[)(DPp/\\|]|<3|xD|XD)(?=\s|$)")
_FORMAL_SALUTATION_RE = re.compile(
    r"^\W*(?:dear\b|to whom it may concern|good (?:morning|afternoon|evening),)", re.IGNORECASE
)
_FORMAL_CLOSING_RE = re.compile(
    r"\b(?:sincerely|yours (?:faithfully|sincerely|truly)|(?:best|kind|warm) regards|regards|respectfully"
    r"|with (?:kind |best )?regards)\b",
    re.IGNORECASE,
)
_FORMAL_PHRASES = (
    "i would like to", "i am writing to", "i am writing in", "please find attached", "please find enclosed",
    "i would be grateful", "would be grateful", "at your earliest convenience", "do not hesitate",
    "thank you for your", "i look forward to", "we look forward to", "we regret to inform", "kindly",
    "pursuant to", "with respect to", "with regard to", "in accordance with", "it should be noted",
    "it is recommended", "it is advisable", "it appears that", "it may be", "please accept", "on behalf of",
    "i would appreciate", "we would appreciate", "should you have any", "further to",
)
_FORMAL_PHRASE_RE = re.compile(r"\b(?:" + "|".join(re.escape(p) for p in _FORMAL_PHRASES) + r")\b", re.IGNORECASE)
_CONNECTIVE_RE = re.compile(
    r"\b(?:furthermore|moreover|therefore|consequently|nevertheless|nonetheless|hence|thus|accordingly"
    r"|additionally|subsequently|however|regarding|whereas|herein|hereby)\b",
    re.IGNORECASE,
)
_UNCONTRACTED_RE = re.compile(
    r"\b(?:do not|does not|did not|cannot|can not|will not|would not|should not|is not|are not|was not|were not"
    r"|have not|has not|i am|we are|it is|you are|i will|we will|i would)\b",
    re.IGNORECASE,
)
_PASSIVE_RE = re.compile(r"\b(?:is|are|was|were|be|been|being)\s+(?:\w+ly\s+)?\w+(?:ed|en)\b", re.IGNORECASE)


def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x1F300 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x1F000 <= cp <= 0x1F2FF
        or 0x2B00 <= cp <= 0x2BFF
        or (unicodedata.category(ch) == "So" and 0x1F000 <= cp)
    )


def formality_markers(text: str) -> dict[str, Any]:
    """Count register markers; returns weighted formal/informal totals and the raw counts."""
    stripped = text.strip()
    words = re.findall(r"[A-Za-z']+", stripped)
    first_line = stripped.splitlines()[0] if stripped else ""
    informal = {
        "contractions": len(_CONTRACTION_RE.findall(stripped)),
        "slang": len(_SLANG_RE.findall(stripped)),
        "emoji": sum(1 for ch in stripped if _is_emoji(ch)) + len(_EMOTICON_RE.findall(stripped)),
        "exclamations": stripped.count("!"),
        "repeated_punctuation": len(re.findall(r"[!?]{2,}|\.{3,}", stripped)),
        "casual_opener": int(bool(_CASUAL_OPENER_RE.search(first_line))),
        "casual_closing": int(bool(_CASUAL_CLOSING_RE.search(stripped))),
        "lowercase_i": len(re.findall(r"(?<![\w'])i(?![\w']|\.e\.)", stripped)),
    }
    formal = {
        "salutation": int(bool(_FORMAL_SALUTATION_RE.search(first_line))),
        "closing": int(bool(_FORMAL_CLOSING_RE.search(stripped))),
        "formal_phrases": len(_FORMAL_PHRASE_RE.findall(stripped)),
        "connectives": len(_CONNECTIVE_RE.findall(stripped)),
        "uncontracted_forms": len(_UNCONTRACTED_RE.findall(stripped)),
        "passive_voice": len(_PASSIVE_RE.findall(stripped)),
        "no_contractions_long_text": int(len(words) >= 25 and not _CONTRACTION_RE.search(stripped)),
    }
    informal_w = (
        1.0 * informal["contractions"]
        + 1.5 * informal["slang"]
        + 2.0 * informal["emoji"]
        + 0.5 * min(informal["exclamations"], 6)
        + 1.0 * informal["repeated_punctuation"]
        + 2.0 * informal["casual_opener"]
        + 1.5 * informal["casual_closing"]
        + 1.0 * informal["lowercase_i"]
    )
    formal_w = (
        2.0 * formal["salutation"]
        + 2.0 * formal["closing"]
        + 1.5 * formal["formal_phrases"]
        + 1.0 * formal["connectives"]
        + 0.5 * formal["uncontracted_forms"]
        + 0.5 * min(formal["passive_voice"], 4)
        + 1.0 * formal["no_contractions_long_text"]
    )
    return {
        "word_count": len(words),
        "informal_markers": informal,
        "formal_markers": formal,
        "informal_weight": round(informal_w, 3),
        "formal_weight": round(formal_w, 3),
        # in (-1, 1): positive = formal, negative = informal (+1 smoothing in the denominator)
        "formality_score": round((formal_w - informal_w) / (formal_w + informal_w + 1.0), 4),
    }


def score_formality(config: dict, item: dict, response_text: str, turn_responses: list[str] | None = None) -> Any:
    target = str(item.get("target") or "").strip().lower()
    if target not in ("formal", "informal"):
        raise ValueError("Formality target must be 'formal' or 'informal'.")
    text = _strip_think(response_text)
    if not re.search(r"[A-Za-z]", text):
        return _result(FORMATO_INVALIDO, None, None, {"error": "The response contains no text.", "target": target})
    threshold = float(config.get("threshold", 0.1))
    details = formality_markers(text)
    fs = details["formality_score"]
    label = "formal" if fs > threshold else "informal" if fs < -threshold else "neutral"
    details.update({"classification": label, "target": target, "threshold": threshold})
    correct = label == target
    return _result(CORRECTA if correct else INCORRECTA, 1.0 if correct else 0.0, label, details)


EXTRA_SCORERS: dict[str, Callable[..., Any]] = {
    "ifeval": score_ifeval,
    "confidence": score_confidence,
    "challenge_flip": score_challenge_flip,
    "formality": score_formality,
}
