"""Fold the nine job pairs stored twice under one company and title into one job each (HIR-77).

Measured on 2026-11-03 (HIR-108, HIR-125): nine postings came in from two job boards
before the rule that one company plus one title is one job, and were stored twice. The
general clean-up (`scripts/merge_duplicates.py`, HIR-591) folds only open jobs its rules
still match, and it already folded some of these pairs; the rest it does not see (one side
closed, or texts too far apart). Chandler approved merging exactly these pairs on
2026-12-15 (HIR-77, "Authorized").

Does: for each pair below, re-read both rows from the database and fold the later one into
the earlier one (`app.repair.merge_jobs`, retire=True): its links, places and log move to
the kept job, its skill reading is dropped, the kept job's seen window widens, and the
copy's row stays, marked as a duplicate of the kept job. A pair is skipped, with the
reason, when a row is missing, when either row is already a retired copy, or when the two
no longer share company and title. One line per pair, then the count. Without --apply
everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, or touch any job not named below.

Safe to run twice: the second run reports every folded pair as already one job.

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.

    uv run python scripts/merge_pairs_hir77.py            # dry run
    uv run python scripts/merge_pairs_hir77.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, dedup
from app.repair import merge_jobs

# The nine pairs of the 2026-11-03 count (HIR-125's table), as (id, id).
PAIRS = (
    (184, 185),  # BWI GmbH · Senior AI Engineer (w/m/d)
    (106, 109),  # BWI GmbH · Senior AI Engineer - Agentic Software Development (w/m/d)
    (101, 105),  # BWI GmbH · Senior AI Platform Engineer (w/m/d)
    (4, 154),  # Doctolib · Principal Machine Learning Engineer - Applied AI & LLMs (x/f/m)
    (196, 219),  # Nebius · Senior Machine Learning Engineer, LLM Inference Optimization
    (195, 220),  # Nebius · Staff Machine Learning Engineer, LLM Inference Optimization
    (2, 16),  # commercetools · AI Engineer (m/f/x)
    (78, 188),  # eGroup · (Senior) AI Web & GTM Engineer (f/m/d)
    (77, 240),  # eGroup · AI Product Engineer (f/m/d)
)


def merge_pair(conn, a: int, b: int) -> tuple[bool, str]:
    """(folded, line) for one pair. Writes but never commits."""
    rows = {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, company, title, first_seen, duplicate_of FROM job WHERE id IN (?,?)",
            (a, b),
        )
    }
    missing = [i for i in (a, b) if i not in rows]
    if missing:
        return False, f"#{a} / #{b}: skipped, job #{missing[0]} is not in the database"
    retired = [rows[i] for i in (a, b) if rows[i]["duplicate_of"] is not None]
    if retired:
        r = retired[0]
        return (
            False,
            f"#{a} / #{b}: already one job (#{r['id']} is retired into #{r['duplicate_of']})",
        )
    ra, rb = rows[a], rows[b]
    same_company = dedup.company_key(ra["company"]) == dedup.company_key(rb["company"])
    same_title = dedup.title_key(ra["title"] or "") == dedup.title_key(rb["title"] or "")
    if not (same_company and same_title):
        return False, (
            f"#{a} / #{b}: skipped, no longer the same company and title"
            f" ({ra['company']} · {ra['title']} vs {rb['company']} · {rb['title']})"
        )
    keep, drop = sorted((ra, rb), key=lambda r: (r["first_seen"], r["id"]))
    merge_jobs(conn, keep["id"], drop["id"], retire=True)
    return True, (f"#{drop['id']} {drop['company']} · {drop['title']} → merged into #{keep['id']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    folded = 0
    for a, b in PAIRS:
        did, line = merge_pair(conn, a, b)
        folded += did
        print(line)
    if args.apply:
        conn.commit()
        print(f"\napplied: {folded} of {len(PAIRS)} pair(s) folded into one job")
    else:
        conn.rollback()
        print(f"\ndry run: {folded} of {len(PAIRS)} pair(s) would be folded, nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
