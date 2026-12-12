"""One-off (HIR-774): take Remote (EU) off the two jobs the 12 Dec 2026 audit named.

Each line below was checked against the posting as stored on 12 Dec 2026.

- 4006 Clera "AI Engineer, Core Product": the posting's location heading says "LOCATION /
  On-site. The primary location was not provided." No place left.
- 3970 Block "Senior Machine Learning Engineer, Platform": the link is Indeed's US site
  (www.indeed.com/viewjob?jk=ccb73f966775037d), and the text says "U.S. roles are typically
  open for an average of 55 days". No place left.

Each line is applied only when today's place reader agrees on the stored job: Remote (EU)
is taken off only when `geo.places_of` no longer gives it for the job read as a remote
posting ("Remote") with its stored title, text and every stored link. Otherwise the line
says "skipped".

Does, in one transaction: takes Remote (EU) off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does
not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model. A job left with no
place drops out of every city and the remote view; it stays stored.

Undo, per job: take its row for Remote (EU) out of the removed-places table, put it back in
its places, and set `job.city` back to Remote (EU). The dry run lists every change.

    uv run python scripts/fix_places_hir774.py            # dry run
    uv run python scripts/fix_places_hir774.py --apply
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

# (job id, evidence)
FIXES = [
    (4006, "text: location heading 'LOCATION … On-site. The primary location was not provided.'"),
    (3970, "link: www.indeed.com (Indeed's US site); text: 'U.S. roles are typically open'"),
]


def _agrees(conn, job_id: int, title: str, text: str) -> bool:
    """Does today's place reader drop Remote (EU) for the stored job, read as a remote
    posting, with every stored link?"""
    urls = [
        s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (job_id,)) if s[0]
    ]
    return all(R not in geo.places_of("Remote", title, text, u) for u in urls or [None])


def plan(conn) -> tuple[list[tuple[int, str, str]], list[str]]:
    """(places to take off as (job, place, why), skipped lines)."""
    takes, skipped = [], []
    for job_id, why in FIXES:
        r = conn.execute(
            "SELECT title, description_text FROM job WHERE id = ?", (job_id,)
        ).fetchone()
        if r is None:
            skipped.append(f"job {job_id}: not found, skipped")
            continue
        if not _agrees(conn, job_id, r["title"], r["description_text"] or ""):
            skipped.append(f"job {job_id}: skipped, today's reader does not agree")
            continue
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))
        }
        if R in have:
            takes.append((job_id, R, why))
    return takes, skipped


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    takes, lines = plan(conn)
    # The reviewed routine takes the places off, moves `job.city` to the job's next place,
    # and then commits or rolls back the whole transaction.
    _base.FIXES = [(job_id, place, f"HIR-774 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(_base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — {why}")
    lines.append(f"{len(takes)} places taken off")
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
