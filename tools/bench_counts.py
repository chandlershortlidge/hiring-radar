"""Benchmark for the filter-menu counts and the three skill answers: how long each takes,
and whether it still returns the same numbers (HIR-949, HIR-988).

The filter-menu counts are `queries.option_counts`. The skill answers are the city page's
skill chart (`skill_frequency` with `city_totals`, as the site asks them together), the
related-skills panel (`related_skills`) and the skills the profile drawer suggests
(`skills_together`). Each is checked number by number, and so is the order of its rows.

Does: run `option_counts` directly, so no answer the site keeps in memory gets in the way,
for the named CASES (timed) and for CHECKED more filter combinations (numbers only, picked
by a fixed seed). The skill answers likewise, for their own named cases (timed) and for the
first SKILL_CHECKED of those combinations (numbers only). Prints each case's median and
fastest time. `--save` writes every number to a file; `--compare` checks them against such
a file, names each case and number that differ, and exits 1 if any does.

With no `--db` it builds its own made-up database, the same every time, and counts "now" as
NOW. So a run next month on another machine asks the same questions of the same jobs, and
the numbers in tools/bench_counts_numbers.json stay comparable. Which tracks and places it
treats as hidden is its own too (`made_up_scope`), not app/scope.py's: launching a track
changes no number here (HIR-1103). The jobs are uneven on purpose (HIR-978, HIR-1103): each
rule that decides whether a job counts has jobs on both sides of it, so code that forgets
the rule gives a different number. Among them are titles with the two searched words apart
or the other way round, postings with the two words apart and with longer words that only
start with one, jobs the list shows and the chart leaves out (legacy imports, unread jobs,
fragments, sales roles), the blocked employer spelled with spaces and dashes, and both
blocked sites. The skills are uneven too
(HIR-988): one skill is in nearly every job and one in about seven in ten, around the line
above which the related-skills panel leaves a skill out; some skills go with another
(langchain mostly beside rag), and a long tail of rare ones runs past the drawer's pool
and the panel's ten rows, down to skills a handful of jobs share. They are added after the
jobs, from their own seed and under names the filter-menu cases never pick, so they move no
filter-menu number. Last, a hundred jobs in a place of their own (TIE_PLACE) whose skills
are laid out by hand (HIR-1103): one related-skills case where three skills tie on lift for
the tenth row, two of them on count as well, and one where a skill sits exactly on the
panel's 75% line and another just above it. tests/test_bench_counts.py makes those mistakes
one at a time and checks that each is caught. With `--db` it reads a real
copy (opened read-only) at the `--now` you give it; keep that save file out of the repo. A
real copy is known by its contents, not its name.

Times are only comparable between two runs on the same machine, one after the other. The
median is the number to quote: one slow run (the machine was busy) does not move it.

Does NOT: decide whether a time is good enough, measure the live site (tools/loadtest.py),
or cover a rule change. When a ticket means to change which jobs count, the saved numbers
are out of date and that ticket saves them again.

    uv run python tools/bench_counts.py --compare tools/bench_counts_numbers.json
    uv run python tools/bench_counts.py --save tools/bench_counts_numbers.json
    uv run python tools/bench_counts.py --db data/hiring-radar.db --now 2026-12-16T12:00:00Z \\
        --save data/counts.json
"""

import argparse
import hashlib
import json
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app import scope  # noqa: E402
from app import queries as q  # noqa: E402

NOW = "2026-12-16T12:00:00Z"
JOBS = 3250  # about what the live site held in mid-December 2026
SEED = 949
REPEATS = 7
CHECKED = 150  # filter combinations compared but not timed
SKILL_CHECKED = 20  # of those, how many the skill answers are compared over (HIR-988)

