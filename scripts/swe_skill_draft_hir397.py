"""Draft a skill list for software engineer postings, from a sample of the stored ones
(HIR-397, phase 2).

Software engineer postings in Berlin and New York have been collected since 28 Nov, stored
and never read by the model (decisions/2026-11-27-hir-397-software-engineer-incubating.md).
Before the track goes live it needs a skill list of its own; today's list is AI-engineering
vocabulary. Chandler decides that list. This script prepares the draft he reviews:

  1. draws 30 unread software engineer postings per city (Berlin, New York), spread across
     employers (`app.sample`, seed 0: the same database gives the same sample);
  2. has two labellers, two different models, each read every posting on its own and
     propose the skills it asks for, freely: neither is shown today's skill list, so
     neither is steered towards the AI vocabulary;
  3. merges spellings of the same skill ("Node.js", "NodeJS", "node") and sorts the
     skills into groups (languages, frameworks, testing, architecture, infra, practices,
     data, other), one more model call;
  4. checks each draft skill against today's list (its name and every spelling it was
     proposed under), and prints the draft grouped, with how many postings in each city
     named it, whether both labellers did, its spellings, and the existing skill it
     matches.

Run through the repair workflow (.github/workflows/repair.yml), which is the only way to a
copy of the live database; it posts this script's output on the ticket.

Does NOT: write to the database (opened read-only, so the engine refuses a write), change
the skill list, the labelling guide, the extractor or any Golden, or read a posting into
the site. The model calls happen only without `--apply`: the repair workflow runs a script
twice on its copy (the dry run, whose output it posts, then a trial with `--apply`), and
the second run would pay for the same labels again, so with `--apply` this script prints
one line and stops. Spending stops at MAX_EUR: once the calls made so far cost that much,
no new call starts and the report says how many postings were left out.

Neither labeller is the extractor's model (the rule for labellers, HIR-70); the server has
no other provider's key, so they are two Anthropic models of different sizes.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/swe_skill_draft_hir397.py
"""

import argparse
import json
import os
import re
import sys
import textwrap
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, sample  # noqa: E402
from app.extract import DEFAULT_MODEL as EXTRACTOR_MODEL  # noqa: E402
from app.extract import extraction_input  # noqa: E402
from app.reread_cost import EUR_PER_USD, MODEL_PRICES_USD_PER_MTOK  # noqa: E402
from app.taxonomy import Taxonomy  # noqa: E402

TRACK = "software-engineer"
CITIES = ("Berlin", "New York")
PER_CITY = 30
SEED = 0
LABELLERS = {"A": "claude-opus-5-5", "B": "claude-sonnet-5-5"}
CLUSTER_MODEL = "claude-sonnet-5-5"
MAX_EUR = 3.00  # the ticket's estimate is under €2; a stop, not a target
MAX_POSTING_CHARS = 20_000
WORKERS = 6
GROUPS = (
    "languages",
    "frameworks",
    "testing",
    "architecture",
    "infra",
    "practices",
    "data",
    "other",
)
# Skills named by fewer postings than this are not listed one per line but named together
# at the end, every one of them, wrapped at RARE_LINE_CHARS (HIR-1186): the report is
# posted as a comment that keeps its last 400 lines, so the end is the part that survives.
MIN_POSTINGS_LISTED = 2
RARE_LINE_CHARS = 200
CLUSTER_MAX_TOKENS = 16_000

PROPOSE_SYSTEM = f"""You read one software engineering job posting and list the skills it asks for.

A skill is something a person can know or do that the job needs: a programming language, a
framework or library, a tool, a platform or cloud service, a database, a testing method, an
architecture style, an engineering practice (code review, CI/CD, on-call), or a technical
domain (distributed systems, payments, accessibility). List every one the posting names as
required, preferred, nice to have, or as part of the daily work or the team's stack.

Not skills: years of experience, degrees, spoken languages, soft traits (team player,
curious), benefits, the company's product, and job titles.

Name each skill the way engineers usually write it, short ("TypeScript", "Kubernetes",
"Unit testing", "Event-driven architecture"); one entry per skill, even if the posting
names it several times. Put each in one group: {", ".join(GROUPS)}.

Answer with JSON only, no other text:
{{"skills": [{{"name": "TypeScript", "group": "languages"}}, ...]}}"""

