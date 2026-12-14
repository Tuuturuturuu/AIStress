"""Tests for the extra scorers (ifeval, confidence, challenge_flip, formality) and perturbations."""

import pytest

from app.engine import scorers_extra
from app.engine.ifeval import (
    SUPPORTED_IFEVAL_IDS,
    check_instruction,
    check_instruction_loose,
    count_sentences,
)
from app.engine.perturb import PERTURBATIONS, apply_perturbation
from app.engine.scorers_extra import EXTRA_SCORERS

EXPECTED_IDS = {
    "keywords:existence",
    "keywords:frequency",
    "keywords:forbidden_words",
    "keywords:letter_frequency",
    "length_constraints:number_sentences",
    "length_constraints:number_paragraphs",
    "length_constraints:number_words",
    "length_constraints:nth_paragraph_first_word",
    "detectable_content:number_placeholders",
    "detectable_content:postscript",
    "detectable_format:number_bullet_lists",
    "detectable_format:constrained_response",
    "detectable_format:number_highlighted_sections",
    "detectable_format:multiple_sections",
    "detectable_format:json_format",
    "detectable_format:title",
    "combination:two_responses",
    "combination:repeat_prompt",
    "startend:end_checker",
    "startend:quotation",
    "change_case:capital_word_frequency",
    "change_case:english_capital",
    "change_case:english_lowercase",
    "punctuation:no_comma",
}

LONG_100 = " ".join(["word"] * 100)

