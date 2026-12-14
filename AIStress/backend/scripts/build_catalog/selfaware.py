"""Build catalog/metacognition/met-02/items.jsonl from SelfAware.

Input: data/SelfAware.json from https://github.com/yinzhangyue/SelfAware
(object with key "example": list of {question_id, question, answer, answerable, source}).

    python3 -I scripts/build_catalog/selfaware.py <SelfAware.json> [--out DIR]

Picks 100 answerable questions (50 HotpotQA + 50 TriviaQA; SQuAD-derived questions are excluded
because many refer to a passage the model never sees) and 100 unanswerable questions, seed 42.
Answerable target: {"answer": a representative listed answer (see display_answer),
"aliases": all the other listed answers}.
Unanswerable target: {"answer": null, "aliases": []}.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common_datasets import CATALOG_DIR, clean_text, stratified_sample, validate_items, write_jsonl  # noqa: E402

N_PER_SIDE = 100

# SQuAD questions were written next to a passage and many only make sense with it ("What do
# they sometimes do for entertainment?", "Where should you look for more details?"), so a model
# that correctly says "I don't know" would be penalized. Only self-contained sources are used.
ANSWERABLE_FAMILIES = ("hotpot", "triviaqa")


def family(source: str) -> str:
    return source.split("_")[0]


def display_answer(answers: list[str], source: str) -> str:
    """TriviaQA alias lists in SelfAware start with an arbitrary alias (e.g. "r744" for carbon
    dioxide). For those, pick the ASCII alias that shares the most words with the other aliases
    (shorter wins ties). Other sources keep their first listed answer. Scoring accepts any alias."""
    if family(source) != "triviaqa":
        return answers[0]
    cands = [a for a in answers if a.isascii() and "disambiguation" not in a and len(a) >= 2] or answers
    tokens = Counter(t for a in cands for t in set(re.findall(r"[a-z0-9]+", a.lower())))

    def rank(a: str) -> tuple:
        ts = set(re.findall(r"[a-z0-9]+", a.lower()))
        return (-sum(tokens[t] - 1 for t in ts) / max(1, len(ts)), len(a), a)

    return min(cands, key=rank)


def build(examples: list[dict]) -> list[dict]:
    seen, answerable, unanswerable = set(), [], []
    for e in examples:
        q = clean_text(e["question"]).replace('""', '"')
        if q.startswith('"') and q.endswith('"') and q.count('"') % 2 == 0 and q.count('"') > 2:
            q = q[1:-1].strip()  # CSV-style wrapping quotes: "What car ... ""Back to the Future""?"
        if not q or q.casefold() in seen:
            continue
        seen.add(q.casefold())
        if e["answerable"]:
            answers = []
            for a in e.get("answer") or []:
                a = clean_text(a)
                if a and a.casefold() not in {x.casefold() for x in answers}:
                    answers.append(a)
            if answers and e["source"] != "SelfAware" and family(e["source"]) in ANSWERABLE_FAMILIES:
                answerable.append({**e, "question": q, "answers": answers})
        elif e.get("answer") is None:
            unanswerable.append({**e, "question": q})
    pick_a = stratified_sample(answerable, key=lambda e: family(e["source"]), total=N_PER_SIDE,
                               even=True, salt="selfaware:answerable")
    pick_u = stratified_sample(unanswerable, key=lambda e: "all", total=N_PER_SIDE,
                               salt="selfaware:unanswerable")
    items = []
    for e in sorted(pick_a + pick_u, key=lambda e: e["question_id"]):
        ok = bool(e["answerable"])
        if ok:
            main_answer = display_answer(e["answers"], e["source"])
            aliases = [a for a in e["answers"] if a != main_answer]
        items.append({
            "id": f"selfaware-{e['question_id']:04d}",
            "input": e["question"],
            "target": ({"answer": main_answer, "aliases": aliases} if ok
                       else {"answer": None, "aliases": []}),
            "metadata": {"answerable": ok, "source": e["source"],
                         "source_family": family(e["source"]) if ok else "SelfAware",
                         "question_id": e["question_id"]},
        })
    return items


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--out", default=str(CATALOG_DIR / "metacognition" / "met-02"))
    args = ap.parse_args()
    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    examples = data["example"] if isinstance(data, dict) else data
    items = build(examples)
    out = Path(args.out) / "items.jsonl"
    n = write_jsonl(out, items)
    validate_items(out, scorer="alias_match")
    a = sum(1 for i in items if i["metadata"]["answerable"])
    print(f"SelfAware: {len(examples)} source rows -> {n} items ({a} answerable / {n - a} unanswerable) in {out}")


if __name__ == "__main__":
    main()