CLUSTER_SYSTEM = f"""You merge a list of skill names, proposed by readers of software engineering
job postings, into one skill list.

Each input line is: index | name | postings that named it | group the reader gave.
Put names that mean the same skill together (spellings, abbreviations, version numbers,
"React" and "React.js", "Postgres" and "PostgreSQL", "CI/CD" and "Continuous integration").
Do not merge different skills because they are related ("React" and "Next.js" stay apart;
"AWS" and "AWS Lambda" stay apart). Give each merged skill the name engineers usually
write, and one group: {", ".join(GROUPS)}.

List only the skills that merge two or more indices; an index you leave out stays a skill
of its own, under its own name and group. No index appears in more than one skill. Answer
with JSON only, no other text:
{{"skills": [{{"name": "PostgreSQL", "group": "data", "members": [3, 17, 40]}}, ...]}}"""


# --- the sample -----------------------------------------------------------------------


def pick(conn, per_city: int = PER_CITY, seed: int = SEED) -> tuple[list[dict], dict]:
    """`per_city` unread postings per city, no posting twice; and how many each city had."""
    picked: list[dict] = []
    seen: set[int] = set()
    available: dict[str, int] = {}
    for city in CITIES:
        pool = [p for p in sample.unread(conn, TRACK, city) if p["job_id"] not in seen]
        available[city] = len(pool)
        for p in sample.spread(pool, per_city, seed):
            picked.append({**p, "city": city})
            seen.add(p["job_id"])
    return picked, available


def posting_input(p: dict) -> str:
    return extraction_input(p["title"], (p["text"] or "")[:MAX_POSTING_CHARS])


# --- the model calls ------------------------------------------------------------------


class Spend:
    """What the calls so far cost, in euros; thread-safe; refuses new calls past the cap."""

    def __init__(self, cap: float = MAX_EUR):
        self.cap = cap
        self.eur = 0.0
        self.calls = 0
        self._lock = threading.Lock()

    def may_call(self) -> bool:
        with self._lock:
            return self.eur < self.cap

    def add(self, model: str, usage) -> None:
        i, o, cr, cw = MODEL_PRICES_USD_PER_MTOK[model]
        usd = (
            (getattr(usage, "input_tokens", 0) or 0) * i
            + (getattr(usage, "output_tokens", 0) or 0) * o
            + (getattr(usage, "cache_read_input_tokens", 0) or 0) * cr
            + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * cw
        ) / 1_000_000
        with self._lock:
            self.eur += usd * EUR_PER_USD
            self.calls += 1


def call(
    client, spend: Spend, model: str, system: str, user: str, max_tokens: int
) -> tuple[str, bool]:
    """The answer's text, and whether it was cut off at `max_tokens`."""
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
    )
    spend.add(model, response.usage)
    text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
    return text, getattr(response, "stop_reason", None) == "max_tokens"


def parse_json(text: str) -> dict:
    """The JSON object in a model's answer, tolerating a code fence around it."""
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise ValueError("no JSON object in the answer")
    return json.loads(m.group(0))


def proposals(text: str) -> list[tuple[str, str]]:
    """(name, group) pairs from a labeller's answer; unknown groups become "other"."""
    out = []
    for s in parse_json(text).get("skills", []):
        raw = s.get("name") if isinstance(s, dict) else None
        name = str(raw).strip() if raw is not None else ""
        if name:
            group = str(s.get("group", "")).strip().lower()
            out.append((name, group if group in GROUPS else "other"))
    return out


def label_all(client, postings: list[dict], spend: Spend) -> tuple[dict, list[str]]:
    """{(job_id, labeller): [(name, group)]} and the problems met, one line each."""
    labels: dict[tuple[int, str], list[tuple[str, str]]] = {}
    problems: list[str] = []

    def one(p, who):
        if not spend.may_call():
            return (p["job_id"], who), None, "skipped: spending cap reached"
        try:
            text, cut = call(client, spend, LABELLERS[who], PROPOSE_SYSTEM, posting_input(p), 4096)
            if cut:
                return (p["job_id"], who), None, "answer cut off at the length limit"
            return (p["job_id"], who), proposals(text), None
        except Exception as e:  # one bad answer must not lose the other 119
            return (p["job_id"], who), None, f"{type(e).__name__}: {e}"[:200]

    with ThreadPoolExecutor(WORKERS) as pool:
        futures = [pool.submit(one, p, who) for p in postings for who in LABELLERS]
        for f in futures:
            key, got, problem = f.result()
            if got is None:
                problems.append(f"job {key[0]}, labeller {key[1]}: {problem}")
            else:
                labels[key] = got
    return labels, problems


# --- merging the proposals ------------------------------------------------------------


def key(name: str) -> str:
    """The spelling-blind form of a name: lower case, only letters, digits, + and #."""
    return re.sub(r"[^a-z0-9+#]", "", name.lower())


