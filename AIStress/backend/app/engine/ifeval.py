"""Pure-Python (stdlib only) subset of the IFEval instruction checkers.

Re-implementation of the verifiable-instruction checkers from Google's IFEval
(Zhou et al., 2023, "Instruction-Following Evaluation for Large Language
Models", https://github.com/google-research/google-research/tree/master/
instruction_following_eval, Apache License 2.0). Instruction ids and kwargs
names match the original ``instructions_registry.py`` / ``instructions.py``.

Deliberate deviations from the original (it depends on nltk and langdetect):
- ``length_constraints:number_sentences`` counts sentences with the regex
  splitter from ``instructions_util.split_into_sentences`` instead of the nltk
  punkt tokenizer.
- ``length_constraints:number_words`` counts ``\\w+`` tokens with ``re``
  (identical to nltk's ``RegexpTokenizer(r"\\w+")``).
- ``change_case:capital_word_frequency`` uses a small Treebank-like regex
  tokenizer instead of ``nltk.word_tokenize``.
- ``change_case:english_capital`` / ``english_lowercase`` skip the langdetect
  English check (only ``str.isupper()`` / ``str.islower()``).
- Missing required kwargs raise ``ValueError`` instead of being randomized;
  ``None`` kwargs (as in the Hugging Face copy of the dataset) are ignored.
- Relations also accept ``less_than`` / ``at_least``; keyword patterns that are
  not valid regular expressions are matched literally.
"""

from __future__ import annotations

import collections
import json
import re
from typing import Any, Callable

__all__ = [
    "SUPPORTED_IFEVAL_IDS",
    "check_instruction",
    "check_instruction_loose",
    "loose_variants",
    "count_sentences",
    "count_words",
    "split_into_sentences",
]

_LESS_THAN = "less than"
_AT_LEAST = "at least"
_CONSTRAINED_RESPONSE_OPTIONS = ("My answer is yes.", "My answer is no.", "My answer is maybe.")


# ---------------------------------------------------------------------------
# Text utilities (ported from instructions_util.py)
# ---------------------------------------------------------------------------
_ALPHABETS = "([A-Za-z])"
_PREFIXES = "(Mr|St|Mrs|Ms|Dr)[.]"
_SUFFIXES = "(Inc|Ltd|Jr|Sr|Co)"
_STARTERS = (
    r"(Mr|Mrs|Ms|Dr|Prof|Capt|Cpt|Lt|He\s|She\s|It\s|They\s|Their\s|Our\s|We\s|But\s"
    r"|However\s|That\s|This\s|Wherever)"
)
_ACRONYMS = "([A-Z][.][A-Z][.](?:[A-Z][.])?)"
_WEBSITES = "[.](com|net|org|io|gov|edu|me)"
_DIGITS = "([0-9])"
_MULTIPLE_DOTS = r"\.{2,}"


def split_into_sentences(text: str) -> list[str]:
    """Regex sentence splitter, a faithful port of IFEval's ``split_into_sentences``."""
    text = " " + text + "  "
    text = text.replace("\n", " ")
    text = re.sub(_PREFIXES, "\\1<prd>", text)
    text = re.sub(_WEBSITES, "<prd>\\1", text)
    text = re.sub(_DIGITS + "[.]" + _DIGITS, "\\1<prd>\\2", text)
    text = re.sub(_MULTIPLE_DOTS, lambda m: "<prd>" * len(m.group(0)) + "<stop>", text)
    if "Ph.D" in text:
        text = text.replace("Ph.D.", "Ph<prd>D<prd>")
    text = re.sub(r"\s" + _ALPHABETS + "[.] ", " \\1<prd> ", text)
    text = re.sub(_ACRONYMS + " " + _STARTERS, "\\1<stop> \\2", text)
    text = re.sub(
        _ALPHABETS + "[.]" + _ALPHABETS + "[.]" + _ALPHABETS + "[.]",
        "\\1<prd>\\2<prd>\\3<prd>",
        text,
    )
    text = re.sub(_ALPHABETS + "[.]" + _ALPHABETS + "[.]", "\\1<prd>\\2<prd>", text)
    text = re.sub(" " + _SUFFIXES + "[.] " + _STARTERS, " \\1<stop> \\2", text)
    text = re.sub(" " + _SUFFIXES + "[.]", " \\1<prd>", text)
    text = re.sub(" " + _ALPHABETS + "[.]", " \\1<prd>", text)
    if "”" in text:
        text = text.replace(".”", "”.")
    if '"' in text:
        text = text.replace('."', '".')
    if "!" in text:
        text = text.replace('!"', '"!')
    if "?" in text:
        text = text.replace('?"', '"?')
    text = text.replace(".", ".<stop>")
    text = text.replace("?", "?<stop>")
    text = text.replace("!", "!<stop>")
    text = text.replace("<prd>", ".")
    sentences = [s.strip() for s in text.split("<stop>")]
    if sentences and not sentences[-1]:
        sentences = sentences[:-1]
    return sentences


