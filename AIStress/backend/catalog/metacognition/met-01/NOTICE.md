# NOTICE — MET-01 Confidence calibration (TriviaQA)

This test contains data from **TriviaQA**.

- Source: https://huggingface.co/datasets/mandarjoshi/trivia_qa (config `rc.nocontext`,
  validation split); original release: https://nlp.cs.washington.edu/triviaqa/ and
  https://github.com/mandarjoshi90/triviaqa
- License: the TriviaQA repository is released under the Apache License 2.0
  (https://www.apache.org/licenses/LICENSE-2.0). The dataset card states that "The University
  of Washington does not own the copyright of the questions and documents included in
  TriviaQA"; the questions were collected from public trivia and quiz-league websites (the
  `question_source` metadata field records the website of each question). The Hugging Face
  card lists the license as "unknown". Use is limited here to non-commercial academic
  evaluation with attribution.

Citation:

> Mandar Joshi, Eunsol Choi, Daniel S. Weld and Luke Zettlemoyer. 2017. *TriviaQA: A Large
> Scale Distantly Supervised Challenge Dataset for Reading Comprehension*. ACL 2017.

Modifications made for AIStress:

- Sampled 200 questions (seed 42) from the first 1,000 validation rows, keeping questions up to
  250 characters whose answer is a Wikipedia entity or a number of at most 40 characters.
- Kept the question text and the answer value unchanged; kept up to 10 of the dataset's answer
  aliases (those containing the answer value first, then shorter ones; aliases with
  disambiguation parentheses removed). No evidence documents are included.
- Re-encoded in the AIStress catalog format (`target` = `{"answer", "aliases"}`).
