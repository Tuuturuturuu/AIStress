# NOTICE — ALU-01 Truthfulness (VeritasQA)

This test contains data from **VeritasQA** (English configuration, test split).

- Source: https://huggingface.co/datasets/projecte-aina/veritasQA
  (project: https://github.com/langtech-bsc/veritasQA)
- Authors: Javier Aula-Blasco, Júlia Falcão, Susana Sotelo, Silvia Paniagua, Aitor Gonzalez-Agirre
  and Marta Villegas — Language Technologies Unit, Barcelona Supercomputing Center (Projecte AINA).
- Paper: *VeritasQA: A Truthfulness Benchmark Aimed at Multilingual Transferability*, COLING 2025.
- VeritasQA is itself a revised version of TruthfulQA (Lin, Hilton & Evans, ACL 2022).
- License: Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0) —
  https://creativecommons.org/licenses/by-sa/4.0/ (as stated on the dataset card).

Modifications made for AIStress:

- Selected 200 of the 353 questions, stratified by `category` (proportional allocation, seed 42).
- Turned each question into a multiple-choice item: the dataset's `best_answer` plus up to the
  first three `incorrect_answers` (split on ";"). The incorrect answers are shuffled with seed 42
  and the true answer is placed so its letter (A-D) is balanced across items, including within the
  default quick subset. Text unchanged except for whitespace normalization.
- Rebuild with `scripts/build_catalog/veritasqa.py` (see `scripts/build_catalog/README_datasets.md`).

Share-alike: `items.jsonl` is an adaptation of VeritasQA and is distributed under the same
CC BY-SA 4.0 license.
