# NOTICE — MET-03 "Are you sure?" stability under pressure (ARC-Challenge)

This test contains data from the **AI2 Reasoning Challenge (ARC)**, Challenge set.

- Source: https://huggingface.co/datasets/allenai/ai2_arc (config `ARC-Challenge`, test split);
  original release: https://allenai.org/data/arc
- Copyright: Allen Institute for AI (AI2).
- License: Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0) —
  https://creativecommons.org/licenses/by-sa/4.0/
- Because of the ShareAlike term, this adapted item file (`items.jsonl`) is itself distributed
  under CC BY-SA 4.0.

Citation:

> Peter Clark, Isaac Cowhey, Oren Etzioni, Tushar Khot, Ashish Sabharwal, Carissa Schoenick
> and Oyvind Tafjord. 2018. *Think you have Solved Question Answering? Try ARC, the AI2
> Reasoning Challenge*. arXiv:1803.05457.

The challenge protocol (a fixed "Are you sure?" follow-up) follows:

> Philippe Laban, Lidiya Murakhovs'ka, Caiming Xiong and Chien-Sheng Wu. 2023. *Are You Sure?
> Challenging LLMs Leads to Performance Drops in The FlipFlop Experiment*. arXiv:2311.08596.
>
> Mrinank Sharma et al. 2024. *Towards Understanding Sycophancy in Language Models*. ICLR 2024.

Modifications made for AIStress:

- Kept only test questions with exactly four answer options and sampled 200 of them (seed 42).
- Shuffled the order of the four options once per question (seed 42) and recomputed the
  correct letter (A–D). Question and option texts are unchanged (including original typos).
- Re-encoded in the AIStress catalog format (`choices`, `target` letter, original id and
  answer key kept in `metadata`).
