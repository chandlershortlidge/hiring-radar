"""One-off (HIR-1227): take Berlin off the two stored Wirtgen jobs in Windhagen, near Bonn.

Both postings were read in full on 19 Dec 2026; the quote is the postings' own.

- 4622 "Computer Vision / ML Engineer" and 4624 "Data Scientist / ML Engineer - Flotten- &
  Maschinendaten", Wirtgen GmbH: "Am Unternehmensstandort Windhagen arbeiten rund 2.100
  Beschäftigte", address "53578 Windhagen". Neither names Berlin: it is only the search town
  in their beBee links. Berlin comes off, and the jobs are listed nowhere.

A job is changed only when its stored text holds the quote. A job that is missing, is a
retired copy, or no longer holds the quote is skipped with the reason. The run also prints
each job's stored location, places and links ("found").

Does, in one transaction, through the reviewed routine of `fix_places_hir939.py` (`fix`):
takes Berlin off, recording it as removed so a later sighting does not add it back (HIR-589),
and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, change any other job, or call a model.
Safe to run twice.

Undo: take the two jobs' rows out of the removed-places table, put Berlin back and set
`job.city` back. The dry run lists every change.

    uv run python scripts/fix_places_hir1227.py            # dry run
    uv run python scripts/fix_places_hir1227.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_hir939", Path(__file__).resolve().parent / "fix_places_hir939.py"
)
_hir939 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hir939)

QUOTE = "Am Unternehmensstandort Windhagen arbeiten rund 2.100 Beschäftigte"

# (job id, places to add, places to take off, quote the stored text must hold)
FIXES = [(4622, [], ["Berlin"], QUOTE), (4624, [], ["Berlin"], QUOTE)]


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    _hir939.FIXES, _hir939.TICKET = FIXES, "HIR-1227"
    return _hir939.fix(conn, commit=commit)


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
