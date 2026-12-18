"""One-off (HIR-1072): put job 2631 (SVA, "System Engineer – Data Science") back under Hamburg.

The job was listed under no place after 17 Dec 2026. The HIR-700 cleanup of 8 Dec took
Hamburg off as a town the posting never names: its stored location, "Hamburg • über
Trabajo.org", is Google for Jobs' copy of a Trabajo listing, whose link names no town. The
HIR-1000 repair of 17 Dec then rightly took off Remote (EU), its last place.

The job also has a StudySmarter link, ".../companies/sva-system-vertrieb-alexander-gmbh/
hamburg/system-engineer-data-science-m-w-d-51170185/". By HIR-700's own rule a city named in
the listing's own link counts as the posting naming it (`geo.listing_link_text`; the
docstring's example is the same board under its new name, talents.vaia.com). That board is
not one of those whose link carries a search's town (learn4good, arbeitnow, XING, Jooble,
JobLeads outside the US). So Hamburg is right under the recorded rules, and the 8 Dec run
did not have, or did not read, this link.

The evidence is the link, not the stored location: the job is changed only when one of its
links names Hamburg as the listing's own (`geo.unnamed_cities` finds Hamburg named with that
link alone). A job that is missing, is a retired copy, has no such link, or is already under
Hamburg is skipped with the reason.

Does, in one transaction: sets `job.city` to Hamburg when it is empty (the trigger of
migration 022 adds the `job_place` row), or else adds the `job_place` row. The row in the
removed-places table that records the 8 Dec removal is left as it is: it is the history,
and with Hamburg back it changes nothing (ingest only skips adding a removed place).

Does NOT remove a job or a place, touch any other job, its skills or sightings, put Remote
(EU) back, or call a model. Safe to run twice.

Undo: delete the job's Hamburg row from `job_place` and set `job.city` back to empty. The dry
run lists the change.

    uv run python scripts/fix_places_hir1072.py            # dry run
    uv run python scripts/fix_places_hir1072.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402

JOB = 2631
PLACE = "Hamburg"


def _places(conn, job_id: int, table: str = "job_place") -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            f"SELECT place FROM {table} WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]


def plan(conn) -> tuple[bool, list[str]]:
    """(whether to add the place, the found and skipped lines)."""
    r = conn.execute(
        "SELECT company, title, location_raw, city, duplicate_of FROM job WHERE id = ?", (JOB,)
    ).fetchone()
    if r is None:
        return False, [f"job {JOB}: skipped, not found"]
    links = conn.execute(
        "SELECT source, url, first_seen FROM job_source WHERE job_id = ? ORDER BY id", (JOB,)
    ).fetchall()
    lines = [
        f"found: job {JOB} {r['company']!r} — {r['title']!r}: location {r['location_raw']!r}, "
        f"city {r['city']!r}, places {_places(conn, JOB)}, "
        f"removed before {_places(conn, JOB, 'job_place_removed')}"
    ]
    naming = []
    for s in links:
        names = not geo.unnamed_cities([PLACE], None, None, [s["url"]])
        lines.append(
            f"found: job {JOB} link {s['source']} {s['url']} (first seen {s['first_seen']}): "
            f"{'names' if names else 'does not name'} {PLACE}"
        )
        if names:
            naming.append(s["url"])
    if r["duplicate_of"] is not None:
        lines.append(f"job {JOB}: skipped, it is a retired copy of job {r['duplicate_of']}")
        return False, lines
    if PLACE in _places(conn, JOB):
        lines.append(f"job {JOB}: already under {PLACE!r}")
        return False, lines
    if not naming:
        lines.append(f"job {JOB}: skipped, none of its links names {PLACE}")
        return False, lines
    lines.append(f"job {JOB}: {PLACE!r} named by its link {naming[0]}")
    return True, lines


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the change; commit only when asked (the dry run rolls back)."""
    add, lines = plan(conn)
    try:
        if add:
            city = conn.execute("SELECT city FROM job WHERE id = ?", (JOB,)).fetchone()[0]
            if city:
                conn.execute(
                    "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (JOB, PLACE)
                )
                lines.append(f"job {JOB}: added {PLACE!r} place; city {city!r} kept")
            else:
                conn.execute("UPDATE job SET city = ? WHERE id = ?", (PLACE, JOB))
                lines.append(f"job {JOB}: added {PLACE!r} place; city {city!r} -> {PLACE!r}")
        lines.append(f"{int(add)} places added")
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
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