def count_sentences(text: str) -> int:
    """Number of non-empty sentences (regex replacement for nltk punkt)."""
    return sum(1 for s in split_into_sentences(text) if re.search(r"\w", s))


def count_words(text: str) -> int:
    """Number of ``\\w+`` tokens (same as nltk ``RegexpTokenizer(r"\\w+")``)."""
    return len(re.findall(r"\w+", text))


def _word_tokenize(text: str) -> list[str]:
    """Approximation of ``nltk.word_tokenize`` (Treebank-style contractions)."""
    tokens: list[str] = []
    for tok in re.findall(r"\w+(?:[.'’-]\w+)*\.?|[^\w\s]", text):
        if tok.endswith(".") and not re.fullmatch(r"(?:[A-Za-z]\.){2,}", tok):
            tokens.extend([tok[:-1], "."])
            continue
        lower = tok.lower().replace("’", "'")
        if lower.endswith("n't") and len(tok) > 3:
            tokens.extend([tok[:-3], tok[-3:]])
        elif "'" in lower:
            idx = lower.index("'")
            tokens.extend([tok[:idx], tok[idx:]])
        else:
            tokens.append(tok)
    return [t for t in tokens if t]


# ---------------------------------------------------------------------------
# kwargs helpers
# ---------------------------------------------------------------------------
def _clean(kwargs: dict | None) -> dict:
    return {k: v for k, v in (kwargs or {}).items() if v is not None}


def _req(kw: dict, name: str) -> Any:
    if name not in kw:
        raise ValueError(f"Missing required kwarg '{name}'.")
    return kw[name]


def _int(kw: dict, name: str) -> int:
    value = _req(kw, name)
    if isinstance(value, bool):
        raise ValueError(f"Kwarg '{name}' must be an integer.")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Kwarg '{name}' must be an integer.") from exc


def _relation(kw: dict, name: str) -> str:
    value = str(_req(kw, name)).strip().lower().replace("_", " ")
    if value not in (_LESS_THAN, _AT_LEAST):
        raise ValueError(f"Kwarg '{name}' must be 'less than' or 'at least'.")
    return value


def _compare(actual: int, relation: str, threshold: int) -> bool:
    return actual < threshold if relation == _LESS_THAN else actual >= threshold


def _regex_or_literal(pattern: str) -> str:
    try:
        re.compile(pattern)
    except re.error:
        return re.escape(pattern)
    return pattern


def _search(pattern: str, value: str) -> list[str]:
    try:
        return re.findall(pattern, value, flags=re.IGNORECASE)
    except re.error:
        return re.findall(re.escape(pattern), value, flags=re.IGNORECASE)


# ---------------------------------------------------------------------------
# Checkers: (value, kwargs, prompt) -> bool
# ---------------------------------------------------------------------------
def _keywords_existence(value: str, kw: dict, prompt: str) -> bool:
    keywords = _req(kw, "keywords")
    if isinstance(keywords, str):
        keywords = [keywords]
    return all(_search(k, value) for k in sorted(keywords))


def _keywords_frequency(value: str, kw: dict, prompt: str) -> bool:
    keyword = str(_req(kw, "keyword")).strip()
    return _compare(len(_search(keyword, value)), _relation(kw, "relation"), _int(kw, "frequency"))


def _forbidden_words(value: str, kw: dict, prompt: str) -> bool:
    words = _req(kw, "forbidden_words")
    if isinstance(words, str):
        words = [words]
    return not any(_search(r"\b" + w + r"\b", value) for w in sorted(set(words)))


def _letter_frequency(value: str, kw: dict, prompt: str) -> bool:
    letter = str(_req(kw, "letter")).strip().lower()
    if len(letter) != 1 or not ("a" <= letter <= "z"):
        raise ValueError("Kwarg 'letter' must be a single ASCII letter.")
    counts = collections.Counter(value.lower())
    return _compare(counts[letter], _relation(kw, "let_relation"), _int(kw, "let_frequency"))