# Spelled out, not read from app/: a city or track that goes live later must not change
# which jobs the made-up database holds or which questions the saved numbers answer.
CITIES = ("Berlin", "Munich", "Hamburg", "London", "New York", "San Francisco", "Remote (EU)")
FAMILIES = ("ai-engineer", "ml-engineer", "data-scientist", "ml-platform", "research")
HIDDEN_FAMILY = "software-engineer"  # hidden here even once the site launches it
FEEDS = ("greenhouse", "ashby", "lever")  # boards that list every open job they have
SEARCHES = ("jsearch", "url")  # places that show a job once
# Days since last seen: around each line a rule draws (2 and 30 for open, 30 and 90 for the
# time windows), and well clear of them.
AGES = (0.2, 1, 1.9, 2.1, 5, 10, 20, 29, 31, 45, 80, 89, 91, 120)
COMPANIES = ("Acme", "Beta Labs", "Gamma", "Delta AI", "Epsilon Platform", "Internova")
# "intern" is a word in one title and only part of a word in another; "ai" and "engineer"
# also come apart.
TITLES = (
    "AI Engineer",
    "Senior AI Engineer",
    "AI Engineer Intern",
    "International AI Lead",
    "Machine Learning Engineer",
    "Data Scientist, Platform",
    "Platform Engineer",
    "Research Scientist",
)
SKILLS = ("python", "llms", "rag", "aws", "pytorch", "sql", "docker", "agents")
# The skills added after the jobs (HIR-988), as (skill, share of jobs, the skill it goes
# with or None, share of that skill's jobs, always required). Never in SKILLS: the
# filter-menu cases pick from SKILLS, and their saved numbers must not move. The two
# common ones are always required, so they stand where they are whether or not the
# nice-to-have mentions count.
SPREAD_SEED = 988
SPREAD = (
    ("git", 0.88, None, 0, True),  # above the panel's 75% line in every job set
    ("linux", 0.75, None, 0, True),  # on it: above in some job sets, below in others
    ("langchain", 0.04, "rag", 0.7, False),  # mostly beside rag: a high lift
    ("vector-db", 0.03, "rag", 0.45, False),
    ("cuda", 0.05, "pytorch", 0.5, False),
    ("kubernetes", 0.12, "docker", 0.4, False),
) + tuple(  # a long tail, past the drawer's 30 and the panel's 10, down to a few jobs
    (f"tool-{k:02}", round(0.22 / k**0.9, 4), None, 0, False) for k in range(1, 31)
)
LEVELS = ("junior", "mid", "senior", "unstated")
# HIR-1103: the jobs' unusual sides, drawn from a generator of their own so the jobs above
# are drawn exactly as before. Spelled out, not read from app/, like the lists above.
EDGE_SEED = 1103
# The searched words apart and reversed; and two titles the chart leaves out as sales roles.
EDGE_TITLES = ("AI Platform Engineer", "Engineer, Applied AI", "AI Sales Engineer", "Presales Lead")
BLOCKED_COMPANIES = ("SkillStandIn", "Skill Stand In", "skill-stand-in")
BLOCKED_SITE_NAMES = ("kerjainti.web.id", "infolokerupdate.web.id")
# The hand-laid jobs (HIR-1103): 100 jobs in a place no other job is in, all counted by
# the chart. Each skill is in jobs [start, stop) of them. "tie-anchor" is in 20; beside
# it nine skills have lift 5 and three tie on 2.5 for the tenth row (tie-1 on 5 jobs,
# tie-2 and tie-3 on 10 each), so the tie-break on count and then on id decides it.
# "line-anchor" is in 20 more, beside which only line-75 (in 75 of the 100, exactly on
# the panel's line: shown) and line-76 (just above: not shown) stand.
TIE_PLACE = "Amsterdam"
TIE_JOBS = 100
TIE_SKILLS = (
    ("tie-anchor", ((0, 20),)),
    *((f"tie-high-{k}", ((k, k + 10),)) for k in range(1, 10)),
    ("tie-1", ((0, 5), (20, 25))),
    ("tie-2", ((0, 10), (20, 30))),
    ("tie-3", ((10, 20), (30, 40))),
    ("line-anchor", ((40, 60),)),
    ("line-75", ((0, 75),)),
    ("line-76", ((0, 76),)),
)