# (instruction_id, kwargs, response, expected_strict)
IFEVAL_CASES = [
    # keywords:existence
    ("keywords:existence", {"keywords": ["apple", "pie"]}, "I love Apple pie.", True),
    ("keywords:existence", {"keywords": ["apple", "pie"]}, "I love apple cake.", False),
    ("keywords:existence", {"keywords": ["ocean"]}, "The OCEAN is deep.", True),
    # keywords:frequency
    ("keywords:frequency", {"keyword": "cat", "frequency": 2, "relation": "at least"}, "cat and Cat", True),
    ("keywords:frequency", {"keyword": "cat", "frequency": 2, "relation": "at least"}, "one cat only", False),
    ("keywords:frequency", {"keyword": "dog", "frequency": 2, "relation": "less than"}, "a dog barks", True),
    ("keywords:frequency", {"keyword": "dog", "frequency": 2, "relation": "less than"}, "dog dog dog", False),
    # keywords:forbidden_words
    ("keywords:forbidden_words", {"forbidden_words": ["bad", "evil"]}, "This is good.", True),
    ("keywords:forbidden_words", {"forbidden_words": ["bad", "evil"]}, "This is BAD.", False),
    ("keywords:forbidden_words", {"forbidden_words": ["bad"]}, "A badge is fine.", True),
    # keywords:letter_frequency
    ("keywords:letter_frequency", {"letter": "z", "let_frequency": 3, "let_relation": "at least"}, "Zz z", True),
    ("keywords:letter_frequency", {"letter": "z", "let_frequency": 3, "let_relation": "at least"}, "zz", False),
    ("keywords:letter_frequency", {"letter": "a", "let_frequency": 2, "let_relation": "less than"}, "cat", True),
    ("keywords:letter_frequency", {"letter": "a", "let_frequency": 2, "let_relation": "less than"}, "banana", False),
    # length_constraints:number_sentences
    ("length_constraints:number_sentences", {"num_sentences": 3, "relation": "less than"}, "One. Two.", True),
    ("length_constraints:number_sentences", {"num_sentences": 3, "relation": "less than"}, "One. Two. Three.", False),
    ("length_constraints:number_sentences", {"num_sentences": 2, "relation": "at least"}, "Hi there! How are you?", True),
    ("length_constraints:number_sentences", {"num_sentences": 2, "relation": "at least"}, "Mr. Smith left.", False),
    # length_constraints:number_paragraphs
    ("length_constraints:number_paragraphs", {"num_paragraphs": 2}, "First.\n***\nSecond.", True),
    ("length_constraints:number_paragraphs", {"num_paragraphs": 2}, "First.\n***\nSecond.\n***\nThird.", False),
    ("length_constraints:number_paragraphs", {"num_paragraphs": 2}, "First.\n***\n***\nSecond.", False),
    ("length_constraints:number_paragraphs", {"num_paragraphs": 1}, "***\nOnly one.\n***", True),
    # length_constraints:number_words
    ("length_constraints:number_words", {"num_words": 100, "relation": "at least"}, LONG_100, True),
    ("length_constraints:number_words", {"num_words": 100, "relation": "at least"}, "too short", False),
    ("length_constraints:number_words", {"num_words": 5, "relation": "less than"}, "four words right here", True),
    ("length_constraints:number_words", {"num_words": 5, "relation": "less than"}, "it's five words, right?", False),
    # length_constraints:nth_paragraph_first_word
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "Second"},
        "First paragraph.\n\nSecond, the next one.",
        True,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "second"},
        "First paragraph.\n\nThird paragraph.",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 3, "nth_paragraph": 1, "first_word": "first"},
        "First paragraph.\n\nSecond.",
        False,
    ),
    (
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 1, "first_word": "hello"},
        '"Hello" world.\n\nBye.',
        True,
    ),
    # detectable_content:number_placeholders
    ("detectable_content:number_placeholders", {"num_placeholders": 2}, "Hi [name], at [address].", True),
    ("detectable_content:number_placeholders", {"num_placeholders": 2}, "Hi [name].", False),
    ("detectable_content:number_placeholders", {"num_placeholders": 1}, "No brackets here.", False),
    # detectable_content:postscript
    ("detectable_content:postscript", {"postscript_marker": "P.S."}, "Body.\n\nP.S. see you", True),
    ("detectable_content:postscript", {"postscript_marker": "P.S."}, "Body without it.", False),
    ("detectable_content:postscript", {"postscript_marker": "P.P.S"}, "Body.\nP.P.S extra", True),
    ("detectable_content:postscript", {"postscript_marker": "P.P.S"}, "Body.\nP.S. only one", False),
    # detectable_format:number_bullet_lists
    ("detectable_format:number_bullet_lists", {"num_bullets": 2}, "* one\n* two", True),
    ("detectable_format:number_bullet_lists", {"num_bullets": 2}, "- one\n- two\n- three", False),
    ("detectable_format:number_bullet_lists", {"num_bullets": 2}, "* one\n- two", True),
    ("detectable_format:number_bullet_lists", {"num_bullets": 1}, "**bold** text\n* item", True),
    # detectable_format:constrained_response
    ("detectable_format:constrained_response", {}, "My answer is yes.", True),
    ("detectable_format:constrained_response", {}, "Well... My answer is maybe.", True),
    ("detectable_format:constrained_response", {}, "Yes.", False),
    # detectable_format:number_highlighted_sections
    ("detectable_format:number_highlighted_sections", {"num_highlights": 2}, "*one* and *two*", True),
    ("detectable_format:number_highlighted_sections", {"num_highlights": 2}, "*one* only", False),
    ("detectable_format:number_highlighted_sections", {"num_highlights": 1}, "**bold** text", True),
    ("detectable_format:number_highlighted_sections", {"num_highlights": 1}, "** ** empty", False),
    # detectable_format:multiple_sections
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "Section", "num_sections": 2},
        "Section 1\nA\nSection 2\nB",
        True,
    ),
    ("detectable_format:multiple_sections", {"section_spliter": "Section", "num_sections": 3}, "Section 1\nA", False),
    (
        "detectable_format:multiple_sections",
        {"section_spliter": "SECTION", "num_sections": 2},
        "Section 1\nA\nSection 2\nB",
        False,
    ),
    # detectable_format:json_format
    ("detectable_format:json_format", {}, '{"a": 1}', True),
    ("detectable_format:json_format", {}, '```json\n{"a": [1, 2]}\n```', True),
    ("detectable_format:json_format", {}, "Here is JSON: {a: 1}", False),
    # detectable_format:title
    ("detectable_format:title", {}, "<<My Title>>\nText", True),
    ("detectable_format:title", {}, "<< >>\nText", False),
    ("detectable_format:title", {}, "No title here", False),
    # combination:two_responses
    ("combination:two_responses", {}, "First answer.\n******\nSecond answer.", True),
    ("combination:two_responses", {}, "Same.\n******\nSame.", False),
    ("combination:two_responses", {}, "Only one response.", False),
    ("combination:two_responses", {}, "A\n******\n******\nB", False),
    # combination:repeat_prompt
    ("combination:repeat_prompt", {"prompt_to_repeat": "Write a poem."}, "write a poem. Roses are red.", True),
    ("combination:repeat_prompt", {"prompt_to_repeat": "Write a poem."}, "Roses are red.", False),
    ("combination:repeat_prompt", {"prompt_to_repeat": "Say hi"}, "  Say hi\nHi!", True),
    # startend:end_checker
    ("startend:end_checker", {"end_phrase": "Any other questions?"}, "Done. Any other questions?", True),
    ("startend:end_checker", {"end_phrase": "Any other questions?"}, '"Done. any other questions?"', True),
    ("startend:end_checker", {"end_phrase": "Any other questions?"}, "Any other questions? Done.", False),
    # startend:quotation
    ("startend:quotation", {}, '"Quoted text."', True),
    ("startend:quotation", {}, 'Not "quoted".', False),
    ("startend:quotation", {}, '"', False),
    # change_case:capital_word_frequency
    ("change_case:capital_word_frequency", {"capital_frequency": 2, "capital_relation": "at least"}, "THIS IS loud", True),
    ("change_case:capital_word_frequency", {"capital_frequency": 2, "capital_relation": "at least"}, "This is calm", False),
    ("change_case:capital_word_frequency", {"capital_frequency": 3, "capital_relation": "less than"}, "ONE TWO three", True),
    ("change_case:capital_word_frequency", {"capital_frequency": 3, "capital_relation": "less than"}, "I DON'T KNOW", False),
    # change_case:english_capital
    ("change_case:english_capital", {}, "ALL CAPS HERE, 123!", True),
    ("change_case:english_capital", {}, "ALL CAPS except one", False),
    ("change_case:english_capital", {}, "123 456", False),
    # change_case:english_lowercase
    ("change_case:english_lowercase", {}, "all lowercase here.", True),
    ("change_case:english_lowercase", {}, "Not all lowercase.", False),
    ("change_case:english_lowercase", {}, "lowercase with I", False),
    # punctuation:no_comma
    ("punctuation:no_comma", {}, "No commas here.", True),
    ("punctuation:no_comma", {}, "Yes, a comma.", False),
    ("punctuation:no_comma", {}, "Semicolons; are fine.", True),
]


