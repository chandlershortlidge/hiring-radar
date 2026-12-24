"""One-off (HIR-655): add missing places for jobs 204, 1118, and 1753 using app.geo.

PR #1072 (0fe71fb3) added the HIR-655 rules to `app/geo.py` (`title_work_cities`,
`stepstone_link_cities`, `remote_open_to_europe`). Live API check on 2026-12-24:

- 204 PTA: stored under `["Berlin"]` only; its StepStone link encodes Berlin, Dresden,
  Duesseldorf, Frankfurt, Hamburg, Karlsruhe, Kassel, Koeln, Mannheim, Muenchen.
- 1118 dida Datenschmiede GmbH: stored under `["Berlin"]` only; its StepStone link encodes
  Berlin and Frankfurt.
- 1753 Makersite GmbH: already stored under `["Berlin", "Remote (EU)"]`; included here so
  the run confirms `Remote (EU)` is present without duplicating it.

Does, in one transaction: reads each job and all of its stored `job_source` rows, computes
the union of `geo.places_of(location_raw, title, clean_posting_text(description_text), url)`
(or with `url=None` when a job has no `job_source` rows), and adds any missing place with
`INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)`.

Strictly additive-only: skips missing jobs, retired copies (`duplicate_of IS NOT NULL`),
places already in `job_place`, and places recorded in `job_place_removed`. Does NOT remove
any place, modify `job.city`, touch skills or sightings, or call a model. Safe to run twice.

Undo: remove the inserted `(job_id, place)` rows from `job_place`. The dry run lists every
addition.

    uv run python scripts/fix_places_hir655.py            # dry run
    uv run python scripts/fix_places_hir655.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402

JOB_IDS = (204, 1118, 1753)


def _places(conn, job_id: int, table: str = "job_place") -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            f"SELECT place FROM {table} WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]


def _ordered(places) -> list[str]:
    cities = list(geo.CITIES)
    return sorted(
        set(places),
        key=lambda p: (
            (0, cities.index(p), p)
            if p in cities
            else (1, 0, p)
            if p == geo.REMOTE_EU
            else (2, 0, p)
        ),
    )


def fix(conn, commit: bool = False) -> list[str]:
    """Add missing HIR-655 places for JOB_IDS; commit only when asked (dry run rolls back)."""
    lines: list[str] = []
    added = 0
    try:
        for job_id in JOB_IDS:
            r = conn.execute(
                "SELECT id, company, title, description_text, location_raw, duplicate_of"
                " FROM job WHERE id = ?",
                (job_id,),
            ).fetchone()
            if r is None:
                lines.append(f"job {job_id}: skipped, not found")
                continue

            current = _places(conn, job_id)
            removed = _places(conn, job_id, "job_place_removed")
            text = clean_posting_text(r["description_text"] or "")
            sources = conn.execute(
                "SELECT source, url FROM job_source WHERE job_id = ? ORDER BY id",
                (job_id,),
            ).fetchall()

            candidates: list[str] = []
            link_lines: list[str] = []
            if sources:
                for s in sources:
                    found = geo.places_of(r["location_raw"], r["title"], text, s["url"])
                    candidates.extend(found)
                    link_lines.append(
                        f"found: job {job_id} link {s['source']} {s['url']}: places_of {found}"
                    )
            else:
                candidates.extend(geo.places_of(r["location_raw"], r["title"], text, None))

            computed = _ordered(candidates)
            lines.append(
                f"found: job {job_id} {r['company']!r} — {r['title']!r}: "
                f"location {r['location_raw']!r}, places {current}, "
                f"removed before {removed}, computed {computed}"
            )
            lines.extend(link_lines)

            if r["duplicate_of"] is not None:
                lines.append(
                    f"job {job_id}: skipped, it is a retired copy of job {r['duplicate_of']}"
                )
                continue

            current_set = set(current)
            removed_set = set(removed)
            job_added = 0
            for place in computed:
                if place in current_set:
                    continue
                if place in removed_set:
                    lines.append(
                        f"job {job_id}: {place!r} not added, it was removed on purpose before"
                    )
                    continue
                cur = conn.execute(
                    "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)",
                    (job_id, place),
                )
                if cur.rowcount:
                    added += 1
                    job_added += 1
                    lines.append(f"job {job_id}: added {place!r}")
            if job_added == 0:
                lines.append(f"job {job_id}: no missing places to add")

        lines.append(f"{added} places added")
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
