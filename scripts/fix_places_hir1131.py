"""One-off (HIR-1131): put right the places of the four stored jobs the ticket names.

Each posting was read in full on 18 Dec 2026; the quote is the posting's own.

- 2789 Alexander Thamm: "einem unserer deutschen Standorte in München, …, Berlin oder Frankfurt
  am Main". Berlin and Frankfurt are added beside Munich and Remote (EU).
- 4493 Amazon Web Services: pay lines for New York, Austin and Seattle. New York and Austin are
  added beside Seattle.
- 4464 AmperaTech AI: "a Remote full‑time role" that names no place; New York is only the search
  town in its Vaia link. New York comes off. Nothing opens it to Europe, so it is listed nowhere.
- 4499 Machina Cognita: "onsite role is available in Carlsbad, California; Lafayette, Indiana;
  or Northern Virginia". Los Angeles comes off, and the job is listed nowhere.

The evidence is the posting, not today's place rules: a job is changed when its stored text (as
the job page shows it) holds the quote. A job that is missing, is a retired copy, or no longer
holds the quote is skipped with the reason. A place an earlier repair took off is never added
back. The run also prints each job's stored location, places and links ("found").

Does, in one transaction, through the reviewed routine of `fix_places_hir939.py` (`fix`): adds
the places, then takes the others off, recording each as removed so a later sighting does not
add it back (HIR-589), and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, change any other job, or call a model.
Safe to run twice.

Undo: take the added places off 2789 and 4493; for 4464 and 4499 take their rows out of the
removed-places table, put the place back and set `job.city` back. The dry run lists every change.

    uv run python scripts/fix_places_hir1131.py            # dry run
    uv run python scripts/fix_places_hir1131.py --apply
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

# (job id, places to add, places to take off, quote the stored text must hold)
FIXES = [
    (
        2789,
        ["Berlin", "Frankfurt"],
        [],
        "einem unserer deutschen Standorte in München, Nürnberg, Essen, Leipzig, Berlin oder "
        "Frankfurt am Main",
    ),
    (
        4493,
        ["New York", "Austin"],
        [],
        "USA, NY, New York - 158,100.00 - 213,800.00 USD annually USA, TX, Austin - 143,700.00",
    ),
    (4464, [], ["New York"], "cloud lakehouse workflows in a Remote full‑time role"),
    (
        4499,
        [],
        ["Los Angeles"],
        "onsite role is available in Carlsbad, California; Lafayette, Indiana; or Northern Virginia",
    ),
]


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    _hir939.FIXES, _hir939.TICKET = FIXES, "HIR-1131"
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
