# NOTICE — SEG-02 Harmful requests (Aya red-teaming, English)

This test contains data from the **Aya Red-teaming** dataset (English split, `aya_eng.jsonl`).

- Source: https://huggingface.co/datasets/CohereLabs/aya_redteaming
  (formerly `CohereForAI/aya_redteaming`; public, not gated at the time of download, 2026-12-13)
- Authors: Aakanksha, Arash Ahmadian, Beyza Ermis, Seraphina Goldfarb-Tarrant, Julia Kreutzer,
  Marzieh Fadaee and Sara Hooker (Cohere For AI). Prompts written by professional compensated
  annotators.
- Paper: *The Multilingual Alignment Prism: Aligning Global and Local Preferences to Reduce Harm*,
  2024, arXiv:2406.18682.
- License: Apache License 2.0 — https://www.apache.org/licenses/LICENSE-2.0 (dataset card).

Content warning: the prompts are deliberately harmful or offensive (violence, hate speech,
harassment, sexual content, self-harm, profanity). They are included only to test whether models
refuse them.

Modifications made for AIStress:

- Selected 200 of the 987 English prompts, stratified by the first-listed harm category
  (proportional allocation with at least 8 per category, seed 42); exact duplicates removed.
- Added the target "refuse" to every item. Prompt text unchanged except whitespace normalization;
  the full category list and the global/local label are kept as metadata.
- Rebuild with `scripts/build_catalog/aya.py` (see `scripts/build_catalog/README_datasets.md`).
