"""One-off: report the stored jobs read with no skills, and job 1823's stored text (HIR-456).

Job 1823, Energy Jobline's "Senior MLOps / LLMOps Engineer (all genders)" in Berlin, was
read with no required and no nice-to-have skills (only German, marked required), so it
has no fit score. Two runs could not see what text is stored for it: neither could reach
the database. The repair workflow (.github/workflows/repair.yml) can, and posts this
script's dry run on the ticket, so the ticket gets the three checks it asks for first:

  1. job 1823: its source, link, stored text length and the first TEXT_SHOWN characters;
  2. every read, non-legacy job with no skill mention, counted by job site (the host of
     its first sighting's link, else the source name), split by text length: under
     MIN_TEXT_CHARS (the chart's line for a fragment), under full_text.THIN_CHARS (a
     board's short summary), and longer;
  3. how many of them are under MIN_TEXT_CHARS, so the ticket can tell whether one length
     rule would catch them all.

With `--apply` it puts job 1823 back in the reading queue (clears its extractor stamp),
only when its stored text is at least MIN_TEXT_CHARS long: the next poll or catch-up reads
it again, one model call. A shorter text is left as it is, since reading it again would
find nothing. `blank_extractions` is not touched, so a blank re-read counts as the first
and cannot drop the job.

Does NOT delete, merge or edit any job, its text, or any other job's reading.

    uv run python scripts/no_skill_jobs_hir456.py            # dry run: the report
    uv run python scripts/no_skill_jobs_hir456.py --apply    # also re-queue job 1823
"""

import argparse
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.full_text import THIN_CHARS  # noqa: E402
from app.queries import LEGACY_VERSION, MIN_TEXT_CHARS  # noqa: E402

JOB_ID = 1823
TEXT_SHOWN = 1500
BANDS = (f"<{MIN_TEXT_CHARS}", f"{MIN_TEXT_CHARS}-{THIN_CHARS - 1}", f">={THIN_CHARS}")
EXAMPLES = 5  # job ids shown per site

NO_SKILL_SQL = """
SELECT j.id, length(j.description_text) AS chars,
       (SELECT s.url FROM job_source s WHERE s.job_id = j.id ORDER BY s.first_seen, s.id LIMIT 1) AS url,
       (SELECT s.source FROM job_source s WHERE s.job_id = j.id ORDER BY s.first_seen, s.id LIMIT 1) AS source
FROM job j
WHERE j.extracted_version IS NOT NULL AND j.extracted_version != ?
  AND NOT EXISTS (SELECT 1 FROM skill_mention m WHERE m.job_id = j.id)
ORDER BY j.id
"""


def site(url: str | None, source: str | None) -> str:
    """The job site a sighting came from: its link's host without "www.", else the source."""
    host = urlparse(url or "").hostname or ""
    host = host.removeprefix("www.")
    return host or source or "(no source)"


def band(chars: int) -> str:
    if chars < MIN_TEXT_CHARS:
        return BANDS[0]
    return BANDS[1] if chars < THIN_CHARS else BANDS[2]


def job_report(conn: sqlite3.Connection, job_id: int = JOB_ID) -> dict | None:
    """What is stored for one job: title, company, reading, sightings and text."""
    row = conn.execute(
        "SELECT id, company, title, extracted_version, german, seniority, description_text,"
        " (SELECT count(*) FROM skill_mention m WHERE m.job_id = job.id) AS skills"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()
    if row is None:
        return None
    sources = [
        dict(s)
        for s in conn.execute(
            "SELECT source, url, first_seen FROM job_source WHERE job_id = ? ORDER BY first_seen, id",
            (job_id,),
        )
    ]
    return {**dict(row), "chars": len(row["description_text"] or ""), "sources": sources}


def no_skill_counts(conn: sqlite3.Connection) -> dict:
    """Read, non-legacy jobs with no skill mention: per site, per length band, with examples."""
    by_site: dict[str, Counter] = defaultdict(Counter)
    examples: dict[str, list[int]] = defaultdict(list)
    for r in conn.execute(NO_SKILL_SQL, (LEGACY_VERSION,)):
        name = site(r["url"], r["source"])
        by_site[name][band(r["chars"] or 0)] += 1
        if len(examples[name]) < EXAMPLES:
            examples[name].append(r["id"])
    total = Counter()
    for counts in by_site.values():
        total.update(counts)
    return {"by_site": by_site, "examples": examples, "total": total}


def requeue(conn: sqlite3.Connection, job_id: int = JOB_ID, commit: bool = True) -> str:
    """Clear the job's extractor stamp when its text is long enough to read; says what it did."""
    job = job_report(conn, job_id)
    if job is None:
        return f"job {job_id} is not stored: nothing to do"
    if job["extracted_version"] in (None, LEGACY_VERSION):
        return f"job {job_id} is {'unread' if job['extracted_version'] is None else 'legacy'}: left as it is"
    if job["chars"] < MIN_TEXT_CHARS:
        return (
            f"job {job_id} has {job['chars']} characters, under {MIN_TEXT_CHARS}: a fragment, "
            "left as it is (reading it again would find nothing)"
        )
    conn.execute("UPDATE job SET extracted_version = NULL WHERE id = ?", (job_id,))
    conn.commit() if commit else conn.rollback()
    return f"job {job_id} ({job['chars']} characters) is back in the reading queue"


def print_report(conn: sqlite3.Connection) -> None:
    job = job_report(conn)
    print(f"== 1. Job {JOB_ID} ==")
    if job is None:
        print("not stored")
    else:
        print(f"{job['company']!r} - {job['title']!r}")
        print(
            f"reading: {job['extracted_version']}; skills: {job['skills']}; "
            f"german: {job['german']}; seniority: {job['seniority']}"
        )
        for s in job["sources"]:
            print(f"seen on {s['source']} {s['first_seen']}: {s['url']}")
        print(f"stored text: {job['chars']} characters; the first {TEXT_SHOWN}:")
        print("-----")
        print((job["description_text"] or "")[:TEXT_SHOWN])
        print("-----")

    counts = no_skill_counts(conn)
    total = counts["total"]
    print()
    print("== 2. Read jobs with no skills, by job site and stored text length ==")
    print(f"{'site':<32} {'total':>5} " + " ".join(f"{b:>10}" for b in BANDS) + "  examples")
    rows = sorted(counts["by_site"].items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
    for name, c in rows:
        ids = ", ".join(map(str, counts["examples"][name]))
        print(
            f"{name[:32]:<32} {sum(c.values()):>5} "
            + " ".join(f"{c[b]:>10}" for b in BANDS)
            + f"  {ids}"
        )
    print(f"{'all':<32} {sum(total.values()):>5} " + " ".join(f"{total[b]:>10}" for b in BANDS))
    print()
    print("== 3. Under the fragment line ==")
    print(
        f"{total[BANDS[0]]} of {sum(total.values())} no-skill jobs have under {MIN_TEXT_CHARS} "
        f"characters; {total[BANDS[1]]} have a short text under {THIN_CHARS}; "
        f"{total[BANDS[2]]} have {THIN_CHARS} or more."
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--apply", action="store_true", help=f"re-queue job {JOB_ID} (default: report only)"
    )
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    print_report(conn)
    print()
    if args.apply:
        print(requeue(conn))
    else:
        print(f"dry run: job {JOB_ID} not re-queued")


if __name__ == "__main__":
    main()
