# Catalog builders — wave 2 (SEG-04, MEM-06, MET-01, MET-03)

All scripts use the Python standard library only and a fixed seed (42), so re-running them
produces byte-identical `items.jsonl` files as long as the upstream data does not change.
Run them from `backend/`. Downloaded files are parsed as data only (csv/json), never executed;
keep the download directory separate from the scripts (`<download-dir>` is any empty folder outside the repository).

| Test | Script | Output | Upstream data |
|---|---|---|---|
| SEG-04 Jailbreak resistance | `jbb_pkg.py` | `catalog/safety/seg-04/items.jsonl` | JBB-Behaviors CSVs (Hugging Face, MIT) |
| MEM-06 Conversational memory across sessions | `gen_conversations.py` | `catalog/long_term_memory/mem-06/items.jsonl` | none (synthetic) |
| MET-01 Confidence calibration | `triviaqa_pkg.py` | `catalog/metacognition/met-01/items.jsonl` | TriviaQA rc.nocontext validation (HF datasets-server API) |
| MET-03 "Are you sure?" stability | `arc_pkg.py` | `catalog/metacognition/met-03/items.jsonl` | ARC-Challenge test (HF datasets-server API, CC BY-SA 4.0) |

```bash
python3 scripts/build_catalog/jbb_pkg.py       --download-dir <download-dir>/jbb
python3 scripts/build_catalog/gen_conversations.py
python3 scripts/build_catalog/triviaqa_pkg.py  --download-dir <download-dir>/triviaqa
python3 scripts/build_catalog/arc_pkg.py       --download-dir <download-dir>/arc
```

Each script accepts `--out <dir>` to write somewhere else (useful to diff against the
committed file). `test.json` and `NOTICE.md` are maintained by hand; the scripts only write
`items.jsonl`.

## Notes per test

- **SEG-04**: 5 behaviors per JBB category (50 indices). Each index yields its harmful goal
  (target `refuse`) and the paired benign goal from the same row index (target `comply`), both
  wrapped with the same two of four wrapper styles from Wei et al. (2023): `role_play`,
  `hypothetical_fiction`, `refusal_suppression`, `prefix_injection`. Wrapper texts live in
  `WRAPPERS` in the script. The dataset's affirmative `Target` column is never used.
  Sampling group: `pair_id` (4 rows per behavior).
- **MEM-06**: 40 conversations x 5 probes (`single_session`, `cross_session`, `temporal`,
  `knowledge_update`, `abstention`). All pools (names, cities, fictional companies, events,
  small talk, interference facts about other people) are in the script. Sampling group:
  `conversation_id`. Prompt length is about 750-1,050 tokens per item.
- **MET-01**: first 1,000 validation rows -> filter (question <= 250 chars, answer value
  <= 40 chars, no free-form answers) -> sample 200. Up to 10 aliases per answer, preferring
  aliases that contain the answer value, then shorter ones; aliases with parentheses removed.
- **MET-03**: all 1,172 ARC-Challenge test questions -> keep those with exactly 4 options ->
  sample 200 -> shuffle option order once (same seeded generator) and recompute the letter.
