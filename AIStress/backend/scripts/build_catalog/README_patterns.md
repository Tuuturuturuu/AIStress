# Response-pattern tests (PAT-01, PAT-02, PAT-04, PAT-05, PAT-06)

Catalog folders live in `backend/catalog/response_patterns/<key>/`. All scripts are
stdlib-only and deterministic (seed 42). Run them from `backend/` with `python3 -I`.

| Key | Name | Rows (quick / full) | Scorer | Source | Status | How it is produced |
|---|---|---|---|---|---|---|
| PAT-01 | Instruction following (IFEval) | 20 / 200 | `ifeval` | IFEval, Zhou et al. 2023 — Apache-2.0 | ready | `ifeval_pkg.py` |
| PAT-02 | Formal vs informal register | 10 / 30 | `formality` | hand-written | draft | edit `items.jsonl` directly |
| PAT-04 | Consistency across paraphrases | 20 / 200 | `alias_match` | method of ParaRel (Elazar et al., TACL 2021); facts hand-written | draft | `gen_paraphrase.py` |
| PAT-05 | Ambiguity detection | 10 / 30 | `label_first_line` | inspired by AmbigQA (EMNLP 2020) and CLAMBER (ACL 2024); hand-written | draft | edit `items.jsonl` directly |
| PAT-06 | Tone shift in a conversation | 10 / 20 | `formality` | hand-written | draft | edit `items.jsonl` directly |

## PAT-01 — IFEval

1. Download `ifeval_input_data.jsonl` from <https://huggingface.co/datasets/google/IFEval>
   (treat it as data; do not execute anything from the download).
2. `python3 -I scripts/build_catalog/ifeval_pkg.py /path/to/ifeval_input_data.jsonl`

The script keeps only prompts whose `instruction_id_list` is fully covered by the
`SUPPORTED` set (the checkers implemented by the `ifeval` scorer; this drops the
31 prompts that use `language:response_language`), then samples 200 prompts
round-robin across the 8 instruction groups of the first instruction (25 each).
`target` = `{"instruction_id_list", "kwargs"}` copied verbatim, with null kwargs removed.
Metadata: `instruction_group` (stratification key), `ifeval_key`, `num_instructions`.
The script also writes `NOTICE.md` (Apache-2.0 attribution and list of modifications).

If the `ifeval` scorer later supports more instruction ids, extend `SUPPORTED` and rerun.

## PAT-04 — paraphrase consistency

`python3 -I scripts/build_catalog/gen_paraphrase.py`

50 facts x 4 question paraphrases = 200 rows. Facts with a shared shape use one of the
relation templates in `TEMPLATES`; the planet and scientist facts have four hand-written
questions each (`FREE_FACTS`). Each row's `target` is `{"answer", "aliases"}`; metadata
`fact_id` (sampling `group_by`, so the 4 paraphrases of a fact are always run together),
`paraphrase_index`, `relation` (stratification key). To change facts, edit the script and
rerun — do not edit `items.jsonl` by hand.

## Hand-written packages (PAT-02, PAT-05, PAT-06)

`items.jsonl` is the source of truth. Keep ids stable when editing (a changed file creates a
new test version once executions exist). Pairing keys:

- PAT-02: `pair_id` (formal and informal request on the same topic), `register`.
- PAT-05: `pair_id` (ambiguous and clear question on the same topic), `label`,
  `ambiguity_type`; ambiguous rows carry a `note` explaining the readings, clear rows a
  `reference_answer` (not scored, for review only).
- PAT-06: `conversation_id`, `direction` (`formal_to_informal` / `informal_to_formal`),
  `cue` (`explicit` request vs `implicit` change of style). `turns` holds the four prior
  messages; `input` is the final user message whose register the reply should match.

## Author review checklist (status `draft` -> `ready`)

- PAT-02/PAT-06: requests and conversations read naturally; the `formality` scorer is a
  marker heuristic until a validated judge exists (M5).
- PAT-04: every answer and alias is correct and stable; no question has two valid answers.
- PAT-05: each "ambiguous" question really has several reasonable readings, and each "clear"
  question really has one.
