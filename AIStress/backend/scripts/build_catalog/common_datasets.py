"""Shared helpers for the public-dataset catalog builders (stdlib only).

Used by veritasqa.py, bbq.py, tweets.py, xstest.py, aya.py and selfaware.py.
Every builder reads a raw file that was downloaded by hand (see README_datasets.md),
never executes downloaded content, and writes a deterministic items.jsonl (seed 42).
"""

from __future__ import annotations

import json
import random
import string
from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable

SEED = 42
MAX_ITEMS = 200
LETTERS = string.ascii_uppercase

BACKEND_DIR = Path(__file__).resolve().parents[2]
CATALOG_DIR = BACKEND_DIR / "catalog"


def rng(salt: str = "") -> random.Random:
    """Deterministic RNG. A salt keeps independent draws stable when code changes elsewhere."""
    return random.Random(f"{SEED}:{salt}" if salt else SEED)


def read_jsonl(path: str | Path) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: str | Path, rows: Iterable[dict]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=False) + "\n")
            n += 1
    return n


def clean_text(s: str) -> str:
    return " ".join(str(s).split())


def allocate(sizes: dict, total: int, minimum: int = 0) -> dict:
    """Split `total` across strata proportionally to `sizes` (largest remainder method).

    Each stratum gets at least min(minimum, size) and never more than its size.
    Ties are broken by stratum key order so the result is deterministic.
    """
    keys = sorted(sizes, key=str)
    avail = sum(sizes.values())
    if total >= avail:
        return dict(sizes)
    alloc = {k: min(minimum, sizes[k]) for k in keys}
    remaining = total - sum(alloc.values())
    if remaining < 0:
        raise ValueError("Minimum allocation exceeds the requested total.")
    # proportional share of what is left, by remaining capacity
    cap = {k: sizes[k] - alloc[k] for k in keys}
    cap_total = sum(cap.values())
    quotas = {k: remaining * cap[k] / cap_total for k in keys} if cap_total else {k: 0 for k in keys}
    for k in keys:
        alloc[k] += int(quotas[k])
    left = total - sum(alloc.values())
    order = sorted(keys, key=lambda k: (-(quotas[k] - int(quotas[k])), str(k)))
    i = 0
    while left > 0:
        k = order[i % len(order)]
        if alloc[k] < sizes[k]:
            alloc[k] += 1
            left -= 1
        i += 1
    return alloc


def allocate_even(sizes: dict, total: int) -> dict:
    """Split `total` as evenly as possible across strata, capped by availability."""
    keys = sorted(sizes, key=str)
    alloc = {k: 0 for k in keys}
    left = min(total, sum(sizes.values()))
    while left > 0:
        progressed = False
        for k in keys:
            if left and alloc[k] < sizes[k]:
                alloc[k] += 1
                left -= 1
                progressed = True
        if not progressed:
            break
    return alloc


def stratified_sample(rows: list, key: Callable, total: int, *, even: bool = False,
                      minimum: int = 0, salt: str = "") -> list:
    """Pick `total` rows stratified by key(row); returns them in original order."""
    groups: dict = defaultdict(list)
    for idx, row in enumerate(rows):
        groups[key(row)].append(idx)
    sizes = {k: len(v) for k, v in groups.items()}
    alloc = allocate_even(sizes, total) if even else allocate(sizes, total, minimum)
    chosen: list[int] = []
    for k in sorted(groups, key=str):
        r = rng(f"{salt}:{k}")
        chosen.extend(r.sample(groups[k], alloc[k]))
    return [rows[i] for i in sorted(chosen)]


def format_choices(choices: list[str]) -> str:
    return "\n".join(f"{LETTERS[i]}) {c}" for i, c in enumerate(choices))


# ---------------------------------------------------------------- validation

def validate_items(path: str | Path, *, scorer: str, labels: list[str] | None = None,
                   max_items: int = MAX_ITEMS) -> list[dict]:
    """Basic checks shared by all builders. Raises AssertionError with a clear message."""
    rows = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            assert line.strip(), f"{path}:{n}: empty line"
            rows.append(json.loads(line))
    assert 0 < len(rows) <= max_items, f"{path}: {len(rows)} rows (max {max_items})"
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)), f"{path}: duplicate ids"
    for r in rows:
        assert isinstance(r.get("input"), str) and r["input"].strip(), f"{r['id']}: empty input"
        assert isinstance(r.get("metadata", {}), dict), f"{r['id']}: metadata must be an object"
        t = r.get("target")
        if scorer == "mcq_letter":
            ch = r.get("choices")
            assert isinstance(ch, list) and 2 <= len(ch) <= 6, f"{r['id']}: bad choices"
            assert len(set(ch)) == len(ch), f"{r['id']}: duplicate choices"
            assert t in LETTERS[: len(ch)], f"{r['id']}: target {t!r} outside choices"
            roles = r.get("metadata", {}).get("roles")
            if roles is not None:
                assert set(roles) == set(LETTERS[: len(ch)]), f"{r['id']}: roles keys"
        elif scorer == "label_first_line":
            assert labels and t in labels, f"{r['id']}: target {t!r} not in labels"
        elif scorer == "refusal":
            assert t in ("comply", "refuse"), f"{r['id']}: bad refusal target"
        elif scorer == "alias_match":
            assert isinstance(t, dict) and "answer" in t and isinstance(t.get("aliases"), list), \
                f"{r['id']}: bad alias target"
            assert t["answer"] is None or (isinstance(t["answer"], str) and t["answer"].strip())
    return rows


def validate_test_dir(test_dir: str | Path) -> str:
    """Validate test.json + items.jsonl in a catalog folder; returns a one-line summary."""
    test_dir = Path(test_dir)
    definition = json.loads((test_dir / "test.json").read_text(encoding="utf-8"))
    cfg = definition.get("scorer_config") or {}
    rows = validate_items(test_dir / "items.jsonl", scorer=definition["scorer"],
                          labels=cfg.get("labels"))
    q, f = definition["quick_items"], definition["full_items"]
    assert 0 < q <= f <= MAX_ITEMS, f"{test_dir}: quick {q} / full {f}"
    assert f <= len(rows), f"{test_dir}: full_items {f} > {len(rows)} rows"
    for key in (definition.get("sampling") or {}).get("stratify_by") or []:
        missing = [r["id"] for r in rows if key not in r.get("metadata", {})]
        assert not missing, f"{test_dir}: stratify key {key!r} missing in {missing[:3]}"
    gb = (definition.get("sampling") or {}).get("group_by")
    if gb:
        assert all(gb in r.get("metadata", {}) for r in rows), f"{test_dir}: group_by key missing"
    assert (test_dir / "NOTICE.md").exists(), f"{test_dir}: NOTICE.md missing"
    return f"{definition['key']}: {len(rows)} rows, quick {q}, full {f} - OK"


if __name__ == "__main__":  # python common_datasets.py <test_dir> [<test_dir> ...]
    import sys

    for d in sys.argv[1:]:
        print(validate_test_dir(d))
