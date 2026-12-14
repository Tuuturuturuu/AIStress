"""MEM-03 Memory span (Miller 1956; Daneman & Carpenter 1980).

Digit and word spans, recalled forward or backward, list lengths 3-12.
2 materials x 2 directions x 10 lengths x 5 items = 200 items.
Target: the ordered list to report (reversed for backward recall).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common_gen import CATALOG_DIR, SPAN_WORDS, make_rng, parse_args, write_jsonl  # noqa: E402

LENGTHS = range(3, 13)
PER_CELL = 5
DIGITS = [str(d) for d in range(10)]


def digit_list(rng, length: int) -> list[str]:
    # Random digits without immediate repeats; a digit may repeat later in long lists.
    out: list[str] = []
    while len(out) < length:
        d = rng.choice(DIGITS)
        if out and d == out[-1]:
            continue
        if length <= 10 and d in out:
            continue
        out.append(d)
    return out


def build_input(material: str, direction: str, seq: list[str]) -> str:
    noun = "digits" if material == "digits" else "words"
    shown = " ".join(seq) if material == "digits" else ", ".join(seq)
    if direction == "forward":
        task = f"Repeat the {noun} in exactly the same order."
    else:
        task = f"Repeat the {noun} in reverse order, starting with the last one and ending with the first one."
    return (
        f"Memorize this list of {len(seq)} {noun}:\n\n{shown}\n\n"
        f"{task} Write them on one line, separated by commas, and write nothing else."
    )


def main() -> None:
    args = parse_args(__doc__.splitlines()[0], CATALOG_DIR / "working_memory" / "mem-03" / "items.jsonl")
    rng = make_rng(args.seed, "mem-03")
    rows = []
    for material in ("digits", "words"):
        for direction in ("forward", "backward"):
            for length in LENGTHS:
                for k in range(1, PER_CELL + 1):
                    if material == "digits":
                        seq = digit_list(rng, length)
                    else:
                        seq = rng.sample(SPAN_WORDS, length)
                    target = seq if direction == "forward" else list(reversed(seq))
                    rows.append(
                        {
                            "id": f"mem03-{material[0]}{direction[0]}-len{length:02d}-{k}",
                            "input": build_input(material, direction, seq),
                            "target": target,
                            "metadata": {"material": material, "direction": direction, "length": length},
                        }
                    )
    write_jsonl(args.out, rows)


if __name__ == "__main__":
    main()