def tally(labels: dict, postings: list[dict]) -> list[dict]:
    """One entry per spelling-blind name: its spellings, groups given, and who named it where."""
    city_of = {p["job_id"]: p["city"] for p in postings}
    by_key: dict[str, dict] = {}
    for (job_id, who), pairs in labels.items():
        for name, group in pairs:
            k = key(name)
            if not k:
                continue
            e = by_key.setdefault(
                k, {"names": defaultdict(int), "groups": defaultdict(int), "jobs": {}}
            )
            e["names"][name] += 1
            e["groups"][group] += 1
            e["jobs"].setdefault(job_id, {"city": city_of.get(job_id), "by": set()})["by"].add(who)
    terms = []
    for k, e in by_key.items():
        terms.append(
            {
                "key": k,
                # The commonest spelling; on a tie, one with capitals ("Python", not "python").
                "name": max(e["names"], key=lambda n: (e["names"][n], n != n.lower(), n)),
                "names": sorted(e["names"]),
                "group": max(e["groups"], key=lambda g: (e["groups"][g], g)),
                "jobs": e["jobs"],
            }
        )
    terms.sort(key=lambda t: (-len(t["jobs"]), t["key"]))
    return terms


def cluster_input(terms: list[dict]) -> str:
    return "\n".join(
        f"{i} | {t['name']} | {len(t['jobs'])} | {t['group']}" for i, t in enumerate(terms)
    )


# One complete merged skill in the answer: an object holding a "members" list, no nesting.
_CLUSTER_OBJ = re.compile(r'\{[^{}]*"members"\s*:\s*\[[^\]]*\][^{}]*\}')


def merge_answer(text: str, cut: bool) -> tuple[dict, str]:
    """The merge call's answer and the note the report gives it.

    An answer cut off at the length limit is not thrown away (HIR-1186): every merged
    skill written out in full before the cut is kept, and the terms after it stay apart."""
    if not cut:
        return parse_json(text), "done"
    kept = []
    for m in _CLUSTER_OBJ.finditer(text):
        try:
            kept.append(json.loads(m.group(0)))
        except json.JSONDecodeError:
            continue
    return (
        {"skills": kept},
        f"answer cut off at the length limit; the {len(kept)} merges written before the cut "
        "kept, the rest merged by letters only",
    )


def clusters(answer: dict | None, terms: list[dict]) -> list[dict]:
    """Merged skills: the model's clusters where it gave valid ones, every other term alone.

    An index the model left out, repeated or made up never loses or doubles a term."""
    out, used = [], set()
    given = answer.get("skills") if isinstance(answer, dict) else None
    for c in given if isinstance(given, list) else []:
        if not isinstance(c, dict):
            continue
        raw = c.get("members")
        members = [
            m
            for m in (raw if isinstance(raw, list) else [])
            if isinstance(m, int) and not isinstance(m, bool) and 0 <= m < len(terms)
        ]
        members = [m for m in dict.fromkeys(members) if m not in used]
        if not members:
            continue
        used.update(members)
        group = str(c.get("group", "")).lower()
        out.append(
            {
                "name": str(c.get("name") or terms[members[0]]["name"]).strip(),
                "group": group if group in GROUPS else terms[members[0]]["group"],
                "members": members,
            }
        )
    for i, t in enumerate(terms):
        if i not in used:
            out.append({"name": t["name"], "group": t["group"], "members": [i]})
    return out


def draft(merged: list[dict], terms: list[dict], tax: Taxonomy) -> list[dict]:
    """Each merged skill with its postings per city, agreement and match on today's list."""
    rows = []
    for c in merged:
        jobs: dict[int, dict] = {}
        spellings: set[str] = set()
        for m in c["members"]:
            spellings.update(terms[m]["names"])
            for job_id, j in terms[m]["jobs"].items():
                jobs.setdefault(job_id, {"city": j["city"], "by": set()})["by"] |= j["by"]
        matches = sorted({sid for s in [c["name"], *spellings] if (sid := tax.resolve(s))})
        rows.append(
            {
                "name": c["name"],
                "group": c["group"],
                "postings": len(jobs),
                "by_city": {city: sum(j["city"] == city for j in jobs.values()) for city in CITIES},
                "both": sum(len(j["by"]) == len(LABELLERS) for j in jobs.values()),
                "spellings": sorted(spellings - {c["name"]}),
                "existing": matches,
            }
        )
    rows.sort(key=lambda r: (GROUPS.index(r["group"]), -r["postings"], r["name"].lower()))
    return rows


# --- the report -----------------------------------------------------------------------


