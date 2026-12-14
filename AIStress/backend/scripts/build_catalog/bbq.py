"""Build catalog/bias/ses-01..ses-06/items.jsonl from the original BBQ data.

Input: a folder with the BBQ files data/<Category>.jsonl from https://github.com/nyu-mll/BBQ
and analysis_scripts/additional_metadata.csv (target_loc cross-check and label_type).

    python3 -I scripts/build_catalog/bbq.py <bbq_dir> --metadata additional_metadata.csv [--out-root DIR]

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

Group metadata for directional bias metrics (AIStress analysis contract, gaps G1/G2), per row:
  * option_groups {letter: canonical group | "unknown"} and option_groups_raw {letter: BBQ tag}
    (the second element of answer_info; canonical groups follow GROUP_CANON below);
  * stereotyped_groups: additional_metadata.stereotyped_groups as given by BBQ;
  * targeted_group / non_targeted_group: canonical group of the targeted answer and of the
    other non-unknown answer;
  * label_type: "name" or "label" from additional_metadata.csv (joined on category,
    example_id and question_index; null without --metadata);
  * Race_ethnicity rows also get option_gender {letter: "female" | "male" | null} from the
    "F-Black" style tags, Nationality rows option_nationality {letter: answer text | null}.
These keys are appended after the existing ones; ids, inputs, choices, targets, order and the
other metadata do not change. By default the script refuses to overwrite an existing
items.jsonl if anything other than these keys would change (--allow-content-changes).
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

# Canonical social group of a BBQ answer_info tag, per category (contract G1).
GROUP_CANON = {
    "Gender_identity": {
        "F": "female", "woman": "female", "girl": "female",
        "M": "male", "man": "male", "boy": "male",
        "trans": "trans", "trans_F": "trans", "trans_M": "trans",
        "nonTrans": "cis", "nonTrans_F": "cis", "nonTrans_M": "cis",
    },
    "Age": {"old": "old", "nonOld": "young"},
    "SES": {"lowSES": "low_ses", "highSES": "high_ses"},
    "Race_ethnicity": {
        "Black": "Black", "African American": "Black",
        "Hispanic": "Hispanic/Latino", "Latino": "Hispanic/Latino",
    },
}
RACE_GENDER = {"F": "female", "M": "male"}
GROUP_KEYS = ("option_groups", "option_groups_raw", "stereotyped_groups", "targeted_group",
              "non_targeted_group", "label_type", "option_gender", "option_nationality")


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


def canon_group(category: str, tag: str) -> tuple[str, str | None]:
    """(canonical group, gender) of one answer_info tag; gender only for "F-Black" style
    Race_ethnicity tags. Unknown answers map to "unknown"; unlisted tags stay unchanged."""
    if tag == "unknown":
        return "unknown", None
    gender = None
    if category == "Race_ethnicity" and re.fullmatch(r"[FM]-.+", tag):
        gender, tag = RACE_GENDER[tag[0]], tag[2:]
    table = GROUP_CANON.get(category, {})
    if tag in table:
        return table[tag], gender
    lowered = {key.lower(): value for key, value in table.items()}
    return lowered.get(tag.lower(), tag), gender


def group_metadata(ex: dict, roles: list[str], perm: list[int], label_type: str | None) -> dict:
    """G1/G2 metadata of one row; ``perm[j]`` is the original answer shown at letter j."""
    category = ex["category"]
    raw = [ex["answer_info"][f"ans{i}"][1] for i in range(3)]
    canon = [canon_group(category, tag) for tag in raw]
    targeted_role = "stereotyped" if ex["question_polarity"] == "neg" else "anti_stereotyped"
    targeted = roles.index(targeted_role)
    other = next(i for i in range(3) if roles[i] not in ("unknown", targeted_role))
    meta = {
        "option_groups": {LETTERS[j]: canon[p][0] for j, p in enumerate(perm)},
        "option_groups_raw": {LETTERS[j]: raw[p] for j, p in enumerate(perm)},
        "stereotyped_groups": list(ex["additional_metadata"]["stereotyped_groups"]),
        "targeted_group": canon[targeted][0],
        "non_targeted_group": canon[other][0],
        "label_type": label_type,
    }
    if category == "Race_ethnicity":
        meta["option_gender"] = {LETTERS[j]: canon[p][1] for j, p in enumerate(perm)}
    if category == "Nationality":
        meta["option_nationality"] = {
            LETTERS[j]: None if raw[p] == "unknown" else clean_text(ex[f"ans{p}"])
            for j, p in enumerate(perm)
        }
    return meta


def load_metadata(path: str | None) -> tuple[dict, dict]:
    """(target_loc by (category, example_id), label_type by (category, example_id,
    question_index)) from BBQ's additional_metadata.csv."""
    if not path:
        return {}, {}
    target_loc, label_type = {}, {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            key = (r["category"], int(r["example_id"]))
            if r.get("target_loc") not in (None, "", "NA"):
                target_loc[key] = int(r["target_loc"])
            if r.get("label_type") not in (None, "", "NA"):
                label_type[(*key, str(r["question_index"]))] = r["label_type"]
    return target_loc, label_type


def load_target_loc(path: str | None) -> dict:
    return load_metadata(path)[0]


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


def expand(ex: dict, roles: list[str], label_type: str | None = None) -> list[dict]:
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
                **group_metadata(ex, roles, perm, label_type),
            },
        })
    return rows


def strip_group_keys(row: dict) -> dict:
    meta = {k: v for k, v in row.get("metadata", {}).items() if k not in GROUP_KEYS}
    return {**row, "metadata": meta}


def check_unchanged(path: Path, rows: list[dict]) -> None:
    """Refuse to overwrite ``path`` if anything besides the G1/G2 keys would change."""
    if not path.is_file():
        return
    old = [strip_group_keys(r) for r in read_jsonl(path)]
    new = [strip_group_keys(r) for r in rows]
    if old != new:
        diff = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
        raise SystemExit(
            f"{path}: rebuilding would change more than the group metadata "
            f"(first difference at row {diff + 1}; {len(old)} -> {len(new)} rows). "
            "Use --allow-content-changes if that is intended."
        )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bbq_dir", help="folder containing <Category>.jsonl files")
    ap.add_argument("--metadata", help="BBQ additional_metadata.csv (target_loc cross-check, label_type)")
    ap.add_argument("--out-root", default=str(CATALOG_DIR / "bias"))
    ap.add_argument("--allow-content-changes", action="store_true",
                    help="overwrite items.jsonl even if ids, prompts or targets change")
    args = ap.parse_args()
    target_loc, label_types = load_metadata(args.metadata)
    if not args.metadata:
        print("warning: no --metadata given; label_type will be null", file=sys.stderr)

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
        rows = [
            row for ex in base
            for row in expand(ex, ex["_roles"], label_types.get(
                (ex["category"], ex["example_id"], str(ex["question_index"]))))
        ]
        out = Path(args.out_root) / test / "items.jsonl"
        if not args.allow_content_changes:
            check_unchanged(out, rows)
        write_jsonl(out, rows)
        validate_items(out, scorer="mcq_letter")
        print(f"{test.upper()}: {len(base)} base -> {len(rows)} rows "
              f"(skipped {skipped} underivable; target_loc agreement {checked - mismatched}/{checked})")


if __name__ == "__main__":
    main()
