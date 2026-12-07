"""One-off (HIR-686): take off stored jobs a place their posting never gives them.

Two shapes, the ones `geo.places_of` and the JSearch adapter now handle for new postings:

1. Search town. A job found only on JobLeads' European sites or Jooble, which may file a
   job under the town of the search that found it (`geo.search_town_link`). A city in its
   location that its title and text never name is taken off when the text places the job
   in the whole country or in another named place (what `geo.places_of` reads for new
   postings). A posting that names no place at all keeps the board's town (AVIV Group's
   Berlin role, job 376). Checked on the posting text, 7 Dec:
   - 3449 Capgemini, jobleads.com/de "--frankfurt--": "Public Sector in Deutschland",
     Frankfurt never named -> not Frankfurt.
   - 3472 Zypp via nl.jooble.org, filed under Amsterdam: "werkplek in het hart van
     Rotterdam", Amsterdam never named -> not Amsterdam.
2. "Anywhere". A job found only through JSearch whose whole stored location is "Anywhere",
   which JSearch writes for a posting it does not mark remote. Remote (EU) is taken off
   when the title and text alone do not make it EU-remote. Checked 7 Dec:
   - 3460 Payward, uk.linkedin.com: no remote wording anywhere -> not Remote (EU).

The dry run lists every other stored job of the same shape; each line names the job.

Left alone on purpose (the ticket named them; checked on the posting and its stored
location, 7 Dec): 3440 and 203 (the federal job board's own work-place field names Berlin),
3441 and 3446 (the employer's own Indeed listing in that city), 3447 (a Germany-wide role,
waiting on HIR-498), 3425 and 3427 (Taktile's Berlin/London posting is merged into each
job: the places are real), 3459 (two boards list it in London), 3444 (Experteer's own
location). None of them is of either shape above, so the selection never reaches them.

Does, in one transaction: takes each wrong place off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does
not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT add a place, remove a job, touch its skills, or call a model. A job left with no
place drops out of every city and the remote view; it stays stored.

Undo, per job: take its row for that place out of the removed-places table, put the place
back in its places, set its city back. The dry run lists every change.

    uv run python scripts/fix_places_hir686.py            # dry run
    uv run python scripts/fix_places_hir686.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.sources.jsearch import is_anywhere  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_2026_12_06", Path(__file__).resolve().parent / "fix_places_2026_12_06.py"
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)


def wrong_places(conn) -> list[tuple[int, str, str]]:
    """(job id, place, why) for every stored job of either shape, in job id order."""
    out = []
    for r in conn.execute(
        "SELECT id, title, location_raw, description_text FROM job"
        " WHERE duplicate_of IS NULL ORDER BY id"
    ):
        sources = conn.execute(
            "SELECT source, url FROM job_source WHERE job_id = ?", (r["id"],)
        ).fetchall()
        if not sources:
            continue
        places = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
        }
        title, text, loc = r["title"], r["description_text"], r["location_raw"]
        urls = [s["url"] for s in sources]
        if all(geo.search_town_link(u) for u in urls):
            today = set(geo.places_of(loc, title, text, urls[0]))
            for city in geo._cities_in(loc):
                if city in places and city not in today:
                    out.append((r["id"], city, f"search town on {urls[0]}; city never named"))
        if is_anywhere(loc) and all(s["source"] == "jsearch" for s in sources):
            if geo.REMOTE_EU in places and geo.REMOTE_EU not in geo.places_of(
                None, title, text, urls[0]
            ):
                out.append((r["id"], geo.REMOTE_EU, "location 'Anywhere', not marked remote"))
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """Take every wrong place off; commit only when asked (the dry run rolls back)."""
    found = wrong_places(conn)
    _base.FIXES = [(job_id, place, f"HIR-686 {why}") for job_id, place, why in found]
    lines = _base.fix(conn, commit=commit)
    lines.append(f"{len({j for j, _, _ in found})} jobs, {len(found)} places taken off")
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
