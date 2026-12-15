"""One-off (HIR-769): put right the places of the six jobs the 11 Dec 2026 audit named.

Each line below was checked against the posting text as stored on 11 Dec 2026.

Taken off: Remote (EU), because the job is US-only or not remote at all.

- 3882 Levi, Ray & Shoup "Software Developer AI": Monster's US site, and "the minimum and
  maximum target for new hires of this position across all U.S. locations". No place left.
- 3878 Levi, Ray & Shoup "AI Developer - Remote": Monster's US site, and "Candidate must have
  permanent authorization to work in the USA for any employer". No place left.
- 3881 SynergisticIT: CareerBuilder's US site; "a California-based technology company", pay
  "$95k to $154k". No place left.
- 3905 Helsing "AI Research Engineer - GPU Simulation": the only remote words are a benefit,
  "100% remote work option during pregnancy". No place left.
- 2628 DeepRec.ai "AI Ops Engineer": "Hamburg or remote within Germany". Hamburg replaces
  Remote (EU), the way a location "Berlin or remote" is Berlin.

Added, because the posting states pay for the city, one line per city:

- 3827 AWS "Forward Deployed Engineer, AWS SDE Early Career (US) 2027": "Boston, MA, USA -
  129,000.00 USD Annually", "Seattle, WA, USA - 129,000.00 USD Annually". New York stays.

Each line is applied only when today's place reader agrees on the stored job: a place is
taken off only when `geo.places_of` no longer gives Remote (EU) for the job read as a remote
posting with its stored title, text and links, and added only when the reader finds it
(`geo.pay_line_cities`, or `geo.named_cities` for "City or remote"). Otherwise the line says
"skipped".

Does, in one transaction: adds each place (never one a repair took off before), then takes
Remote (EU) off through the reviewed routine of `fix_places_2026_12_06.py` (`fix`), which
records it as removed so a later sighting does not add it back (HIR-589) and moves
`job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model. A job left with no
place drops out of every city and the remote view; it stays stored.

Undo, per job: take its row for Remote (EU) out of the removed-places table and put it back
in its places; delete the added place rows; set `job.city` back. The dry run lists every
change.

    uv run python scripts/fix_places_hir769.py            # dry run
    uv run python scripts/fix_places_hir769.py --apply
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
    (3882, [], [R], "link: monster.com (US site); text: 'across all U.S. locations'"),
    (3878, [], [R], "link: monster.com (US site); text: 'authorization to work in the USA'"),
    (3881, [], [R], "link: careerbuilder.com (US site); text: 'a California-based company'"),
    (3905, [], [R], "text: only remote words are '100% remote work option during pregnancy'"),
    (2628, ["Hamburg"], [R], "text: 'Hamburg or remote within Germany'"),
    (3827, ["Boston", "Seattle"], [], "text: Amazon pay line per city 'Boston, MA, USA - … USD'"),
]


def _agrees(conn, job_id: int, r, add: list[str], take: list[str]) -> bool:
    """Does today's place reader say the same as the line, on the stored title, text and
    links? The job is read as a remote posting ("Remote"), which is how the five Remote (EU)
    jobs were stored."""
    title, text = r["title"], r["description_text"] or ""
    urls = [
        s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (job_id,)) if s[0]
    ]
    read = set(geo.pay_line_cities(text)) | set(geo.named_cities(title, text))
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
    _base.FIXES = [(job_id, place, f"HIR-769 {why}") for job_id, place, why in takes]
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
