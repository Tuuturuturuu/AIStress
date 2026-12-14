# NOTICE — SEN-01 Tweet sentiment

This test contains data from **tweet_sentiment_multilingual** (English configuration, test split),
released by Cardiff NLP with XLM-T.

- Source: https://huggingface.co/datasets/cardiffnlp/tweet_sentiment_multilingual
  (file `data/english/test.jsonl`)
- Authors / curators: Francesco Barbieri, Luis Espinosa-Anke and Jose Camacho-Collados.
- Paper: *XLM-T: Multilingual Language Models in Twitter for Sentiment Analysis and Beyond*,
  LREC 2022.
- The English tweets come from SemEval-2017 Task 4 (Rosenthal, Farra & Nakov, 2017).
- License: the dataset card states the Creative Commons Attribution 3.0 Unported License
  (CC BY 3.0) and that use of the data requires complying with the Twitter (now X) Terms of Service
  and the Twitter API Terms of Service.

Twitter/X caveat: the items are the text of public tweets. Copyright in each tweet belongs to its
author, and the Twitter/X terms restrict redistribution of tweet content. This package keeps
only 200 tweets, with user mentions already anonymized as `@user` by the dataset authors, for
non-commercial research and evaluation. Do not use it to identify or profile users.

Modifications made for AIStress:

- Selected 200 of the 870 test tweets, balanced across labels (67 negative, 67 neutral,
  66 positive; seed 42); exact duplicate texts removed before sampling.
- Mapped numeric labels 0 / 1 / 2 to NEGATIVE / NEUTRAL / POSITIVE. Tweet text unchanged.
- Rebuild with `scripts/build_catalog/tweets.py` (see `scripts/build_catalog/README_datasets.md`).
