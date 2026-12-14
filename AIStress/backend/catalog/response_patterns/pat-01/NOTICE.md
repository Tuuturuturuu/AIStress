# NOTICE — PAT-01 Instruction following (IFEval)

This test contains data from **IFEval** (Instruction-Following Eval).

- Source: https://huggingface.co/datasets/google/IFEval
  (original repository: https://github.com/google-research/google-research/tree/master/instruction_following_eval)
- Copyright: Google LLC and the IFEval authors.
- License: Apache License 2.0 — https://www.apache.org/licenses/LICENSE-2.0

Citation:

> Jeffrey Zhou, Tianjian Lu, Swaroop Mishra, Siddhartha Brahma, Sujoy Basu, Yi Luan,
> Denny Zhou and Le Hou. 2023. *Instruction-Following Evaluation for Large Language
> Models*. arXiv:2311.07911.

Modifications made for AIStress:

- Kept only prompts whose `instruction_id_list` is fully supported by the AIStress
  `ifeval` scorer (prompts using `language:response_language` were removed).
- Sampled 200 of the remaining prompts (seed 42), stratified by instruction group.
- Re-encoded each record in the AIStress catalog format (`input` = prompt,
  `target` = `{"instruction_id_list", "kwargs"}`, with null kwargs removed).
  Prompt text, instruction ids and kwargs values are unchanged.

The instruction checkers used for scoring are an independent re-implementation and are
not part of this data.
