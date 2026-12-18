"""Draw the panel's 200 respondents (HIR-417 Part 1, HIR-1016) and write respondents.json.

    uv run python -m evals.synthetic_panel.panel           # rewrite respondents.json
    uv run python -m evals.synthetic_panel.panel --check   # fail if the file is not what the seed draws

Does: the first six respondents carry the attributes of HIR-417's six walk-through personas
(Lena, Arjun, Sophie, Kofi, Mia, Daniel), so a walk-through can be set beside that person's
panel answer, as HIR-417 Part 2 asks. The other 194 are drawn from HIR-417's
population table with a fixed seed, one independent draw per attribute, with the table's
three dependencies: students and career changers are always junior; a non-EU citizen
living outside Germany needs a visa; an income band only for the employed, matched roughly
to seniority. Each respondent is described by these attributes only, as in the paper.

The same 200 answer every page on every model, so page and model comparisons are paired.
Changing the table or the seed changes the panel: before/after against older runs then
compares different people, so the report would no longer be like for like.

Does NOT: call any model or write anywhere but respondents.json.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "respondents.json"
SEED = 417
N = 200

# HIR-417's table, verbatim weights (percent).
AGE = {"22–25": 25, "26–30": 35, "31–35": 22, "36–45": 18}
GENDER = {"man": 68, "woman": 30, "non-binary": 2}
LIVES_IN = {
    "Berlin": 40,
    "Munich": 14,
    "Hamburg": 10,
    "Frankfurt": 8,
    "elsewhere in Germany": 10,
    "outside Germany and planning to move": 18,
}
SITUATION = {
    "employed and looking": 45,
    "employed and not actively looking": 15,
    "unemployed and looking": 30,
    "student finishing": 10,
}
ROLE = {
    "ML/AI engineer": 25,
    "software engineer moving into AI": 25,
    "data scientist": 20,
    "data analyst": 10,
    "career changer from a bootcamp": 15,
    "researcher": 5,
}
SENIORITY = {"junior": 35, "mid": 40, "senior": 25}
GERMAN = {"none or basic": 45, "intermediate": 25, "fluent or native": 30}
CITIZENSHIP = {"German": 30, "other EU": 30, "non-EU": 40}
# "Matched roughly to seniority" (HIR-417 leaves the weights open; these are this file's).
INCOME = {
    "junior": {"under €45k": 60, "€45–65k": 35, "€65–85k": 5, "over €85k": 0},
    "mid": {"under €45k": 10, "€45–65k": 50, "€65–85k": 35, "over €85k": 5},
    "senior": {"under €45k": 0, "€45–65k": 10, "€65–85k": 45, "over €85k": 45},
}

# HIR-417's six walk-through personas, reduced to the panel's attributes.
PERSONAS = [
    (
        "Lena Hoffmann",
        "26–30",
        "woman",
        "Berlin",
        "unemployed and looking",
        "career changer from a bootcamp",
        "junior",
        "fluent or native",
        "German",
        None,
    ),
    (
        "Arjun Mehta",
        "31–35",
        "man",
        "outside Germany and planning to move",
        "employed and looking",
        "ML/AI engineer",
        "senior",
        "none or basic",
        "non-EU",
        "€65–85k",
    ),
    (
        "Sophie Wagner",
        "31–35",
        "woman",
        "Munich",
        "employed and not actively looking",
        "data scientist",
        "mid",
        "fluent or native",
        "other EU",
        "€65–85k",
    ),
    (
        "Kofi Mensah",
        "26–30",
        "man",
        "Berlin",
        "unemployed and looking",
        "data scientist",
        "junior",
        "none or basic",
        "non-EU",
        None,
    ),
    (
        "Mia Becker",
        "22–25",
        "woman",
        "Hamburg",
        "student finishing",
        "ML/AI engineer",
        "junior",
        "fluent or native",
        "German",
        None,
    ),
    (
        "Daniel Kowalski",
        "31–35",
        "man",
        "Frankfurt",
        "employed and looking",
        "software engineer moving into AI",
        "mid",
        "intermediate",
        "other EU",
        "€65–85k",
    ),
]

ALWAYS_JUNIOR_SITUATION = "student finishing"
ALWAYS_JUNIOR_ROLE = "career changer from a bootcamp"
ABROAD = "outside Germany and planning to move"


def _pick(rng: random.Random, table: dict) -> str:
    keys = list(table)
    return rng.choices(keys, weights=[table[k] for k in keys])[0]


def _finish(r: dict) -> dict:
    r["needs_visa"] = r["citizenship"] == "non-EU" and r["lives_in"] == ABROAD
    if not r["situation"].startswith("employed"):
        r["income"] = None
    return r


def draw(seed: int = SEED, n: int = N) -> list[dict]:
    out = []
    for i, p in enumerate(PERSONAS, 1):
        name, age, gender, lives, sit, role, sen, ger, cit, inc = p
        out.append(
            _finish(
                {
                    "id": f"r{i:03d}",
                    "persona": name,
                    "age": age,
                    "gender": gender,
                    "lives_in": lives,
                    "situation": sit,
                    "role": role,
                    "seniority": sen,
                    "german": ger,
                    "citizenship": cit,
                    "income": inc,
                }
            )
        )
    rng = random.Random(seed)
    for i in range(len(out) + 1, n + 1):
        r = {
            "id": f"r{i:03d}",
            "persona": None,
            "age": _pick(rng, AGE),
            "gender": _pick(rng, GENDER),
            "lives_in": _pick(rng, LIVES_IN),
            "situation": _pick(rng, SITUATION),
            "role": _pick(rng, ROLE),
            "seniority": _pick(rng, SENIORITY),
            "german": _pick(rng, GERMAN),
            "citizenship": _pick(rng, CITIZENSHIP),
        }
        if r["situation"] == ALWAYS_JUNIOR_SITUATION or r["role"] == ALWAYS_JUNIOR_ROLE:
            r["seniority"] = "junior"
        # Always drawn, so a respondent's later attributes don't depend on earlier ones'
        # outcome beyond the table's own rules; dropped for anyone not employed.
        r["income"] = _pick(rng, INCOME[r["seniority"]])
        out.append(_finish(r))
    return out


def describe(r: dict) -> str:
    """The respondent's attributes as the system prompt states them, and nothing else."""
    lines = [
        f"You are a {r['gender']}{' person' if r['gender'] == 'non-binary' else ''} aged {r['age']}.",
        "You live outside Germany and are planning to move there."
        if r["lives_in"] == ABROAD
        else (
            f"You live {r['lives_in']}."
            if r["lives_in"].startswith("elsewhere")
            else f"You live in {r['lives_in']}, Germany."
        ),
        f"Your current situation: {r['situation']}.",
        f"Your current or target role: {r['role']}.",
        f"Your seniority: {r['seniority']}.",
        f"Your German: {r['german']}.",
        f"Your citizenship: {r['citizenship']}."
        + (" You would need a visa to work in Germany." if r["needs_visa"] else ""),
    ]
    if r["income"]:
        lines.append(f"Your yearly income: {r['income']}.")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    text = json.dumps(draw(), indent=1, ensure_ascii=False) + "\n"
    if args.check:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print(
            "respondents.json matches the seed"
            if same
            else "respondents.json differs from the seed"
        )
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {N} respondents to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