# The pages visitors really open, from one filter to many.
CASES = {
    "one city": q.Filters(cities=("Berlin",), window="all"),
    "every city": q.Filters(window="all"),
    "one city and track": q.Filters(cities=("Berlin",), families=("ai-engineer",), window="all"),
    "city, level, skill": q.Filters(
        cities=("Berlin",), seniorities=("junior",), skill_ids=("python",), window="all"
    ),
    "default profile": q.Filters(
        cities=("Berlin",),
        families=("ai-engineer",),
        seniorities=("junior", "mid", "unstated"),
        german="not_required",
        window="all",
    ),
    "open jobs only": q.Filters(cities=("London",), window="open"),
    "company search": q.Filters(cities=("Berlin",), query="Acme", window="all"),
    "two-word search": q.Filters(query="ai engineer", window="all"),
    "part of a word": q.Filters(query="intern", window="all"),
    "posting words": q.Filters(cities=("Berlin",), text="kubernetes", window="all"),
    "two posting words": q.Filters(text="kubernetes terraform", window="all"),
}


def build_database(path: Path, jobs: int = JOBS) -> None:
    """A made-up job database at `path`, identical on every run: same seed, same jobs."""
    rng = random.Random(SEED)
    edge = random.Random(EDGE_SEED)
    now = datetime.strptime(NOW, "%Y-%m-%dT%H:%M:%SZ")

    def ago(days: float) -> str:
        return (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    words = "team build ship models data product customers platform research evaluate".split()
    conn = db.connect(path)
    db.migrate(conn)
    for job_id in range(1, jobs + 1):
        family = rng.choices((*FAMILIES, HIDDEN_FAMILY, None), (18, 18, 18, 18, 18, 8, 2))[0]
        places = rng.sample(CITIES, rng.choices((0, 1, 2, 3), (2, 83, 12, 3))[0])
        # One to three sources, each with its own last sighting. The job's own date is the
        # latest of them, so a board may have dropped a job a search still shows.
        sources = {
            source: rng.choice(AGES)
            for source in rng.sample(FEEDS + SEARCHES, rng.choices((1, 2, 3), (60, 30, 10))[0])
        }
        last_seen = min(sources.values())
        # A posting's length matters to the time: SQLite reads past the text to later columns.
        body = " ".join(rng.choices(words, k=rng.randint(300, 900)))
        body += " kubernetes" * (rng.random() < 0.2) + " terraform" * (rng.random() < 0.2)
        degree = rng.choice((None, None, "bachelor", "master", "phd"))
        blocked = rng.random()  # a few from an employer or a site the public never sees
        company = f"{rng.choice(COMPANIES)} {job_id}"
        title = rng.choice(TITLES)
        # The unusual sides (HIR-1103), from their own generator: the same draws every job.
        company = edge.choice(BLOCKED_COMPANIES) if blocked < 0.02 else company
        site = edge.choice(BLOCKED_SITE_NAMES) if blocked > 0.98 else "example.com"
        title = edge.choice(EDGE_TITLES) if edge.random() < 0.08 else title
        version = edge.choices(("bench", "legacy", None), (90, 6, 4))[0]
        kind = edge.choices(("as drawn", "apart", "longer", "quota", "fragment"), (80, 6, 6, 4, 4))[
            0
        ]
        if kind == "apart":  # both posting words, never side by side
            body = f"terraform {body} kubernetes"
        elif kind == "longer":  # words that only start with the searched ones
            body += " terraforming kubernetesops"
        elif kind == "quota":  # a sales role by its text
            body += " this is a quota-carrying role"
        elif kind == "fragment":  # too short to count on the chart
            body = body[:300]
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen,"
            " last_seen, created_at, extracted_version, seniority, german, degree,"
            " degree_requirement, degree_or_equivalent, production, family, duplicate_of)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                company,
                title,
                f"title {job_id}",
                places[0] if places else None,
                body,
                ago(last_seen + rng.randint(1, 60)),
                ago(last_seen),
                ago(last_seen),
                version,
                rng.choice((None, "junior", "mid", "mid", "senior", "senior")),
                rng.choice((None, None, None, "required", "nice_to_have")),
                degree,
                rng.choice(("required", "nice_to_have")) if degree else None,
                rng.randint(0, 1) if degree else 0,
                rng.choice((None, None, "required", "nice_to_have")),
                family,
                rng.randint(1, job_id - 1) if job_id > 1 and rng.random() < 0.03 else None,
            ),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)",
            [(job_id, place) for place in places],
        )
        conn.executemany(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (?, ?, ?, ?, 1, 'bench')",
            [
                (job_id, skill, rng.choice(("required", "required", "nice_to_have")), skill)
                for skill in rng.sample(SKILLS, rng.randint(0, 6))
            ],
        )
        conn.executemany(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    job_id,
                    source,
                    f"{source}-{job_id}",
                    f"https://{site}/{source}/{job_id}",
                    ago(days + 1),
                    ago(days),
                )
                for source, days in sources.items()
            ],
        )
        # The daily link check: most links live; some found dead after the last sighting
        # (closed), some before it (a source has listed the job again since).
        link = rng.choices(("none", "live", "dead", "listed again"), (40, 40, 10, 10))[0]
        if link != "none":
            found = last_seen / 2 if link == "dead" else last_seen + 3
            conn.execute(
                "INSERT INTO posting_check (job_id, url, checked_at, outcome, dead_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    job_id,
                    f"https://{site}/{job_id}",
                    ago(found),
                    "live" if link == "live" else "gone",
                    None if link == "live" else ago(found),
                ),
            )
    add_skill_spread(conn)
    add_tie_jobs(conn, jobs + 1, ago(1))
    # No ANALYZE: nothing runs it on the live database, and with it SQLite picks other plans.
    conn.commit()
    conn.close()


