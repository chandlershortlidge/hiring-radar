"""One-off (HIR-939): put right the places of the eight stored jobs the ticket names.

Each posting was read on 16 Dec 2026; the quote is the posting's own.

- 4334 Rockstardevelopers: "hat Büros in Stuttgart und München", link ends in "stuttgart", no
  word about remote. Berlin and Remote (EU) come off.
- 4326 Cyber Insight: "hybrid work from Leipzig". Berlin comes off.
- 4302 Code Metal: on us.trabajo.org, names no European place. Remote (EU) comes off.
- 4343 via Code Compass: "Hamburg, Germany (Remote)" and relocation support to Hamburg.
  Hamburg is added, Remote (EU) comes off.
- 4276 Peregrine: "based in or near San Francisco, New York, or Washington, DC". San Francisco
  is added beside New York.
- 1058 BridgingIT: "Standort(e): Berlin, Frankfurt a.M., Hamburg, …, München, …"; remote work is
  only a perk. Remote (EU) comes off, its four cities stay (HIR-831).
- 806, 807 Tide (closed): "Europe: London, Serbia, Sofia, Lithuania, Berlin". London is added
  (HIR-879).

The evidence is the posting, not today's place rules: a job is changed when its stored text (as
the job page shows it) holds the quote, whatever its stored location or other links say. A job
that is missing, is a retired copy, or no longer holds the quote is skipped with the reason. A
place an earlier repair took off is never added back. For each job the run also prints the
stored location, the places, every link, and what today's rules make of each link ("found").

Does, in one transaction: adds the places, then takes the others off through the reviewed
routine of `fix_places_2026_12_06.py` (`fix`), which records each as removed so a later
sighting does not add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, change any other job, or call a model.
Safe to run twice, before or after `merge_pair_hir939.py`.

Undo, per job: take its rows out of the removed-places table, put the places back, delete the
added ones, and set `job.city` back. The dry run lists every change.

    uv run python scripts/fix_places_hir939.py            # dry run
    uv run python scripts/fix_places_hir939.py --apply
"""

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, geo  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "fix_places_2026_12_06", Path(__file__).resolve().parent / "fix_places_2026_12_06.py"
)
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)

R = geo.REMOTE_EU
TICKET = "HIR-939"  # written into the reason of every removed place
TIDE = "Europe: London, Serbia, Sofia, Lithuania, Berlin"

# (job id, places to add, places to take off, quote the stored text must hold)
FIXES = [
    (4334, [], ["Berlin", R], "hat Büros in Stuttgart und München"),
    (4326, [], ["Berlin"], "hybrid work from Leipzig"),
    (4302, [], [R], "Code Metal is hiring a Solutions Engineer"),
    (4343, ["Hamburg"], [R], "Hamburg, Germany (Remote)"),
    (4276, ["San Francisco"], [], "based in or near San Francisco, New York, or Washington, DC"),
    (1058, [], [R], "Standort(e): Berlin, Frankfurt a.M., Hamburg"),
    (806, ["London"], [], TIDE),
    (807, ["London"], [], TIDE),
]


def _places(conn, job_id: int, table: str = "job_place") -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            f"SELECT place FROM {table} WHERE job_id = ? ORDER BY place", (job_id,)
        )
    ]


def _found(conn, job_id: int, r, text: str) -> list[str]:
    """What is stored for the job, and today's places for each of its links. Printed only."""
    lines = [
        f"found: job {job_id} {r['company']!r} — {r['title']!r}: location {r['location_raw']!r}, "
        f"places {_places(conn, job_id)}, removed before {_places(conn, job_id, 'job_place_removed')}"
    ]
    for s in conn.execute("SELECT source, url FROM job_source WHERE job_id = ?", (job_id,)):
        today = geo.places_of(r["location_raw"], r["title"], text, s["url"])
        lines.append(f"found: job {job_id} link {s['source']} {s['url']}: today's rules {today}")
    return lines


def plan(conn) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]], list[str]]:
    """(places to add, places to take off, found and skipped lines)."""
    adds, takes, lines = [], [], []
    for job_id, add, take, quote in FIXES:
        r = conn.execute(
            "SELECT company, title, description_text, location_raw, duplicate_of FROM job"
            " WHERE id = ?",
            (job_id,),
        ).fetchone()
        if r is None:
            lines.append(f"job {job_id}: skipped, not found")
            continue
        text = clean_posting_text(r["description_text"] or "")
        lines += _found(conn, job_id, r, text)
        if r["duplicate_of"] is not None:
            lines.append(f"job {job_id}: skipped, it is a retired copy of job {r['duplicate_of']}")
            continue
        if " ".join(quote.split()) not in " ".join(text.split()):
            lines.append(f"job {job_id}: skipped, its stored text no longer says {quote!r}")
            continue
        have, removed = set(_places(conn, job_id)), set(_places(conn, job_id, "job_place_removed"))
        for p in add:
            if p in removed:
                lines.append(f"job {job_id}: {p!r} not added, an earlier repair took it off")
            elif p in have:
                lines.append(f"job {job_id}: already under {p!r}")
            else:
                adds.append((job_id, p, quote))
        for p in take:
            # Taken off, or only recorded when it is already gone, so it cannot come back.
            if p in have or p not in removed:
                takes.append((job_id, p, quote))
            else:
                lines.append(f"job {job_id}: {p!r} already taken off")
    return adds, takes, lines


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    adds, takes, lines = plan(conn)
    try:
        for job_id, place, why in adds:
            conn.execute("INSERT INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place))
            lines.append(f"job {job_id}: added {place!r} place — text: {why!r}")
    except Exception:
        conn.rollback()
        raise
    # The reviewed routine takes the places off, moves `job.city` to the job's next place,
    # and then commits or rolls back the whole transaction, the places added above included.
    _base.FIXES = [(job_id, place, f"{TICKET} text: {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(_base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — text: {why!r}")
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