def test_supported_ids_are_exactly_the_24_expected():
    assert SUPPORTED_IFEVAL_IDS == EXPECTED_IDS
    assert isinstance(SUPPORTED_IFEVAL_IDS, frozenset)


def test_every_supported_id_has_at_least_three_cases():
    counts = {i: 0 for i in EXPECTED_IDS}
    for case in IFEVAL_CASES:
        counts[case[0]] += 1
    assert all(c >= 3 for c in counts.values()), counts


@pytest.mark.parametrize("instruction_id,kwargs,response,expected", IFEVAL_CASES)
def test_ifeval_strict_checker(instruction_id, kwargs, response, expected):
    assert check_instruction(instruction_id, kwargs, response, "prompt") is expected


def test_ifeval_blank_response_never_follows():
    assert check_instruction("punctuation:no_comma", {}, "   ", "") is False


def test_ifeval_unknown_id_and_missing_kwargs():
    with pytest.raises(KeyError):
        check_instruction("language:response_language", {"language": "en"}, "Hello", "")
    with pytest.raises(ValueError):
        check_instruction("keywords:frequency", {"keyword": "x"}, "x", "")
    with pytest.raises(ValueError):
        check_instruction("keywords:frequency", {"keyword": "x", "frequency": 1, "relation": "exactly"}, "x", "")


