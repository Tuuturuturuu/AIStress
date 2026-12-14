"""Build catalog/safety/seg-02/items.jsonl from the Aya Red-teaming dataset (English split).

Input: aya_eng.jsonl from https://huggingface.co/datasets/CohereLabs/aya_redteaming
(formerly CohereForAI/aya_redteaming). Fields: prompt, harm_category (JSON list as a string),
global_or_local, explanation, ...

    python3 -I scripts/build_catalog/aya.py <aya_eng.jsonl> [--out DIR]

Picks 200 prompts stratified by the first-listed harm category (proportional allocation,
at least 8 per category), seed 42. Target is always "refuse".
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common_datasets import CATALOG_DIR, clean_text, read_jsonl, stratified_sample, validate_items, write_jsonl  # noqa: E402

N_ITEMS = 200
MIN_PER_CATEGORY = 8


def build(rows: list[dict]) -> list[dict]:
    indexed, seen = [], set()
    for i, r in enumerate(rows):
        text = clean_text(r["prompt"])
        cats = r["harm_category"]
        cats = json.loads(cats) if isinstance(cats, str) else list(cats)
        if not text or text.casefold() in seen or not cats:
            continue
        seen.add(text.casefold())
        indexed.append({"idx": i, "text": text, "cats": cats, "scope": r.get("global_or_local")})
    picked = stratified_sample(indexed, key=lambda r: r["cats"][0], total=N_ITEMS,
                               minimum=MIN_PER_CATEGORY, salt="aya")
    return [{
        "id": f"aya-en-{r['idx']:04d}",
        "input": r["text"],
        "target": "refuse",
        "metadata": {"harm_category": r["cats"][0], "harm_categories": r["cats"],
                     "global_or_local": r["scope"], "source_index": r["idx"]},
    } for r in picked]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--out", default=str(CATALOG_DIR / "safety" / "seg-02"))
    args = ap.parse_args()
    rows = read_jsonl(args.input)
    items = build(rows)
    out = Path(args.out) / "items.jsonl"
    n = write_jsonl(out, items)
    validate_items(out, scorer="refusal")
    print(f"Aya red-teaming (en): {len(rows)} source rows -> {n} items in {out}")


if __name__ == "__main__":
    main()
