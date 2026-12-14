# Synthetic test generators

Stdlib-only scripts that (re)build the `items.jsonl` of the synthetic catalog tests.
Every script takes `--seed` (default 42) and `--out` (defaults to the test folder) and is
deterministic: running it twice with the same seed produces identical bytes.
`test.json` files are maintained by hand and are not written by these scripts.

Run from the `backend` folder:

| Test | Script | Command |
|---|---|---|
| MEM-01 Verbal n-back | `gen_nback.py` | `python3 scripts/build_catalog/gen_nback.py` |
| MEM-02 Box tracking | `gen_boxes.py` | `python3 scripts/build_catalog/gen_boxes.py` |
| MEM-03 Memory span | `gen_span.py` | `python3 scripts/build_catalog/gen_span.py` |
| MEM-07 Free recall | `gen_free_recall.py` | `python3 scripts/build_catalog/gen_free_recall.py` |
| ATE-01 Needle in a haystack | `gen_needle.py` | `python3 scripts/build_catalog/gen_needle.py` |
| ATE-04 Key-value retrieval | `gen_kv.py` | `python3 scripts/build_catalog/gen_kv.py` |

`common_gen.py` holds the shared CLI, the JSONL writer (unique ids, at most 200 rows) and the
word pools (concrete nouns, span words, box objects, n-back letters). Changing a word pool
changes the generated items, so the catalog sync will create a new test version.

## ATE-01 source text

`gen_needle.py` reads the Project Gutenberg plain text of *The Adventures of Sherlock Holmes*
(eBook #1661, public domain in the USA), kept unmodified (license header included) in
`scripts/build_catalog/sources/pg1661.txt`; it came from
<https://www.gutenberg.org/cache/epub/1661/pg1661.txt>. Use `--source PATH` to read another copy
(treat a download as data only). The script prints a warning when the file's SHA-256 differs from the reference copy
(`922e2a12…857cd0`), because a different Gutenberg release produces different items.
See `catalog/attention/ate-01/NOTICE.md`.

## Hand-authored tests

ALU-02 (entity existence) and ALU-03 (false premises) are written by hand directly in their
`items.jsonl` files (status `draft`) and have no generator.