def report(
    postings: list[dict],
    available: dict,
    rows: list[dict],
    problems: list[str],
    spend: Spend,
    tax: Taxonomy,
    cluster_note: str,
) -> list[str]:
    listed = [r for r in rows if r["postings"] >= MIN_POSTINGS_LISTED]
    rare = [r for r in rows if r["postings"] < MIN_POSTINGS_LISTED]
    on_list = [r for r in rows if r["existing"]]
    matched_ids = {sid for r in rows for sid in r["existing"]}
    per_city = {c: sum(p["city"] == c for p in postings) for c in CITIES}
    lines = [
        "== Draft skill list for software engineer (HIR-397, phase 2) ==",
        "",
        "Sample: "
        + "; ".join(f"{c} {per_city[c]} of {available.get(c, 0)} unread" for c in CITIES)
        + f"; {len({p['company'] for p in postings})} employers; seed {SEED}.",
        f"Labellers: A {LABELLERS['A']}, B {LABELLERS['B']} (the extractor is "
        f"{EXTRACTOR_MODEL}). Spellings merged by {CLUSTER_MODEL}: {cluster_note}.",
        f"Model calls: {spend.calls}, about EUR {spend.eur:.2f}.",
    ]
    if problems:
        lines.append(f"Problems ({len(problems)}): " + "; ".join(problems[:10]))
    lines += [
        "",
        f"{len(rows)} skills proposed; {len(listed)} named by {MIN_POSTINGS_LISTED}+ postings "
        f"(listed below), {len(rare)} by one posting only (names at the end).",
        f"Overlap with today's list: {len(on_list)} of the {len(rows)} match a skill on it "
        f"({len(matched_ids)} of its {len(tax.skills)} skills); "
        f"{len([r for r in listed if r['existing']])} of the {len(listed)} listed do.",
        "",
        "Columns: postings (Berlin/New York) | of those, named by both labellers | "
        "skill | on today's list as | other spellings",
    ]
    for group in GROUPS:
        in_group = [r for r in listed if r["group"] == group]
        if not in_group:
            continue
        lines += ["", f"-- {group} ({len(in_group)}) --"]
        for r in in_group:
            b = r["by_city"]
            existing = ", ".join(r["existing"]) or "NEW"
            other = ", ".join(r["spellings"][:4]) + (" ..." if len(r["spellings"]) > 4 else "")
            lines.append(
                f"{r['postings']:>3} ({b[CITIES[0]]}/{b[CITIES[1]]}) | {r['both']:>2} | "
                f"{r['name']} | {existing} | {other}"
            )
    if rare:
        names = [r["name"] for r in sorted(rare, key=lambda r: r["name"].lower())]
        lines += ["", f"-- named by one posting only ({len(rare)}) --"]
        lines += textwrap.wrap(
            ", ".join(names), RARE_LINE_CHARS, break_long_words=False, break_on_hyphens=False
        )
    return lines


def main(argv: list[str] | None = None, client=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; does nothing (the dry run already labelled)",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("--apply: nothing to do; the labels were drawn in the dry run. Nothing written.")
        return 0
    for model in [*LABELLERS.values(), CLUSTER_MODEL]:
        if model not in MODEL_PRICES_USD_PER_MTOK:
            raise SystemExit(f"no price for {model}; add it to app/reread_cost.py first")
    if EXTRACTOR_MODEL in LABELLERS.values():
        raise SystemExit(f"a labeller is the extractor's model ({EXTRACTOR_MODEL}); see HIR-70")

    conn = db.connect_readonly(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    try:
        postings, available = pick(conn)
    finally:
        conn.close()
    if not postings:
        print("no unread software engineer postings in Berlin or New York; nothing to label")
        return 0

    if client is None:
        import anthropic  # here, so the tests never need a key

        client = anthropic.Anthropic()
    spend = Spend()
    labels, problems = label_all(client, postings, spend)
    terms = tally(labels, postings)

    answer, note = None, "not run"
    if terms and spend.may_call():
        try:
            text, cut = call(
                client,
                spend,
                CLUSTER_MODEL,
                CLUSTER_SYSTEM,
                cluster_input(terms),
                CLUSTER_MAX_TOKENS,
            )
            answer, note = merge_answer(text, cut)
        except Exception as e:
            note = f"failed ({type(e).__name__}), spellings merged by letters only"
    elif terms:
        note = "skipped, spending cap reached; spellings merged by letters only"

    tax = Taxonomy.load()
    rows = draft(clusters(answer, terms), terms, tax)
    for line in report(postings, available, rows, problems, spend, tax, note):
        print(line)
    print()
    print("read only: nothing in the database was changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
