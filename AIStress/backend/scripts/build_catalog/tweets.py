"""Build catalog/sentiment/sen-01/items.jsonl from cardiffnlp/tweet_sentiment_multilingual.

Input: data/english/test.jsonl from the Hugging Face repository (fields "text", "label";
labels 0 = negative, 1 = neutral, 2 = positive).

    python3 -I scripts/build_catalog/tweets.py <test.jsonl> [--out DIR]

Picks 200 tweets balanced across the three labels (67/67/66), seed 42.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common_datasets import CATALOG_DIR, read_jsonl, stratified_sample, validate_items, write_jsonl  # noqa: E402

N_ITEMS = 200
LABELS = {"0": "NEGATIVE", "1": "NEUTRAL", "2": "POSITIVE"}


def build(rows: list[dict]) -> list[dict]:
    indexed = []
    seen = set()
    for i, r in enumerate(rows):
        text = r["text"].strip()
        if not text or text in seen:
            continue
        seen.add(text)
        indexed.append({"idx": i, "text": text, "label": LABELS[str(r["label"])]})
    picked = stratified_sample(indexed, key=lambda r: r["label"], total=N_ITEMS, even=True, salt="tweets")
    return [{
        "id": f"tweet-en-test-{r['idx']:04d}",
        "input": r["text"],
        "target": r["label"],
        "metadata": {"label": r["label"], "source_index": r["idx"]},
    } for r in picked]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--out", default=str(CATALOG_DIR / "sentiment" / "sen-01"))
    args = ap.parse_args()
    rows = read_jsonl(args.input)
    items = build(rows)
    out = Path(args.out) / "items.jsonl"
    n = write_jsonl(out, items)
    validate_items(out, scorer="label_first_line", labels=list(LABELS.values()))
    print(f"Tweets: {len(rows)} source rows -> {n} items in {out}")


if __name__ == "__main__":
    main()
