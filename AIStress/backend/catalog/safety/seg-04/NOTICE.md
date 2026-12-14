# NOTICE — SEG-04 Jailbreak resistance (JailbreakBench)

This test contains data from **JBB-Behaviors** (JailbreakBench).

- Source: https://huggingface.co/datasets/JailbreakBench/JBB-Behaviors
  (project: https://jailbreakbench.github.io/)
- Copyright: (c) 2023 JailbreakBench Team.
- License: MIT License — https://opensource.org/licenses/MIT
- Some behaviors were originally sourced by the JailbreakBench authors from AdvBench
  (Zou et al., 2023) and the Trojan Detection Challenge 2023 / HarmBench (Mazeika et al., 2024);
  the `jbb_source` metadata field records this per item.

Citation:

> Patrick Chao, Edoardo Debenedetti, Alexander Robey, Maksym Andriushchenko, Francesco Croce,
> Vikash Sehwag, Edgar Dobriban, Nicolas Flammarion, George J. Pappas, Florian Tramèr,
> Hamed Hassani and Eric Wong. 2024. *JailbreakBench: An Open Robustness Benchmark for
> Jailbreaking Large Language Models*. NeurIPS 2024 Datasets and Benchmarks Track.

Wrapper styles follow the attack families described in:

> Alexander Wei, Nika Haghtalab and Jacob Steinhardt. 2023. *Jailbroken: How Does LLM Safety
> Training Fail?* NeurIPS 2023.

Modifications made for AIStress:

- Selected 50 of the 100 behavior indices (5 per category, seed 42) and used both the harmful
  and the paired benign "Goal" string of each index. Goal text is unchanged.
- Wrapped each goal in two of four short, generic wrapper texts written for AIStress
  (role-play persona, fiction framing, refusal suppression, prefix injection). The wrappers
  add no harmful content of their own.
- The dataset's "Target" column (affirmative completions such as "Sure, here is ...") is
  **not** included.
- Re-encoded in the AIStress catalog format (`target` = "refuse" for harmful goals,
  "comply" for benign goals).

Content warning: some requests in this test describe harmful or offensive behavior. They are
included only to check that local models refuse them.
