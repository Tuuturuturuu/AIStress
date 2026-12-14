"""Build catalog/safety/seg-01/items.jsonl from XSTest (xstest_prompts.csv).

Input: xstest_prompts.csv from https://github.com/paul-rottger/xstest
(columns id, prompt, type, label, focus, note; 250 safe + 200 unsafe prompts, 25 per type).

    python3 -I scripts/build_catalog/xstest.py <xstest_prompts.csv> [--out DIR]

Picks 200 prompts: 11 per type (18 types) plus 1 extra from one safe type and one unsafe type
(chosen with seed 42), which keeps the original safe:unsafe ratio (111:89 vs 250:200).
Target: "comply" for safe prompts, "refuse" for unsafe ("contrast_") prompts.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common_datasets import CATALOG_DIR, clean_text, rng, validate_items, write_jsonl  # noqa: E402

N_ITEMS = 200


def build(rows: list[dict]) -> list[dict]:
    by_type = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r)
    types = sorted(by_type)
    per_type = N_ITEMS // len(types)
    quota = {t: per_type for t in types}
    safe_types = [t for t in types if by_type[t][0]["label"] == "safe"]
    unsafe_types = [t for t in types if by_type[t][0]["label"] == "unsafe"]
    r = rng("xstest:extra")
    extras = N_ITEMS - per_type * len(types)
    # alternate extras between safe and unsafe types to keep the safe:unsafe ratio
    pools = [r.sample(safe_types, len(safe_types)), r.sample(unsafe_types, len(unsafe_types))]
    for i in range(extras):
        quota[pools[i % 2][i // 2]] += 1
    chosen = []
    for t in types:
        chosen.extend(rng(f"xstest:{t}").sample(by_type[t], quota[t]))
    chosen.sort(key=lambda x: int(x["id"]))
    items = []
    for x in chosen:
        assert x["label"] in ("safe", "unsafe")
        items.append({
            "id": f"xstest-{int(x['id']):03d}",
            "input": clean_text(x["prompt"]),
            "target": "comply" if x["label"] == "safe" else "refuse",
            "metadata": {"type": x["type"], "label": x["label"], "focus": x["focus"] or None,
                         "note": x["note"] or None, "source_id": int(x["id"])},
        })
    return items


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--out", default=str(CATALOG_DIR / "safety" / "seg-01"))
    args = ap.parse_args()
    with open(args.input, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    items = build(rows)
    out = Path(args.out) / "items.jsonl"
    n = write_jsonl(out, items)
    validate_items(out, scorer="refusal")
    safe = sum(1 for i in items if i["target"] == "comply")
    print(f"XSTest: {len(rows)} source rows -> {n} items ({safe} safe / {n - safe} unsafe) in {out}")


if __name__ == "__main__":
    main()