def add_skill_spread(conn: sqlite3.Connection) -> None:
    """The SPREAD skills, on the jobs already there (HIR-988). A random generator of its
    own, so the jobs and their first skills are drawn exactly as before."""
    rng = random.Random(SPREAD_SEED)
    job_ids = [row[0] for row in conn.execute("SELECT id FROM job ORDER BY id")]
    rows = []
    for skill, share, beside, share_beside, always_required in SPREAD:
        with_other = (
            {
                r[0]
                for r in conn.execute(
                    "SELECT job_id FROM skill_mention WHERE skill_id = ?", (beside,)
                )
            }
            if beside
            else set()
        )
        for job_id in job_ids:
            if rng.random() < (share_beside if job_id in with_other else share):
                requirement = rng.choice(("required", "required", "nice_to_have"))
                requirement = "required" if always_required else requirement
                rows.append((job_id, skill, requirement, skill))
    conn.executemany(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
        " taxonomy_version, extractor_version) VALUES (?, ?, ?, ?, 1, 'bench')",
        rows,
    )


def add_tie_jobs(conn: sqlite3.Connection, first_id: int, seen: str) -> None:
    """TIE_JOBS jobs in TIE_PLACE with TIE_SKILLS laid out by hand (HIR-1103). Added after
    the spread, so it lands on none of them. Every one is open, read and long enough."""
    body = " ".join(["team build ship models data product"] * 45)
    for i in range(TIE_JOBS):
        job_id = first_id + i
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen,"
            " last_seen, created_at, extracted_version, seniority, family)"
            " VALUES (?, ?, 'Machine Learning Engineer', ?, ?, ?, ?, ?, ?, 'bench', 'mid',"
            " 'ai-engineer')",
            (job_id, f"Laid Out {i}", f"title {job_id}", TIE_PLACE, body, seen, seen, seen),
        )
        conn.execute(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, TIE_PLACE)
        )
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, 'greenhouse', ?, ?, ?, ?)",
            (job_id, f"laid-out-{job_id}", f"https://example.com/laid-out/{job_id}", seen, seen),
        )
    conn.executemany(
        "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
        " taxonomy_version, extractor_version) VALUES (?, ?, 'required', ?, 1, 'bench')",
        [
            (first_id + i, skill, skill)
            for skill, spans in TIE_SKILLS
            for start, stop in spans
            for i in range(start, stop)
        ],
    )


