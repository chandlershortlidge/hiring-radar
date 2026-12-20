"""One-off (HIR-1083): move the first date of five folded jobs back to their earliest link.

The fold of 17 Dec 2026 (`merge_groups_hir1001.py`, applied live at 12:34Z) dated each kept
job's own link one second before the copy's link, so that link stays first, but left the job's
own first date where it was. The job then starts one second after its earliest link, which
breaks the stored-data rule that a job's seen window covers every link
(app/invariants.py "seen-covers-sightings"). 3989 is the one the ticket is sure of; 4421, 4426,
1386 and 1220 depend on which link was older. The script was fixed in the same change.

Does: for each of the five jobs, when its earliest link is dated before the job, set the job's
first_seen to that link's date. Prints, for every job, what it found.

Skips a job, with the reason, when it is missing, is a retired copy, has no link, already
starts at or before its earliest link, or starts more than a minute after it: this repair is
for the one-second gap the fold left, and a larger one has another cause to look into first.

Does NOT remove a job, raise a date, touch a link, a place or a skill, change any other job, or
call a model. Safe to run twice: the second run reports every job as already right.

Undo: the dry run prints each job's date before and after; `UPDATE job SET first_seen =
'<before>' WHERE id = <id>` puts one back.

    uv run python scripts/fix_first_seen_hir1083.py            # dry run
    uv run python scripts/fix_first_seen_hir1083.py --apply
"""

import argparse
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402

_STAMP = "%Y-%m-%dT%H:%M:%SZ"
JOBS = (3989, 4421, 4426, 1386, 1220)  # the jobs the HIR-1001 fold kept
MAX_GAP_SECONDS = 60


def _gap(earlier: str, later: str) -> float:
    return (datetime.strptime(later, _STAMP) - datetime.strptime(earlier, _STAMP)).total_seconds()


def fix_one(conn: sqlite3.Connection, job_id: int) -> tuple[bool, str]:
    """(changed, line) for one job. Writes but never commits."""
    row = conn.execute(
        "SELECT first_seen, duplicate_of FROM job WHERE id = ?", (job_id,)
    ).fetchone()
    if row is None:
        return False, f"job {job_id}: skipped, not found"
    if row["duplicate_of"] is not None:
        return False, f"job {job_id}: skipped, it is a retired copy of job {row['duplicate_of']}"
    link = conn.execute(
        "SELECT min(first_seen) FROM job_source WHERE job_id = ?", (job_id,)
    ).fetchone()[0]
    found = f"job {job_id}: first seen {row['first_seen']}, earliest link {link}"
    if link is None:
        return False, f"{found}; skipped, it has no link"
    if link >= row["first_seen"]:
        return False, f"{found}; already right"
    if (gap := _gap(link, row["first_seen"])) > MAX_GAP_SECONDS:
        return False, f"{found}; skipped, {gap:.0f} seconds apart is not the fold's one second"
    conn.execute("UPDATE job SET first_seen = ? WHERE id = ?", (link, job_id))
    return True, f"{found}; first seen {row['first_seen']} -> {link}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    changed = 0
    for job_id in JOBS:
        did, line = fix_one(conn, job_id)
        changed += did
        print(line)
    if args.apply:
        conn.commit()
        print(f"\napplied: {changed} of {len(JOBS)} jobs' first dates moved back")
    else:
        conn.rollback()
        print(
            f"\ndry run: {changed} of {len(JOBS)} jobs' first dates would move back, nothing written"
        )
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
