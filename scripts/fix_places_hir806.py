"""One-off (HIR-806): put right the places of the four stored jobs the 14 Dec 2026 audit named.

Each line below was checked against the posting text as stored on 14 Dec 2026.

- 4117 "Senior Staff Machine Learning Engineer, Post Training" (Airbnb, on talents.vaia.com
  /companies/nubeero-limited/new-york/…-remote-usa-…): "Location: Remote | … Location Type:
  Remote", title "… Remote - USA …". The text never names New York. New York comes off; no
  place is added (the title ties it to the USA).
- 4118 "ML Engineering Manager — AI Platform Lead" (Paylocity, on talents.vaia.com/companies/
  praxis-inc/new-york/remote-…): "This remote position offers strong compensation". The text
  never names New York. New York comes off; no place is added (nothing says it is open to
  Europe).
- 4144 McGraw Hill "Lead Engineer, AI-Powered Learning Products" (talents.vaia.com/companies/
  mcgraw-hill/chicago/remote-…): "fully remote for applicants authorized to work in the United
  States". The text never names Chicago. Chicago comes off; no place is added.
- 4112 Will Werk "AI Research Engineer (Multi-Modal & Vision)" (willwerk.nl/…-in-amsterdam-…):
  "100% remote werken, wereldwijd". The text never names Amsterdam. Remote (EU) is added
  (worldwide remote counts as Remote (EU), HIR-575) and Amsterdam comes off.

Each line is applied only when today's place reader agrees on the stored job: a place is
taken off only when `geo.places_of` no longer gives it for the job's stored location, title,
text and every stored link, and added only when it gives it for one of them. Otherwise the
line says "skipped".

The run also lists, as "look", every other stored job (open or closed) that today's reader
now takes a city off by the HIR-806 rule (`geo.unnamed_remote_cities`: a remote job's Vaia
search town, or a worldwide-remote job's city, that the posting never names). Those are
listed only, never changed: each is to be read against its posting first.

Does, in one transaction: adds each place (never one a repair took off before), then takes
the cities off through the reviewed routine of `fix_places_2026_12_06.py` (`fix`), which
records each as removed so a later sighting does not add it back (HIR-589) and moves
`job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model.

Undo, per job: take its row out of the removed-places table and put the place back in its
places; for 4112 also delete its added Remote (EU) row; set `job.city` back to the city. The
dry run lists every change.

    uv run python scripts/fix_places_hir806.py            # dry run
    uv run python scripts/fix_places_hir806.py --apply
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
    (4117, [], ["New York"], "text: 'Location: Remote', title 'Remote - USA'; Vaia search town"),
    (4118, [], ["New York"], "text: 'This remote position'; Vaia search town"),
    (4144, [], ["Chicago"], "text: 'fully remote … authorized to work in the United States'"),
    (4112, [R], ["Amsterdam"], "text: '100% remote werken, wereldwijd'; never names Amsterdam"),
]


def _urls(conn, job_id: int) -> list[str]:
    return [
        s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (job_id,)) if s[0]
    ]


def _reads(conn, job_id: int, r) -> list[set[str]]:
    """Today's places for the stored job, once per stored link."""
    return [
        set(geo.places_of(r["location_raw"], r["title"], r["description_text"] or "", u))
        for u in _urls(conn, job_id) or [None]
    ]


def _agrees(reads: list[set[str]], add: list[str], take: list[str]) -> bool:
    """Does today's place reader say the same as the line?"""
    return all(any(p in rd for rd in reads) for p in add) and all(
        all(p not in rd for rd in reads) for p in take
    )


def plan(conn) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]], list[str]]:
    """(places to add, places to take off, skipped lines), each place as (job, place, why)."""
    adds, takes, skipped = [], [], []
    for job_id, add, take, why in FIXES:
        r = conn.execute(
            "SELECT title, description_text, location_raw FROM job WHERE id = ?", (job_id,)
        ).fetchone()
        if r is None:
            skipped.append(f"job {job_id}: not found, skipped")
            continue
        if not _agrees(_reads(conn, job_id, r), add, take):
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


def look(conn) -> list[str]:
    """Other stored jobs with a city that the HIR-806 rule now takes off: listed for a person
    to read, never changed."""
    named = {j for j, *_ in FIXES}
    out = []
    rows = conn.execute(
        "SELECT DISTINCT j.id, j.title, j.description_text, j.location_raw FROM job j"
        " JOIN job_place p ON p.job_id = j.id ORDER BY j.id"
    ).fetchall()
    for r in rows:
        if r["id"] in named:
            continue
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
        }
        cities = [c for c in geo.CITIES if c in have]
        if not cities:
            continue
        text = r["description_text"] or ""
        gone = {
            c
            for u in _urls(conn, r["id"]) or [None]
            for c in geo.unnamed_remote_cities(cities, r["title"], text, u)
        }
        if gone:
            out.append(
                f"look: job {r['id']} {r['title']!r}: the HIR-806 rule takes off "
                f"{', '.join(sorted(gone))}, not changed"
            )
    return out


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
    _base.FIXES = [(job_id, place, f"HIR-806 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(_base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — {why}")
    lines += look(conn)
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
