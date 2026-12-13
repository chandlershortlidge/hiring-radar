"""One-off (HIR-779): put right the places of the jobs the 13 Dec 2026 audit named, and one
more stored job the new rule reads the same way.

Each line below was checked against the posting text as stored on 13 Dec 2026.

- 4096 Sonder Health (posted by Eleve Talent) "Founding Product Engineer, AI & Full-stack":
  "Are based in the NYC metro area and excited to work together in-office 3–4 days a week",
  pay "$185,000–$215,000". New York replaces Remote (EU).
- 4103 Mimica "Senior/Lead Machine Learning Engineer": "This is a fully remote position. …
  we're only considering candidates based in the UK or Europe". Remote (EU) is added; London
  stays.
- 1163 Platform Engineering Masters "AI Content Systems Engineer": "This position is fully
  remote and is open to applicants based in Europe." Remote (EU) is added; Berlin stays.
  Found by reading 488 stored postings with the new rules: the only other job that moves.

Each line is applied only when today's place reader agrees on the stored job: Remote (EU)
is taken off only when `geo.places_of` no longer gives it for the job read as a remote
posting ("Remote") with its stored title, text and every stored link, and a place is added
only when the reader gives it for the job (New York through `geo.named_cities`, Remote (EU)
through `geo.remote_open_to_europe`). Otherwise the line says "skipped".

Does, in one transaction: adds each place (never one a repair took off before), then takes
Remote (EU) off through the reviewed routine of `fix_places_2026_12_06.py` (`fix`), which
records it as removed so a later sighting does not add it back (HIR-589) and moves
`job.city` to the job's next place (4096: New York).

Does NOT remove a job, touch its skills or sightings, or call a model.

Undo, per job: delete the added place rows; for 4096 also take its row for Remote (EU) out
of the removed-places table, put it back in its places, and set `job.city` back to
Remote (EU). The dry run lists every change.

    uv run python scripts/fix_places_hir779.py            # dry run
    uv run python scripts/fix_places_hir779.py --apply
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

# (job id, places to add, places to take off, evidence)
FIXES = [
    (
        4096,
        ["New York"],
        [R],
        "text: 'based in the NYC metro area … in-office 3–4 days a week'",
    ),
    (4103, [R], [], "text: 'fully remote position … candidates based in the UK or Europe'"),
    (1163, [R], [], "text: 'fully remote and is open to applicants based in Europe'"),
]


def _agrees(conn, job_id: int, r, add: list[str], take: list[str]) -> bool:
    """Does today's place reader say the same as the line, on the stored title, text and
    links?"""
    title, text = r["title"], r["description_text"] or ""
    urls = [
        s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (job_id,)) if s[0]
    ]
    read = set(geo.named_cities(title, text))
    if geo.remote_open_to_europe(text):
        read.add(R)
    if any(p not in read for p in add):
        return False
    if R in take:
        return all(R not in geo.places_of("Remote", title, text, u) for u in urls or [None])
    return True


def plan(conn) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]], list[str]]:
    """(places to add, places to take off, skipped lines), each place as (job, place, why)."""
    adds, takes, skipped = [], [], []
    for job_id, add, take, why in FIXES:
        r = conn.execute(
            "SELECT title, description_text FROM job WHERE id = ?", (job_id,)
        ).fetchone()
        if r is None:
            skipped.append(f"job {job_id}: not found, skipped")
            continue
        if not _agrees(conn, job_id, r, add, take):
            skipped.append(f"job {job_id}: skipped, today's reader does not agree")
            continue
        removed = {
            x[0]
            for x in conn.execute("SELECT place FROM job_place_removed WHERE job_id = ?", (job_id,))
        }
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))
        }
        adds += [(job_id, p, why) for p in add if p not in removed and p not in have]
        takes += [(job_id, p, why) for p in take if p in have]
    return adds, takes, skipped


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    adds, takes, lines = plan(conn)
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
    _base.FIXES = [(job_id, place, f"HIR-779 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(_base.fix(conn, commit=commit), takes):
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
