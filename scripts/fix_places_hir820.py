"""One-off (HIR-820): put right the places of the eight stored jobs the 15 Dec 2026 audit named.

Each line below was checked against the posting text as stored on 15 Dec 2026.

- 4260 "AI Research Engineer (Agentic Post-training)" (via Will Werk, on Jooble): "100% remote
  werken, wereldwijd"; Amsterdam only in the "in Amsterdam" the board put at the end of the
  title. Remote (EU) is added, Amsterdam comes off, as for its twin 4112 (HIR-806).
- 4218 Netflix (talents.vaia.com/companies/netflix/chicago/…): "Remote, United States". Chicago
  comes off.
- 4174 Zillow (…/zillow-inc/new-york/…): "categorized as a Remote position … may live in any of
  the 50 United States"; New York only in a list of pay states. New York comes off.
- 4029 Aretiforce (…/aretiforce-b-corp/new-york/…): "This fully remote role". New York comes off.
- 4017 Twilio (…/twilio-inc/new-york/…): "In this remote US role". New York comes off.
- 4199 Maximus (Jooble): "This is a remote position."; Boston is never named. Boston comes off.
- 4193 Appian (Monster): "based at our headquarters in McLean, Virginia … in the office 5 days a
  week". Austin comes off.
- 4207 Nominal: "based in one of several offices including San Francisco, New York, Los Angeles,
  Austin, Seattle, or London". The five cities beside Seattle are added.

The checks are those of `fix_places_hir806.py` (`plan`): a line is applied only when today's
place reader agrees on the stored job. A place is taken off only when `geo.places_of` no longer
gives it for the job's stored location, title, text and every stored link, and added only when
it gives it for one of them, and never when a repair took it off before. Otherwise the line
says "skipped". It works whether or not 4260's title still ends in "in Amsterdam".

The run also lists, as "look", every other stored job (open or closed) that has a city today's
reader takes off by the HIR-806 and HIR-820 rules. Those are listed only, never changed.

Does, in one transaction: adds each place, then takes the cities off through the reviewed
routine of `fix_places_2026_12_06.py` (`fix`), which records each as removed so a later
sighting does not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model.

Undo, per job: take its row out of the removed-places table and put the place back in its
places, and set `job.city` back to the city; for 4260 and 4207 also delete the added places.
The dry run lists every change.

    uv run python scripts/fix_places_hir820.py            # dry run
    uv run python scripts/fix_places_hir820.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_hir806", Path(__file__).resolve().parent / "fix_places_hir806.py"
)
_hir806 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hir806)

# (job id, places to add, places to take off, evidence)
FIXES = [
    (4260, [geo.REMOTE_EU], ["Amsterdam"], "text: '100% remote werken, wereldwijd'"),
    (4218, [], ["Chicago"], "text: 'Remote, United States'; Vaia search town"),
    (4174, [], ["New York"], "text: 'may live in any of the 50 United States'; Vaia search town"),
    (4029, [], ["New York"], "text: 'This fully remote role'; Vaia search town"),
    (4017, [], ["New York"], "text: 'In this remote US role'; Vaia search town"),
    (4199, [], ["Boston"], "text: 'This is a remote position.'; never names Boston"),
    (4193, [], ["Austin"], "text: 'based at our headquarters in McLean, Virginia'"),
    (
        4207,
        ["San Francisco", "New York", "Los Angeles", "Austin", "London"],
        [],
        "text: 'based in one of several offices including …'",
    ),
]
_hir806.FIXES = FIXES


def look(conn) -> list[str]:
    """Other stored jobs with a city today's rules take off: listed for a person to read,
    never changed."""
    named = {j for j, *_ in FIXES}
    out = []
    for r in conn.execute(
        "SELECT id, title, description_text FROM job"
        " WHERE id IN (SELECT job_id FROM job_place) ORDER BY id"
    ).fetchall():
        if r["id"] in named:
            continue
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
        }
        cities = [c for c in geo.CITIES if c in have]
        title, text = r["title"], r["description_text"] or ""
        gone = {
            c
            for u in _hir806._urls(conn, r["id"]) or [None]
            for c in geo.unnamed_remote_cities(cities, title, text, u)
        }
        if geo.based_elsewhere(cities, title, text):
            gone |= set(cities)
        if gone:
            out.append(
                f"look: job {r['id']} {title!r}: today's rules take off "
                f"{', '.join(sorted(gone))}, not changed"
            )
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    adds, takes, lines = _hir806.plan(conn)
    try:
        for job_id, place, why in adds:
            conn.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )
            lines.append(f"job {job_id}: added {place!r} place — {why}")
    except Exception:
        conn.rollback()
        raise
    # The reviewed routine takes the places off, moves `job.city` to the job's next place,
    # and then commits or rolls back the whole transaction, the places added above included.
    base = _hir806._base
    base.FIXES = [(job_id, place, f"HIR-820 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — {why}")
    lines += look(conn)
    lines.append(f"{len(adds)} places added, {len(takes)} places taken off")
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