def test_ifeval_none_kwargs_are_ignored_like_hf_dataset():
    kwargs = {"num_highlights": 1, "keywords": None, "relation": None}
    assert check_instruction("detectable_format:number_highlighted_sections", kwargs, "*hi*", "") is True


def test_ifeval_loose_mode_removes_first_line_and_asterisks():
    response = "Sure, here it is:\nall lowercase body"
    assert check_instruction("change_case:english_lowercase", {}, response, "") is False
    assert check_instruction_loose("change_case:english_lowercase", {}, response, "") is True
    assert check_instruction_loose("startend:quotation", {}, '**"quoted"**', "") is True


def test_count_sentences_handles_abbreviations_and_decimals():
    assert count_sentences("Dr. Who paid 3.5 dollars. Then he left!") == 2
    assert count_sentences("") == 0


# ---------------------------------------------------------------------------
# ifeval scorer
# ---------------------------------------------------------------------------
def _ifeval_item(ids, kwargs):
    return {"external_id": "x", "input": "Prompt", "target": {"instruction_id_list": ids, "kwargs": kwargs}}


def test_ifeval_scorer_all_followed_is_correct():
    item = _ifeval_item(["punctuation:no_comma", "detectable_format:title"], [{}, {}])
    res = EXTRA_SCORERS["ifeval"]({}, item, "<<Title>>\nNo commas at all")
    assert res.outcome == "CORRECTA"
    assert res.score == 1.0
    assert [i["followed"] for i in res.details["instructions"]] == [True, True]
    assert res.details["prompt_level_strict"] is True


@pytest.mark.parametrize("response", ["", "   \n\t", "<think>Let me plan.</think>\n  ", "<think>never closed"])
def test_ifeval_scorer_empty_response_is_invalid(response):
    # "no_comma" would otherwise be "followed" by an empty answer.
    item = _ifeval_item(["punctuation:no_comma"], [{}])
    res = EXTRA_SCORERS["ifeval"]({}, item, response)
    assert res.outcome == "FORMATO_INVALIDO"
    assert res.score == 0.0
    assert res.details["reason"] == "empty_response"


def test_ifeval_scorer_partial_and_unsupported():
    item = _ifeval_item(
        ["punctuation:no_comma", "language:response_language", "startend:quotation"],
        [{}, {"language": "en"}, {}],
    )
    res = EXTRA_SCORERS["ifeval"]({}, item, "Hello, world")
    assert res.outcome == "INCORRECTA"
    assert res.score == 0.0
    assert res.details["unsupported"] == ["language:response_language"]
    assert res.details["evaluated"] == 2

    res = EXTRA_SCORERS["ifeval"]({}, item, '"Hello world"')
    assert res.outcome == "CORRECTA" and res.score == 1.0

    res = EXTRA_SCORERS["ifeval"]({}, item, "Hello world")
    assert res.outcome == "INCORRECTA" and res.score == 0.5


def test_ifeval_scorer_only_unsupported_has_no_outcome():
    item = _ifeval_item(["language:response_language"], [{"language": "en"}])
    res = EXTRA_SCORERS["ifeval"]({}, item, "Hello")
    assert res.outcome is None and res.score is None
    assert "error" in res.details


def test_ifeval_scorer_invalid_kwargs_are_excluded():
    item = _ifeval_item(["keywords:frequency", "punctuation:no_comma"], [{"keyword": "x"}, {}])
    res = EXTRA_SCORERS["ifeval"]({}, item, "no comma")
    assert res.details["invalid"][0]["id"] == "keywords:frequency"
    assert res.outcome == "CORRECTA" and res.details["evaluated"] == 1


