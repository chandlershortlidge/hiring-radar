"""One-off (HIR-650): give 18 stored jobs the places their own posting names.

Each was filed under the town of the search or alert that found it (jobleads.com/de,
jooble, arbeitnow, talent.com, vaia), a city its posting never names. Checked on each
posting's text, 6 Dec 2026:

- 3217, 247 Mercor: "Location: Remote" -> Remote (EU), not Berlin.
- 3341 Nextview: work rights in Poland or Czechia only -> no tracked place, not Amsterdam.
- 1122 indigo.ai (Milan): "fully remote, no need to be in a specific location" -> Remote (EU),
  not New York.
- 1753 Makersite: "Location: EU (Remote)", "work from anywhere in the EU", Berlin office
  -> Berlin and Remote (EU).
- 352 mycareernow: a "100 % remote" training course -> not Berlin (no place added).
- 1600 Bose: "primary work location of Framingham, Massachusetts" -> not Berlin or London.
- 2818, 2819 RWE: the role is in Essen -> not Hamburg.
- 2806 Projekt 3T: "100 % remote innerhalb von Deutschland" -> Remote (EU) only, not Berlin.
- 3355 Disney: "Location New York, New York … / Glendale, California" -> New York, not Seattle.
- 3377 Collective.work: France and Europe, London never named -> not London.
- 3360 Samsara: "This remote US role" -> not Los Angeles.
- 3371 DAiNA: no city in the text, Berlin only in the JobLeads link -> not Berlin.
- 789 Sidekick: "Location: Remote (Europe)" -> Remote (EU), not Berlin.
- 367, 368, 369 MAIA: remote from anywhere in Germany, office in Leipzig -> not Berlin. No
  place added: Remote (EU) on a Germany-only role is an audit error (HIR-498, still open),
  and these three jobs are closed.

Does, in one transaction: adds the right place (skipped when that place was taken off the
job on purpose before), then takes the wrong one off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does
not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills, or call a model. A job left with no place drops
out of every city and the remote view; it stays stored.

Undo, per job: take its row for that place out of the removed-places table, put the place
back in its places, set its city back; and take off any place this script added. The dry
run lists every change.

    uv run python scripts/fix_places_hir650.py            # dry run
    uv run python scripts/fix_places_hir650.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_2026_12_06", Path(__file__).resolve().parent / "fix_places_2026_12_06.py"
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)

R = geo.REMOTE_EU

# (job id, places to take off, places to add, what the posting says)
CHANGES = [
    (3217, ("Berlin",), (R,), "text: Location: Remote; Berlin never named"),
    (247, ("Berlin",), (R,), "text: Location: Remote; Berlin never named"),
    (3341, ("Amsterdam",), (), "text: work rights in Poland or Czechia only"),
    (1122, ("New York",), (R,), "text: Milan company, fully remote, no location needed"),
    (1753, (), (R,), "text: Location: EU (Remote); work from anywhere in the EU"),
    (352, ("Berlin",), (), "text: 100 % remote training course; Berlin never named"),
    (1600, ("Berlin", "London"), (), "text: primary work location Framingham, Massachusetts"),
    (2818, ("Hamburg",), (), "link: role in Essen; Hamburg never named"),
    (2819, ("Hamburg",), (), "link: role in Essen; Hamburg never named"),
    (2806, ("Berlin",), (), "text: 100 % remote within Germany; Berlin only in the link"),
    (3355, ("Seattle",), ("New York",), "text: Location New York / Glendale; Seattle never named"),
    (3377, ("London",), (), "text: France and across Europe; London never named"),
    (3360, ("Los Angeles",), (), "text: remote US role"),
    (3371, ("Berlin",), (), "text: no city; Berlin only in the JobLeads link"),
    (789, ("Berlin",), (R,), "text: Location: Remote (Europe)"),
    (367, ("Berlin",), (), "text: remote anywhere in Germany; office in Leipzig"),
    (368, ("Berlin",), (), "text: remote anywhere in Germany; office in Leipzig"),
    (369, ("Berlin",), (), "text: remote anywhere in Germany; office in Leipzig"),
]


def fix(conn, commit: bool = False) -> list[str]:
    """Apply CHANGES; commit only when asked (the caller's dry run rolls back)."""
    lines = []
    for job_id, _, adds, why in CHANGES:
        if conn.execute("SELECT 1 FROM job WHERE id = ?", (job_id,)).fetchone() is None:
            lines.append(f"job {job_id}: not found, nothing added")
            continue
        for place in adds:
            if conn.execute(
                "SELECT 1 FROM job_place_removed WHERE job_id = ? AND place = ?", (job_id, place)
            ).fetchone():
                lines.append(f"job {job_id}: {place!r} was removed on purpose before, not added")
                continue
            had = conn.execute(
                "SELECT 1 FROM job_place WHERE job_id = ? AND place = ?", (job_id, place)
            ).fetchone()
            conn.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )
            lines.append(f"job {job_id}: {'already had' if had else 'added'} {place!r} ({why})")
    _base.FIXES = [
        (job_id, place, f"HIR-650 {why}") for job_id, takes, _, why in CHANGES for place in takes
    ]
    # `fix` commits or rolls back the whole transaction, the additions above included.
    return lines + _base.fix(conn, commit=commit)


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
