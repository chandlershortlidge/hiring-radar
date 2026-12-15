"""One-off (HIR-498): list the stored Germany-only remote jobs under every German city.

Chandler, 14 Dec 2026: a remote job open only to people living in Germany is listed under
Berlin, Hamburg, Frankfurt and Munich, and under no other place (not Remote (EU)). New
postings are read that way by `geo.places_of` from this change on; this script puts the
stored jobs right.

Which jobs: every stored job, open or closed, whose title or text says it is open only to
people living in Germany (`geo.germany_only_remote`) and that today's place reader gives exactly
the four German cities for, read with its stored location, title and text once per stored link
(every link must agree). The four cities alone are not enough: an office job can name all four
(268 System Verification, 1058 BridgingIT), and is left as it is. The text is read as the job
page shows it, without the web markup some stored texts still hold
(`html_text.clean_posting_text`, HIR-830). The 14 Dec audit's cases are among them: 4162 Findr
("working fully remotely from anywhere in Germany"), 2806 Projekt 3T ("100 % remote innerhalb von
Deutschland"), 2202 Sport Alliance ("100% mobile work within Germany"), 3036 Grafana Labs
("interested in applicants from Germany"), 1064 / 1910 Synera ("residency in Germany"), 951
anacision ("flexible Arbeitsorte (innerhalb Deutschlands)"), 367 MAIA ("Wohnsitz … in
Deutschland"), 2241 Trust In SODA ("Innerhalb Deutschlands kannst du überall wohnen"), 2628
DeepRec ("Hamburg or remote within Germany").

For each such job, in one transaction:
- adds each German city it lacks. A city an earlier repair took off it (a board's search
  town, HIR-650/686) is added back and its "removed" record dropped: under the new rule the
  job belongs there. Each such line says "re-added".
- takes Remote (EU) off through the reviewed routine of `fix_places_2026_12_06.py` (`fix`),
  which records it as removed so a later sighting does not add it back (HIR-589) and moves
  `job.city` to the job's first German city.

Listed only, never changed ("look"): a city outside Germany on such a job (a place another
sighting of it gave, e.g. London on 3036); each is to be read against its postings first.

Does NOT remove a job, touch its skills or sightings, or call a model.

Undo, per job: delete the German cities the run added (its lines say which), take its row
for Remote (EU) out of the removed-places table and put Remote (EU) back in its places, put
back any "removed" record dropped for a re-added city, and set `job.city` back. The dry run
lists every change.

    uv run python scripts/fix_places_hir498.py            # dry run
    uv run python scripts/fix_places_hir498.py --apply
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
GERMAN = list(geo.GERMAN_CITIES)
WHY = "Germany-only remote job: every German city, not Remote (EU) (Chandler, 14 Dec)"


def _urls(conn, job_id: int) -> list[str]:
    return [
        s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (job_id,)) if s[0]
    ]


def germany_only(conn, r) -> bool:
    """Does the posting say it is open only to people living in Germany, and does today's reader
    give exactly the four German cities for every one of its stored links? An office job that
    names all four cities passes only the second check, and is not one. The text is read as the job page shows it: some stored texts still
    hold web markup, which hides the wording from the reader (HIR-830)."""
    text = clean_posting_text(r["description_text"] or "")
    return geo.germany_only_remote(r["title"], text) and all(
        geo.places_of(r["location_raw"], r["title"], text, u) == GERMAN
        for u in _urls(conn, r["id"]) or [None]
    )


def plan(conn):
    """(cities to add as (job, place, re-added?), Remote (EU) to take off as job ids, look
    lines)."""
    adds, takes, look = [], [], []
    rows = conn.execute(
        "SELECT id, title, description_text, location_raw FROM job ORDER BY id"
    ).fetchall()
    for r in rows:
        if not germany_only(conn, r):
            continue
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
        }
        removed = {
            x[0]
            for x in conn.execute(
                "SELECT place FROM job_place_removed WHERE job_id = ?", (r["id"],)
            )
        }
        adds += [(r["id"], c, c in removed) for c in GERMAN if c not in have]
        if R in have:
            takes.append(r["id"])
        others = sorted(p for p in have if p != R and p not in GERMAN)
        if others:
            look.append(
                f"look: job {r['id']} {r['title']!r}: Germany-only remote, also under "
                f"{', '.join(others)}; not changed"
            )
    return adds, takes, look


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    adds, takes, look = plan(conn)
    lines = []
    try:
        for job_id, place, readded in adds:
            conn.execute(
                "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, place)
            )
            if readded:
                conn.execute(
                    "DELETE FROM job_place_removed WHERE job_id = ? AND place = ?",
                    (job_id, place),
                )
            lines.append(f"job {job_id}: {'re-added' if readded else 'added'} {place!r} place")
        # A job that had no place at all gets its first German city as `job.city`.
        for job_id in {j for j, _, _ in adds}:
            conn.execute(
                "UPDATE job SET city = ? WHERE id = ? AND (city IS NULL OR city = '')",
                (GERMAN[0], job_id),
            )
    except Exception:
        conn.rollback()
        raise
    # The reviewed routine takes Remote (EU) off, moves `job.city` to the job's next place
    # (its first German city), and then commits or rolls back the whole transaction, the
    # cities added above included.
    _base.FIXES = [(job_id, R, f"HIR-498 {WHY}") for job_id in takes]
    lines += _base.fix(conn, commit=commit)
    lines += look
    lines.append(
        f"{len({j for j, _, _ in adds} | set(takes))} jobs: {len(adds)} German cities added, "
        f"{len(takes)} Remote (EU) places taken off"
    )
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
