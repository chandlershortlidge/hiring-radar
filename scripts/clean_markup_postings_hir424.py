"""Turn the stored postings that are still web-page code into plain text, and have the model
read them again (HIR-424). Run it through the repair workflow (.github/workflows/repair.yml).

Why: before HIR-420 some postings were stored as markup (tags, inline styles), sometimes with
the tags entity-escaped (`&lt;p&gt;`). The job page now shows them as text, but the stored
copy still holds the code: search (`job_fts`, kept in step by triggers) and the duplicate
check read it, and the model's skills, seniority, German and degree answers were read off it.

Does: find every job whose stored text `looks_like_markup`, print the count and, per source
and site, the job ids (the same grouping as `python -m app markup-postings`), what kind of
markup each holds (tags written out, or escaped), where job 1679 came from, and what reading
them again costs. With --apply it replaces each stored text with `clean_posting_text` of it,
which is exactly what the job page already shows, and clears the extraction stamp of each
job that is not a retired copy and not a legacy import, so the next hourly read reads it
again. It then counts again; the line "still web-page code: 0" is the check.

Does NOT: delete or merge a job, call a model itself, touch a posting that is not markup, or
change a job's plain facts (pay, work mode, summary; their reader already cleans the text).
A retired copy (folded into another job) gets clean text but is not read again: nothing of
it is shown. A legacy import keeps its stamp: it is never read.

Refuses --apply when reading them again would cost more than MAX_EUR, which is Chandler's
limit for a one-off spend (AGENTS.md "What Chandler is asked", item 5).

Safe to run twice: the second run finds nothing. Undo: the backup the workflow takes first.

    uv run python scripts/clean_markup_postings_hir424.py            # dry run
    uv run python scripts/clean_markup_postings_hir424.py --apply
"""

import argparse
import os
import sqlite3
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.html_text import _TAG, MIN_TAGS, clean_posting_text, looks_like_markup  # noqa: E402
from app.reread_cost import cost_of_reading  # noqa: E402

MAX_EUR = 10.0
NAMED_JOB = 1679  # the job HIR-420 was reported on; its source confirms the cause


def kind(text: str) -> str:
    """'tags' when the markup is written out, 'escaped tags' when it only shows once
    unescaped (the cause HIR-420 named)."""
    return "tags" if len(_TAG.findall(text)) >= MIN_TAGS else "escaped tags"


def first_source(conn: sqlite3.Connection, job_id: int) -> str:
    r = conn.execute(
        "SELECT source, url FROM job_source WHERE job_id = ? ORDER BY first_seen, id LIMIT 1",
        (job_id,),
    ).fetchone()
    if r is None:
        return "(no source)"
    host = urllib.parse.urlsplit(r["url"] or "").hostname
    return " ".join(x for x in (r["source"], host) if x)


def affected(conn: sqlite3.Connection) -> list[dict]:
    """Every stored job whose text is markup, oldest first. Reads only."""
    return [
        dict(r)
        for r in conn.execute(
            "SELECT id, company, title, description_text, extracted_version, duplicate_of"
            " FROM job ORDER BY id"
        )
        if looks_like_markup(r["description_text"] or "")
    ]


def rereads(jobs: list[dict]) -> list[dict]:
    """The ones the model reads again: not a retired copy, not a legacy import."""
    return [j for j in jobs if j["duplicate_of"] is None and j["extracted_version"] != "legacy"]


def clean(conn: sqlite3.Connection, jobs: list[dict]) -> int:
    """Store the plain text of each job, and un-stamp the ones to read again. One
    transaction; a row whose text changed since it was read is left alone. Returns the
    number of jobs changed."""
    again = {j["id"] for j in rereads(jobs)}
    changed = 0
    with conn:
        for j in jobs:
            old = j["description_text"]
            new = clean_posting_text(old)
            if j["id"] in again:
                sql = (
                    "UPDATE job SET description_text = ?, extracted_version = NULL,"
                    " blank_extractions = 0 WHERE id = ? AND description_text = ?"
                )
            else:
                sql = "UPDATE job SET description_text = ? WHERE id = ? AND description_text = ?"
            changed += conn.execute(sql, (new, j["id"], old)).rowcount
    return changed


def report(conn: sqlite3.Connection, jobs: list[dict]) -> list[str]:
    lines = [f"stored postings that are web-page code: {len(jobs)}"]
    by_source: dict[str, list[dict]] = {}
    for j in jobs:
        by_source.setdefault(first_source(conn, j["id"]), []).append(j)
    for name, group in sorted(by_source.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        escaped = sum(kind(j["description_text"]) == "escaped tags" for j in group)
        lines.append(
            f"  {name:<44}{len(group):>5}  ({escaped} with escaped tags)   job ids: "
            + ", ".join(str(j["id"]) for j in group)
        )
    named = conn.execute("SELECT description_text FROM job WHERE id = ?", (NAMED_JOB,)).fetchone()
    if named is None:
        lines.append(f"job {NAMED_JOB}: not in this database")
    else:
        srcs = conn.execute(
            "SELECT source, url FROM job_source WHERE job_id = ? ORDER BY first_seen, id",
            (NAMED_JOB,),
        ).fetchall()
        text = named["description_text"] or ""
        what = kind(text) if looks_like_markup(text) else "plain text now"
        lines.append(
            f"job {NAMED_JOB}: {what}; sources: "
            + ("; ".join(f"{s['source']} {s['url'] or ''}".strip() for s in srcs) or "none")
        )
        lines.append(f"  stored text starts: {text[:160]!r}")
    again = rereads(jobs)
    cost = cost_of_reading(conn, len(again))
    lines.append(
        f"to be read again by the model: {len(again)} "
        f"(left out: {len(jobs) - len(again)} retired copies or legacy imports); "
        f"about €{cost.eur_total:.2f} at €{cost.eur_per_reading:.4f} a reading"
        + ("" if cost.measured else " (estimate: too few logged readings to average)")
    )
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="store the plain text and re-read")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    jobs = affected(conn)
    for line in report(conn, jobs):
        print(line)
    if not args.apply:
        print("[dry run] nothing changed; add --apply to store the plain text")
        return 0
    eur = cost_of_reading(conn, len(rereads(jobs))).eur_total
    if eur > MAX_EUR:
        print(f"STOPPED: reading them again costs about €{eur:.2f}, over the €{MAX_EUR:.0f} limit")
        return 1
    print(f"cleaned: {clean(conn, jobs)} job(s); they are read again on the next hourly read")
    print(f"still web-page code: {len(affected(conn))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
