"""One-off: give stored jobs the other cities their own text lists as places to work (HIR-652).

A posting filed under one city ("Berlin") whose text says "am Standort Berlin oder Frankfurt
am Main", "Standorte: Leipzig, Berlin, …, Hamburg und München", or starts with a line
"BERLIN, HAMBURG, COLOGNE, MUNICH" was counted under that one city only. `geo.places_of`
now reads those lists for new postings (`geo.work_cities`); this adds the same cities to
the jobs already stored, open and closed.

Does: for each job (not a retired duplicate) whose stored location names a tracked city,
add a `job_place` row for every tracked city that today's `geo.places_of` gives it, that
`geo.work_cities` read from its text, and that it does not have yet. A place a repair took
off a job (`job_place_removed`) is never added back. One transaction.

Does NOT: remove a place, change `job.city` (the job's first city stays its first), add
Remote (EU), delete a job, touch its skills, or call a model.

Undo: restore from the backup the repair workflow takes before it applies, or take off the
added place rows the run log lists, one job and city per line.

    uv run python scripts/add_listed_cities_hir652.py            # dry run
    uv run python scripts/add_listed_cities_hir652.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402


def gains(conn) -> list[tuple[int, str | None, str | None, list[str]]]:
    """(job id, company, title, cities to add) for every stored job missing a listed city."""
    have: dict[int, set[str]] = {}
    for job_id, place in conn.execute("SELECT job_id, place FROM job_place"):
        have.setdefault(job_id, set()).add(place)
    for job_id, place in conn.execute("SELECT job_id, place FROM job_place_removed"):
        have.setdefault(job_id, set()).add(place)
    out = []
    for r in conn.execute(
        "SELECT id, company, title, location_raw, description_text FROM job"
        " WHERE duplicate_of IS NULL ORDER BY id"
    ):
        listed = geo.work_cities(r["description_text"])
        if not listed or not geo.city_of(r["location_raw"]):
            continue
        today = geo.places_of(r["location_raw"], r["title"], r["description_text"])
        missing = [
            c for c in today if c in listed and c in geo.CITIES and c not in have.get(r["id"], ())
        ]
        if missing:
            out.append((r["id"], r["company"], r["title"], missing))
    return out


def fix(conn, commit: bool = False) -> list[str]:
    found = gains(conn)
    try:
        conn.executemany(
            "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)",
            [(job_id, c) for job_id, _, _, cities in found for c in cities],
        )
    except Exception:
        conn.rollback()
        raise
    conn.commit() if commit else conn.rollback()
    lines = [f"job {j} {co!r} — {t!r}: + {', '.join(cs)}" for j, co, t, cs in found]
    per_city: dict[str, int] = {}
    for *_, cs in found:
        for c in cs:
            per_city[c] = per_city.get(c, 0) + 1
    lines.append(
        f"{len(found)} jobs gain a city"
        + (
            ": " + ", ".join(f"{c} +{per_city[c]}" for c in geo.CITIES if c in per_city)
            if found
            else ""
        )
    )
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
