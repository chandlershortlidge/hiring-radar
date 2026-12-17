"""Report: the Almedia junior engineer's stored skills, and other postings that hire into
separate tracks (HIR-1012, for HIR-468).

HIR-468 teaches the reader that a posting hiring into separate tracks, where the candidate
picks one ("Junior Engineer (Typescript / Python / DevOps / AI / Data)"), stores each
track's skills as one "any one of" set. Its pull request needs two things only the live
database holds, and the repair workflow (.github/workflows/repair.yml) posts this script's
dry run on the ticket:

  1. for jobs 1884 and 75 (the same Almedia posting, stored twice): each stored skill, its
     requirement and its alternative group number (the "before");
  2. every stored posting whose title names two or more roles or stacks split by "/" (a
     gender marker such as "(m/w/d)" does not count) and whose text offers a choice of
     track (CHOICE_PHRASES), with id, title, company, open or closed by the dashboard's
     rule, and how many required skills it has.

Does NOT write anything: the database is opened read-only, so the engine itself refuses a
write. `--apply` exists only because the repair workflow requires the switch (its trial run
on a copy passes it); with or without it the script prints the same report and changes
nothing. No model call, no re-read.

    uv run python scripts/track_postings_hir1012.py
"""

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.queries import open_clause  # noqa: E402

JOB_IDS = (1884, 75)

# "(m/w/d)", "m/f/d", "w/m/x", "f/m/d/x": the gender marker on German titles, not two roles.
GENDER_MARKER = re.compile(r"\b[mwfdxi](?:\s*/\s*[mwfdxi]){1,3}\b", re.IGNORECASE)
# Something on each side of a slash, after gender markers are taken out.
TWO_ROLES = re.compile(r"\w[^/]*/\s*[^\s/)]")

# Wording that offers the candidate a choice of track. The ticket's five phrases, plus the
# same phrases with the obvious other nouns and numbers, and the German forms.
CHOICE_PHRASES = re.compile(
    r"choose one"
    r"|pick one"
    r"|one of (?:our|these|the following|the|two|three|four|five) (?:\w+ )?(?:tracks|teams|paths)"
    r"|(?:two|three|four|five|several|multiple|different) tracks"
    r"|eine[rs]? der folgenden",
    re.IGNORECASE,
)


def title_names_tracks(title: str | None) -> bool:
    """True when the title lists two or more roles or stacks split by "/"."""
    return bool(TWO_ROLES.search(GENDER_MARKER.sub(" ", title or "")))


def choice_phrase(text: str | None) -> str | None:
    """The first wording in the text that offers a choice of track, or None."""
    m = CHOICE_PHRASES.search(text or "")
    return m.group(0) if m else None


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def job_skills(conn: sqlite3.Connection, job_id: int) -> dict | None:
    """One job's title, company and stored skills (skill, requirement, group)."""
    job = conn.execute(
        "SELECT id, company, title, extracted_version, duplicate_of FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()
    if job is None:
        return None
    skills = [
        dict(r)
        for r in conn.execute(
            "SELECT skill_id, requirement, alternative_group FROM skill_mention WHERE job_id = ?"
            " ORDER BY requirement, alternative_group IS NULL, alternative_group, skill_id",
            (job_id,),
        )
    ]
    return {**dict(job), "skills": skills}


def track_postings(conn: sqlite3.Connection, now: str | None = None) -> list[dict]:
    """Stored postings with tracks in the title and a choice offered in the text."""
    oc, params = open_clause(now or _now())
    rows = conn.execute(
        f"SELECT j.id, j.title, j.company, j.description_text, j.duplicate_of, ({oc}) AS is_open,"
        " (SELECT count(*) FROM skill_mention m WHERE m.job_id = j.id"
        "  AND m.requirement = 'required') AS required"
        " FROM job j WHERE j.title LIKE '%/%' ORDER BY j.id",
        params,
    )
    found = []
    for r in rows:
        if not title_names_tracks(r["title"]):
            continue
        phrase = choice_phrase(r["description_text"])
        if phrase is None:
            continue
        found.append(
            {
                "id": r["id"],
                "title": r["title"],
                "company": r["company"],
                "open": bool(r["is_open"]),
                "duplicate_of": r["duplicate_of"],
                "required": r["required"],
                "phrase": phrase,
            }
        )
    return found


def print_report(conn: sqlite3.Connection, now: str | None = None) -> None:
    print("== 1. The Almedia junior engineer posting: skills stored today ==")
    for job_id in JOB_IDS:
        job = job_skills(conn, job_id)
        print()
        if job is None:
            print(f"job {job_id}: not stored")
            continue
        copy = f"; a retired copy of job {job['duplicate_of']}" if job["duplicate_of"] else ""
        print(
            f"job {job_id}: {job['company']!r} - {job['title']!r} "
            f"(reading {job['extracted_version']}{copy}); {len(job['skills'])} skills"
        )
        print(f"  {'skill':<32} {'requirement':<13} group")
        for s in job["skills"]:
            group = s["alternative_group"] if s["alternative_group"] is not None else "-"
            print(f"  {s['skill_id']:<32} {s['requirement']:<13} {group}")

    found = track_postings(conn, now)
    print()
    print("== 2. Postings with several tracks in the title and a choice offered in the text ==")
    print(f"{len(found)} found ({sum(f['open'] for f in found)} open)")
    print(f"{'id':>6}  {'open':<6} {'req':>3}  company - title  [wording found]")
    for f in found:
        state = "open" if f["open"] else "closed"
        copy = f" (copy of {f['duplicate_of']})" if f["duplicate_of"] else ""
        print(
            f"{f['id']:>6}  {state:<6} {f['required']:>3}  "
            f"{f['company']} - {f['title']}{copy}  [{f['phrase']}]"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; this script writes nothing either way",
    )
    ap.parse_args()
    conn = db.connect_readonly(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    print_report(conn)
    print()
    print("read only: nothing was changed")


if __name__ == "__main__":
    main()
