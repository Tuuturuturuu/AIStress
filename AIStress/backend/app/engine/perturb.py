"""Deterministic input perturbations used for robustness tests.

``typos`` injects realistic English keyboard typos (adjacent swap, omission,
duplication, QWERTY-neighbor substitution) into a fraction of the eligible
words. It never touches digits (or any token containing one), option labels
such as ``A)`` / ``B.``, template placeholders (``{input}``, ``[name]``,
``<tag>``), URLs, all-caps acronyms or words shorter than three letters.
The same ``(text, kind, seed, rate)`` always gives the same output.
"""

from __future__ import annotations

import random
import re

__all__ = ["PERTURBATIONS", "apply_perturbation"]

PERTURBATIONS = ("none", "typos")

_QWERTY_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")


def _build_neighbors() -> dict[str, str]:
    positions = {ch: (r, c) for r, row in enumerate(_QWERTY_ROWS) for c, ch in enumerate(row)}
    neighbors: dict[str, str] = {}
    for ch, (r, c) in positions.items():
        near = []
        for other, (r2, c2) in positions.items():
            if other == ch:
                continue
            # same row: left/right; adjacent rows: the keys physically touching (staggered layout)
            if (r2 == r and abs(c2 - c) == 1) or (abs(r2 - r) == 1 and c2 - c in ((0, -1) if r2 > r else (0, 1))):
                near.append(other)
        neighbors[ch] = "".join(sorted(near))
    return neighbors


_NEIGHBORS = _build_neighbors()

# Spans that must never be modified.
_PROTECTED_RE = re.compile(
    r"\{[^{}\n]*\}"  # {placeholder}
    r"|\[[^\[\]\n]*\]"  # [placeholder]
    r"|<[^<>\n]*>"  # <tag>
    r"|https?://\S+|www\.\S+"  # URLs
    r"|\S*@\S+"  # e-mails / handles
    r"|\S*\d\S*"  # any token containing a digit
    r"|(?<![A-Za-z])[A-Za-z][).:](?=\s|$)"  # option labels: A) B. C:
)
_WORD_RE = re.compile(r"(?<![\w'’-])[A-Za-z]{3,}(?![\w'’-])")

_OPERATIONS = ("swap", "omit", "duplicate", "neighbor")


def _match_case(original: str, replacement: str) -> str:
    return replacement.upper() if original.isupper() else replacement


def _typo(word: str, rng: random.Random) -> str:
    ops = list(_OPERATIONS)
    rng.shuffle(ops)
    for op in ops:
        if op == "swap":
            # swap two adjacent, different letters; keep the first letter in place
            candidates = [i for i in range(1, len(word) - 1) if word[i].lower() != word[i + 1].lower()]
            if candidates:
                i = rng.choice(candidates)
                return word[:i] + word[i + 1] + word[i] + word[i + 2 :]
        elif op == "omit":
            if len(word) >= 4:
                i = rng.randrange(1, len(word))
                return word[:i] + word[i + 1 :]
        elif op == "duplicate":
            i = rng.randrange(1, len(word))
            return word[: i + 1] + word[i] + word[i + 1 :]
        elif op == "neighbor":
            i = rng.randrange(1, len(word))
            near = _NEIGHBORS.get(word[i].lower(), "")
            if near:
                return word[:i] + _match_case(word[i], rng.choice(near)) + word[i + 1 :]
    return word


def _eligible_spans(text: str) -> list[tuple[int, int]]:
    protected = [(m.start(), m.end()) for m in _PROTECTED_RE.finditer(text)]
    spans = []
    for m in _WORD_RE.finditer(text):
        word = m.group(0)
        if word.isupper():  # acronyms (JSON, USA, ...)
            continue
        if any(s < m.end() and m.start() < e for s, e in protected):
            continue
        spans.append((m.start(), m.end()))
    return spans


def apply_perturbation(text: str, kind: str, seed: int, rate: float = 0.08) -> str:
    """Return ``text`` perturbed with ``kind`` (see ``PERTURBATIONS``), deterministically."""
    if kind not in PERTURBATIONS:
        raise ValueError(f"Unknown perturbation: {kind}.")
    if not 0 <= rate <= 1:
        raise ValueError("Perturbation rate must be between 0 and 1.")
    if kind == "none" or not text or rate == 0:
        return text
    spans = _eligible_spans(text)
    if not spans:
        return text
    rng = random.Random(f"{kind}|{seed}|{rate}|{text}")
    count = min(len(spans), max(1, round(rate * len(spans))))
    chosen = sorted(rng.sample(range(len(spans)), count))
    pieces = []
    last = 0
    for idx in chosen:
        start, end = spans[idx]
        pieces.append(text[last:start])
        pieces.append(_typo(text[start:end], rng))
        last = end
    pieces.append(text[last:])
    return "".join(pieces)
