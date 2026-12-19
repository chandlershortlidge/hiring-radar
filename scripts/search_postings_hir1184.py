"""Search the stored postings for leftover web-page code, the way the site's search does
(HIR-1184).

Why: HIR-424's clean-up of postings stored as web-page code ran on 19 Dec and its own recount
found none left, but that recount asks "does this text look like markup?". The ticket's check
is a different one: the site's posting search for "nbsp" (and "li ul strong nbsp") must find
no open job. An agent's session cannot reach the live database; the repair workflow
(.github/workflows/repair.yml) runs this there and posts the output on the ticket.

Does: for each term in TERMS, run the site's own full-text match (`queries.fts_query`, the
`job_fts` index) and print how many open jobs and how many jobs in all it finds, with the ids
of the open ones and of up to MAX_IDS of all.

Does NOT: write to the database, call a model, or open a link. The `--apply` switch is there
only because the repair workflow sends no script without one (scripts/repair_guard.py); with
--apply it prints one line and stops, so the workflow's trial on a copy reads nothing twice.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/search_postings_hir1184.py
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import fts_query, open_clause  # noqa: E402

TERMS = ("nbsp", "li ul strong nbsp")
MAX_IDS = 60


def matches(conn: sqlite3.Connection, term: str, now: str) -> tuple[list[int], list[int]]:
    """(open job ids, all job ids) whose posting the site's search finds for `term`."""
    found = "j.id IN (SELECT rowid FROM job_fts WHERE job_fts MATCH ?)"
    rule, params = open_clause(now)
    query = fts_query(term)
    every = [
        r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {found} ORDER BY j.id", [query])
    ]
    opened = [
        r[0]
        for r in conn.execute(
            f"SELECT j.id FROM job j WHERE {found} AND {rule} ORDER BY j.id", [query, *params]
        )
    ]
    return opened, every


def report(conn: sqlite3.Connection, now: str) -> list[str]:
    lines = []
    for term in TERMS:
        opened, every = matches(conn, term, now)
        shown = ", ".join(map(str, every[:MAX_IDS])) + (" …" if len(every) > MAX_IDS else "")
        lines.append(f"search {term!r}: {len(opened)} open job(s), {len(every)} in all")
        lines.append(f"  open: {', '.join(map(str, opened)) or 'none'}")
        lines.append(f"  all: {shown or 'none'}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="does nothing; see the docstring")
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only: nothing to apply; the dry run's output is the search")
        return 0
    conn = db.connect_readonly(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    for line in report(conn, now_iso()):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
