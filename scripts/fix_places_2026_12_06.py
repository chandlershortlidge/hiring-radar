"""One-off: take the wrong place off three jobs Chandler reported on 6 Dec 2026.

- 3372, Puffy "AI Agent Engineer, Internal Workflows": filed under Berlin; the posting
  says "Location: Dubai, UAE (On-site)".
- 3359, Memorang "Forward-Deployed AI Engineer": filed under Remote (EU); it is a senior
  Los Angeles / US listing (the aggregator's link says "remote--los-angeles").
- 3379, Reply "Graduate AI & Machine Learning Engineer": filed under Remote (EU); it is
  UK-based (it asks for a "2.1" degree, a UK grade).

`geo.places_of` now places the first and third like this for new postings (a posting's own
"Location:" line outside the EU, and a UK degree grade, outrank the stored location). The
second has almost no text to go on, so it is named here by hand.

Does: for each job, delete the wrong `job_place` row, record it in `job_place_removed` so a
later sighting does not add it back (HIR-589), and set `job.city` to the job's next place,
or empty. One transaction.

Does NOT delete a job, touch its skills, or call a model. A job left with no place is out of
every city and the remote view.

Undo, per job: `DELETE FROM job_place_removed WHERE job_id = <id> AND place = '<place>'`,
`INSERT INTO job_place (job_id, place) VALUES (<id>, '<place>')`, and set `job.city` back.

    uv run python scripts/fix_places_2026_12_06.py            # dry run
    uv run python scripts/fix_places_2026_12_06.py --apply
"""

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402

FIXES = [
    (3372, "Berlin", "text: Location: Dubai, UAE (On-site)"),
    (3359, geo.REMOTE_EU, "hand: senior Los Angeles / US listing (Chandler, 6 Dec)"),
    (3379, geo.REMOTE_EU, "text: UK degree grade (2.1); UK graduate role (Chandler, 6 Dec)"),
]


def _order(place: str) -> int:
    return list(geo.CITIES).index(place) if place in geo.CITIES else len(geo.CITIES)


def fix(conn, commit: bool = False, when: str | None = None) -> list[str]:
    when = when or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = []
    try:
        for job_id, place, why in FIXES:
            r = conn.execute(
                "SELECT company, title, city FROM job WHERE id = ?", (job_id,)
            ).fetchone()
            if r is None:
                lines.append(f"job {job_id}: not found, skipped")
                continue
            had = conn.execute(
                "SELECT 1 FROM job_place WHERE job_id = ? AND place = ?", (job_id, place)
            ).fetchone()
            others = sorted(
                {
                    x[0]
                    for x in conn.execute(
                        "SELECT place FROM job_place WHERE job_id = ? AND place != ?",
                        (job_id, place),
                    )
                },
                key=_order,
            )
            city_after = r["city"] if r["city"] != place else (others[0] if others else None)
            conn.execute("DELETE FROM job_place WHERE job_id = ? AND place = ?", (job_id, place))
            conn.execute("UPDATE job SET city = ? WHERE id = ?", (city_after, job_id))
            conn.execute(
                "INSERT OR REPLACE INTO job_place_removed (job_id, place, removed_at, reason)"
                " VALUES (?, ?, ?, ?)",
                (job_id, place, when, f"fix_places_2026_12_06: {why}"),
            )
            lines.append(
                f"job {job_id} {r['company']!r} — {r['title']!r}: "
                f"{'removed' if had else 'no'} {place!r} place; city {r['city']!r} -> {city_after!r}"
            )
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()
    return lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args()
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    for line in fix(conn, commit=args.apply):
        print(("" if args.apply else "[dry run] ") + line)


if __name__ == "__main__":
    main()
