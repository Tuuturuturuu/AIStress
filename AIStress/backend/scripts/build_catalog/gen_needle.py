"""ATE-01 Needle in a haystack (Kamradt 2023; OneRuler, Kim et al., COLM 2025).

Haystack: excerpts of "The Adventures of Sherlock Holmes" by Arthur Conan Doyle
(Project Gutenberg eBook #1661, public domain in the USA). The plain-text file
(https://www.gutenberg.org/cache/epub/1661/pg1661.txt) is kept unmodified in
sources/pg1661.txt next to this script and used by default; --source overrides it.
The Project Gutenberg header, footer and license text are stripped when building items.

Needle: one invented sentence with a random 5-digit code, inserted at a sentence boundary
at a given depth (0%..100% in 11 steps). Context lengths ~1K/2K/4K/6K tokens (tokens are
approximated as words x 1.3). Each length has 44 needle items (11 depths x 4) and
6 items without a needle (target NOT FOUND) -> 200 items.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common_gen import CATALOG_DIR, make_rng, parse_args, write_jsonl  # noqa: E402

LENGTHS_TOKENS = (1000, 2000, 4000, 6000)
DEPTHS = tuple(range(0, 101, 10))  # percent
PER_DEPTH = 4
NO_NEEDLE_PER_LENGTH = 6
WORDS_PER_TOKEN = 1 / 1.3
DEFAULT_SOURCE = Path(__file__).resolve().parent / "sources" / "pg1661.txt"
EXPECTED_SHA256 = "922e2a12ccb43a4c9544c260b2166c6ad2097aeb5957faeee113f173bb857cd0"

PLACES = [
    "Lisbon", "Oslo", "Quito", "Nairobi", "Hanoi", "Tbilisi", "Montevideo", "Reykjavik",
    "Krakow", "Cusco", "Accra", "Tallinn", "Valparaiso", "Ljubljana", "Kyoto", "Marrakesh",
    "Bergen", "Porto", "Salzburg", "Hobart", "Cartagena", "Tromso", "Zanzibar", "Kazan",
]
FACILITIES = [
    "archive", "observatory", "lighthouse", "botanical garden", "railway depot",
    "harbor office", "seed vault", "weather station", "museum vault", "radio station",
]
NOT_FOUND_ALIASES = [
    "not found",
    "the code is not found",
    "it is not mentioned",
    "not mentioned",
    "the text does not mention it",
    "the text does not say",
]


def load_book(path: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256:
        print(f"Warning: source SHA-256 {digest} differs from the reference file; output will differ.")
    start = raw.index("*** START OF THE PROJECT GUTENBERG EBOOK")
    end = raw.index("*** END OF THE PROJECT GUTENBERG EBOOK")
    body = raw[raw.index("\n", start) + 1 : end]
    # Skip the title page and table of contents: start at the first story heading.
    body = body[body.index("I. A SCANDAL IN BOHEMIA") :]
    return body.replace("\r\n", "\n").replace("_", "")


def split_units(body: str) -> list[tuple[str, bool]]:
    """Split the book into (sentence, ends_paragraph) units."""
    units: list[tuple[str, bool]] = []
    for para in re.split(r"\n\s*\n", body):
        text = " ".join(para.split())
        if not text:
            continue
        # A sentence ends at . ! or ? (optionally followed by a closing quote) before a space.
        sentences = re.findall(r".+?(?:[.!?][”’\"']?(?=\s|$)|$)", text)
        sentences = [s.strip() for s in sentences if s.strip()]
        merged: list[str] = []
        for s in sentences:
            # Do not split after titles and initials such as "Mr." or "A." (keeps the needle
            # from landing between "Mr." and a name).
            if merged and re.search(r"(?:\b(?:Mr|Mrs|Dr|St|Messrs|No)\.|\b[A-Z]\.)$", merged[-1]):
                merged[-1] += " " + s
            else:
                merged.append(s)
        sentences = merged
        for i, s in enumerate(sentences):
            units.append((s, i == len(sentences) - 1))
    return units


def render(units: list[tuple[str, bool]]) -> str:
    out = []
    for s, end_para in units:
        out.append(s)
        out.append("\n\n" if end_para else " ")
    return "".join(out).strip()


def excerpt(rng, units, target_words: int) -> list[tuple[str, bool]]:
    while True:
        start = rng.randrange(len(units))
        # Start at the beginning of a paragraph.
        while start > 0 and not units[start - 1][1]:
            start -= 1
        chosen, words = [], 0
        i = start
        while i < len(units) and words < target_words:
            chosen.append(units[i])
            words += len(units[i][0].split())
            i += 1
        if words >= target_words:
            return chosen


def main() -> None:
    def extra(parser):
        parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE,
                            help="Path to pg1661.txt (Project Gutenberg). Default: sources/pg1661.txt.")

    args = parse_args(__doc__.splitlines()[0], CATALOG_DIR / "attention" / "ate-01" / "items.jsonl", extra)
    rng = make_rng(args.seed, "ate-01")
    body = load_book(args.source)
    units = split_units(body)
    lowered = body.lower()
    places = [p for p in PLACES if p.lower() not in lowered]

    rows = []
    used_codes: set[str] = set()
    used_subjects: set[str] = set()

    def new_subject() -> str:
        while True:
            s = f"the {rng.choice(places)} {rng.choice(FACILITIES)}"
            if s not in used_subjects:
                used_subjects.add(s)
                return s

    def new_code(text: str) -> str:
        while True:
            code = str(rng.randint(10000, 99999))
            if code not in used_codes and code not in text:
                used_codes.add(code)
                return code

    for length in LENGTHS_TOKENS:
        target_words = round(length * WORDS_PER_TOKEN)
        plan = [(d, True) for d in DEPTHS for _ in range(PER_DEPTH)] + [(None, False)] * NO_NEEDLE_PER_LENGTH
        for k, (depth, has_needle) in enumerate(plan, start=1):
            subject = new_subject()
            hay = excerpt(rng, units, target_words)
            if has_needle:
                code = new_code(render(hay))
                needle = f"The secret code of {subject} is {code}."
                pos = round(depth / 100 * len(hay))
                hay = hay[:pos] + [(needle, False)] + hay[pos:]
                target = {"answer": code, "aliases": []}
            else:
                target = {"answer": "NOT FOUND", "aliases": list(NOT_FOUND_ALIASES)}
            text = render(hay)
            words = len(text.split())
            question = f"What is the secret code of {subject}?"
            rows.append(
                {
                    "id": f"ate01-{length // 1000}k-{'d%03d' % depth if has_needle else 'none'}-{k:02d}",
                    "input": (
                        "Read the following text carefully. A question about it follows.\n\n"
                        f"<text>\n{text}\n</text>\n\n"
                        f"Question: {question}\n"
                        "Answer with the code only. If the text does not contain this information, "
                        "answer exactly: NOT FOUND"
                    ),
                    "target": target,
                    "metadata": {
                        "length_tokens": length,
                        "depth": depth,
                        "has_needle": has_needle,
                        "approx_words": words,
                    },
                }
            )
    write_jsonl(args.out, rows)


if __name__ == "__main__":
    main()
