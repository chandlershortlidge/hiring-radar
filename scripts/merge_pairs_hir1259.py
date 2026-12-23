"""Fold two more repeated listings into the job that stays listed (HIR-1259).

The company clean-up of 2026-12-20 gave both copies of two jobs the same company name, so they now
show as repeats. Both full texts of each pair were read from the live site on 2026-12-23:

- 1797 and 1737 are United Airlines' "Lead AI Process Engineer" in Chicago. 1797 is the employer's
  own careers page (careers.united.com, 6,505 chars); 1737 is a job-board summary on jobleads.com
  (2,420 chars). Both name "Airport Operations, Contact Centers, Network Planning" and Digital
  Products, sharing 65% of the shorter text's three-word runs (containment 0.6497).
- 110 and 918 are Smartly.io's "Senior Machine Learning Engineer, AI Platform" in Berlin. 110 is
  tracked on Greenhouse + Arbeitsagentur (5,989 chars, open); 918 is a closed Arbeitnow copy
  (5,791 chars, still counted in longer time windows). Both open "We are looking for a Senior
  Machine Learning Engineer to join the AI Platform Team at Smartly!" and share 99% of their
  wording (containment 0.9884).

166 (Smartly.io, "Senior Software Engineer - AI Platform") is a separate role and is never touched
(it also lacks the title word "Learning", the phrase, and the 90% overlap floor). Job 165 returned
HTTP 404 from the public API on 2026-12-23 (not publicly listed; 110 already holds the Greenhouse
posting first seen on 2026-10-19 at the same second as 166), so 165 is left untouched and only
noted read-only when present in the database.

Does: each pair goes through the reviewed fold of `merge_pairs_hir1153.py` (`fold`), with all its
checks: company, title word, shared wording, a phrase both texts hold, places taken off, the kept
job open afterwards, and its own link still the Apply link (`merge_jobs(..., retire=True)` marks
moved `job_source` rows `folded = 1`, and `_own_link_stays` / `_keep_the_full_jobs_link` verifies
the kept job's own link stays first). A pair that fails any check is skipped whole, with the
reason, and nothing of it changes. Without --apply everything is rolled back: the dry run writes
nothing.

Does NOT: remove a stored job, call a model, touch 166 or 165, or touch any job not named below.

Safe to run twice: the second run reports each folded pair as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

    uv run python scripts/merge_pairs_hir1259.py            # dry run
    uv run python scripts/merge_pairs_hir1259.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from scripts.merge_pairs_hir1153 import Pair, fold  # noqa: E402

_UNITED = ("United", "United Airlines")
_SMARTLY = ("Smartly.io", "Smartly")
# Each floor sits below what the pair measured on 2026-12-23 (the number in each comment).
PAIRS = (
    Pair(
        1797,
        1737,
        _UNITED,
        _UNITED,
        0.5,  # 0.6497
        "Airport Operations, Contact Centers, Network Planning",
        title_word="Process",
    ),
    Pair(
        110,
        918,
        _SMARTLY,
        _SMARTLY,
        0.9,  # 0.9884
        "We are looking for a Senior Machine Learning Engineer to join the AI Platform Team at Smartly!",
        title_word="Learning",
    ),
)


def _note_job_165(conn: sqlite3.Connection) -> str | None:
    """Read-only diagnostic note for job #165 (never modified)."""
    row = conn.execute("SELECT id, company, title, duplicate_of FROM job WHERE id = 165").fetchone()
    if row is None:
        return None
    status = (
        f"already retired into #{row['duplicate_of']}"
        if row["duplicate_of"] is not None
        else "not retired (untouched)"
    )
    return f"note: #165 ({row['company']} · {row['title']}) is {status}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    now = now_iso()
    folded = 0
    for p in PAIRS:
        did, line = fold(conn, p, now)
        folded += did
        print(line)
    if note := _note_job_165(conn):
        print(note)
    if args.apply:
        conn.commit()
        print(f"\napplied: {folded} of {len(PAIRS)} copies folded")
    else:
        conn.rollback()
        print(f"\ndry run: {folded} of {len(PAIRS)} copies would be folded, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
