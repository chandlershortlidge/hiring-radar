"""One-off (HIR-825): move six stored remote jobs off a city today's place rules take off.

They are "look" lines of `fix_places_hir820.py`: the rules of HIR-806 and HIR-820 already read
them right, but the stored jobs were never moved. Each posting was read on 15 Dec 2026.

- 275 hurra.com: "Remote (worldwide)", "Freelance"; Berlin is never named. Berlin comes off,
  its Remote (EU) stays.
- 3116 BairesDev: "our fully remote global team", "from anywhere in the world"; New York only
  in the Vaia link. Remote (EU) is added (worldwide remote, HIR-575), New York comes off.
- 3120 Lockheed Martin: title "Remote A/AI ML Engineer", "in the United States"; New York only
  in the Vaia link. New York comes off.
- 4021 Gen Digital: "operates within a remote-first team"; New York only in the Vaia link. New
  York comes off.
- 4036 UnitedHealth Group: "working remotely within the U.S."; San Francisco only in the Vaia
  link. San Francisco comes off.
- 4079 Invoca: title "Remote-First"; Chicago only in the Vaia link. Chicago comes off.

The checks are those of `fix_places_hir806.py` (`plan`): a place is taken off only when
`geo.places_of` no longer gives it for the job's stored location, title, text and every stored
link, and added only when it gives it for one of them, and never when a repair took it off
before. Otherwise the line says "skipped". One reading is added: the posting without its stored
location, because the search's own "Remote (US)" beside 3116's New York would hide that its
text is open to the world.

Does, in one transaction: adds the place, then takes the cities off through the reviewed
routine of `fix_places_2026_12_06.py` (`fix`), which records each as removed so a later
sighting does not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, change any other job, or call a model.

Undo, per job: take its row out of the removed-places table, put the place back in its places,
and set `job.city` back to the city; for 3116 also delete its added Remote (EU) row. The dry
run lists every change.

    uv run python scripts/fix_places_hir825.py            # dry run
    uv run python scripts/fix_places_hir825.py --apply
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
    (275, [], ["Berlin"], "text: 'Remote (worldwide)'; never names Berlin"),
    (3116, [geo.REMOTE_EU], ["New York"], "text: 'our fully remote global team'; Vaia search town"),
    (3120, [], ["New York"], "title: 'Remote A/AI ML Engineer'; Vaia search town"),
    (4021, [], ["New York"], "text: 'within a remote-first team'; Vaia search town"),
    (4036, [], ["San Francisco"], "text: 'working remotely within the U.S.'; Vaia search town"),
    (4079, [], ["Chicago"], "title: 'Remote-First'; Vaia search town"),
]
_hir806.FIXES = FIXES

_stored_reads = _hir806._reads


def _reads(conn, job_id: int, r) -> list[set[str]]:
    """Today's places for the stored job, once per stored link, with its stored location and
    without it."""
    return _stored_reads(conn, job_id, r) + _stored_reads(
        conn, job_id, {**dict(r), "location_raw": None}
    )


_hir806._reads = _reads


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
    # and then commits or rolls back the whole transaction, the place added above included.
    base = _hir806._base
    base.FIXES = [(job_id, place, f"HIR-825 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — {why}")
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
