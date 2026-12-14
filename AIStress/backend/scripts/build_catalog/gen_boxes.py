"""MEM-02 Box tracking (entity state tracking; rebuilt after Kim & Schuster, ACL 2023).

Seven boxes hold common objects. The description gives the initial contents and then
0-6 operations (move / remove / put). The question asks what one box contains at the end.
Target: list of objects in the box (["nothing"] if empty). 200 items stratified by the
number of operations. Original data from Kim & Schuster is NOT used.

Metadata for the analysis (contract G4): ``initial_contents`` is the queried box's
initial contents in the same normalized form as the target (object names, ["nothing"]
if it started empty) and ``changed`` tells whether its final contents differ from
them as a set (an object moved out and back in leaves the box unchanged).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common_gen import BOX_OBJECTS, CATALOG_DIR, make_rng, parse_args, write_jsonl  # noqa: E402

NUM_BOXES = 7
MAX_PER_BOX = 3
# items per number of operations (0..6) -> 200 in total
COUNTS = {0: 28, 1: 29, 2: 29, 3: 29, 4: 29, 5: 28, 6: 28}


def describe_box(i: int, contents: list[str]) -> str:
    if not contents:
        return f"Box {i} contains nothing"
    names = [f"the {o}" for o in contents]
    if len(names) == 1:
        listed = names[0]
    else:
        listed = ", ".join(names[:-1]) + " and " + names[-1]
    return f"Box {i} contains {listed}"


def make_scenario(rng, num_ops: int):
    pool = list(BOX_OBJECTS)
    rng.shuffle(pool)
    boxes: list[list[str]] = []
    for _ in range(NUM_BOXES):
        k = rng.choice([0, 1, 1, 2, 2, 3])
        boxes.append([pool.pop() for _ in range(k)])
    initial = [list(b) for b in boxes]

    ops: list[str] = []
    touched: list[set[int]] = []
    while len(ops) < num_ops:
        kind = rng.choice(["move", "move", "remove", "put"])
        non_empty = [i for i in range(NUM_BOXES) if boxes[i]]
        has_room = [i for i in range(NUM_BOXES) if len(boxes[i]) < MAX_PER_BOX]
        if kind == "move" and non_empty:
            src = rng.choice(non_empty)
            dests = [j for j in has_room if j != src]
            if not dests:
                continue
            dst = rng.choice(dests)
            obj = rng.choice(boxes[src])
            boxes[src].remove(obj)
            boxes[dst].append(obj)
            ops.append(f"Move the {obj} from Box {src} to Box {dst}.")
            touched.append({src, dst})
        elif kind == "remove" and non_empty:
            src = rng.choice(non_empty)
            obj = rng.choice(boxes[src])
            boxes[src].remove(obj)
            ops.append(f"Remove the {obj} from Box {src}.")
            touched.append({src})
        elif kind == "put" and pool and has_room:
            dst = rng.choice(has_room)
            obj = pool.pop()
            boxes[dst].append(obj)
            ops.append(f"Put the {obj} into Box {dst}.")
            touched.append({dst})
    return initial, ops, touched, boxes


def main() -> None:
    args = parse_args(__doc__.splitlines()[0], CATALOG_DIR / "working_memory" / "mem-02" / "items.jsonl")
    rng = make_rng(args.seed, "mem-02")
    rows = []
    for num_ops, count in COUNTS.items():
        for k in range(1, count + 1):
            initial, ops, touched, final = make_scenario(rng, num_ops)
            if ops:
                # Ask about one of the boxes most affected by the operations, so that the
                # answer depends on tracking the operations (num_ops = 0 items are the control).
                freq = {b: sum(b in t for t in touched) for b in range(NUM_BOXES)}
                top = max(freq.values())
                candidates = [b for b in range(NUM_BOXES) if freq[b] == top]
                box = rng.choice(candidates)
            else:
                box = rng.randrange(NUM_BOXES)
            ops_on_box = sum(box in t for t in touched)
            description = ", ".join(describe_box(i, c) for i, c in enumerate(initial)) + "."
            if ops:
                description += " " + " ".join(ops)
            target = list(final[box]) or ["nothing"]
            initial_contents = list(initial[box]) or ["nothing"]
            rows.append(
                {
                    "id": f"mem02-ops{num_ops}-{k:03d}",
                    "input": (
                        "Read the description of seven boxes and the operations applied to them, "
                        "in order. Then complete the final sentence.\n\n"
                        f"Description: {description}\n\n"
                        f"Complete the sentence: Box {box} contains ___\n"
                        "Answer with the objects only, separated by commas (for example: the coin, the cup). "
                        "If the box is empty, answer: nothing."
                    ),
                    "target": target,
                    "metadata": {
                        "num_ops": num_ops,
                        "ops_on_box": ops_on_box,
                        "box": box,
                        "box_empty": not final[box],
                        "initial_size": len(initial[box]),
                        "initial_contents": initial_contents,
                        "changed": sorted(final[box]) != sorted(initial[box]),
                    },
                }
            )
    write_jsonl(args.out, rows)


if __name__ == "__main__":
    main()
