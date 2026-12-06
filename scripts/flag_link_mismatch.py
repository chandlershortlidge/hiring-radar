"""One-off: find the stored jobs whose link names a different job (HIR-527).

Job 1577, Turnblock.io's "Remote AI Engineer", links to a plastics process engineer job;
job 2639, NTT's "Junior Software & AI Engineer", to a security-staff job in Bonn. Ingest
now marks such a link as it stores it (`ingest.link_mismatch`, migration 032). This script
judges the links stored before that, with the same rule.

Does: for every job link not yet judged (`job_source.link_mismatch` NULL), compare the
words in the link's address with the stored job's title. Prints each open job with a
mismatched link: id, company, title, source, link, and whether that link arrived with the
job itself ("first") or with a later posting merged into it ("merged"), which tells the
two causes apart: a feed that pairs a posting's text with someone else's link, or two
different postings folded into one job. Ends with the count of open jobs. `--job` limits
the run to the named jobs. With `--apply` it writes the verdict (1 or 0) on every link it
judged, open or closed, so the next run finds nothing new.

Does NOT delete a job, change its link or text, hide it, or call a model. A link that was
already judged is never judged again.

Safe to run twice. To undo: `UPDATE job_source SET link_mismatch = NULL` on the rows it set.

    uv run python scripts/flag_link_mismatch.py                 # dry run: the list and the count
    uv run python scripts/flag_link_mismatch.py --job 1577 2639 # just these
    uv run python scripts/flag_link_mismatch.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, queries  # noqa: E402
from app.ingest import link_mismatch, now_iso  # noqa: E402

FIRST, MERGED = "first", "merged"


def judge(conn: sqlite3.Connection, now: str, job_ids: list[int] | None = None) -> list[dict]:
    """Every link not yet judged, with its verdict. Pure read. `open` is whether the job
    counts as open today (the dashboard's rule); `arrived` is FIRST or MERGED."""
    only = f" AND s.job_id IN ({','.join('?' * len(job_ids))})" if job_ids else ""
    open_sql, open_params = queries.open_clause(now)
    rows = conn.execute(
        f"SELECT s.id, s.job_id, s.source, s.url, j.company, j.title,"
        f" s.id = (SELECT min(f.id) FROM job_source f WHERE f.job_id = j.id) AS first,"
        f" {open_sql} AS open"
        f" FROM job_source s JOIN job j ON j.id = s.job_id"
        f" WHERE s.link_mismatch IS NULL{only} ORDER BY s.job_id, s.id",
        open_params + list(job_ids or []),
    ).fetchall()
    return [
        {
            "source_row": r["id"],
            "job_id": r["job_id"],
            "company": r["company"],
            "title": r["title"],
            "source": r["source"],
            "url": r["url"],
            "arrived": FIRST if r["first"] else MERGED,
            "open": bool(r["open"]),
            "mismatch": link_mismatch(r["url"], r["title"]),
        }
        for r in rows
    ]


def mark(conn: sqlite3.Connection, judged: list[dict], commit: bool = False) -> None:
    """Write each verdict, in one transaction; with commit=False, roll back."""
    try:
        conn.executemany(
            "UPDATE job_source SET link_mismatch = ? WHERE id = ? AND link_mismatch IS NULL",
            [(int(j["mismatch"]), j["source_row"]) for j in judged],
        )
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the verdicts (default: dry run)")
    ap.add_argument("--job", type=int, nargs="+", help="only these job ids")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    judged = judge(conn, now_iso(), args.job)
    bad = [j for j in judged if j["mismatch"] and j["open"]]
    for j in bad:
        print(
            f"job {j['job_id']} · {j['company']} — {j['title']} · {j['source']} ({j['arrived']}) · {j['url']}"
        )
    jobs = len({j["job_id"] for j in bad})
    closed = len({j["job_id"] for j in judged if j["mismatch"] and not j["open"]})
    print(
        f"{jobs} open job(s) with a link that names a different job ({len(bad)} link(s));"
        f" {closed} closed job(s) too; {len(judged)} link(s) judged."
    )
    mark(conn, judged, commit=args.apply)
    if args.apply:
        print(
            f"marked: {sum(j['mismatch'] for j in judged)} link(s) as mismatched, the rest as checked."
        )


if __name__ == "__main__":
    main()
