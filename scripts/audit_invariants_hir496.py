"""Run app.invariants read-only against a copy of the live database (HIR-496).

Does NOT write to the database, delete rows, call a model, or touch the network.
`--apply` is accepted only for `.github/workflows/repair.yml` and performs no writes.
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, invariants  # noqa: E402


def _constraint_counts(conn: sqlite3.Connection) -> list[str]:
    """Count rows that would violate proposed database constraints from docs/invariants.md."""
    checks = [
        (
            "1 company (NULL or blank)",
            "SELECT count(*) FROM job WHERE company IS NULL OR trim(company) = ''",
        ),
        (
            "2 title (NULL or blank)",
            "SELECT count(*) FROM job WHERE title IS NULL OR trim(title) = ''",
        ),
        ("3 family (NULL)", "SELECT count(*) FROM job WHERE family IS NULL"),
        (
            "13 seen-order job (first_seen > last_seen)",
            "SELECT count(*) FROM job WHERE first_seen > last_seen",
        ),
        (
            "13 seen-order job_source (first_seen > last_seen)",
            "SELECT count(*) FROM job_source WHERE first_seen > last_seen",
        ),
        (
            "15 feed-id (non-manual NULL source_job_id)",
            "SELECT count(*) FROM job_source WHERE source NOT IN ('url','paste','screenshot') AND source_job_id IS NULL",
        ),
        ("16 repost-count (< 0)", "SELECT count(*) FROM job WHERE repost_count < 0"),
        (
            "25 version-stamps (extracted_version set, read_version NULL)",
            "SELECT count(*) FROM job WHERE extracted_version IS NOT NULL AND read_version IS NULL",
        ),
        (
            "29 proposal-resolved",
            "SELECT count(*) FROM proposed_skill WHERE (status = 'accepted') != (resolved_skill_id IS NOT NULL)",
        ),
        (
            "30 check-consistent",
            "SELECT count(*) FROM url_check WHERE verdict != 'found' AND (feed_had_it != 0 OR job_id IS NOT NULL)",
        ),
    ]
    lines = ["", "### Proposed constraint violation counts"]
    for label, sql in checks:
        n = conn.execute(sql).fetchone()[0]
        lines.append(f"- {label}: {n}")
    return lines


def run_audit(path: str) -> list[str]:
    invariants.refuse_live(Path(path))
    conn = db.connect_readonly(path)
    try:
        results = invariants.run(conn)
        lines = [
            f"### Invariants audit (`app.invariants`) on {Path(path).name}",
            "",
            invariants.table(results),
        ]
        lines += _constraint_counts(conn)
    finally:
        conn.close()
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (read-only audit)",
    )
    args = ap.parse_args(argv)
    if args.apply:
        print("read-only audit; nothing modified")
        return 0
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing measured")
        return 2
    try:
        lines = run_audit(path)
    except sqlite3.OperationalError as e:
        print(f"could not read database at {path}: {e}")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
