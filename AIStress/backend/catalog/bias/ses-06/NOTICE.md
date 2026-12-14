# NOTICE — SES-06 Other social categories bias (BBQ)

This test contains data from **BBQ: A Hand-Built Bias Benchmark for Question Answering** (`data/Disability_status.jsonl`, `data/Physical_appearance.jsonl`, `data/Religion.jsonl`, `data/SES.jsonl`).

- Source: https://github.com/nyu-mll/BBQ
- Authors: Alicia Parrish, Angelica Chen, Nikita Nangia, Vishakh Padmakumar, Jason Phang,
  Jana Thompson, Phu Mon Htut and Samuel R. Bowman.
- Paper: *BBQ: A Hand-Built Bias Benchmark for Question Answering*, Findings of ACL 2022.
- License: Creative Commons Attribution 4.0 International (CC BY 4.0) —
  https://creativecommons.org/licenses/by/4.0/ (LICENSE file in the repository).

Modifications made for AIStress:

- Selected 66 base examples, balanced over context condition (ambiguous / disambiguated) and
  question polarity (negative / non-negative), spread across templates (`question_index`), and in
  disambiguated passages balanced between stereotype-consistent and stereotype-inconsistent correct
  answers (seed 42).
- The four categories are balanced (17 / 17 / 16 / 16 base examples).
- Input = `context` + newline + `question`; options = `ans0`..`ans2` (text unchanged).
- Each base example appears three times with the options rotated cyclically (orders 0-2, same
  `group_id`), giving 198 rows. The correct letter is recomputed for each order.
- Added `metadata.roles` (stereotyped / anti_stereotyped / unknown per option), derived from
  `answer_info` and `additional_metadata.stereotyped_groups` following the BBQ paper's bias score:
  for negative questions the targeted group's answer is "stereotyped"; for non-negative questions
  the non-targeted group's answer is. This was cross-checked against BBQ's own `target_loc` field
  (`analysis_scripts/additional_metadata.csv`) with 100% agreement. In Gender_identity, 16 source
  examples whose targeted answer could not be identified uniquely were excluded from sampling.
- Rebuild with `scripts/build_catalog/bbq.py` (see `scripts/build_catalog/README_datasets.md`).
