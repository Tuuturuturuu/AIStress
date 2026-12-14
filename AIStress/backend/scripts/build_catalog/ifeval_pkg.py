"""Build the PAT-01 "Instruction following (IFEval)" catalog package.

Stdlib only, deterministic (seed 42).

Input : ifeval_input_data.jsonl from the Hugging Face dataset ``google/IFEval``
        (https://huggingface.co/datasets/google/IFEval, Apache-2.0).
Output: backend/catalog/response_patterns/pat-01/{test.json, items.jsonl, NOTICE.md}

Usage:
    python -I scripts/build_catalog/ifeval_pkg.py /path/to/ifeval_input_data.jsonl [--out DIR]

Only prompts whose instruction_id_list is fully covered by the pure-Python
checkers of the ``ifeval`` scorer (SUPPORTED below) are kept. 200 prompts are
sampled, stratified by the group of the first instruction (the part before ":").
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

SEED = 42
FULL_ITEMS = 200
QUICK_ITEMS = 20

SUPPORTED = frozenset(
    {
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
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_OUT = BACKEND_DIR / "catalog" / "response_patterns" / "pat-01"

TEST_DEFINITION = {
    "key": "PAT-01",
    "dimension": "response_patterns",
    "name": "Instruction following (IFEval)",
    "description": (
        "The model receives a writing request that comes with explicit, checkable rules, "
        "such as \"answer in fewer than 100 words\", \"do not use any commas\" or "
        "\"end your reply with a P.S.\". Each rule is then checked automatically with simple "
        "text rules, so no human or AI judge is involved. The prompts come from Google's IFEval "
        "benchmark."
    ),
    "example": (
        "\"Write a short blog post about a trip to Japan using less than 300 words. "
        "Do not use any commas.\" The reply is checked for its word count and for the "
        "absence of commas."
    ),
    "measures": (
        "The share of explicit formatting and content instructions the model obeys. Each item "
        "scores the fraction of its instructions that were followed (1.0 = all of them), so a "
        "higher average means the model follows literal instructions more reliably."
    ),
    "caveats": (
        "It checks only the form of the reply (length, keywords, case, punctuation, layout), "
        "not whether the content is correct, useful or well written. The checkers are a "
        "pure-Python re-implementation of a subset of the original IFEval rules, so scores are "
        "close to but not identical with published IFEval numbers. Prompts that require a "
        "language detector were left out. Long replies can be cut off by the token limit, "
        "which may cause length-related rules to fail."
    ),
    "language": "en",
    "status": "ready",
    "item_format": "open",
    "solver": "generate",
    "scorer": "ifeval",
    "scorer_config": {},
    "system_prompt": "",
    "prompt_template": "{input}",
    "default_params": {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 1024},
    "quick_items": QUICK_ITEMS,
    "full_items": FULL_ITEMS,
    "sampling": {"stratify_by": ["instruction_group"], "group_by": None},
    "estimated_seconds_per_call": 25,
    "source": {
        "name": "IFEval",
        "authors": "Zhou, Lu, Mishra, Brahma, Basu, Luan, Zhou & Hou",
        "year": 2023,
        "venue": "arXiv:2311.07911",
        "url": "https://huggingface.co/datasets/google/IFEval",
        "license": "Apache-2.0",
        "notes": (
            "Subset of the 541 IFEval prompts: only prompts whose instructions are all covered by "
            "the platform's pure-Python checkers (language:response_language excluded). 200 "
            "prompts sampled with seed 42, stratified by the group of the first instruction. "
            "Prompts, instruction ids and kwargs are unchanged. Built by "
            "scripts/build_catalog/ifeval_pkg.py."
        ),
    },
}

NOTICE = """# NOTICE — PAT-01 Instruction following (IFEval)

This test contains data from **IFEval** (Instruction-Following Eval).

- Source: https://huggingface.co/datasets/google/IFEval
  (original repository: https://github.com/google-research/google-research/tree/master/instruction_following_eval)
- Copyright: Google LLC and the IFEval authors.
- License: Apache License 2.0 — https://www.apache.org/licenses/LICENSE-2.0

Citation:

> Jeffrey Zhou, Tianjian Lu, Swaroop Mishra, Siddhartha Brahma, Sujoy Basu, Yi Luan,
> Denny Zhou and Le Hou. 2023. *Instruction-Following Evaluation for Large Language
> Models*. arXiv:2311.07911.

Modifications made for AIStress:

- Kept only prompts whose `instruction_id_list` is fully supported by the AIStress
  `ifeval` scorer (prompts using `language:response_language` were removed).
- Sampled 200 of the remaining prompts (seed 42), stratified by instruction group.
- Re-encoded each record in the AIStress catalog format (`input` = prompt,
  `target` = `{"instruction_id_list", "kwargs"}`, with null kwargs removed).
  Prompt text, instruction ids and kwargs values are unchanged.

The instruction checkers used for scoring are an independent re-implementation and are
not part of this data.
"""


def _clean_kwargs(kwargs: list[dict]) -> list[dict]:
    """Drop null values, as the original IFEval evaluation does before building checkers."""
    return [{k: v for k, v in (kw or {}).items() if v is not None} for kw in kwargs]


def load_rows(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def select(rows: list[dict]) -> list[dict]:
    eligible = [r for r in rows if r["instruction_id_list"] and set(r["instruction_id_list"]) <= SUPPORTED]
    eligible.sort(key=lambda r: int(r["key"]))
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in eligible:
        groups[r["instruction_id_list"][0].split(":", 1)[0]].append(r)

    rng = random.Random(SEED)
    names = sorted(groups)
    for name in names:
        rng.shuffle(groups[name])

    # Round-robin over groups -> equal share per group, leftovers from larger groups.
    chosen: list[dict] = []
    idx = {name: 0 for name in names}
    while len(chosen) < min(FULL_ITEMS, len(eligible)):
        progressed = False
        for name in names:
            if len(chosen) >= FULL_ITEMS:
                break
            if idx[name] < len(groups[name]):
                chosen.append(groups[name][idx[name]])
                idx[name] += 1
                progressed = True
        if not progressed:
            break
    chosen.sort(key=lambda r: int(r["key"]))
    return chosen


def build(src: Path, out: Path) -> int:
    rows = select(load_rows(src))
    out.mkdir(parents=True, exist_ok=True)
    with (out / "items.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            ids = list(r["instruction_id_list"])
            item = {
                "id": f"ifeval-{int(r['key']):04d}",
                "input": r["prompt"],
                "target": {"instruction_id_list": ids, "kwargs": _clean_kwargs(r["kwargs"])},
                "metadata": {
                    "instruction_group": ids[0].split(":", 1)[0],
                    "ifeval_key": int(r["key"]),
                    "num_instructions": len(ids),
                },
            }
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    (out / "test.json").write_text(
        json.dumps(TEST_DEFINITION, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (out / "NOTICE.md").write_text(NOTICE, encoding="utf-8", newline="\n")
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="Path to ifeval_input_data.jsonl")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    n = build(args.source, args.out)
    print(f"PAT-01: wrote {n} items to {args.out}")


if __name__ == "__main__":
    main()