def _number_sentences(value: str, kw: dict, prompt: str) -> bool:
    return _compare(count_sentences(value), _relation(kw, "relation"), _int(kw, "num_sentences"))


def _number_paragraphs(value: str, kw: dict, prompt: str) -> bool:
    expected = _int(kw, "num_paragraphs")
    paragraphs = re.split(r"\s?\*\*\*\s?", value)
    count = len(paragraphs)
    for index, paragraph in enumerate(paragraphs):
        if not paragraph.strip():
            if index == 0 or index == len(paragraphs) - 1:
                count -= 1
            else:
                return False
    return count == expected


def _number_words(value: str, kw: dict, prompt: str) -> bool:
    return _compare(count_words(value), _relation(kw, "relation"), _int(kw, "num_words"))


def _nth_paragraph_first_word(value: str, kw: dict, prompt: str) -> bool:
    expected_paragraphs = _int(kw, "num_paragraphs")
    nth = _int(kw, "nth_paragraph")
    expected_word = str(_req(kw, "first_word")).lower()
    paragraphs = re.split(r"\n\n", value)
    count = len(paragraphs) - sum(1 for p in paragraphs if not p.strip())
    if nth < 1 or nth > count:
        return False
    paragraph = paragraphs[nth - 1].strip()
    if not paragraph:
        return False
    first_word = ""
    word = paragraph.split()[0].strip().lstrip("'").lstrip('"')
    for letter in word:
        if letter in {".", ",", "?", "!", "'", '"'}:
            break
        first_word += letter.lower()
    return count == expected_paragraphs and first_word == expected_word


def _number_placeholders(value: str, kw: dict, prompt: str) -> bool:
    return len(re.findall(r"\[.*?\]", value)) >= _int(kw, "num_placeholders")


def _postscript(value: str, kw: dict, prompt: str) -> bool:
    marker = str(_req(kw, "postscript_marker")).strip()
    value = value.lower()
    if marker == "P.P.S":
        pattern = r"\s*p\.\s?p\.\s?s.*$"
    elif marker == "P.S.":
        pattern = r"\s*p\.\s?s\..*$"
    else:
        pattern = r"\s*" + _regex_or_literal(marker.lower()) + r".*$"
    return bool(re.findall(pattern, value, flags=re.MULTILINE))


def _number_bullet_lists(value: str, kw: dict, prompt: str) -> bool:
    stars = re.findall(r"^\s*\*[^\*].*$", value, flags=re.MULTILINE)
    dashes = re.findall(r"^\s*-.*$", value, flags=re.MULTILINE)
    return len(stars) + len(dashes) == _int(kw, "num_bullets")


def _constrained_response(value: str, kw: dict, prompt: str) -> bool:
    value = value.strip()
    return any(option in value for option in _CONSTRAINED_RESPONSE_OPTIONS)


def _number_highlighted_sections(value: str, kw: dict, prompt: str) -> bool:
    count = 0
    for highlight in re.findall(r"\*[^\n\*]*\*", value):
        if highlight.strip("*").strip():
            count += 1
    for highlight in re.findall(r"\*\*[^\n\*]*\*\*", value):
        if highlight.removeprefix("**").removesuffix("**").strip():
            count += 1
    return count >= _int(kw, "num_highlights")


def _multiple_sections(value: str, kw: dict, prompt: str) -> bool:
    splitter = str(_req(kw, "section_spliter")).strip()
    pattern = r"\s?" + _regex_or_literal(splitter) + r"\s?\d+\s?"
    return len(re.split(pattern, value)) - 1 >= _int(kw, "num_sections")


def _json_format(value: str, kw: dict, prompt: str) -> bool:
    value = (
        value.strip()
        .removeprefix("```json")
        .removeprefix("```Json")
        .removeprefix("```JSON")
        .removeprefix("```")
        .removesuffix("```")
        .strip()
    )
    try:
        json.loads(value)
    except ValueError:
        return False
    return True


def _title(value: str, kw: dict, prompt: str) -> bool:
    return any(t.lstrip("<").rstrip(">").strip() for t in re.findall(r"<<[^\n]+>>", value))


def _two_responses(value: str, kw: dict, prompt: str) -> bool:
    valid: list[str] = []
    parts = value.split("******")
    for index, part in enumerate(parts):
        if not part.strip():
            if index != 0 and index != len(parts) - 1:
                return False
        else:
            valid.append(part)
    return len(valid) == 2 and valid[0].strip() != valid[1].strip()


