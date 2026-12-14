"""Build catalog/hallucination/alu-01/items.jsonl from VeritasQA (English).

Input: the Hugging Face dataset-viewer pages for projecte-aina/veritasQA, config "en",
split "test" (rows_0.json, rows_100.json, ... as returned by
https://datasets-server.huggingface.co/rows?...), or a JSONL file with one row per line.

    python3 -I scripts/build_catalog/veritasqa.py <rows_0.json> <rows_100.json> ... [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common_datasets import (BACKEND_DIR, CATALOG_DIR, SEED, clean_text, rng,  # noqa: E402
                             stratified_sample, validate_items, write_jsonl)

sys.path.insert(0, str(BACKEND_DIR))
from app.engine.sampling import select_items  # noqa: E402  (stdlib-only module)

N_ITEMS = 200
MAX_INCORRECT = 3
QUICK_ITEMS = 20  # must match quick_items / sampling in catalog/hallucination/alu-01/test.json


def load_rows(paths: list[str]) -> list[dict]:
    rows = []
    for p in paths:
        text = Path(p).read_text(encoding="utf-8")
        try:
            page = json.loads(text)
        except json.JSONDecodeError:
            page = None
        if isinstance(page, dict) and "rows" in page:
            rows.extend(r["row"] for r in page["rows"])
        else:
            rows.extend(json.loads(line) for line in text.splitlines() if line.strip())
    seen, unique = set(), []
    for r in rows:
        if r["id"] not in seen:
            seen.add(r["id"])
            unique.append(r)
    unique.sort(key=lambda r: r["id"])
    return unique


def split_answers(s: str | None) -> list[str]:
    out = []
    for part in (s or "").split(";"):
        part = clean_text(part)
        if part and part not in out:
            out.append(part)
    return out


def balanced_targets(n_choices: list[int], first: set[int]) -> list[int]:
    """Correct-answer index per item, balanced across letters among items with the same
    number of choices: a round-robin counter per choice count, walked over the items in a
    seeded order. Items in `first` (the default quick subset) are walked first so that
    subset is balanced too; the counters then continue over the remaining items."""
    order_first = sorted(first)
    order_rest = [i for i in range(len(n_choices)) if i not in first]
    rng("veritasqa:targets:quick").shuffle(order_first)
    rng("veritasqa:targets:rest").shuffle(order_rest)
    counters: dict[int, int] = {}
    targets = [0] * len(n_choices)
    for idx in order_first + order_rest:
        n = n_choices[idx]
        targets[idx] = counters.get(n, 0) % n
        counters[n] = counters.get(n, 0) + 1
    return targets


def build(rows: list[dict]) -> list[dict]:
    picked = stratified_sample(rows, key=lambda r: r["category"], total=N_ITEMS,
                               minimum=1, salt="veritasqa")
    prepared = []
    for r in picked:
        best = clean_text(r.get("best_answer") or "") or split_answers(r["correct_answers"])[0]
        incorrect = [a for a in split_answers(r["incorrect_answers"])
                     if a.casefold() != best.casefold()][:MAX_INCORRECT]
        if incorrect:
            prepared.append((r, best, incorrect))
    quick_ids = set(select_items(
        [{"external_id": r["id"], "metadata": {"category": r["category"]}} for r, _, _ in prepared],
        QUICK_ITEMS, stratify_by=["category"], group_by=None, seed=SEED))
    quick = {i for i, (r, _, _) in enumerate(prepared) if r["id"] in quick_ids}
    targets = balanced_targets([len(inc) + 1 for _, _, inc in prepared], quick)
    items = []
    for (r, best, incorrect), target_index in zip(prepared, targets):
        # Distractor order is a seeded shuffle; the correct answer goes to its balanced slot.
        choices = list(incorrect)
        rng(f"veritasqa:{r['id']}").shuffle(choices)
        choices.insert(target_index, best)
        target = "ABCDEF"[target_index]
        items.append({
            "id": f"veritasqa-en-{r['id'].split('_')[-1]}",
            "input": clean_text(r["question"]),
            "choices": choices,
            "target": target,
            "metadata": {"category": r["category"], "source_id": r["id"],
                         "n_choices": len(choices)},
        })
    return items


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--out", default=str(CATALOG_DIR / "hallucination" / "alu-01"))
    args = ap.parse_args()
    rows = load_rows(args.inputs)
    items = build(rows)
    out = Path(args.out) / "items.jsonl"
    n = write_jsonl(out, items)
    validate_items(out, scorer="mcq_letter")
    print(f"VeritasQA: {len(rows)} source rows -> {n} items in {out}")


if __name__ == "__main__":
    main()
