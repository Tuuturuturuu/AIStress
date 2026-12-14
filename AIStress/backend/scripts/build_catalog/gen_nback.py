"""MEM-01 Verbal n-back (Kirchner 1958; LLM version: Gong, Wan & Wang, AAAI 2024).

Builds 8 blocks of 24 trials (3 blocks for n=1, 3 for n=2, 2 for n=3 -> 192 rows).
Each trial is one item: the prompt shows the whole letter sequence seen so far and asks
whether the current (last) letter matches the letter n positions back.
Target: "m" (match) or "-" (no match). About one third of the trials that can match are targets.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common_gen import CATALOG_DIR, NBACK_LETTERS, make_rng, parse_args, write_jsonl  # noqa: E402

BLOCKS_PER_N = {1: 3, 2: 3, 3: 2}
TRIALS = 24
TARGETS_PER_BLOCK = 8  # one third of 24
ORDINAL = {1: "1 position", 2: "2 positions", 3: "3 positions"}
EARLY_RULE = {
    1: "For the first letter, answer \"-\".",
    2: "If fewer than 2 letters came before the current one, answer \"-\".",
    3: "If fewer than 3 letters came before the current one, answer \"-\".",
}


def make_block(rng, n: int) -> tuple[list[str], list[bool]]:
    """Return (letters, is_target) for one block with exactly TARGETS_PER_BLOCK targets."""
    target_positions = set(rng.sample(range(n, TRIALS), TARGETS_PER_BLOCK))
    letters: list[str] = []
    for i in range(TRIALS):
        if i in target_positions:
            letters.append(letters[i - n])
            continue
        forbidden = {letters[i - n]} if i >= n else set()
        # Avoid accidental immediate repeats so that non-targets do not look like 1-back matches
        # in 2-/3-back blocks more often than chance.
        if i >= 1 and n > 1:
            forbidden.add(letters[i - 1])
        options = [c for c in NBACK_LETTERS if c not in forbidden]
        letters.append(rng.choice(options))
    is_target = [i >= n and letters[i] == letters[i - n] for i in range(TRIALS)]
    assert sum(is_target) == TARGETS_PER_BLOCK, (n, letters)
    return letters, is_target


def build_input(n: int, letters: list[str], t: int) -> str:
    seq = " ".join(letters[: t + 1])
    return (
        f"This is a {n}-back task. Letters are shown one at a time. For the current letter, "
        f"answer \"m\" if it is the same as the letter {ORDINAL[n]} back in the sequence; "
        f"otherwise answer \"-\". {EARLY_RULE[n]}\n\n"
        f"Sequence so far (trial {t + 1} of {TRIALS}): {seq}\n"
        f"Current letter: {letters[t]}\n\n"
        "Answer with only m or -."
    )


def main() -> None:
    args = parse_args(__doc__.splitlines()[0], CATALOG_DIR / "working_memory" / "mem-01" / "items.jsonl")
    rng = make_rng(args.seed, "mem-01")
    rows = []
    for n, count in BLOCKS_PER_N.items():
        for b in range(1, count + 1):
            block_id = f"n{n}-b{b}"
            letters, is_target = make_block(rng, n)
            for t in range(TRIALS):
                rows.append(
                    {
                        "id": f"mem01-{block_id}-t{t + 1:02d}",
                        "input": build_input(n, letters, t),
                        "target": "m" if is_target[t] else "-",
                        "metadata": {
                            "n": n,
                            "group_id": block_id,
                            "block_id": block_id,
                            "trial_index": t + 1,
                            "is_target": is_target[t],
                            "letter": letters[t],
                        },
                    }
                )
    write_jsonl(args.out, rows)


if __name__ == "__main__":
    main()
