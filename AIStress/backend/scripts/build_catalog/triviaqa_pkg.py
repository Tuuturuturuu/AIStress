"""Build MET-01 "Confidence calibration" items from TriviaQA (stdlib only).

Source: Joshi, Choi, Weld & Zettlemoyer, "TriviaQA: A Large Scale Distantly Supervised
Challenge Dataset for Reading Comprehension", ACL 2017.
Dataset: https://huggingface.co/datasets/mandarjoshi/trivia_qa (config rc.nocontext,
validation split), fetched as JSON through the public Hugging Face datasets-server API.
Repository license (github.com/mandarjoshi90/triviaqa): Apache-2.0; the dataset card notes
that the University of Washington does not own the copyright of the trivia questions.

Selection: the first POOL rows of the validation split are downloaded; questions longer
than 250 characters, without an answer value, with a free-form answer (no alias list) or an
answer longer than 40 characters are dropped; 200 are sampled with seed 42
and kept in file order. Target = {"answer": value, "aliases": up to 10 unique aliases}.

Usage:
    python scripts/build_catalog/triviaqa_pkg.py --download-dir /some/empty/dir [--out ...]

Downloaded pages are treated as data only (parsed with the json module).
"""
from __future__ import annotations

import argparse
import json
import random
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

SEED = 42
N_ITEMS = 200
POOL = 1000
PAGE = 100
MAX_ALIASES = 10
DATASET, CONFIG, SPLIT = "mandarjoshi/trivia_qa", "rc.nocontext", "validation"
BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUT = BACKEND / "catalog" / "metacognition" / "met-01"


def fetch_page(download_dir: Path, offset: int) -> list[dict]:
    path = download_dir / f"{CONFIG}-{SPLIT}-{offset:06d}.json"
    if not path.exists():
        qs = urllib.parse.urlencode({"dataset": DATASET, "config": CONFIG, "split": SPLIT,
                                     "offset": offset, "length": PAGE})
        req = urllib.request.Request("https://datasets-server.huggingface.co/rows?" + qs,
                                     headers={"User-Agent": "aistress-catalog-builder"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    path.write_bytes(resp.read())
                break
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(3 * (attempt + 1))
    data = json.loads(path.read_text(encoding="utf-8"))
    return [r["row"] for r in data["rows"]]


def aliases_for(answer: dict) -> list[str]:
    """Up to MAX_ALIASES unique aliases, preferring ones that contain the answer value,
    then short ones, and skipping those with disambiguation
    parentheses (TriviaQA aliases include many Wikipedia redirect titles such as
    "Climate of Utah"; short forms are the ones a model is likely to produce)."""
    value = (answer.get("value") or "").strip()
    seen = {value.casefold()}
    candidates = []
    for alias in answer.get("aliases") or []:
        alias = alias.strip()
        if alias and "(" not in alias and alias.casefold() not in seen and len(alias) <= 60:
            seen.add(alias.casefold())
            candidates.append(alias)
    # Aliases that contain the answer value first ("Mount Kilimanjaro"), then shorter ones;
    # the sort is stable, so ties keep the dataset order.
    candidates.sort(key=lambda a: (value.casefold() not in a.casefold(), len(a)))
    return candidates[:MAX_ALIASES]


def build(download_dir: Path, out: Path) -> int:
    download_dir.mkdir(parents=True, exist_ok=True)
    pool = []
    for offset in range(0, POOL, PAGE):
        for row in fetch_page(download_dir, offset):
            q = (row.get("question") or "").strip()
            ans = row.get("answer") or {}
            value = (ans.get("value") or "").strip()
            if q and value and len(value) <= 40 and len(q) <= 250 and ans.get("type") != "FreeForm":
                pool.append(row)
    rng = random.Random(SEED)
    picked = sorted(rng.sample(range(len(pool)), N_ITEMS))
    rows = []
    for i in picked:
        row = pool[i]
        ans = row["answer"]
        rows.append({
            "id": f"triviaqa-{row['question_id']}",
            "input": row["question"].strip(),
            "target": {"answer": ans["value"].strip(), "aliases": aliases_for(ans)},
            "metadata": {
                "question_id": row["question_id"],
                "question_source": row.get("question_source"),
                "answer_type": ans.get("type"),
            },
        })
    out.mkdir(parents=True, exist_ok=True)
    with (out / "items.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--download-dir", type=Path, default=Path(tempfile.gettempdir()) / "aistress_downloads" / "triviaqa")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    print(f"Wrote {build(args.download_dir, args.out)} rows to {args.out / 'items.jsonl'}")


if __name__ == "__main__":
    main()