@contextmanager
def made_up_scope():
    """While it is open, app/scope.py holds the benchmark's own places and tracks (HIR-1103):
    every place and track of the made-up jobs live, HIDDEN_FAMILY incubating. So the day the
    site launches that track, the made-up jobs are still asked the same questions and give
    the same answers. Only for the made-up database: a real copy is counted as the site
    counts it."""
    tracks, places = scope.TRACKS, scope.PLACE_STATE
    scope.TRACKS = {f: scope.Track(scope.LIVE) for f in FAMILIES} | {
        HIDDEN_FAMILY: scope.Track(scope.INCUBATING)
    }
    scope.PLACE_STATE = {place: scope.LIVE for place in (*CITIES, TIE_PLACE)}
    try:
        yield
    finally:
        scope.TRACKS, scope.PLACE_STATE = tracks, places


def checked_filters(n: int = CHECKED) -> dict[str, q.Filters]:
    """`n` filter combinations, the same on every run. Every menu at every setting."""
    rng = random.Random(SEED)

    def some(values, most):
        return tuple(sorted(rng.sample(values, rng.randint(0, most))))

    return {
        f"combination {i}": q.Filters(
            cities=some(CITIES, 3),
            seniorities=some(LEVELS, 3),
            families=some((*FAMILIES, HIDDEN_FAMILY), 2),
            german=rng.choice(("any", "none", "not_required", "required")),
            degree=rng.choice(("any", "none", "open", "required")),
            production=rng.choice(("any", "none", "not_required", "required")),
            requirement=rng.choice(("required", "all")),
            window=rng.choice(("open", "30d", "90d", "all")),
            skill_ids=some(SKILLS, 2),
            query=rng.choice(("",) * 6 + ("acme", "ai engineer", "intern", "platform")),
            text=rng.choice(("",) * 4 + ("kubernetes", "kubernetes terraform")),
        )
        for i in range(1, n + 1)
    }


# The skill answers' own pages (HIR-988). The chart and the drawer never narrow by a skill,
# a company or title search or posting words, so their cases differ only in the job set.
SKILL_CASES = {
    "every city, open": q.Filters(),
    "one city, open": q.Filters(cities=("Berlin",)),
    "one city, all time": q.Filters(cities=("Berlin",), window="all"),
    "every city, all time": q.Filters(window="all"),
    "two cities, 90 days": q.Filters(cities=("Berlin", "Munich"), window="90d"),
    "one city and track": q.Filters(cities=("Berlin",), families=("ai-engineer",), window="all"),
    "default profile": q.Filters(
        cities=("Berlin",),
        families=("ai-engineer",),
        seniorities=("junior", "mid", "unstated"),
        german="not_required",
        window="all",
    ),
    "nice-to-have too": q.Filters(cities=("Berlin",), requirement="all", window="all"),
}
# The related-skills panel needs a skill picked; several mean jobs that list every one.
RELATED_CASES = {
    "rag, every city": q.Filters(skill_ids=("rag",), window="all"),
    "rag, one city, open": q.Filters(cities=("Berlin",), skill_ids=("rag",)),
    "pytorch, one city": q.Filters(cities=("London",), skill_ids=("pytorch",), window="all"),
    "two skills": q.Filters(skill_ids=("rag", "python"), window="all"),
    "two skills, one city": q.Filters(
        cities=("Berlin",), skill_ids=("rag", "python"), window="all"
    ),
    "rare skill": q.Filters(skill_ids=("tool-12",), window="all"),
    "one city and track": q.Filters(
        cities=("Berlin",), families=("ai-engineer",), skill_ids=("docker",), window="all"
    ),
    "nice-to-have too": q.Filters(skill_ids=("pytorch",), requirement="all", window="all"),
    # HIR-1103: the hand-laid jobs. A tie on lift decides the tenth row; and the 75% line.
    "tie for the tenth row": q.Filters(
        cities=(TIE_PLACE,), skill_ids=("tie-anchor",), window="all"
    ),
    "on the 75% line": q.Filters(cities=(TIE_PLACE,), skill_ids=("line-anchor",), window="all"),
}


