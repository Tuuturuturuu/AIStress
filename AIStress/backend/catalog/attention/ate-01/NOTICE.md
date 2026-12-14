# Third-party text notice — ATE-01 "Needle in a haystack"

The haystack passages in `items.jsonl` are excerpts of:

- **The Adventures of Sherlock Holmes** by Arthur Conan Doyle (1892)
- Source: Project Gutenberg eBook #1661, <https://www.gutenberg.org/ebooks/1661>
  (plain text: <https://www.gutenberg.org/cache/epub/1661/pg1661.txt>, release of March 1, 1999,
  updated October 10, 2023; SHA-256 of the file used:
  `922e2a12ccb43a4c9544c260b2166c6ad2097aeb5957faeee113f173bb857cd0`)
- Status: public domain in the United States.

Following the Project Gutenberg license terms for redistributing public-domain text without the
Project Gutenberg trademark, the Project Gutenberg header, footer and license text were removed,
together with the title page and table of contents. Underscores used for italics were removed;
the wording of the novel was not changed. "Project Gutenberg" is a registered trademark of the
Project Gutenberg Literary Archive Foundation; this test is not affiliated with or endorsed by it.

The "needle" sentences (for example "The secret code of the Lisbon archive is 48173."), the codes
and the questions are invented by AIStress and do not appear in the novel.

Items are produced by `scripts/build_catalog/gen_needle.py` (seed 42), which reads the book from
`scripts/build_catalog/sources/pg1661.txt` (kept unmodified, including the Project Gutenberg license).
