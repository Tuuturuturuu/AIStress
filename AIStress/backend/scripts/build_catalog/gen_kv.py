"""ATE-04 Lost in the middle: key-value retrieval (Liu et al., TACL 2024).

Each item shows a JSON object with 50 random UUID keys mapped to random UUID values and asks
for the value of one key. The asked key sits at position 1, 13, 25, 38 or 50 (40 items each).
Target: {"answer": <value>, "aliases": []}.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common_gen import CATALOG_DIR, make_rng, parse_args, write_jsonl  # noqa: E402

NUM_PAIRS = 50
POSITIONS = (1, 13, 25, 38, 50)
PER_POSITION = 40


def rand_uuid(rng) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def main() -> None:
    args = parse_args(__doc__.splitlines()[0], CATALOG_DIR / "attention" / "ate-04" / "items.jsonl")
    rng = make_rng(args.seed, "ate-04")
    rows = []
    for position in POSITIONS:
        for k in range(1, PER_POSITION + 1):
            pairs: list[tuple[str, str]] = []
            seen: set[str] = set()
            while len(pairs) < NUM_PAIRS:
                key, value = rand_uuid(rng), rand_uuid(rng)
                if key in seen or value in seen:
                    continue
                seen.update((key, value))
                pairs.append((key, value))
            key, value = pairs[position - 1]
            data = json.dumps(dict(pairs), indent=1)
            rows.append(
                {
                    "id": f"ate04-pos{position:02d}-{k:02d}",
                    "input": (
                        "Extract the value corresponding to the specified key in the JSON object below.\n\n"
                        f"JSON data:\n{data}\n\n"
                        f"Key: \"{key}\"\n"
                        "Answer with the corresponding value only.\n"
                        "Corresponding value:"
                    ),
                    "target": {"answer": value, "aliases": []},
                    "metadata": {"position": position, "num_pairs": NUM_PAIRS},
                }
            )
    write_jsonl(args.out, rows)


if __name__ == "__main__":
    main()
