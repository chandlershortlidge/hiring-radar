"""One-off (HIR-878): job 2040 (Databricks, "Forward Deployed Engineer - Emerging Enterprise
& DNB") shows only the places its own posting names.

Other Databricks roles were folded into this job before HIR-718 (the Staff role in Berlin and
Munich, a Full Stack role in Amsterdam, ...), and each added its city to the job. The HIR-621
split repair takes those roles out, but leaves the places alone when the job keeps a sighting
the board no longer lists (it cannot tell which role that sighting was), and its dry run of
17 Dec printed exactly that for job 2040. The job's own posting is London only.

Does, for job 2040 only: fetches Databricks' Greenhouse board once, now; finds the job's
sightings the board lists under the job's own title; keeps `job.city` and every place those
sightings name; takes every other place off the job and records it in the removed-places
table (migration 036, HIR-589), so a later sighting of a closed folded-in posting does not
put it back.

Skipped, with the reason: the job is missing, is a retired copy, or has another title; the
board fails to fetch; none of the job's own-title sightings is listed now (nothing to
compare with); the job still holds a listed sighting of another role (the split repair has
not been applied yet: run it first, or the places of roles still on the job would go).

Does NOT remove a job or a sighting, touch any other job, its skills, or call a model. Safe
to run twice.

Undo, per place the run lists as taken off: insert it back into `job_place` for job 2040 and
delete its row from `job_place_removed`.

    uv run python scripts/fix_places_hir878.py            # dry run
    uv run python scripts/fix_places_hir878.py --apply
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup, geo, ingest, titles  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402
from app.sources import registry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FEEDS = ROOT / "config" / "feeds.json"
JOB = 2040
TITLE = "Forward Deployed Engineer - Emerging Enterprise & DNB"
SOURCE, TOKEN = "greenhouse", "databricks"
REASON = "HIR-878: only other Databricks roles folded into this job named it"


def _feed() -> dict:
    feeds = json.loads(FEEDS.read_text())["feeds"]
    return next(f for f in feeds if f["type"] == SOURCE and f.get("token") == TOKEN)


def _places(conn, job_id: int, table: str = "job_place") -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            f"SELECT place FROM {table} WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]


def _key(p, company) -> str:
    text = clean_posting_text(p.description_text)
    return dedup.title_key(titles.stored_title(p.location_raw, p.title, text, company) or "")


def plan(conn, fetch, job_id: int = JOB) -> tuple[list[str], list[str]]:
    """(the places to take off, the found and skipped lines)."""
    head = f"job {job_id}"
    r = conn.execute(
        "SELECT company, title, city, duplicate_of FROM job WHERE id = ?", (job_id,)
    ).fetchone()
    if r is None:
        return [], [f"{head}: skipped, not found"]
    lines = [
        f"found: {head} {r['company']!r} — {r['title']!r}: city {r['city']!r}, "
        f"places {_places(conn, job_id)}, "
        f"removed before {_places(conn, job_id, 'job_place_removed')}"
    ]
    if r["duplicate_of"] is not None:
        return [], lines + [f"{head}: skipped, it is a retired copy of job {r['duplicate_of']}"]
    own = dedup.title_key(TITLE)
    if dedup.title_key(r["title"] or "") != own:
        return [], lines + [f"{head}: skipped, its title is not {TITLE!r}"]
    try:
        listed = {p.source_job_id: p for p in fetch(_feed()) if p.source_job_id}
    except Exception as e:
        return [], lines + [f"{head}: skipped, {SOURCE}:{TOKEN} fetch failed ({type(e).__name__})"]
    sightings = conn.execute(
        "SELECT source, source_job_id FROM job_source WHERE job_id = ? ORDER BY id", (job_id,)
    ).fetchall()
    mine, others, unread = [], [], 0
    for s in sightings:
        p = listed.get(s["source_job_id"]) if s["source"] == SOURCE else None
        if p is None:
            unread += 1
        elif _key(p, r["company"]) == own:
            mine.append(p)
        else:
            others.append(p)
    lines.append(
        f"found: {head} sightings: {len(mine)} listed under its own title, "
        f"{len(others)} listed under another title, {unread} not listed now or from another source"
    )
    for p in mine:
        lines.append(f"found: {head} own posting {p.source_job_id} at {p.location_raw!r}")
    if others:
        names = ", ".join(sorted({repr(p.title) for p in others}))
        return [], lines + [
            f"{head}: skipped, it still holds other roles ({names}); apply the split repair first"
        ]
    if not mine:
        return [], lines + [f"{head}: skipped, its own posting is not listed now"]
    keep = {r["city"]} if r["city"] else set()
    for p in mine:
        keep |= set(geo.places_of(p.location_raw, p.title, p.description_text, p.url))
    drop = [x for x in _places(conn, job_id) if x not in keep]
    lines.append(f"{head}: keeps {sorted(keep)}")
    return drop, lines


def fix(conn, fetch=registry.fetch, job_id: int = JOB, commit: bool = False) -> list[str]:
    """Apply the change; commit only when asked (the dry run rolls back)."""
    drop, lines = plan(conn, fetch, job_id)
    when = ingest.now_iso()
    try:
        for place in drop:
            conn.execute("DELETE FROM job_place WHERE job_id = ? AND place = ?", (job_id, place))
            conn.execute(
                "INSERT OR REPLACE INTO job_place_removed (job_id, place, removed_at, reason)"
                " VALUES (?, ?, ?, ?)",
                (job_id, place, when, REASON),
            )
            lines.append(f"job {job_id}: place {place} taken off")
        lines.append(f"{len(drop)} places taken off")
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