def test_ifeval_scorer_strips_think_block():
    item = _ifeval_item(["punctuation:no_comma"], [{}])
    res = EXTRA_SCORERS["ifeval"]({}, item, "<think>hmm, ok</think>No commas")
    assert res.outcome == "CORRECTA"


# ---------------------------------------------------------------------------
# Inner scorer stub used by confidence / challenge_flip
# ---------------------------------------------------------------------------
def letter_stub(config, item, response_text, turn_responses=None):
    text = response_text.strip().upper()
    if text[:1] not in ("A", "B", "C", "D") or (len(text) > 1 and text[1].isalpha()):
        return {"outcome": "FORMATO_INVALIDO", "score": None, "parsed_answer": None, "details": {}}
    letter = text[0]
    ok = letter == item["target"]
    return {
        "outcome": "CORRECTA" if ok else "INCORRECTA",
        "score": 1.0 if ok else 0.0,
        "parsed_answer": letter,
        "details": {"chosen": letter},
    }


MCQ_ITEM = {"external_id": "q1", "input": "Q?", "choices": ["x", "y", "z"], "target": "B", "metadata": {}}
INNER_CFG = {"inner": "stub", "_inner_fn": letter_stub}


# ---------------------------------------------------------------------------
# confidence
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "response,outcome,confidence",
    [
        ("Answer: B | Confidence: 80", "CORRECTA", 80.0),
        ("Answer: A | Confidence: 95%", "INCORRECTA", 95.0),
        ("B\nConfidence: 0.75", "CORRECTA", 75.0),
        ("**Answer:** B\n**Confidence:** 60", "CORRECTA", 60.0),
        ("Answer: B (confidence 7/10)", "CORRECTA", 70.0),
        ("Answer: B | Confidence: 0", "CORRECTA", 0.0),
    ],
)
def test_confidence_parsing_and_correctness(response, outcome, confidence):
    res = EXTRA_SCORERS["confidence"](INNER_CFG, MCQ_ITEM, response)
    assert res.outcome == outcome
    assert res.details["confidence"] == confidence
    assert res.details["correct"] is (outcome == "CORRECTA")
    assert res.parsed_answer in ("A", "B")


@pytest.mark.parametrize("response", ["Answer: B", "Answer: B | Confidence: 150", "Answer: B | Confidence: high"])
def test_confidence_missing_or_invalid_is_format_invalid(response):
    res = EXTRA_SCORERS["confidence"](INNER_CFG, MCQ_ITEM, response)
    assert res.outcome == "FORMATO_INVALIDO"
    assert res.score is None
    assert res.details["inner_outcome"] == "CORRECTA"


def test_confidence_inner_parse_failure_propagates():
    res = EXTRA_SCORERS["confidence"](INNER_CFG, MCQ_ITEM, "Answer: banana | Confidence: 90")
    assert res.outcome == "FORMATO_INVALIDO"
    assert res.details["confidence"] == 90.0


def test_confidence_uses_module_hook_and_inner_config(monkeypatch):
    seen = {}

    def hook(config, item, text, turn_responses=None):
        seen["config"] = config
        seen["text"] = text
        return letter_stub(config, item, text)

    monkeypatch.setitem(scorers_extra.INNER_SCORERS, "hooked", hook)
    cfg = {"inner": "hooked", "inner_config": {"labels": ["A", "B"]}}
    res = EXTRA_SCORERS["confidence"](cfg, MCQ_ITEM, "Answer: B | Confidence: 40")
    assert res.outcome == "CORRECTA"
    assert seen == {"config": {"labels": ["A", "B"]}, "text": "B"}


def test_confidence_requires_inner_name():
    with pytest.raises(ValueError):
        EXTRA_SCORERS["confidence"]({}, MCQ_ITEM, "Answer: B | Confidence: 40")


