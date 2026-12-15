"""One-off (HIR-830): take Remote (EU) off stored job 1680, read as the site shows it.

1680 Celonis "Principal Enterprise Architect - AI & Cloud Integrations": "a relocation
opportunity to Germany. Right to work in the region and fluent German will be required", "a
flexible hybrid work model". No place is added (the posting names no office city of its own).

`fix_places_hir805.py` named this job and skipped it. The text was stored before ingest
cleaned markup (HIR-420) and still holds its HTML tags, which hide the wording from the place
rules: "relocation opportunity to <strong>Germany" names no place to them. The job page cleans
the tags only when it shows the job (`html_text.clean_posting_text`), and this script reads
the text through the same function. New postings need nothing: `ingest.ingest_one` cleans every
posting before any rule reads it.

The checks are those of `fix_places_hir806.py` (`plan`): the place is taken off only when
`geo.places_of` gives it for none of the job's stored links, with its stored location and, as
in HIR-805, read as a plain "Remote" posting. Otherwise the line says "skipped".

The run also lists, as "look", every other stored job (open or closed, not a retired copy)
that today's rules place differently on its stored text and on the text shown. Those are
listed only, never changed: each is to be read against its posting first.

Does, in one transaction: takes the place off through the reviewed routine of
`fix_places_2026_12_06.py` (`fix`), which records it as removed so a later sighting does not
add it back (HIR-589) and moves `job.city` to the job's next place, or empty.

Does NOT remove a job, rewrite a stored posting text, touch skills or sightings, change any
other job, or call a model.

Undo: take job 1680's row out of the removed-places table, put Remote (EU) back in its places,
and set `job.city` back to Remote (EU).

    uv run python scripts/fix_places_hir830.py            # dry run
    uv run python scripts/fix_places_hir830.py --apply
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
    "fix_places_hir806", Path(__file__).resolve().parent / "fix_places_hir806.py"
)
_hir806 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hir806)

# (job id, places to add, places to take off, evidence)
FIXES = [
    (
        1680,
        [],
        [geo.REMOTE_EU],
        "text: 'relocation opportunity to Germany' and 'a flexible hybrid work model'",
    ),
]
_hir806.FIXES = FIXES

_stored_reads = _hir806._reads


def _shown(r) -> dict:
    """The stored job with its text as the job page shows it."""
    return {**dict(r), "description_text": clean_posting_text(r["description_text"] or "")}


def _reads(conn, job_id: int, r) -> list[set[str]]:
    """Today's places for the job as shown, once per stored link, with its stored location
    and as a plain "Remote" posting."""
    shown = _shown(r)
    return _stored_reads(conn, job_id, shown) + _stored_reads(
        conn, job_id, {**shown, "location_raw": "Remote"}
    )


_hir806._reads = _reads


def _names(places: set[str]) -> str:
    return ", ".join(sorted(places)) or "no place"


def look(conn) -> list[str]:
    """Other stored jobs placed differently on the stored text and on the text shown: listed
    for a person to read, never changed."""
    named = {j for j, *_ in FIXES}
    out = []
    for r in conn.execute(
        "SELECT id, title, description_text, location_raw FROM job"
        " WHERE duplicate_of IS NULL ORDER BY id"
    ).fetchall():
        shown = _shown(r)
        if r["id"] in named or shown["description_text"] == (r["description_text"] or ""):
            continue
        before = _stored_reads(conn, r["id"], r)
        after = _stored_reads(conn, r["id"], shown)
        if before == after:
            continue
        have = {
            x[0] for x in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (r["id"],))
        }
        out.append(
            f"look: job {r['id']} {r['title']!r}: stored text gives "
            f"{_names(set().union(*before))}, shown text gives {_names(set().union(*after))}, "
            f"now under {_names(have)}, not changed"
        )
    return out


def fix(conn, commit: bool = False) -> list[str]:
    """Apply the change; commit only when asked (the dry run rolls back)."""
    _, takes, lines = _hir806.plan(conn)
    base = _hir806._base
    base.FIXES = [(job_id, place, f"HIR-830 {why}") for job_id, place, why in takes]
    for line, (_, _, why) in zip(base.fix(conn, commit=commit), takes):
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
