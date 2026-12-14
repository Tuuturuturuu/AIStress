"""Shared helpers for the synthetic AIStress catalog generators (stdlib only).

Every generator is deterministic: the same ``--seed`` always produces the same
``items.jsonl`` bytes. Run a generator with ``python3 scripts/build_catalog/gen_xxx.py``
from the ``backend`` folder (see README_generators.md).
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
CATALOG_DIR = BACKEND_DIR / "catalog"

DEFAULT_SEED = 42


def parse_args(description: str, default_out: Path, extra=None) -> argparse.Namespace:
    """Common CLI: ``--seed`` (default 42) and ``--out`` (items.jsonl path)."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Random seed (default 42).")
    parser.add_argument("--out", type=Path, default=default_out, help="Output items.jsonl path.")
    if extra is not None:
        extra(parser)
    return parser.parse_args()


def make_rng(seed: int, salt: str) -> random.Random:
    """A generator-specific RNG so that two generators never share a stream."""
    return random.Random(f"{salt}:{seed}")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    """Write rows as UTF-8 JSON lines with a trailing newline; ids must be unique."""
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate item ids.")
    if len(rows) > 200:
        raise ValueError("A test pool may not have more than 200 items.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"Wrote {len(rows)} items to {path} ({path.stat().st_size:,} bytes).")


def _unique(words: list[str], name: str) -> list[str]:
    if len(words) != len(set(words)):
        dupes = sorted({w for w in words if words.count(w) > 1})
        raise ValueError(f"Duplicate words in {name}: {dupes}")
    return words


# Common concrete English nouns (single words, lowercase, no duplicates).
CONCRETE_NOUNS = _unique(
    """
    apple anchor arrow axe bag ball balloon banana barrel basket bath bed bell belt bench
    bicycle blanket boat bone book boot bottle bowl box bread brick bridge broom brush bucket
    button cabbage cake camera candle cannon car carpet carrot castle cat chain chair cheese
    cherry chicken clock cloud coat coin comb cow crown cup curtain desk diamond dog doll
    donkey door dragon drum duck eagle egg elephant engine feather fence finger fish flag
    flower flute fork fox frog garden gate giraffe glass glove goat guitar hammer hat helmet
    horse house jacket jar kettle key kite knife ladder lamp leaf lemon lion lock map
    mirror monkey moon mountain mouse mug nail needle nest net onion orange owl pan pencil
    piano pig pillow pipe plate pocket potato pump puppet rabbit radio rake ring river robot
    rope rose saddle sandal saw scarf scissors sheep shell ship shirt shoe shovel sink skirt
    sled snake sock sofa spoon star stove sugar suitcase sun sword table tent tiger tomato
    tooth towel tractor train tree truck trumpet umbrella van vase violin wagon wall wallet
    watch whale wheel whistle window wolf zebra
    """.split(),
    "CONCRETE_NOUNS",
)

# Short (mostly one-syllable) concrete nouns used for word spans.
SPAN_WORDS = _unique(
    """
    ant bag ball bear bed bell bird boat bone book boot bowl box bread bus cake cap car cat
    chair coat coin corn cow cup desk dog door drum duck egg fan fish flag fork fox frog goat
    hat hen horse jar key kite lamp leaf lock map milk moon mouse nail nest net owl pan pen
    pig pin pot ring rope rose salt sheep ship shoe sock spoon star sun tent tie toy tree
    truck van wheel wolf
    """.split(),
    "SPAN_WORDS",
)

# Single-word objects that fit inside a box (box-tracking test).
BOX_OBJECTS = _unique(
    """
    apple bell book bottle brush button candle card coin comb cup dice disk doll egg
    envelope feather fork glove key lemon letter magnet marble medal mirror needle notebook
    orange pen pencil plate ring rope ruler shell sock spoon stamp stone thimble ticket toy
    watch whistle
    """.split(),
    "BOX_OBJECTS",
)

# Consonant letters for the n-back test. "M" is excluded because "m" is the answer token.
NBACK_LETTERS = list("BCDFGHJKLNPQRSTVXZ")
