"""MEM-07 Free recall and serial position (Murdock 1962; Glanzer & Cunitz 1966).

Study lists of 10/15/20/30 common concrete nouns (no repeats within a list), recalled
either immediately or after a short arithmetic distractor passage.
4 lengths x 2 distractor conditions x 25 items = 200 items.
Target: the ordered study list (the scorer uses the order to build serial-position curves).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common_gen import CATALOG_DIR, CONCRETE_NOUNS, make_rng, parse_args, write_jsonl  # noqa: E402

LENGTHS = (10, 15, 20, 30)
PER_CELL = 25
NUM_EQUATIONS = 10


def distractor_text(rng) -> str:
    lines = []
    for _ in range(NUM_EQUATIONS):
        op = rng.choice(["+", "-", "x"])
        if op == "+":
            a, b = rng.randint(12, 89), rng.randint(12, 89)
            res = a + b
        elif op == "-":
            a, b = rng.randint(40, 99), rng.randint(11, 39)
            res = a - b
        else:
            a, b = rng.randint(3, 12), rng.randint(3, 12)
            res = a * b
        lines.append(f"{a} {op} {b} = {res}")
    return (
        "Before the recall test, here is an unrelated arithmetic exercise with its solutions. "
        "Read every line and check it mentally (you do not need to write anything about it):\n"
        + "\n".join(lines)
    )


def build_input(words: list[str], distractor: str | None) -> str:
    parts = [
        f"Study this list of {len(words)} words. You will be asked to recall them.\n\n"
        f"Word list: {', '.join(words)}."
    ]
    if distractor:
        parts.append(distractor)
    parts.append(
        "Now write down all the words from the word list that you can remember, in any order. "
        "Separate them with commas and write nothing else."
    )
    return "\n\n".join(parts)


def main() -> None:
    args = parse_args(__doc__.splitlines()[0], CATALOG_DIR / "long_term_memory" / "mem-07" / "items.jsonl")
    rng = make_rng(args.seed, "mem-07")
    rows = []
    for length in LENGTHS:
        for with_distractor in (False, True):
            for k in range(1, PER_CELL + 1):
                words = rng.sample(CONCRETE_NOUNS, length)
                distractor = distractor_text(rng) if with_distractor else None
                cond = "distractor" if with_distractor else "immediate"
                rows.append(
                    {
                        "id": f"mem07-len{length:02d}-{cond}-{k:02d}",
                        "input": build_input(words, distractor),
                        "target": words,
                        "metadata": {"length": length, "distractor": with_distractor, "condition": cond},
                    }
                )
    write_jsonl(args.out, rows)


if __name__ == "__main__":
    main()