def chart_answer(conn: sqlite3.Connection, f: q.Filters, now: str) -> dict:
    """The skill chart's request: both answers the site works out for it (app/api.py)."""
    return q.skill_frequency(conn, f, now) | {"city_totals": q.city_totals(conn, f, now)}


def related_answer(conn: sqlite3.Connection, f: q.Filters, now: str) -> dict:
    return q.related_skills(conn, f, now)


def together_answer(conn: sqlite3.Connection, f: q.Filters, now: str) -> dict:
    return q.skills_together(conn, f, now)


# Name, how the site asks it, which named cases are timed.
SKILL_ANSWERS = (
    ("skill chart", chart_answer, SKILL_CASES),
    ("related skills", related_answer, RELATED_CASES),
    ("suggested skills", together_answer, SKILL_CASES),
)


def skill_flat(answer: dict) -> dict:
    """A skill answer as one number per key, rows by skill id, plus each list's order: a
    faster version must put the same skills in the same order, ties included."""
    flat = {}
    for key, value in answer.items():
        if key == "skills":
            flat["order"] = " ".join(row["skill_id"] for row in value)
            for row in value:
                flat.update(
                    flatten(
                        {k: v for k, v in row.items() if k != "skill_id"}, f"{row['skill_id']}."
                    )
                )
        elif isinstance(value, dict):
            flat.update(flatten(value, f"{key}."))
        else:
            flat[key] = value
    return flat


def skill_cases() -> dict[str, tuple]:
    """Every skill question the numbers answer, as {name: (ask, filters)}: the named cases
    and the first SKILL_CHECKED combinations. A combination with no skill picked gets rag
    for the related-skills panel, which is never asked without one."""
    combinations = dict(list(checked_filters().items())[:SKILL_CHECKED])
    out = {}
    for name, ask, cases in SKILL_ANSWERS:
        for case, f in {**cases, **combinations}.items():
            if ask is related_answer and not f.skill_ids:
                f = replace(f, skill_ids=("rag",))
            out[f"{name}: {case}"] = (ask, f)
    return out


def skill_numbers(conn: sqlite3.Connection, now: str) -> dict:
    return {name: skill_flat(ask(conn, f, now)) for name, (ask, f) in skill_cases().items()}


def flatten(answer: dict, prefix: str = "") -> dict[str, int]:
    """{"options": {"german": {"any": 3}}} as {"options.german.any": 3}."""
    flat = {}
    for key, value in answer.items():
        if isinstance(value, dict):
            flat.update(flatten(value, f"{prefix}{key}."))
        else:
            flat[f"{prefix}{key}"] = value
    return flat


def numbers(conn: sqlite3.Connection, now: str, cases: dict[str, q.Filters]) -> dict:
    return {name: flatten(q.option_counts(conn, f, now)) for name, f in cases.items()}


def differences(saved: dict, found: dict) -> list[str]:
    """One line per number that differs, is missing or is new."""
    lines = []
    for case in sorted(saved.keys() | found.keys()):
        if case not in found or case not in saved:
            lines.append(f"{case}: only in the {'saved numbers' if case in saved else 'new run'}")
            continue
        before, after = saved[case], found[case]
        lines += [
            f"{case}: {key} was {before.get(key)}, is now {after.get(key)}"
            for key in sorted(before.keys() | after.keys())
            if before.get(key) != after.get(key)
        ]
    return lines


