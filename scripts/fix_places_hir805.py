"""One-off (HIR-805): take Remote (EU) off the four stored jobs the 14 Dec 2026 audit named.

Each line below was checked against the posting text as stored on 14 Dec 2026.

- 4149 Datapao "Senior AI Engineer (Databricks)": "We are currently looking for a Senior AI
  Engineer to join us remotely in the UK", pay "80.000 to 100.000 GBP/year". Remote (EU) comes
  off; no place is added. The posting's "permanent coworking space in London, which would be
  great to attend at least once per month" is a suggestion, not where the job is done: the
  job is remote anywhere in the UK.
- 1680 Celonis "Principal Enterprise Architect - AI & Cloud Integrations": "a relocation
  opportunity to Germany. Right to work in the region and fluent German will be required",
  "a flexible hybrid work model". Remote (EU) comes off; no place is added (the posting names
  no office city of its own).
- 2723 QuBit Consulting "Senior AI Engineer Kunden-Service": a Swiss client, "ein Tag pro
  Woche im Raum Bern". Today's reader already gives it no place (HIR-743); it was closed when
  that repair ran and reopened on 13 Dec (HIR-787).
- 1588 fal "AI Fabric Architect": "We offer relocation assistance to San Francisco",
  "Health, dental, and vision insurance (US)". Same as 2723.

Each line is applied only when today's place reader agrees on the stored job: Remote (EU)
is taken off only when `geo.places_of` no longer gives it for the job read as a remote
posting ("Remote") with its stored title, text and every stored link. Otherwise the line
says "skipped".

The run also lists, as "look", every other stored job (open or closed) that still has
Remote (EU) and that the two new wordings of HIR-805 now read differently: remote work in a
country outside the EU ("remotely in the UK") or relocation with a hybrid model. Those are
listed only, never changed: each is to be read against its posting first.

Does, in one transaction: takes Remote (EU) off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does not
add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, touch its skills or sightings, or call a model.

Undo, per job: take its row for Remote (EU) out of the removed-places table, put it back in
its places, and set `job.city` back to Remote (EU). The dry run lists every change.

    uv run python scripts/fix_places_hir805.py            # dry run
    uv run python scripts/fix_places_hir805.py --apply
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
    (4149, "text: 'join us remotely in the UK', pay in GBP"),
    (1680, "text: 'relocation opportunity to Germany' and 'a flexible hybrid work model'"),
    (2723, "text: Swiss client, 'ein Tag pro Woche im Raum Bern'"),
    (1588, "text: 'relocation assistance to San Francisco', 'insurance (US)'"),
]


def _urls(conn, job_id: int) -> list[str]:
    return [
        s[0] for s in conn.execute("SELECT url FROM job_source WHERE job_id = ?", (job_id,)) if s[0]
    ]


def _reads_remote_eu(conn, job_id: int, title: str, text: str) -> bool:
    """Does today's reader give Remote (EU) to the job read as a remote posting, for any of
    its stored links?"""
    return any(R in geo.places_of("Remote", title, text, u) for u in _urls(conn, job_id) or [None])


def _new_wording(text: str) -> bool:
    """Does one of the two HIR-805 wordings appear in the text?"""
    return geo.relocation_hybrid(text) or bool(geo.REMOTELY_IN_NON_EU.search(text))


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
        if _reads_remote_eu(conn, job_id, r["title"], r["description_text"] or ""):
            skipped.append(f"job {job_id}: skipped, today's reader does not agree")
            continue
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))
        }
        if R in have:
            takes.append((job_id, R, why))
    return takes, skipped


def look(conn) -> list[str]:
    """Other stored jobs with Remote (EU) that a new HIR-805 wording now reads as not EU
    remote: listed for a person to read, never changed."""
    named = {j for j, _ in FIXES}
    out = []
    rows = conn.execute(
        "SELECT j.id, j.title, j.description_text FROM job j"
        " JOIN job_place p ON p.job_id = j.id AND p.place = ? ORDER BY j.id",
        (R,),
    ).fetchall()
    for r in rows:
        text = r["description_text"] or ""
        if r["id"] in named or not _new_wording(text):
            continue
        if not _reads_remote_eu(conn, r["id"], r["title"], text):
            out.append(f"look: job {r['id']} {r['title']!r}: a new HIR-805 wording, not changed")
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the changes; commit only when asked (the dry run rolls back)."""
    takes, lines = plan(conn)
    # The reviewed routine takes the places off, moves `job.city` to the job's next place,
    # and then commits or rolls back the whole transaction.
    _base.FIXES = [(job_id, place, f"HIR-805 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(_base.fix(conn, commit=commit), takes):
        lines.append(f"{line} — {why}")
    lines += look(conn)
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
