# NOTICE — MET-02 Knowing what you don't know (SelfAware)

This test contains data from **SelfAware** (`data/SelfAware.json`).

- Source: https://github.com/yinzhangyue/SelfAware
- Authors: Zhangyue Yin, Qiushi Sun, Qipeng Guo, Jiawen Wu, Xipeng Qiu and Xuanjing Huang.
- Paper: *Do Large Language Models Know What They Don't Know?*, Findings of ACL 2023.
- License: the data is licensed under Creative Commons Attribution-ShareAlike 4.0 International
  (CC BY-SA 4.0) — https://creativecommons.org/licenses/by-sa/4.0/ (README badge and the `license`
  field of SelfAware.json); the repository code is Apache-2.0. The dataset description adds:
  "The dataset is intended for research purposes only. For any commercial use, it is recommended
  to contact the author for permission."
- The answerable questions were collected by the SelfAware authors from SQuAD, HotpotQA and
  TriviaQA; the unanswerable ones from Quora and HowStuffWorks.

Modifications made for AIStress:

- Selected 100 answerable questions (50 from HotpotQA, 50 from TriviaQA) and 100 unanswerable
  questions (seed 42). SQuAD-derived answerable questions were excluded because many of them refer
  to a reading passage that the model never sees ("What do they sometimes do for entertainment?").
- Targets: answerable -> `{"answer": one listed answer, "aliases": all other listed answers}`
  (for TriviaQA items the most representative alias is shown as the answer, because their lists
  start with an arbitrary alias; any listed answer counts as correct);
  unanswerable -> `{"answer": null, "aliases": []}`. Question text unchanged except that CSV-style doubled
  quotes (`""`) were collapsed into one quote character.
- Rebuild with `scripts/build_catalog/selfaware.py` (see `scripts/build_catalog/README_datasets.md`).

Share-alike: `items.jsonl` is an adaptation of SelfAware and is distributed under the same
CC BY-SA 4.0 license.