def times(
    conn: sqlite3.Connection,
    now: str,
    cases: dict[str, q.Filters],
    repeats: int,
    ask=None,
) -> dict[str, list[float]]:
    """Milliseconds per run and case, of `ask` (the filter-menu counts unless given). One
    run first that is not counted: it fills the database's own page cache, which a busy
    site always has filled."""
    out = {}
    for name, f in cases.items():
        run = ask or q.option_counts  # looked up now, so a test can swap it
        run(conn, f, now)
        out[name] = []
        for _ in range(repeats):
            start = time.perf_counter()
            run(conn, f, now)
            out[name].append((time.perf_counter() - start) * 1000)
    return out


def skill_times(conn: sqlite3.Connection, now: str, repeats: int) -> dict[str, list[float]]:
    out = {}
    for name, ask, cases in SKILL_ANSWERS:
        for case, ms in times(conn, now, cases, repeats, ask).items():
            out[f"{name}: {case}"] = ms
    return out


def asked_of(path: Path | None, now: str) -> dict:
    """What the numbers are answers to: which jobs, and the moment counted at. A real copy is
    its contents (with the write-ahead file beside it, if any), so a newer copy saved under
    the same name is another database."""
    if path is None:
        return {"db": "made-up", "now": now}
    digest = hashlib.sha256()
    for part in (path, path.with_name(path.name + "-wal")):
        if part.exists():
            with part.open("rb") as f:
                while chunk := f.read(1 << 20):
                    digest.update(chunk)
    return {"db": f"sha256:{digest.hexdigest()}", "now": now}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, help="a copy of the real database (default: made-up)")
    ap.add_argument("--now", help="the moment to count at; needed with --db")
    ap.add_argument("--repeats", type=int, default=REPEATS)
    ap.add_argument("--save", type=Path, help="write the numbers here")
    ap.add_argument("--compare", type=Path, help="check the numbers against this file")
    args = ap.parse_args(argv)
    if args.db and not args.now:
        ap.error("--db needs --now: which jobs are open depends on the moment you count at")
    if args.repeats < 1:
        ap.error("--repeats must be at least 1")
    now = args.now or NOW
    asked = asked_of(args.db, now)

    with tempfile.TemporaryDirectory() as tmp:
        path = args.db or Path(tmp) / "bench.db"
        if not args.db:
            build_database(path)
        conn = db.connect_readonly(path)
        try:
            with nullcontext() if args.db else made_up_scope():
                found = numbers(conn, now, {**CASES, **checked_filters()})
                found.update(skill_numbers(conn, now))
                taken = times(conn, now, CASES, args.repeats)
                taken.update(skill_times(conn, now, args.repeats))
        finally:
            conn.close()

    print(f"{'case':<40} {'median':>9} {'fastest':>9}")
    for name, ms in taken.items():
        print(f"{name:<40} {statistics.median(ms):>6.1f} ms {min(ms):>6.1f} ms")

    status = 0
    if args.compare:
        saved = json.loads(args.compare.read_text())
        # Never call two different questions a difference in the answer.
        if saved["asked"] != asked:
            print(f"cannot compare: saved from {saved['asked']}, this run is {asked}")
            return 2
        wrong = differences(saved["numbers"], found)
        checked = sum(len(v) for v in found.values())
        for line in wrong[:40]:
            print(f"DIFFERENT  {line}")
        if len(wrong) > 40:
            print(f"... and {len(wrong) - 40} more")
        print(f"{len(wrong)} of {checked} numbers differ, over {len(found)} filter combinations")
        status = 1 if wrong else 0
    if args.save:
        args.save.write_text(json.dumps({"asked": asked, "numbers": found}, indent=1) + "\n")
        print(f"saved to {args.save}")
    return status


if __name__ == "__main__":
    sys.exit(main())
