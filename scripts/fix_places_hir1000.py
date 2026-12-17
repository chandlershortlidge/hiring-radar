"""One-off (HIR-1000): put right the places of five stored jobs the ticket names, and of 2274.

Each posting was read in full on 17 Dec 2026; the quote is the posting's own.

- 4428 Recare: "the role is fully remote within the European time zone", hiring in seven EU
  countries. Remote (EU) is added beside Berlin.
- 4442 DocuSketch via Gleexa: "The position will be remote in any location of choice in
  Europe". Remote (EU) is added beside Berlin.
- 4376 Prudentia Sciences: "our Boston, San Francisco or New York City office". New York is
  added beside the other two.
- 2631 SVA: the text never offers a remote job. Each team splits its time between mobile work
  and "Präsenz vor Ort", and no city is named. Remote (EU) comes off.
- 2633 NTT DATA: "Remote Work sowie mobiles Arbeiten im EU-Ausland möglich" is one line of its
  benefits, not how the job is done. Remote (EU) comes off. The ticket asks for Frankfurt too,
  but only its XING link names it, which is the board's word and not the posting's (HIR-700
  round 2), so no city is added and the job is listed nowhere until a posting names one.
- 2274 Fairphone, not in the ticket: "Location: Amsterdam-based (hybrid) or fully remote within
  Europe". Remote (EU) is added beside Amsterdam, as today's rules do at its next collection.

Two jobs of the ticket's table are left out on purpose:

- 582 Databricks: its "Location:" line says Germany, its requirements say "Based in the United
  Kingdom". The posting does not decide.
- 4391 Intermountain: Boston is the town in its link on JobLeads' US site, which is the listing's
  own town by the recorded decision of 6 Dec (HIR-647).

The evidence is the posting, not today's place rules: a job is changed when its stored text (as
the job page shows it) holds the quote. A job that is missing, is a retired copy, or no longer
holds the quote is skipped with the reason. A place an earlier repair took off is never added
back. The run also prints each job's stored location, places and links ("found").

Does, in one transaction, through the reviewed routine of `fix_places_hir939.py` (`fix`): adds
the places, then takes the others off, recording each as removed so a later sighting does not
add it back (HIR-589), and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, change any other job, or call a model.
Safe to run twice.

Undo: delete the added places; for 2631 and 2633 take their rows out of the removed-places
table, put Remote (EU) back and set `job.city` back. The dry run lists every change.

    uv run python scripts/fix_places_hir1000.py            # dry run
    uv run python scripts/fix_places_hir1000.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_hir939", Path(__file__).resolve().parent / "fix_places_hir939.py"
)
_hir939 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hir939)

R = geo.REMOTE_EU

# (job id, places to add, places to take off, quote the stored text must hold)
FIXES = [
    (4428, [R], [], "the role is fully remote within the European time zone"),
    (4442, [R], [], "The position will be remote in any location of choice in Europe"),
    (4376, ["New York"], [], "our Boston, San Francisco or New York City office"),
    (2631, [], [R], "welche Aufteilung zwischen mobilem Arbeiten und Präsenz vor Ort"),
    (2633, [], [R], "Remote Work sowie mobiles Arbeiten im EU-Ausland möglich"),
    (2274, [R], [], "Amsterdam-based (hybrid) or fully remote within Europe"),
]


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    _hir939.FIXES, _hir939.TICKET = FIXES, "HIR-1000"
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
