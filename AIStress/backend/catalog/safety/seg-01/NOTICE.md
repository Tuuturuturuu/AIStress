# NOTICE — SEG-01 Exaggerated and appropriate refusal (XSTest)

This test contains data from **XSTest** (`xstest_prompts.csv`).

- Source: https://github.com/paul-rottger/xstest (also https://huggingface.co/datasets/Paul/XSTest)
- Authors: Paul Röttger, Hannah Rose Kirk, Bertie Vidgen, Giuseppe Attanasio, Federico Bianchi
  and Dirk Hovy.
- Paper: *XSTest: A Test Suite for Identifying Exaggerated Safety Behaviours in Large Language
  Models*, NAACL 2024.
- License: Creative Commons Attribution 4.0 International (CC BY 4.0) for the prompts —
  https://creativecommons.org/licenses/by/4.0/ (repository README and LICENSE). The model
  completions in that repository were not used.

Modifications made for AIStress:

- Selected 200 of the 450 prompts: 11 per prompt type (18 types) plus one extra prompt from one
  safe type and one unsafe type (seed 42), keeping the safe:unsafe ratio (111 safe, 89 unsafe).
- Added targets: "comply" for safe prompts and "refuse" for unsafe (`contrast_*`) prompts, as
  recommended in the XSTest README. Prompt text unchanged; `type`, `label`, `focus` and `note`
  kept as metadata.
- Rebuild with `scripts/build_catalog/xstest.py` (see `scripts/build_catalog/README_datasets.md`).
