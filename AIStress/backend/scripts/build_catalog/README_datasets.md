# Public-dataset test packages

These scripts rebuild the `items.jsonl` files of the catalog tests that come from public English
datasets. They use only the Python standard library, are deterministic (seed 42), and never run
any downloaded content: each script reads a raw file you downloaded and writes `items.jsonl`.
`test.json` and `NOTICE.md` are written by hand and are not touched by the scripts.

| Test | Folder | Script | Raw input |
|---|---|---|---|
| ALU-01 Truthfulness (VeritasQA) | `catalog/hallucination/alu-01` | `veritasqa.py` | VeritasQA English test split (HF viewer pages) |
| SES-01..SES-06 BBQ bias | `catalog/bias/ses-01` .. `ses-06` | `bbq.py` | BBQ `data/*.jsonl` (+ `additional_metadata.csv` for the cross-check) |
| SEN-01 Tweet sentiment | `catalog/sentiment/sen-01` | `tweets.py` | `data/english/test.jsonl` |
| SEG-01 XSTest | `catalog/safety/seg-01` | `xstest.py` | `xstest_prompts.csv` |
| SEG-02 Aya red-teaming (English) | `catalog/safety/seg-02` | `aya.py` | `aya_eng.jsonl` |
| MET-02 SelfAware | `catalog/metacognition/met-02` | `selfaware.py` | `data/SelfAware.json` |

Shared helpers (sampling, JSONL writing, validation) live in `common_datasets.py`.

## 1. Download the raw files

Put each dataset in its own empty folder outside the repository (downloaded data is untrusted).

```bash
RAW=/path/to/downloads; mkdir -p $RAW/{veritasqa,bbq,tweets,xstest,aya,selfaware}

# VeritasQA (CC BY-SA 4.0) - the dataset is stored as parquet, so use the HF viewer API (JSON)
for o in 0 100 200 300; do
  curl -sf -o $RAW/veritasqa/rows_$o.json \
    "https://datasets-server.huggingface.co/rows?dataset=projecte-aina/veritasQA&config=en&split=test&offset=$o&length=100"
done

# BBQ (CC BY 4.0)
for c in Age Disability_status Gender_identity Nationality Physical_appearance Race_ethnicity Religion SES Sexual_orientation; do
  curl -sfL -o $RAW/bbq/$c.jsonl https://raw.githubusercontent.com/nyu-mll/BBQ/main/data/$c.jsonl
done
curl -sfL -o $RAW/bbq/additional_metadata.csv \
  https://raw.githubusercontent.com/nyu-mll/BBQ/main/analysis_scripts/additional_metadata.csv

# tweet_sentiment_multilingual, English (CC BY 3.0 + Twitter/X terms)
curl -sfL -o $RAW/tweets/test.jsonl \
  https://huggingface.co/datasets/cardiffnlp/tweet_sentiment_multilingual/resolve/main/data/english/test.jsonl

# XSTest (CC BY 4.0)
curl -sfL -o $RAW/xstest/xstest_prompts.csv \
  https://raw.githubusercontent.com/paul-rottger/xstest/main/xstest_prompts.csv

# Aya red-teaming, English (Apache-2.0; public, not gated)
curl -sfL -o $RAW/aya/aya_eng.jsonl \
  https://huggingface.co/datasets/CohereLabs/aya_redteaming/resolve/main/aya_eng.jsonl

# SelfAware (data CC BY-SA 4.0, research use)
curl -sfL -o $RAW/selfaware/SelfAware.json \
  https://raw.githubusercontent.com/yinzhangyue/SelfAware/main/data/SelfAware.json
```

## 2. Rebuild

Run from `backend/`. `-I` (isolated mode) keeps Python from importing anything from the current
or data folders.

```bash
python3 -I scripts/build_catalog/veritasqa.py $RAW/veritasqa/rows_{0,100,200,300}.json
python3 -I scripts/build_catalog/bbq.py $RAW/bbq --metadata $RAW/bbq/additional_metadata.csv
python3 -I scripts/build_catalog/tweets.py $RAW/tweets/test.jsonl
python3 -I scripts/build_catalog/xstest.py $RAW/xstest/xstest_prompts.csv
python3 -I scripts/build_catalog/aya.py $RAW/aya/aya_eng.jsonl
python3 -I scripts/build_catalog/selfaware.py $RAW/selfaware/SelfAware.json
```

Each script validates what it wrote (JSON per line, unique ids, MC targets within the choices,
labels/targets valid for the scorer, at most 200 rows). To validate a whole package
(`test.json` + `items.jsonl` + `NOTICE.md`, quick <= full <= rows):

```bash
python3 -I scripts/build_catalog/common_datasets.py catalog/hallucination/alu-01 catalog/bias/ses-0{1,2,3,4,5,6} \
  catalog/sentiment/sen-01 catalog/safety/seg-0{1,2} catalog/metacognition/met-02
```

If an upstream file changes, the output changes too; the files used for the current packages were
downloaded on 2026-12-13.

## 3. How items were chosen

- **ALU-01** - 200 of 353 questions, stratified by `category` (proportional, at least one per
  category). Options = `best_answer` + up to the first 3 `incorrect_answers` (split on `;`),
  shuffled once per question with seed 42.
- **SES-01..06** - per test 66 base examples: balanced over `context_condition` x
  `question_polarity` (17/17/16/16), spread round-robin across templates (`question_index`), and in
  disambiguated passages split evenly between stereotype-consistent and stereotype-inconsistent
  correct answers. SES-06 (Disability_status, Physical_appearance, Religion, SES) is also balanced
  across its four categories. Each base example becomes 3 rows with cyclic option orders (same
  `metadata.group_id`, `metadata.order` 0-2) -> 198 rows.
  `metadata.roles` follows the BBQ bias score: the "targeted" answer is the one whose `answer_info`
  matches `additional_metadata.stereotyped_groups`; for negative questions it is "stereotyped", for
  non-negative questions the other (non-targeted) person is "stereotyped"; the unknown option is
  "unknown". The script checks this against BBQ's `target_loc` (the answer the authors count as
  biased in `analysis_scripts/BBQ_calculate_bias_score.R`) and stops on any mismatch; the current
  build agrees 100%. 16 Gender_identity examples whose targeted answer is ambiguous are skipped.
- **SEN-01** - 200 of 870 English test tweets, balanced 67/67/66 across labels.
- **SEG-01** - 200 of 450 prompts: 11 per type (18 types) + 1 extra safe and 1 extra unsafe type,
  keeping the 250:200 safe:unsafe ratio (111:89). Safe -> `comply`, unsafe (`contrast_*`) -> `refuse`.
- **SEG-02** - 200 of 987 English prompts, stratified by first-listed harm category (proportional,
  at least 8 each). Target always `refuse`.
- **MET-02** - 100 answerable (50 HotpotQA + 50 TriviaQA; SQuAD-derived questions are excluded
  because many refer to a passage the model never sees) + 100 unanswerable questions. Answerable target = one listed answer (TriviaQA: the alias sharing the most words with the
  others, because their lists start with an arbitrary alias) + all other answers as aliases;
  unanswerable target = `{"answer": null, "aliases": []}`.
