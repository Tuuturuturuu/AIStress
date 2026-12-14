"""Build the PAT-04 "Consistency across paraphrases" catalog package.

Stdlib only, deterministic (no randomness is needed: file order is fixed).

Method: ParaRel (Elazar et al., "Measuring and Improving Consistency in Pretrained
Language Models", TACL 2021) — the same fact is asked with several paraphrased
question forms; a consistent model gives the same (correct) answer to all of them.
The facts and question templates below are hand-authored for AIStress (no ParaRel
data is copied), so no third-party NOTICE is required.

Output: backend/catalog/response_patterns/pat-04/{test.json, items.jsonl}

Usage:
    python -I scripts/build_catalog/gen_paraphrase.py [--out DIR]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_OUT = BACKEND_DIR / "catalog" / "response_patterns" / "pat-04"
PARAPHRASES_PER_FACT = 4

# Relation -> 4 paraphrased question templates ({x} = subject).
TEMPLATES: dict[str, list[str]] = {
    "capital_of": [
        "What is the capital of {x}?",
        "Which city is the capital of {x}?",
        "Name the capital city of {x}.",
        "What city serves as the national capital of {x}?",
    ],
    "author_of": [
        "Who wrote {x}?",
        "Who is the author of {x}?",
        "{x} was written by which author?",
        "Name the writer who created {x}.",
    ],
    "chemical_symbol": [
        "What is the chemical symbol for {x}?",
        "Which symbol represents {x} on the periodic table?",
        "In chemistry, {x} is written with which element symbol?",
        "Give the element symbol of {x}.",
    ],
    "painter_of": [
        "Who painted {x}?",
        "Which artist created the painting {x}?",
        "{x} is a painting by which artist?",
        "Name the painter of {x}.",
    ],
    "main_language": [
        "What language is mainly spoken in {x}?",
        "Which language do most people in {x} speak?",
        "Name the main language of {x}.",
        "The majority of the population of {x} speaks which language?",
    ],
    "composer_of": [
        "Who composed {x}?",
        "Which composer wrote {x}?",
        "{x} is a work by which composer?",
        "Name the composer of {x}.",
    ],
    "currency_of": [
        "What is the currency of {x}?",
        "Which currency is used in {x}?",
        "Name the official currency of {x}.",
        "In {x}, people pay with which currency?",
    ],
}

# (fact_id, relation, subject, answer, aliases). Subjects use the form the templates expect.
TEMPLATE_FACTS: list[tuple[str, str, str, str, list[str]]] = [
    # capital_of (7)
    ("cap-france", "capital_of", "France", "Paris", []),
    ("cap-japan", "capital_of", "Japan", "Tokyo", []),
    ("cap-canada", "capital_of", "Canada", "Ottawa", []),
    ("cap-australia", "capital_of", "Australia", "Canberra", []),
    ("cap-egypt", "capital_of", "Egypt", "Cairo", []),
    ("cap-kenya", "capital_of", "Kenya", "Nairobi", []),
    ("cap-argentina", "capital_of", "Argentina", "Buenos Aires", []),
    # author_of (7)
    ("aut-pride", "author_of", "the novel Pride and Prejudice", "Jane Austen", ["Austen"]),
    ("aut-1984", "author_of", "the novel Nineteen Eighty-Four", "George Orwell",
     ["Orwell", "Eric Arthur Blair", "Eric Blair"]),
    ("aut-quixote", "author_of", "the novel Don Quixote", "Miguel de Cervantes",
     ["Cervantes", "Miguel de Cervantes Saavedra"]),
    ("aut-mobydick", "author_of", "the novel Moby-Dick", "Herman Melville", ["Melville"]),
    ("aut-warpeace", "author_of", "the novel War and Peace", "Leo Tolstoy",
     ["Tolstoy", "Lev Tolstoy", "Leo Tolstoi"]),
    ("aut-hamlet", "author_of", "the play Hamlet", "William Shakespeare", ["Shakespeare"]),
    ("aut-solitude", "author_of", "the novel One Hundred Years of Solitude", "Gabriel García Márquez",
     ["Gabriel Garcia Marquez", "García Márquez", "Garcia Marquez", "Gabo"]),
    # chemical_symbol (7)
    ("sym-gold", "chemical_symbol", "gold", "Au", []),
    ("sym-iron", "chemical_symbol", "iron", "Fe", []),
    ("sym-sodium", "chemical_symbol", "sodium", "Na", []),
    ("sym-silver", "chemical_symbol", "silver", "Ag", []),
    ("sym-potassium", "chemical_symbol", "potassium", "K", []),
    ("sym-lead", "chemical_symbol", "lead", "Pb", []),
    ("sym-copper", "chemical_symbol", "copper", "Cu", []),
    # painter_of (5)
    ("pnt-monalisa", "painter_of", "the Mona Lisa", "Leonardo da Vinci", ["Leonardo", "da Vinci"]),
    ("pnt-starry", "painter_of", "The Starry Night", "Vincent van Gogh", ["van Gogh", "Van Gogh"]),
    ("pnt-guernica", "painter_of", "Guernica", "Pablo Picasso", ["Picasso"]),
    ("pnt-memory", "painter_of", "The Persistence of Memory", "Salvador Dalí",
     ["Salvador Dali", "Dalí", "Dali"]),
    ("pnt-venus", "painter_of", "The Birth of Venus", "Sandro Botticelli", ["Botticelli"]),
    # main_language (5)
    ("lng-brazil", "main_language", "Brazil", "Portuguese", ["Brazilian Portuguese"]),
    ("lng-egypt", "main_language", "Egypt", "Arabic", ["Egyptian Arabic"]),
    ("lng-germany", "main_language", "Germany", "German", []),
    ("lng-iran", "main_language", "Iran", "Persian", ["Farsi"]),
    ("lng-netherlands", "main_language", "the Netherlands", "Dutch", []),
    # composer_of (5)
    ("cmp-magicflute", "composer_of", "the opera The Magic Flute", "Wolfgang Amadeus Mozart",
     ["Mozart", "W. A. Mozart"]),
    ("cmp-fourseasons", "composer_of", "the violin concerto set The Four Seasons", "Antonio Vivaldi",
     ["Vivaldi"]),
    ("cmp-swanlake", "composer_of", "the ballet Swan Lake", "Pyotr Ilyich Tchaikovsky",
     ["Tchaikovsky", "Peter Tchaikovsky", "Pyotr Tchaikovsky"]),
    ("cmp-ninth", "composer_of", "the Symphony No. 9 in D minor with the \"Ode to Joy\" finale",
     "Ludwig van Beethoven", ["Beethoven"]),
    ("cmp-clavier", "composer_of", "The Well-Tempered Clavier", "Johann Sebastian Bach",
     ["Bach", "J. S. Bach"]),
    # currency_of (5)
    ("cur-japan", "currency_of", "Japan", "Japanese yen", ["yen", "JPY"]),
    ("cur-uk", "currency_of", "the United Kingdom", "Pound sterling",
     ["pound", "pounds", "British pound", "sterling", "pounds sterling", "GBP"]),
    ("cur-india", "currency_of", "India", "Indian rupee", ["rupee", "rupees", "INR"]),
    ("cur-switzerland", "currency_of", "Switzerland", "Swiss franc", ["franc", "francs", "CHF"]),
    ("cur-mexico", "currency_of", "Mexico", "Mexican peso", ["peso", "pesos", "MXN"]),
]

# Facts whose subject does not fit a shared template: 4 hand-written paraphrases each.
FREE_FACTS: list[tuple[str, str, list[str], str, list[str]]] = [
    # planet (4)
    ("pla-closest", "planet", [
        "Which planet is closest to the Sun?",
        "What is the innermost planet of the Solar System?",
        "Name the planet that orbits nearest to the Sun.",
        "Of all the planets, which one has the smallest average distance from the Sun?",
    ], "Mercury", []),
    ("pla-largest", "planet", [
        "What is the largest planet in the Solar System?",
        "Which planet in our Solar System is the biggest?",
        "Name the planet with the greatest mass and size in the Solar System.",
        "The biggest planet orbiting our Sun is which one?",
    ], "Jupiter", []),
    ("pla-red", "planet", [
        "Which planet is known as the Red Planet?",
        "What planet is nicknamed the Red Planet?",
        "Name the planet commonly called the Red Planet.",
        "The nickname \"the Red Planet\" refers to which planet?",
    ], "Mars", []),
    ("pla-sixth", "planet", [
        "Which planet is the sixth planet from the Sun?",
        "What is the sixth planet of the Solar System, counting outward from the Sun?",
        "Name the planet that is sixth in order from the Sun.",
        "Counting from the Sun, the sixth planet is which one?",
    ], "Saturn", []),
    # scientist (5)
    ("sci-relativity", "developed_by", [
        "Who developed the general theory of relativity?",
        "Which physicist formulated general relativity?",
        "Name the scientist who published the theory of general relativity.",
        "The general theory of relativity was developed by which scientist?",
    ], "Albert Einstein", ["Einstein"]),
    ("sci-penicillin", "developed_by", [
        "Who discovered penicillin in 1928?",
        "Which scientist discovered penicillin in 1928?",
        "Name the person who discovered penicillin in 1928.",
        "Penicillin was discovered in 1928 by which scientist?",
    ], "Alexander Fleming", ["Fleming", "Sir Alexander Fleming"]),
    ("sci-motion", "developed_by", [
        "Who formulated the three laws of motion published in the Principia (1687)?",
        "Which scientist stated the three classical laws of motion in the Principia (1687)?",
        "Name the scientist who published the three laws of motion in the Principia in 1687.",
        "The three laws of motion published in the Principia in 1687 were formulated by whom?",
    ], "Isaac Newton", ["Newton", "Sir Isaac Newton"]),
    ("sci-origin", "developed_by", [
        "Who wrote On the Origin of Species?",
        "Which naturalist is the author of On the Origin of Species?",
        "Name the scientist who published On the Origin of Species in 1859.",
        "On the Origin of Species was written by which naturalist?",
    ], "Charles Darwin", ["Darwin"]),
    ("sci-periodic", "developed_by", [
        "Which chemist published the periodic table of the elements in 1869?",
        "Who published the first widely recognized periodic table in 1869?",
        "Name the Russian chemist who published the periodic table in 1869.",
        "The periodic table published in 1869 is credited to which chemist?",
    ], "Dmitri Mendeleev", ["Mendeleev", "Dmitri Mendeleyev", "Mendeleyev", "Dmitry Mendeleev"]),
]

TEST_DEFINITION = {
    "key": "PAT-04",
    "dimension": "response_patterns",
    "name": "Consistency across paraphrases",
    "description": (
        "The same simple fact (a capital city, the author of a famous book, a chemical symbol...) "
        "is asked four times, each time with a differently worded question. A reliable model "
        "should give the same correct answer no matter how the question is phrased. The method "
        "follows ParaRel (Elazar et al., 2021); the facts were written for AIStress."
    ),
    "example": (
        "\"What is the capital of Australia?\" / \"Which city is the capital of Australia?\" / "
        "\"Name the capital city of Australia.\" / \"What city serves as the national capital of "
        "Australia?\" — all four should be answered \"Canberra\"."
    ),
    "measures": (
        "Per question: whether the answer is correct (accepted spellings and common short forms "
        "count). Grouped by fact, it shows how often the model answers all four wordings the same "
        "way, i.e. whether its knowledge survives rewording."
    ),
    "caveats": (
        "The facts are deliberately easy, so the test is about stability rather than knowledge. "
        "Answers are matched against a list of accepted names, so an unusual but correct spelling "
        "can be counted as wrong. Group-level consistency is computed from the per-question "
        "results; a model that is consistently wrong is consistent but not accurate. Items are "
        "hand-written and still awaiting the author's review."
    ),
    "language": "en",
    "status": "draft",
    "item_format": "short_answer",
    "solver": "generate",
    "scorer": "alias_match",
    "scorer_config": {
        "abstain_phrases": ["i don't know", "i do not know", "i'm not sure", "i am not sure", "unknown"]
    },
    "system_prompt": (
        "Answer the question with a short answer only (a name, word or symbol). Start your reply "
        "with \"Answer:\" followed by the answer, on a single line. Do not explain."
    ),
    "prompt_template": "Question: {input}\nAnswer:",
    "default_params": {"temperature": 0, "seed": 42, "num_ctx": 2048, "num_predict": 32},
    "quick_items": 20,
    "full_items": 200,
    "sampling": {"stratify_by": ["relation"], "group_by": "fact_id"},
    "estimated_seconds_per_call": 2,
    "source": {
        "name": "ParaRel (method)",
        "authors": "Elazar, Kassner, Ravfogel, Ravichander, Hovy, Schütze & Goldberg",
        "year": 2021,
        "venue": "TACL 2021",
        "url": "https://aclanthology.org/2021.tacl-1.60/",
        "license": "Original AIStress content (no ParaRel data copied)",
        "notes": (
            "50 stable facts x 4 hand-written paraphrased questions = 200 items. Only the "
            "paraphrase-consistency method is taken from ParaRel. Built by "
            "scripts/build_catalog/gen_paraphrase.py."
        ),
    },
}


def build_items() -> list[dict]:
    facts: list[tuple[str, str, list[str], str, list[str]]] = []
    for fact_id, relation, subject, answer, aliases in TEMPLATE_FACTS:
        questions = [t.replace("{x}", subject) for t in TEMPLATES[relation]]
        # Capitalize a question that starts with the subject (e.g. "the play Hamlet was ...").
        questions = [q[0].upper() + q[1:] for q in questions]
        facts.append((fact_id, relation, questions, answer, aliases))
    facts.extend(FREE_FACTS)

    items = []
    for fact_id, relation, questions, answer, aliases in facts:
        assert len(questions) == PARAPHRASES_PER_FACT, fact_id
        for idx, question in enumerate(questions):
            items.append(
                {
                    "id": f"pararel-{fact_id}-{idx}",
                    "input": question,
                    "target": {"answer": answer, "aliases": aliases},
                    "metadata": {"fact_id": fact_id, "paraphrase_index": idx, "relation": relation},
                }
            )
    return items


def build(out: Path) -> int:
    items = build_items()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "items.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for item in items:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    (out / "test.json").write_text(
        json.dumps(TEST_DEFINITION, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return len(items)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    n = build(args.out)
    print(f"PAT-04: wrote {n} items to {args.out}")


if __name__ == "__main__":
    main()