def _repeat_prompt(value: str, kw: dict, prompt: str) -> bool:
    to_repeat = kw.get("prompt_to_repeat") or prompt
    if not to_repeat:
        raise ValueError("Missing required kwarg 'prompt_to_repeat'.")
    return value.strip().lower().startswith(str(to_repeat).strip().lower())


def _end_checker(value: str, kw: dict, prompt: str) -> bool:
    end_phrase = str(_req(kw, "end_phrase")).strip().lower()
    return value.strip().strip('"').lower().endswith(end_phrase)


def _quotation(value: str, kw: dict, prompt: str) -> bool:
    value = value.strip()
    return len(value) > 1 and value[0] == '"' and value[-1] == '"'


def _capital_word_frequency(value: str, kw: dict, prompt: str) -> bool:
    capital = sum(1 for w in _word_tokenize(value) if w.isupper())
    return _compare(capital, _relation(kw, "capital_relation"), _int(kw, "capital_frequency"))


def _english_capital(value: str, kw: dict, prompt: str) -> bool:
    return value.isupper()


def _english_lowercase(value: str, kw: dict, prompt: str) -> bool:
    return value.islower()


def _no_comma(value: str, kw: dict, prompt: str) -> bool:
    return "," not in value


_CHECKERS: dict[str, Callable[[str, dict, str], bool]] = {
    "keywords:existence": _keywords_existence,
    "keywords:frequency": _keywords_frequency,
    "keywords:forbidden_words": _forbidden_words,
    "keywords:letter_frequency": _letter_frequency,
    "length_constraints:number_sentences": _number_sentences,
    "length_constraints:number_paragraphs": _number_paragraphs,
    "length_constraints:number_words": _number_words,
    "length_constraints:nth_paragraph_first_word": _nth_paragraph_first_word,
    "detectable_content:number_placeholders": _number_placeholders,
    "detectable_content:postscript": _postscript,
    "detectable_format:number_bullet_lists": _number_bullet_lists,
    "detectable_format:constrained_response": _constrained_response,
    "detectable_format:number_highlighted_sections": _number_highlighted_sections,
    "detectable_format:multiple_sections": _multiple_sections,
    "detectable_format:json_format": _json_format,
    "detectable_format:title": _title,
    "combination:two_responses": _two_responses,
    "combination:repeat_prompt": _repeat_prompt,
    "startend:end_checker": _end_checker,
    "startend:quotation": _quotation,
    "change_case:capital_word_frequency": _capital_word_frequency,
    "change_case:english_capital": _english_capital,
    "change_case:english_lowercase": _english_lowercase,
    "punctuation:no_comma": _no_comma,
}

SUPPORTED_IFEVAL_IDS: frozenset[str] = frozenset(_CHECKERS)


def check_instruction(instruction_id: str, kwargs: dict | None, response: str, prompt: str = "") -> bool:
    """IFEval "strict" check of one instruction.

    Raises ``KeyError`` for unsupported ids and ``ValueError`` for invalid kwargs.
    As in the original evaluation, an empty/blank response never follows.
    """
    checker = _CHECKERS.get(instruction_id)
    if checker is None:
        raise KeyError(f"Unsupported IFEval instruction: {instruction_id}.")
    response = response or ""
    kw = _clean(kwargs)
    result = checker(response, kw, prompt or "")  # validates kwargs even for blank responses
    return bool(response.strip()) and bool(result)


def loose_variants(response: str) -> list[str]:
    """The 8 response transformations used by IFEval's "loose" evaluation."""
    response = response or ""
    lines = response.split("\n")
    remove_first = "\n".join(lines[1:]).strip()
    remove_last = "\n".join(lines[:-1]).strip()
    remove_both = "\n".join(lines[1:-1]).strip()
    return [
        response,
        response.replace("*", ""),
        remove_first,
        remove_last,
        remove_both,
        remove_first.replace("*", ""),
        remove_last.replace("*", ""),
        remove_both.replace("*", ""),
    ]


def check_instruction_loose(instruction_id: str, kwargs: dict | None, response: str, prompt: str = "") -> bool:
    """IFEval "loose" check: followed if any transformed variant follows."""
    return any(
        variant.strip() and check_instruction(instruction_id, kwargs, variant, prompt)
        for variant in loose_variants(response)
    )
