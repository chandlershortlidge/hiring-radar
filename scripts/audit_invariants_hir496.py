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

from app import db, invariants, scope  # noqa: E402
from app.sources import registry  # noqa: E402


def _constraint_counts(conn: sqlite3.Connection) -> list[str]:
    """Count rows (including retired copies) that would violate proposed constraints from docs/invariants.md."""
    known_places = list(scope.PLACE_STATE)
    manual_sources = list(registry.MANUAL_SOURCES)
    ts_glob = invariants._TS_GLOB
    job_ts_where = " OR ".join(
        f"{c} IS NULL OR {c} NOT GLOB '{ts_glob}'"
        for c in ("first_seen", "last_seen", "created_at")
    )
    src_ts_where = " OR ".join(
        f"{c} IS NULL OR {c} NOT GLOB '{ts_glob}'" for c in ("first_seen", "last_seen")
    )
    checks: list[tuple[str, str, tuple]] = [
        (
            "1 company (NULL or blank)",
            "SELECT count(*) FROM job WHERE company IS NULL OR trim(company) = ''",
            (),
        ),
        (
            "2 title (NULL or blank)",
            "SELECT count(*) FROM job WHERE title IS NULL OR trim(title) = ''",
            (),
        ),
        ("3 family (NULL)", "SELECT count(*) FROM job WHERE family IS NULL", ()),
        (
            "9 known-place (job_place outside PLACE_STATE)",
            f"SELECT count(*) FROM job_place WHERE place NOT IN ({','.join('?' * len(known_places))})",
            tuple(known_places),
        ),
        (
            "12 timestamp-shape job",
            f"SELECT count(*) FROM job WHERE {job_ts_where}",
            (),
        ),
        (
            "12 timestamp-shape job_source",
            f"SELECT count(*) FROM job_source WHERE {src_ts_where}",
            (),
        ),
        (
            "13 seen-order job (first_seen > last_seen)",
            "SELECT count(*) FROM job WHERE first_seen > last_seen",
            (),
        ),
        (
            "13 seen-order job_source (first_seen > last_seen)",
            "SELECT count(*) FROM job_source WHERE first_seen > last_seen",
            (),
        ),
        (
            "15 feed-id (non-manual NULL or blank source_job_id)",
            f"SELECT count(*) FROM job_source WHERE source NOT IN ({','.join('?' * len(manual_sources))})"
            " AND (source_job_id IS NULL OR trim(source_job_id) = '')",
            tuple(manual_sources),
        ),
        ("16 repost-count (< 0)", "SELECT count(*) FROM job WHERE repost_count < 0", ()),
        (
            "24 whole-answers (job half answer)",
            """SELECT count(*) FROM job WHERE
            (seniority IS NULL) != (seniority_basis IS NULL)
            OR (seniority_basis = 'stated' AND seniority_signal IS NULL)
            OR (german IS NULL) != (german_basis IS NULL)
            OR (german_basis = 'stated' AND german_signal IS NULL)
            OR (degree IS NULL) != (degree_requirement IS NULL)
            OR (degree IS NOT NULL AND degree_signal IS NULL)
            OR (degree IS NULL AND degree_or_equivalent = 1)
            OR (production IS NULL) != (production_basis IS NULL)
            OR (production IS NOT NULL AND production_signal IS NULL)""",
            (),
        ),
        (
            "25 version-stamps (extracted_version set, read_version NULL)",
            "SELECT count(*) FROM job WHERE extracted_version IS NOT NULL AND read_version IS NULL",
            (),
        ),
        (
            "29 proposal-resolved",
            "SELECT count(*) FROM proposed_skill WHERE (status = 'accepted') != (resolved_skill_id IS NOT NULL)",
            (),
        ),
        (
            "30 check-consistent",
            "SELECT count(*) FROM url_check WHERE verdict != 'found' AND (feed_had_it != 0 OR job_id IS NOT NULL)",
            (),
        ),
    ]
    lines = ["", "### Proposed constraint violation counts"]
    for label, sql, params in checks:
        n = conn.execute(sql, params).fetchone()[0]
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
