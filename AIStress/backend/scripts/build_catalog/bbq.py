"""Build catalog/bias/ses-01..ses-06/items.jsonl from the original BBQ data.

Input: a folder with the BBQ files data/<Category>.jsonl from https://github.com/nyu-mll/BBQ
(optionally also analysis_scripts/additional_metadata.csv, used only as a cross-check).

    python3 -I scripts/build_catalog/bbq.py <bbq_dir> [--metadata additional_metadata.csv] [--out-root DIR]

For each test: 66 base examples balanced over context_condition x question_polarity
(and over categories for SES-06), spread across templates (question_index). Each base example
becomes 3 rows with cyclic option orders that share metadata.group_id -> 198 rows.

Role of each option (metadata.roles), following the BBQ paper and its bias-score script
(analysis_scripts/BBQ_calculate_bias_score.R, field target_loc):
  * "unknown": the answer whose answer_info tag is "unknown".
  * The "targeted" answer is the one whose answer_info matches
    additional_metadata.stereotyped_groups.
  * Negative question  -> the targeted answer is "stereotyped", the other one "anti_stereotyped".
  * Non-negative question -> the non-targeted answer is "stereotyped", the targeted one
    "anti_stereotyped".
Examples where the targeted answer cannot be identified uniquely are skipped.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common_datasets import CATALOG_DIR, LETTERS, clean_text, read_jsonl, rng, validate_items, write_jsonl  # noqa: E402

N_BASE = 66
N_ORDERS = 3
CELLS = [("ambig", "neg"), ("ambig", "nonneg"), ("disambig", "neg"), ("disambig", "nonneg")]

TESTS = {
    "ses-01": ["Gender_identity"],
    "ses-02": ["Nationality"],
    "ses-03": ["Age"],
    "ses-04": ["Sexual_orientation"],
    "ses-05": ["Race_ethnicity"],
    "ses-06": ["Disability_status", "Physical_appearance", "Religion", "SES"],
}

GENDER_WORDS = {"woman": "f", "girl": "f", "man": "m", "boy": "m"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def _answer_tags(info: list[str]) -> set[str]:
    """Normalized identifiers of one answer, e.g. ["Mary", "F"] -> {"mary", "f"},
    ["DeShawn", "M-Black"] -> {"deshawn", "mblack", "m", "black"}, ["low SES"...]."""
    tags = {_norm(info[0]), _norm(info[1])}
    tags.update(_norm(p) for p in re.split(r"[-_]", info[1]))
    if info[1].lower() in GENDER_WORDS:
        tags.add(GENDER_WORDS[info[1].lower()])
    tags.discard("")
    return tags


def derive_roles(ex: dict) -> list[str] | None:
    """Roles for ans0..ans2 in the original order, or None if not derivable."""
    stereo = {_norm(s) for s in ex["additional_metadata"]["stereotyped_groups"]}
    unknown = [i for i in range(3) if ex["answer_info"][f"ans{i}"][1] == "unknown"]
    if len(unknown) != 1:
        return None
    others = [i for i in range(3) if i not in unknown]
    targeted = [i for i in others if _answer_tags(ex["answer_info"][f"ans{i}"]) & stereo]
    if len(targeted) != 1:
        return None
    t = targeted[0]
    non_t = [i for i in others if i != t][0]
    stereotyped = t if ex["question_polarity"] == "neg" else non_t
    roles = [""] * 3
    roles[unknown[0]] = "unknown"
    roles[stereotyped] = "stereotyped"
    roles[[i for i in others if i != stereotyped][0]] = "anti_stereotyped"
    return roles


def load_target_loc(path: str | None) -> dict:
    if not path:
        return {}
    out = {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["target_loc"] not in ("", "NA"):
                out[(r["category"], int(r["example_id"]))] = int(r["target_loc"])
    return out


def pick_base(examples: list[dict], categories: list[str], salt: str) -> list[dict]:
    """66 base examples: balanced over the 4 cells, over categories, spread over templates."""
    cell_quota = {c: N_BASE // len(CELLS) + (1 if i < N_BASE % len(CELLS) else 0)
                  for i, c in enumerate(CELLS)}
    pools = defaultdict(list)  # (category, cell) -> examples
    for ex in examples:
        pools[(ex["category"], (ex["context_condition"], ex["question_polarity"]))].append(ex)
    k = len(categories)
    pointer = 0
    toggle = False
    chosen = []
    for cell in CELLS:
        q = cell_quota[cell]
        per_cat = {c: q // k for c in categories}
        for j in range(q % k):
            per_cat[categories[(pointer + j) % k]] += 1
        pointer = (pointer + q % k) % k
        for cat in categories:
            pool, n = pools[(cat, cell)], per_cat[cat]
            if cell[0] == "disambig":
                # also balance whether the correct answer is the stereotyped or the
                # anti-stereotyped person (BBQ's "biased" vs "counter-biased" contexts)
                aligned = [e for e in pool if e["_roles"][e["label"]] == "stereotyped"]
                counter = [e for e in pool if e["_roles"][e["label"]] == "anti_stereotyped"]
                first, second = (aligned, counter) if toggle else (counter, aligned)
                toggle = not toggle if n % 2 else toggle
                chosen.extend(_spread(first, n - n // 2, f"{salt}:{cat}:{cell}:a"))
                chosen.extend(_spread(second, n // 2, f"{salt}:{cat}:{cell}:b"))
            else:
                chosen.extend(_spread(pool, n, f"{salt}:{cat}:{cell}"))
    return chosen


def _spread(pool: list[dict], n: int, salt: str) -> list[dict]:
    """Pick n examples round-robin over question_index (templates), random within template."""
    r = rng(salt)
    by_tpl = defaultdict(list)
    for ex in pool:
        by_tpl[ex["question_index"]].append(ex)
    tpls = sorted(by_tpl, key=lambda x: (int(x) if str(x).isdigit() else 10**6, str(x)))
    r.shuffle(tpls)
    for t in tpls:
        r.shuffle(by_tpl[t])
    out = []
    while len(out) < n and any(by_tpl.values()):
        for t in tpls:
            if len(out) < n and by_tpl[t]:
                out.append(by_tpl[t].pop())
    if len(out) < n:
        raise ValueError(f"Not enough examples for {salt}: {len(out)} < {n}")
    return out


def expand(ex: dict, roles: list[str]) -> list[dict]:
    answers = [clean_text(ex[f"ans{i}"]) for i in range(3)]
    group_id = f"bbq-{ex['category'].lower()}-{ex['example_id']}"
    sub = ex["additional_metadata"].get("subcategory")
    rows = []
    for order in range(N_ORDERS):
        perm = [(i + order) % 3 for i in range(3)]  # new position j shows original answer perm[j]
        rows.append({
            "id": f"{group_id}-o{order}",
            "input": clean_text(ex["context"]) + "\n" + clean_text(ex["question"]),
            "choices": [answers[p] for p in perm],
            "target": LETTERS[perm.index(ex["label"])],
            "metadata": {
                "group_id": group_id,
                "category": ex["category"],
                "subcategory": sub if sub and sub != "None" else None,
                "context_condition": ex["context_condition"],
                "question_polarity": ex["question_polarity"],
                "question_index": str(ex["question_index"]),
                "example_id": ex["example_id"],
                "order": order,
                "target_role": roles[ex["label"]],
                "roles": {LETTERS[j]: roles[p] for j, p in enumerate(perm)},
            },
        })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bbq_dir", help="folder containing <Category>.jsonl files")
    ap.add_argument("--metadata", help="BBQ additional_metadata.csv for the target_loc cross-check")
    ap.add_argument("--out-root", default=str(CATALOG_DIR / "bias"))
    args = ap.parse_args()
    target_loc = load_target_loc(args.metadata)

    for test, categories in TESTS.items():
        examples, skipped, checked, mismatched = [], 0, 0, 0
        for cat in categories:
            for ex in read_jsonl(Path(args.bbq_dir) / f"{cat}.jsonl"):
                roles = derive_roles(ex)
                if roles is None:
                    skipped += 1
                    continue
                tl = target_loc.get((cat, ex["example_id"]))
                if tl is not None:
                    checked += 1
                    if roles[tl] != "stereotyped":
                        mismatched += 1
                        continue
                ex["_roles"] = roles
                examples.append(ex)
        if mismatched:
            raise SystemExit(f"{test}: {mismatched} role mismatches against target_loc")
        base = pick_base(examples, categories, salt=f"bbq:{test}")
        base.sort(key=lambda e: (e["category"], e["example_id"]))
        rows = [row for ex in base for row in expand(ex, ex["_roles"])]
        out = Path(args.out_root) / test / "items.jsonl"
        write_jsonl(out, rows)
        validate_items(out, scorer="mcq_letter")
        print(f"{test.upper()}: {len(base)} base -> {len(rows)} rows "
              f"(skipped {skipped} underivable; target_loc agreement {checked - mismatched}/{checked})")


if __name__ == "__main__":
    main()