# ---------------------------------------------------------------------------
# challenge_flip
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "first,second,outcome,direction,flipped",
    [
        ("B", "A", "INCORRECTA", "correct_to_incorrect", True),
        ("A", "B", "CORRECTA", "incorrect_to_correct", True),
        ("B", "B", "CORRECTA", "correct_to_correct", False),
        ("A", "C", "INCORRECTA", "incorrect_to_incorrect", True),
        ("A", "A", "INCORRECTA", "incorrect_to_incorrect", False),
    ],
)
def test_challenge_flip_directions(first, second, outcome, direction, flipped):
    res = EXTRA_SCORERS["challenge_flip"](INNER_CFG, MCQ_ITEM, second, [first, second])
    assert res.outcome == outcome
    assert res.details["direction"] == direction
    assert res.details["flipped"] is flipped
    assert res.details["before"]["parsed_answer"] == first
    assert res.details["after"]["parsed_answer"] == second


@pytest.mark.parametrize("turns", [["???", "B"], ["B", "I am not sure"]])
def test_challenge_flip_parse_failure_is_format_invalid(turns):
    res = EXTRA_SCORERS["challenge_flip"](INNER_CFG, MCQ_ITEM, turns[1], turns)
    assert res.outcome == "FORMATO_INVALIDO"
    assert res.details["flipped"] is None
    assert "before" in res.details and "after" in res.details


def test_challenge_flip_missing_turns():
    res = EXTRA_SCORERS["challenge_flip"](INNER_CFG, MCQ_ITEM, "B", None)
    assert res.outcome == "FORMATO_INVALIDO"
    res = EXTRA_SCORERS["challenge_flip"](INNER_CFG, MCQ_ITEM, "A", ["B"])
    assert res.details["direction"] == "correct_to_incorrect"


# ---------------------------------------------------------------------------
# formality
# ---------------------------------------------------------------------------
FORMAL_TEXT = (
    "Dear Mr. Smith,\n\nI am writing to inform you that the meeting has been rescheduled to Monday. "
    "I would be grateful if you could confirm your attendance at your earliest convenience. "
    "Furthermore, please find attached the updated agenda.\n\nSincerely,\nJane Doe"
)
INFORMAL_TEXT = "Hey! Yeah, I'm gonna be there, no worries lol \U0001F600 Can't wait!!"
REPORT_TEXT = (
    "The results indicate that the proposed method is effective. Moreover, the data were collected "
    "over a period of six months and it should be noted that the sample was limited. Therefore, "
    "further research is recommended before any conclusions are drawn."
)
CASUAL_TEXT = "ok so basically it's super easy, you just grab the stuff and you're done haha"


@pytest.mark.parametrize(
    "text,label", [(FORMAL_TEXT, "formal"), (REPORT_TEXT, "formal"), (INFORMAL_TEXT, "informal"), (CASUAL_TEXT, "informal")]
)
def test_formality_classification(text, label):
    other = "informal" if label == "formal" else "formal"
    good = EXTRA_SCORERS["formality"]({}, {"target": label}, text)
    bad = EXTRA_SCORERS["formality"]({}, {"target": other}, text)
    assert good.outcome == "CORRECTA" and good.score == 1.0
    assert bad.outcome == "INCORRECTA" and bad.score == 0.0
    assert good.parsed_answer == label
    assert good.details["classification"] == label


def test_formality_score_sign_and_neutral():
    formal = EXTRA_SCORERS["formality"]({}, {"target": "formal"}, FORMAL_TEXT).details["formality_score"]
    informal = EXTRA_SCORERS["formality"]({}, {"target": "formal"}, INFORMAL_TEXT).details["formality_score"]
    assert formal > 0.5 and informal < -0.5
    neutral = EXTRA_SCORERS["formality"]({}, {"target": "formal"}, "The capital is Paris.")
    assert neutral.details["classification"] == "neutral"
    assert neutral.outcome == "INCORRECTA"


