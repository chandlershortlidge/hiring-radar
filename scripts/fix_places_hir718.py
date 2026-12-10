"""One-off (HIR-718): put right the places of the nine jobs the 9 Dec 2026 audit named.

Each line below was checked against the posting text and, for jobs with several sightings,
the employer's own board as it stood on 9 Dec 2026.

Taken off, because another role or a search copy brought them in:

- 444 OpenAI "Applied AI Engineer, Startups": Berlin, Munich and London came from copies
  found through Google for Jobs (de.linkedin.com, talenthunt.work), stored before HIR-700
  took a search's town off such copies. OpenAI's own board lists the role in San Francisco
  and New York City only; the text says "based in our San Francisco or New York offices".
- 1145 Cohere "Software Engineer, ML Ops": San Francisco, New York and Seattle came from two
  other roles merged into it for their alike text ("Software Engineer, GPU Infrastructure",
  Seattle / New York / California; "Software Engineer, ML Workload Platform", United
  States). Its own listing names London, Europe, Berlin, United Kingdom.
- 2040 Databricks "Forward Deployed Engineer - Emerging Enterprise & DNB": the eight US
  cities came from Databricks' US "Sr. Forward Deployed Engineer" roles merged into it; the
  role is "for the Emerging Enterprise & Digital Natives business in EMEA". Its European
  cities stay until the roles merged into it are split out (they are real Databricks roles
  in Berlin, Munich and Amsterdam).
- 3071 Air Apps "AI/ML Engineer, Berlin": Remote (EU); "a fully onsite position, based at
  our office in Lisbon".
- 3640 Conquest Consulting: Remote (EU); "100% remote but must be in living in Austin TX".
- 1007 Red Commerce: Remote (EU), replaced by Frankfurt (below): a job never counts under a
  city and Remote (EU) at once ("a city match wins", HIR-289).

Added, because the posting names them as places to work:

- 3640: Austin.
- 812 Microsoft "Senior Data and Cloud Engineer, AI for Science": Amsterdam and London, "For
  our labs in Amsterdam (NL), London (UK), Cambridge (UK), and Berlin (DE)".
- 1007: Frankfurt, title "…Entwickler--remote/Frankfurt", text "Ort: Remote + Frankfurt".

Left alone on purpose: 2020 Clera and 1151 Databricks "Senior Manager, AI Forward Deployed
Engineering". Their other cities come from the employer's own copies of the same role, one
per city (Clera's board lists "Forward Deployed Engineer" in Berlin, Munich, San Francisco
and New York, each "On-site in <city>"), and a role posted for several cities counts under
each (HIR-289).

The places that `geo.places_of` reads from one posting (3071, 3640, 812, 1007) are applied
only when today's reader gives the same answer for the stored job; otherwise the line says
"skipped". The merged jobs (444, 1145, 2040) are named by hand: the database does not keep
which sighting brought which place.

Does, in one transaction: adds each place (never one a repair took off before), then takes
each wrong place off through the reviewed routine of `fix_places_2026_12_06.py` (`fix`),
which records it as removed so a later sighting does not add it back (HIR-589) and moves
`job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model. A job left with no
place drops out of every city and the remote view; it stays stored.

Undo, per job: take its rows for those places out of the removed-places table and put them
back in its places; delete the added place rows; set `job.city` back. The dry run lists
every change.

    uv run python scripts/fix_places_hir718.py            # dry run
    uv run python scripts/fix_places_hir718.py --apply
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
US_EIGHT = [
    "San Francisco",
    "New York",
    "Austin",
    "Boston",
    "Seattle",
    "Los Angeles",
    "Chicago",
    "San Jose",
]

# (job id, places to add, places to take off, evidence, read from the posting by geo?)
FIXES = [
    (
        444,
        [],
        ["Berlin", "Munich", "London"],
        "employer's board: San Francisco, New York City; text: 'based in our San Francisco or"
        " New York offices'",
        False,
    ),
    (
        1145,
        [],
        ["San Francisco", "New York", "Seattle"],
        "own listing: London; Europe; Berlin; United Kingdom; US cities from merged roles"
        " 'GPU Infrastructure', 'ML Workload Platform'",
        False,
    ),
    (
        2040,
        [],
        US_EIGHT,
        "text: 'Emerging Enterprise & Digital Natives business in EMEA'; US cities from merged"
        " US 'Sr. Forward Deployed Engineer' roles",
        False,
    ),
    (3071, [], [R], "text: 'a fully onsite position, based at our office in Lisbon'", True),
    (3640, ["Austin"], [R], "text: '100% remote but must be in living in Austin TX'", True),
    (
        812,
        ["Amsterdam", "London"],
        [],
        "text: 'For our labs in Amsterdam (NL), London (UK), Cambridge (UK), and Berlin (DE)'",
        True,
    ),
    (
        1007,
        ["Frankfurt"],
        [R],
        "title: '--remote/Frankfurt'; text: 'Ort: Remote + Frankfurt'",
        True,
    ),
]


def _read_today(conn, job_id: int) -> list[str] | None:
    """What today's place reader gives the stored job, or None when it is not stored."""
    r = conn.execute(
        "SELECT location_raw, title, description_text FROM job WHERE id = ?", (job_id,)
    ).fetchone()
    if r is None:
        return None
    url = conn.execute(
        "SELECT url FROM job_source WHERE job_id = ? ORDER BY id LIMIT 1", (job_id,)
    ).fetchone()
    return geo.places_of(r["location_raw"], r["title"], r["description_text"], url and url[0])


def plan(conn) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]], list[str]]:
    """(places to add, places to take off, skipped lines), each place as (job, place, why)."""
    adds, takes, skipped = [], [], []
    for job_id, add, take, why, read in FIXES:
        today = _read_today(conn, job_id)
        if today is None:
            skipped.append(f"job {job_id}: not found, skipped")
            continue
        if read and (any(p not in today for p in add) or any(p in today for p in take)):
            skipped.append(f"job {job_id}: skipped, today's reader gives {today}")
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
            conn.execute(
                "UPDATE job SET city = ? WHERE id = ? AND (city IS NULL OR city = '')",
                (place, job_id),
            )
            lines.append(f"job {job_id}: added {place!r} place — {why}")
    except Exception:
        conn.rollback()
        raise
    # The reviewed routine takes the places off and then commits or rolls back the whole
    # transaction, the places added above included.
    _base.FIXES = [(job_id, place, f"HIR-718 {why}") for job_id, place, why in takes]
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
