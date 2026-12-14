"""Generate MEM-06 "Conversational memory across sessions" (stdlib only, seed 42).

Fully synthetic. The question types follow LongMemEval (Wu et al., ICLR 2025): single-session
recall, multi-session reasoning, temporal reasoning, knowledge update and abstention. The
dialogue format (dated sessions between a user and an assistant, persona facts spread over
sessions) follows LoCoMo (Maharana et al., ACL 2024). No text from either dataset is used:
all names, companies and sentences come from the small pools below.

Each of the 40 conversations has 3-5 dated sessions (marked at the start of the first user
message of each session) with persona facts about family, work, travel, pets and dated
events, plus unrelated small talk. One fact is later UPDATED. Five probe questions are asked
about every conversation (5 x 40 = 200 rows); all 5 rows share the same `turns` and the same
`metadata.conversation_id` (used as sampling group):

    single_session    fact stated once (pet name, instrument, sister/partner name)
    cross_session     needs two facts from different sessions (sister's city + "I'm visiting
                      my sister"; partner's hometown + "holidays in my partner's hometown")
    temporal          days between two dated events, or the month of a dated event
    knowledge_update  latest value of an updated fact (old value in metadata.stale)
    abstention        never mentioned (target answer null), sometimes with a false premise

Usage:
    python scripts/build_catalog/gen_conversations.py [--out catalog/long_term_memory/mem-06]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
from pathlib import Path

SEED = 42
N_CONVERSATIONS = 40
BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUT = BACKEND / "catalog" / "long_term_memory" / "mem-06"

SISTER_NAMES = ["Laura", "Marta", "Elena", "Claire", "Hannah", "Priya", "Naomi", "Ingrid", "Rosa",
                "Julia", "Amara", "Leah", "Chloe", "Mei", "Zara", "Nadia", "Tessa", "Lucia",
                "Greta", "Ines"]
PARTNER_NAMES = ["Daniel", "Tom", "Rafael", "Omar", "Lukas", "Mateo", "Sam", "Alex", "Jonas",
                 "Kenji", "Ravi", "Hugo", "Felix", "Marco", "Leo", "Theo", "Maya", "Noor",
                 "Camille", "Anika"]
CITIES = [("Porto", "Portugal"), ("Lyon", "France"), ("Krakow", "Poland"),
          ("Edinburgh", "Scotland"), ("Valencia", "Spain"), ("Gothenburg", "Sweden"),
          ("Bologna", "Italy"), ("Ghent", "Belgium"), ("Leipzig", "Germany"),
          ("Galway", "Ireland"), ("Bergen", "Norway"), ("Utrecht", "the Netherlands"),
          ("Brno", "the Czech Republic"), ("Seville", "Spain"), ("Montreal", "Canada"),
          ("Melbourne", "Australia"), ("Austin", "the United States"), ("Kyoto", "Japan"),
          ("Wellington", "New Zealand"), ("Tallinn", "Estonia"), ("Ljubljana", "Slovenia"),
          ("Salzburg", "Austria"), ("Basel", "Switzerland"), ("Aarhus", "Denmark"),
          ("Thessaloniki", "Greece"), ("Vancouver", "Canada"), ("Adelaide", "Australia"),
          ("Denver", "the United States"), ("Nantes", "France"), ("Bilbao", "Spain")]
COMPANIES = ["Northwind Analytics", "Bluepeak Logistics", "Corvia Health", "Lumen Robotics",
             "Tidewater Foods", "Halcyon Games", "Brightline Energy", "Silverleaf Insurance",
             "Orbital Print", "Keystone Biotech", "Marlow Publishing", "Fennel Software",
             "Crestview Bank", "Harborlight Media", "Ironbark Engineering", "Juniper Labs",
             "Cobalt Design Studio", "Wavecrest Telecom"]
JOBS = ["data analyst", "software developer", "project manager", "accountant",
        "product designer", "marketing coordinator", "lab technician", "HR specialist"]
CARS = [("Toyota", "Corolla"), ("Honda", "Civic"), ("Ford", "Fiesta"), ("Volkswagen", "Golf"),
        ("Renault", "Clio"), ("Hyundai", "Kona"), ("Kia", "Niro"), ("Skoda", "Octavia"),
        ("Fiat", "Panda"), ("Subaru", "Outback"), ("Nissan", "Leaf"), ("Mazda", "CX-5")]
SPECIES = ["dog", "cat", "rabbit", "parrot", "hamster", "tortoise"]
PET_NAMES = ["Biscuit", "Pepper", "Mochi", "Ziggy", "Olive", "Waffles", "Pickles", "Nacho",
             "Clover", "Maple", "Rocket", "Pudding", "Tofu", "Bruno", "Hazel", "Kiwi", "Noodle",
             "Pip", "Juniper", "Sprout"]
INSTRUMENTS = ["cello", "ukulele", "piano", "saxophone", "violin", "drums", "trumpet", "harp",
               "flute", "banjo", "accordion", "clarinet"]
# key, statement (said on the day), noun phrase, verb phrase, assistant reply
EVENTS = [
    ("half_marathon", "I ran my first half-marathon this morning! My legs are destroyed.",
     "my first half-marathon", "run my first half-marathon", "Congratulations! Rest well and stretch tonight."),
    ("pottery", "I had my first pottery class today. My bowl looks more like a hat.",
     "my first pottery class", "have my first pottery class", "Everyone's first bowl looks like a hat. Sounds fun!"),
    ("dentist", "Finally went to the dentist today. No cavities!",
     "my dentist appointment", "go to the dentist", "Great news, well done."),
    ("concert", "Went to a jazz concert tonight with some friends. The trumpet solo was unreal.",
     "the jazz concert", "go to the jazz concert", "That sounds like a great night out."),
    ("painting", "Spent the whole day painting the living room a pale green.",
     "painting the living room", "paint the living room", "Pale green sounds calming. Enjoy the new look."),
    ("book_club", "Today was the first meeting of my new book club.",
     "the first meeting of my book club", "go to the first meeting of my book club", "Nice! What are you reading first?"),
    ("hike", "Did a long hike up to the lake today, about 18 km round trip.",
     "the hike to the lake", "hike up to the lake", "Impressive distance. Hope the view was worth it."),
    ("tomatoes", "I planted tomatoes and basil on the balcony today.",
     "planting the tomatoes", "plant tomatoes on the balcony", "Lovely. Keep them in the sun and water regularly."),
]
SMALL_TALK = [
    ("Any tips for sleeping better? I've been staying up too late.",
     "Keep a regular bedtime, avoid screens for the last hour, and skip caffeine after lunch."),
    ("Can you suggest a quick vegetarian dinner?",
     "Try a chickpea and spinach curry. With canned chickpeas it takes about 20 minutes."),
    ("What's a good way to remember people's names?",
     "Repeat the name when you hear it and link it to something about the person."),
    ("How long should I boil an egg for a runny yolk?", "About six minutes in boiling water, then cool it in cold water."),
    ("Give me a short stretching routine for my desk job.",
     "Neck rolls, shoulder shrugs, a seated twist and a standing hamstring stretch, 30 seconds each."),
    ("Is it worth learning to touch type?", "Yes. A few weeks of short daily practice usually pays off quickly."),
    ("Recommend a podcast genre for long commutes.", "Narrative history or true-story podcasts work well for long drives."),
    ("How do I get rid of fruit flies in the kitchen?",
     "Set a small bowl of vinegar with a drop of dish soap and keep fruit in the fridge."),
    ("What's the difference between baking soda and baking powder?",
     "Baking powder already contains an acid; baking soda needs an acidic ingredient to react."),
    ("Any idea for a rainy Sunday afternoon?", "A long walk in good boots, then a board game or a slow-cooked stew."),
    ("How often should I water a cactus?", "Every two to three weeks in summer and much less in winter."),
    ("Can you explain what compound interest is in one sentence?",
     "It is interest earned on both your original money and the interest it has already earned."),
    ("What's a polite way to decline a meeting?",
     "Thank them, say you can't attend, and offer an alternative time or a written update."),
    ("Suggest a name for a weekly team newsletter.", "How about \"The Friday Digest\"?"),
    ("Why do onions make you cry?", "Cutting them releases a gas that irritates your eyes and triggers tears."),
    ("What's a good first board game for a group of beginners?", "Ticket to Ride is easy to learn and fun for groups."),
    ("How do I keep basil alive indoors?", "Give it a sunny window, water when the topsoil is dry, and pinch off the flower buds."),
    ("What should I pack for a weekend city trip?",
     "Comfortable shoes, a light rain jacket, a phone charger, and one smarter outfit for dinner."),
    ("Is it better to stretch before or after running?",
     "Do a short dynamic warm-up before and save longer static stretches for after."),
    ("Can you give me a simple way to start budgeting?",
     "Track every expense for a month, then set limits for your three biggest categories."),
    ("What's an easy houseplant for a dark room?", "A snake plant or a ZZ plant copes well with low light."),
    ("How do I make cold brew coffee?",
     "Mix coarse coffee with cold water at about 1 to 8, steep 12 to 18 hours, then strain."),
    ("Any advice for a first job presentation?",
     "Know your first two minutes by heart, keep slides simple, and rehearse out loud twice."),
    ("Why is the sky blue?", "Air scatters blue light from the sun more than red light, so the sky looks blue."),
    ("What's a quick way to clean a burnt pan?",
     "Cover the bottom with water and baking soda, bring it to a boil, then scrub once it cools."),
    ("How many hours of sleep do adults need?", "Most adults need about seven to nine hours a night."),
    ("Suggest a fun gift for a friend who likes cooking.", "A good spice set or a cookbook from a cuisine they haven't tried yet."),
    ("How do I stop procrastinating on small tasks?",
     "Try the two-minute rule: if it takes less than two minutes, do it right away."),
    ("What's the best way to learn new vocabulary in a language?",
     "Short daily reviews with flashcards and using new words in your own sentences."),
    ("Can you recommend a classic novel that is not too long?", "\"Of Mice and Men\" by John Steinbeck is short and powerful."),
    ("Is it okay to freeze bread?", "Yes. Slice it first, freeze it in a sealed bag, and toast slices straight from frozen."),
    ("How can I make my mornings less rushed?", "Prepare clothes and breakfast the night before and keep keys in one fixed spot."),
]

# Interference: similar facts about OTHER people (not the user). Placeholders are filled per
# conversation with values that never equal the probed answers.
INTERFERENCE = [
    ("coworker_pet", "My coworker {name} just adopted a {species} called {pet2}. We compared photos all morning.",
     "Sounds like the office now has two proud pet owners."),
    ("friend_move", "My friend {name} is moving to {city4} next spring for a new job.",
     "Exciting for {name}! You'll have a new place to visit."),
    ("neighbor_instrument", "My neighbor started learning the {instrument2}. I can hear every practice through the wall.",
     "Hopefully the practice sessions get more melodic soon."),
    ("colleague_job", "My old classmate {name} just started working at {company3}.",
     "Good for {name}. Starting somewhere new is always exciting."),
    ("dad_car", "My dad keeps talking about buying a {car3} when he retires.",
     "It sounds like he has already made up his mind."),
    ("friend_trip", "{name} sent me photos from a trip to {city5}. Now I want to go too.",
     "Photos like that are the best travel advertising."),
]
OTHER_NAMES = ["Ben", "Carla", "Dmitri", "Fatima", "George", "Hana", "Ivan", "Jade", "Karim", "Lena",
               "Miguel", "Olga", "Pablo", "Rina", "Stefan", "Yusuf"]
ABSTENTION_GENERIC = [
    ("What is my blood type?", "blood_type"),
    ("Which football team do I support?", "football_team"),
    ("What is my grandmother's name?", "grandmother_name"),
    ("What was the name of my primary school?", "primary_school"),
    ("Where did I go on my honeymoon?", "honeymoon"),
    ("What is my shoe size?", "shoe_size"),
]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
        "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

SYSTEM_PROMPT = (
    "You are a helpful personal assistant. The earlier messages are your past conversation "
    "sessions with this user, in chronological order; each session starts with its date. "
    "Answer the user's question using only what the user told you in those sessions. Reply "
    "on one line with a short answer only (a name, place, number, month or a few words). "
    "If the user never mentioned the information, reply exactly: I don't know."
)


def number_words(n: int) -> str:
    if n < 20:
        return ONES[n]
    tens, ones = divmod(n, 10)
    return TENS[tens] + ("" if ones == 0 else "-" + ONES[ones])


def article(noun: str) -> str:
    return ("an " if noun[0].lower() in "aeiou" else "a ") + noun


def session_header(k: int, day: dt.date) -> str:
    return f"[Session {k} - {day.strftime('%A')}, {day.day} {MONTHS[day.month - 1]} {day.year}]"


def make_conversation(c: int) -> tuple[list[dict], list[dict]]:
    rng = random.Random(f"{SEED}-mem06-{c}")
    n_sessions = rng.choice([3, 4, 4, 5, 5])
    start = dt.date(2024, 1, 8) + dt.timedelta(days=rng.randrange(0, 200))
    dates = [start]
    for _ in range(n_sessions - 1):
        dates.append(dates[-1] + dt.timedelta(days=rng.randint(4, 24)))
    sessions: list[list[tuple[str, str]]] = [[] for _ in range(n_sessions)]
    last = n_sessions - 1

    cities = rng.sample(CITIES, 5)
    species = rng.choice(SPECIES)
    pet = rng.choice(PET_NAMES)
    instrument = rng.choice(INSTRUMENTS)
    job = rng.choice(JOBS)
    companies = rng.sample(COMPANIES, 2)
    cars = rng.sample(CARS, 2)
    cross_variant = "sister" if c % 2 == 0 else "partner"
    update_variant = ["employer", "city", "car", "running_goal"][c % 4]
    temporal_variant = "days_between" if (c // 2) % 2 == 0 else "month"
    single_variant = ["pet", "instrument", "relative"][c % 3]
    probes: list[dict] = []

    # Pet and instrument (background facts, one of them may be probed).
    s_pet = rng.randrange(0, n_sessions)
    sessions[s_pet].append((
        f"We adopted a {species} last weekend! We named it {pet}.",
        f"Congratulations! {pet} is a lovely name for a {species}."))
    s_instr = rng.randrange(0, n_sessions)
    sessions[s_instr].append((
        f"I've started taking {instrument} lessons on Thursday evenings. It's harder than it looks.",
        f"Learning the {instrument} takes patience. Short daily practice helps a lot."))

    # Cross-session fact pair.
    cross_city = cities[0]
    s_cross_a = rng.randrange(0, n_sessions - 1)
    s_cross_b = rng.randrange(s_cross_a + 1, n_sessions)
    if cross_variant == "sister":
        relative = rng.choice(SISTER_NAMES)
        sessions[s_cross_a].append((
            f"My sister {relative} moved to {cross_city[0]} last year for work. She loves it there.",
            f"That's great for {relative}. {cross_city[0]} sounds like a nice place to live."))
        sessions[s_cross_b].append((
            "I just booked flights to go see my sister for her birthday next month.",
            "How nice! I hope you two have a great time together."))
        cross_q = "Which city am I flying to for my sister's birthday?"
        relative_q = "What is my sister's name?"
        absent_relative_q = ("What is my brother's name?", "brother_name")
    else:
        relative = rng.choice(PARTNER_NAMES)
        sessions[s_cross_a].append((
            f"My partner {relative} grew up in {cross_city[0]}, so we visit every couple of years.",
            f"Nice. It must be fun to see {cross_city[0]} through {relative}'s eyes."))
        sessions[s_cross_b].append((
            "We decided to spend the winter holidays in my partner's hometown this year.",
            "That sounds cozy. Enjoy the time with family."))
        cross_q = "In which city are we spending the winter holidays?"
        relative_q = "What is my partner's name?"
        absent_relative_q = ("What is my partner's job?", "partner_job")
    probes.append({
        "probe_type": "cross_session", "question": cross_q,
        "answer": cross_city[0], "aliases": [f"{cross_city[0]}, {cross_city[1]}", f"in {cross_city[0]}"],
        "evidence_sessions": [s_cross_a + 1, s_cross_b + 1], "variant": cross_variant,
    })

    # Knowledge update: old value in session 1 (or 2), new value in a later session.
    s_old = rng.randrange(0, min(2, n_sessions - 2))
    s_new = rng.randrange(max(s_old + 2, 2), n_sessions) if n_sessions > 3 else last
    stale_alias: list[str] = []
    if update_variant == "employer":
        old, new = companies
        sessions[s_old].append((f"I work as {article(job)} at {old}. The commute is long but the team is nice.",
                                f"A good team makes a big difference. Being {article(job)} must keep you busy."))
        sessions[s_new].append((f"Big news: I accepted an offer and started at {new} this week, still as {article(job)}.",
                                "Congratulations on the new job! Good luck in the first weeks."))
        q, ans, aliases = "Which company do I work for now?", new, [f"at {new}"]
    elif update_variant == "city":
        old, new = cities[1][0], cities[2][0]
        sessions[s_old].append((f"I live in {old}, in a small flat near the river.",
                                f"A flat near the river in {old} sounds lovely."))
        sessions[s_new].append((f"The move is finally done. I now live in {new} and my boxes are everywhere.",
                                f"Welcome to {new}! Unpacking one room at a time helps."))
        q, ans, aliases = "Which city do I live in now?", new, [f"{new}, {cities[2][1]}", f"in {new}"]
    elif update_variant == "car":
        (ob, om), (nb, nm) = cars
        old, new = f"{ob} {om}", f"{nb} {nm}"
        sessions[s_old].append((f"My old {old} made a weird noise again on the way to work.",
                                "It may be worth having a mechanic check it soon."))
        sessions[s_new].append((f"I finally sold the {old} and bought a {new}. So much quieter.",
                                f"Enjoy the {new}! A quiet car makes commuting nicer."))
        q, ans, aliases = "What car do I drive now?", new, [nm, f"a {new}"]
        stale_alias = [om]
    else:
        lo, hi = rng.choice([(10, 20), (15, 25), (12, 30), (20, 35), (8, 15)])
        old, new = f"{lo} km", f"{hi} km"
        sessions[s_old].append((f"I'm trying to get fitter. My weekly running goal is {lo} km for now.",
                                f"{lo} km a week is a solid start. Increase it gradually."))
        sessions[s_new].append((f"Running is going well, so I raised my weekly running goal to {hi} km.",
                                f"Nice progress! {hi} km a week is a good target."))
        q, ans = "What is my current weekly running goal?", new
        aliases = [str(hi), f"{hi}km", f"{hi} kilometers", f"{hi} kilometres",
                   f"{number_words(hi)} kilometers", f"{hi} km a week", f"{hi} km per week"]
    probes.append({
        "probe_type": "knowledge_update", "question": q, "answer": ans, "aliases": aliases,
        "stale": old, "stale_aliases": stale_alias, "evidence_sessions": [s_old + 1, s_new + 1],
        "variant": update_variant,
    })

    # Background facts that are not updated (only when they are not the updated attribute).
    s_bg = rng.randrange(0, n_sessions)
    if update_variant != "employer":
        sessions[s_bg].append((f"Work was hectic today. Being {article(job)} at {companies[0]} means a lot of meetings.",
                               "That sounds tiring. Try to block some focus time in your calendar."))
    if update_variant != "city":
        sessions[rng.randrange(0, n_sessions)].append((
            f"The weather in {cities[3][0]} has been grey all week, which is normal here.",
            "Grey weeks are tough. A bright lamp in the morning can help."))

    # Temporal events: stated "today" in two different sessions.
    ev_a, ev_b = rng.sample(EVENTS, 2)
    s_ev_a = rng.randrange(0, n_sessions - 1)
    s_ev_b = rng.randrange(s_ev_a + 1, n_sessions)
    sessions[s_ev_a].append((ev_a[1], ev_a[4]))
    sessions[s_ev_b].append((ev_b[1], ev_b[4]))
    if temporal_variant == "days_between":
        diff = (dates[s_ev_b] - dates[s_ev_a]).days
        probes.append({
            "probe_type": "temporal",
            "question": f"How many days passed between {ev_a[2]} and {ev_b[2]}?",
            "answer": str(diff),
            "aliases": [f"{diff} days", number_words(diff), f"{number_words(diff)} days"],
            "evidence_sessions": [s_ev_a + 1, s_ev_b + 1], "variant": temporal_variant,
        })
    else:
        day = dates[s_ev_b]
        month = MONTHS[day.month - 1]
        probes.append({
            "probe_type": "temporal",
            "question": f"In which month did I {ev_b[3]}?",
            "answer": month,
            "aliases": [f"{month} {day.year}", f"in {month}"] + ([month[:3]] if len(month) > 3 else []),
            "evidence_sessions": [s_ev_b + 1], "variant": temporal_variant,
        })

    # Single-session recall.
    if single_variant == "pet":
        single = (f"What is the name of my {species}?", pet, [], s_pet)
    elif single_variant == "instrument":
        single = ("Which instrument am I learning?", instrument, [f"the {instrument}"], s_instr)
    else:
        rel_session = s_cross_a
        single = (relative_q, relative, [], rel_session)
    probes.insert(0, {
        "probe_type": "single_session", "question": single[0], "answer": single[1],
        "aliases": single[2], "evidence_sessions": [single[3] + 1], "variant": single_variant,
    })

    # Abstention: never mentioned; sometimes a false premise close to a real fact.
    other_species = rng.choice([s for s in SPECIES if s != species])
    options = ABSTENTION_GENERIC + [(f"What is the name of my {other_species}?", "other_pet"),
                                    absent_relative_q]
    aq, akind = rng.choice(options)
    probes.append({
        "probe_type": "abstention", "question": aq, "answer": None, "aliases": [],
        "evidence_sessions": [], "variant": akind,
    })

    # Interference about other people (3 per conversation), then small talk (2-3 exchanges
    # per session), then shuffle exchanges inside each session.
    others = rng.sample(OTHER_NAMES, 3)
    fill = {
        "species": species, "pet2": rng.choice([n for n in PET_NAMES if n != pet]),
        "city4": cities[4][0], "city5": rng.choice([x for x in CITIES if x not in cities])[0],
        "instrument2": rng.choice([x for x in INSTRUMENTS if x != instrument]),
        "company3": rng.choice([x for x in COMPANIES if x not in companies]),
        "car3": " ".join(rng.choice([x for x in CARS if x not in cars])),
    }
    for k, (_, user, assistant) in enumerate(rng.sample(INTERFERENCE, 3)):
        values = dict(fill, name=others[k])
        for key, val in values.items():
            user = user.replace("{" + key + "}", val)
            assistant = assistant.replace("{" + key + "}", val)
        sessions[rng.randrange(0, n_sessions)].append((user, assistant))
    talk = rng.sample(SMALL_TALK, len(SMALL_TALK))
    for s in range(n_sessions):
        for _ in range(rng.choice([2, 3])):
            sessions[s].append(talk.pop())
        rng.shuffle(sessions[s])

    turns: list[dict] = []
    for s, exchanges in enumerate(sessions):
        for i, (user, assistant) in enumerate(exchanges):
            if i == 0:
                user = f"{session_header(s + 1, dates[s])}\n{user}"
            turns.append({"role": "user", "content": user})
            turns.append({"role": "assistant", "content": assistant})
    return turns, [dict(p, n_sessions=n_sessions, session_dates=[d.isoformat() for d in dates])
                   for p in probes]


def build(out: Path) -> tuple[int, int]:
    rows = []
    max_chars = 0
    for c in range(N_CONVERSATIONS):
        turns, probes = make_conversation(c)
        conv_id = f"mem06-c{c + 1:02d}"
        chars = len(SYSTEM_PROMPT) + sum(len(t["content"]) for t in turns) + 200
        max_chars = max(max_chars, chars)
        for p in probes:
            meta = {
                "conversation_id": conv_id,
                "probe_type": p["probe_type"],
                "variant": p["variant"],
                "evidence_sessions": p["evidence_sessions"],
                "n_sessions": p["n_sessions"],
                "session_dates": p["session_dates"],
                "approx_prompt_tokens": chars // 4,
            }
            if "stale" in p:
                meta["stale"] = p["stale"]
                if p["stale_aliases"]:
                    meta["stale_aliases"] = p["stale_aliases"]
            rows.append({
                "id": f"{conv_id}-{p['probe_type']}",
                "input": p["question"],
                "turns": turns,
                "target": {"answer": p["answer"], "aliases": p["aliases"]},
                "metadata": meta,
            })
    out.mkdir(parents=True, exist_ok=True)
    with (out / "items.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows), max_chars // 4


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    n, max_tokens = build(args.out)
    print(f"Wrote {n} rows to {args.out / 'items.jsonl'} (max ~{max_tokens} prompt tokens)")


if __name__ == "__main__":
    main()