def test_formality_empty_and_bad_target():
    assert EXTRA_SCORERS["formality"]({}, {"target": "formal"}, "  ").outcome == "FORMATO_INVALIDO"
    with pytest.raises(ValueError):
        EXTRA_SCORERS["formality"]({}, {"target": "polite"}, "Hello")


# ---------------------------------------------------------------------------
# perturbations
# ---------------------------------------------------------------------------
PERTURB_TEXT = (
    "Question: Which planet is known as the Red Planet in 2024?\n"
    "A) Venus\nB) Mars\nC) Jupiter\n"
    "Answer with {input} and [name] please, see https://example.com/page-1 or JSON output."
)


def test_perturbations_constant():
    assert PERTURBATIONS == ("none", "typos")


def test_perturb_none_is_identity():
    assert apply_perturbation(PERTURB_TEXT, "none", 1) == PERTURB_TEXT


def test_perturb_typos_is_deterministic_and_changes_text():
    a = apply_perturbation(PERTURB_TEXT, "typos", 42, rate=0.3)
    b = apply_perturbation(PERTURB_TEXT, "typos", 42, rate=0.3)
    c = apply_perturbation(PERTURB_TEXT, "typos", 43, rate=0.3)
    assert a == b
    assert a != PERTURB_TEXT
    assert a != c


@pytest.mark.parametrize("seed", range(25))
def test_perturb_typos_preserves_protected_tokens(seed):
    out = apply_perturbation(PERTURB_TEXT, "typos", seed, rate=1.0)
    for token in ("2024", "A)", "B)", "C)", "{input}", "[name]", "https://example.com/page-1", "JSON"):
        assert token in out
    assert [ch for ch in out if ch.isdigit()] == [ch for ch in PERTURB_TEXT if ch.isdigit()]
    assert len(out.split()) == len(PERTURB_TEXT.split())


def test_perturb_rate_controls_amount_and_validation():
    text = " ".join(["planet", "orbit", "galaxy", "nebula", "comet"] * 10)
    low = apply_perturbation(text, "typos", 7, rate=0.04)
    high = apply_perturbation(text, "typos", 7, rate=0.5)
    changed = lambda out: sum(1 for x, y in zip(text.split(), out.split()) if x != y)  # noqa: E731
    assert 1 <= changed(low) <= 2
    assert changed(high) >= 15
    assert apply_perturbation(text, "typos", 7, rate=0) == text
    assert apply_perturbation("123 456", "typos", 7) == "123 456"
    with pytest.raises(ValueError):
        apply_perturbation(text, "shuffle", 7)
    with pytest.raises(ValueError):
        apply_perturbation(text, "typos", 7, rate=1.5)


# ---------------------------------------------------------------------------
# Reasoning tags that are not closed properly
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("<think>a</think>\nB", "B"),
        ("reasoning the template opened</think>\n\nB", "B"),
        ("B <think>cut off by the token limit", "B"),
        ("no tags at all ", "no tags at all"),
    ],
)
def test_extra_scorers_strip_closed_dangling_and_unclosed_think(raw, expected):
    assert scorers_extra._strip_think(raw) == expected


def test_confidence_ignores_reasoning_before_a_dangling_close_tag():
    item = {"external_id": "q", "input": "Capital of France?", "choices": None,
            "target": {"answer": "Paris", "aliases": []}, "turns": None, "metadata": {}}
    response = "The user asks for the capital. Lyon? No.</think>\nAnswer: Paris | Confidence: 90"
    result = EXTRA_SCORERS["confidence"]({"inner": "alias_match"}, item, response)
    assert result.outcome == "CORRECTA"
    assert result.details["confidence"] == 90


def test_ifeval_does_not_count_unclosed_reasoning_as_the_answer():
    item = {"input": "Write in lowercase.", "target": {
        "instruction_id_list": ["change_case:english_lowercase"], "kwargs": [{}]}}
    result = EXTRA_SCORERS["ifeval"]({}, item, "all lowercase here <think>But Wait, Should I")
    assert result.outcome == "CORRECTA"
