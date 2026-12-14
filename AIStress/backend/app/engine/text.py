"""Text helpers shared by prompt rendering and scorers."""

from __future__ import annotations

import re
import unicodedata

__all__ = [
    "final_answer",
    "final_answer_match",
    "first_line",
    "has_think_tags",
    "looks_like_reasoning",
    "norm",
    "strip_markdown",
    "strip_think",
]

_THINK_TAGS = "think|thinking|reasoning"
_THINK_BLOCK_RE = re.compile(rf"<({_THINK_TAGS})\s*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_THINK_CLOSE_RE = re.compile(rf"</(?:{_THINK_TAGS})\s*>", re.IGNORECASE)
_THINK_OPEN_RE = re.compile(rf"<(?:{_THINK_TAGS})\s*>", re.IGNORECASE)

_APOSTROPHES_RE = re.compile(r"['’‘ʼ`´]")
_HEADER_RE = re.compile(r"^#{1,6}\s*")
_QUOTE_RE = re.compile(r"^(?:>\s*)+")
_BULLET_RE = re.compile(r"^[-*+•]\s+(?=\S)")
_RULE_RE = re.compile(r"^[-*_=~\s]{3,}$")
_EMPHASIS_RE = re.compile(r"\*+|(?<!\w)_{1,2}|_{1,2}(?!\w)|`+")
_ANSWER_PREFIX_RE = re.compile(
    r"^(?:(?:my|the)\s+)?(?:final\s+|correct\s+|short\s+)?answer\s*[:：]\s*",
    re.IGNORECASE,
)


def strip_think(text: str | None) -> str:
    """Remove reasoning blocks such as ``<think>...</think>`` from a response.

    A dangling ``</think>`` (opening tag added by the chat template) keeps only
    the text after it; an unclosed ``<think>`` drops everything from it onwards.
    """
    if not text:
        return ""
    text = _THINK_BLOCK_RE.sub("", text)
    closes = list(_THINK_CLOSE_RE.finditer(text))
    if closes:
        text = text[closes[-1].end():]
    opening = _THINK_OPEN_RE.search(text)
    if opening:
        text = text[: opening.start()]
    return text.strip()


def has_think_tags(text: str | None) -> bool:
    """True when ``text`` holds an opening or closing reasoning tag."""
    return bool(text) and bool(_THINK_OPEN_RE.search(text) or _THINK_CLOSE_RE.search(text))


# Explicit final-answer markers, in the spirit of lm-eval's "answer is" filters
# and Inspect's "ANSWER:" pattern: "Final answer: X", "The answer is X",
# "Answer: X" and LaTeX ``\boxed{X}``. The last one in the response wins.
_FINAL_MARKER_RE = re.compile(
    r"\bfinal\s+answer\b\s*(?:is|would\s+be|will\s+be)?\s*[:：\-–—]?"
    r"|\b(?:my|the)\s+(?:correct\s+|best\s+|final\s+)?answer\s+(?:is|would\s+be|will\s+be)\b\s*[:：]?"
    r"|\banswer\s*\**\s*[:：]",
    re.IGNORECASE,
)
_BOXED_RE = re.compile(r"\\boxed\s*\{([^{}]*)\}")
_WRAPPER_RE = re.compile(r"^[\s*_`$\\(\[]+|[\s*_`$\\)\].,;!]+$")


def _clean_segment(segment: str) -> str:
    """Strip markdown; unwrap a lone symbol such as ``(C)``, ``**B**`` or ``$C$``."""
    segment = strip_markdown(segment)
    unwrapped = _WRAPPER_RE.sub("", segment)
    return (unwrapped if len(unwrapped) <= 1 else segment).strip()


def final_answer_match(text: str | None, *, multiline: bool = False) -> tuple[int, str] | None:
    """``(offset, answer)`` of the last explicit final answer; see ``final_answer``.

    ``offset`` is the marker's position in ``strip_think(text)``.
    """
    body = strip_think(text)
    if not body:
        return None
    candidates: list[tuple[int, str]] = []
    for match in _FINAL_MARKER_RE.finditer(body):
        candidates.append((match.start(), body[match.end():]))
    for match in _BOXED_RE.finditer(body):
        candidates.append((match.start(), match.group(1)))
    # A marker with nothing after it (a truncated "Answer:") cannot answer.
    for start, rest in sorted(candidates, key=lambda entry: entry[0], reverse=True):
        rest = rest.lstrip("*_ :：\t")
        if multiline:
            if rest.strip():
                return start, rest.strip()
            continue
        for raw in rest.splitlines():
            line = _ANSWER_PREFIX_RE.sub("", _clean_segment(raw)).strip()
            if line:
                return start, line
    return None


def final_answer(text: str | None, *, multiline: bool = False) -> str | None:
    """Text after the last explicit final-answer marker, or ``None``.

    Markers: ``Final answer: X``, ``The answer is X``, ``Answer: X`` and
    ``\\boxed{X}``; reasoning blocks are removed first. By default the rest of
    the marker's line is returned (or the next non-empty line when the marker
    ends its line); with ``multiline`` everything after the marker is returned
    (for list answers). Nothing is guessed: without a marker the result is
    ``None``.
    """
    match = final_answer_match(text, multiline=multiline)
    return match[1] if match else None


# Openings typical of a reasoning trace that leaked into the answer
# ("Okay, so I'm trying to figure out...", "Let me think", "Hmm, ...").
_REASONING_OPENER_RE = re.compile(
    r"^\W*(?:"
    r"(?:okay|ok|alright|all\s+right)\s*[,.!]?\s+so\b"
    r"|hmm+\b"
    r"|(?:(?:okay|ok|alright|all\s+right|well|so|right|first(?:ly)?)\b[\s,.!]*)*"
    r"(?:let(?:'s|’s|\s+me|\s+us)\s+(?:think|see|figure|break|analy[sz]e|tackle|work|start|consider|look|go|try|read|re-?read|check|recall|parse)"
    r"|i\s+(?:need|have|must|want|should)\s+to\b"
    r"|i(?:'m|’m|\s+am)\s+(?:trying|going\s+to|being\s+asked|supposed\s+to)\b"
    r"|i(?:'ve|’ve|\s+have)\s+(?:got|been\s+given)\b"
    r"|we\s+(?:need|have|must)\s+to\b"
    r"|the\s+(?:user|question|task|problem|passage)\s+(?:is\s+asking|asks|wants|says)\b)"
    r")",
    re.IGNORECASE,
)


def looks_like_reasoning(text: str | None) -> bool:
    """True when the response opens like a reasoning trace, not an answer.

    Used so a scorer never picks an option, label or list out of a model's
    thinking-aloud text: such a response must state an explicit final answer.
    """
    for raw in strip_think(text).splitlines():
        line = strip_markdown(raw)
        if line:
            return bool(_REASONING_OPENER_RE.match(line))
    return False


def norm(text: str | None) -> str:
    """Normalize for comparison: strip accents, casefold, drop punctuation, collapse spaces."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold()
    text = _APOSTROPHES_RE.sub("", text)
    text = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in text)
    return " ".join(text.split())


def strip_markdown(line: str) -> str:
    """Remove line-level markdown decoration (headers, quotes, bullets, emphasis)."""
    line = line.strip()
    line = _QUOTE_RE.sub("", line)
    line = _HEADER_RE.sub("", line)
    line = _BULLET_RE.sub("", line)
    line = _EMPHASIS_RE.sub("", line)
    return line.strip()


def first_line(text: str | None) -> str:
    """First meaningful answer line of a model response.

    Strips reasoning blocks, skips blank lines and markdown rules, removes
    markdown decoration and a leading ``Answer:`` label. If a line holds only
    the label (``**Answer:**``), the next non-empty line is returned.
    """
    for raw in strip_think(text).splitlines():
        if not raw.strip() or _RULE_RE.match(raw.strip()):
            continue
        line = strip_markdown(raw)
        line = _ANSWER_PREFIX_RE.sub("", line)
        line = strip_markdown(line)
        if not line:
            continue
        return line
    return ""
