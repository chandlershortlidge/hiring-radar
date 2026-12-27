"""Set skills on short job-board summaries to nice-to-have with no group (HIR-993).

New readings apply this rule in `app.extract.extraction_from_message` (without bumping
`extractor_version`). This script brings already-stored open and closed jobs into line
for free, so "What's rising" compares consistent periods.

Does: for every job (open or closed) whose `extraction_input(title, description_text)`
satisfies `app.extract.is_summary`, updates any `skill_mention` row whose `requirement` is
not `'nice_to_have'` or whose `alternative_group` is not `NULL`, printing every change.
Without `--apply` everything is rolled back: the dry run writes nothing.

Does NOT: delete jobs or mentions, call a model, re-read postings, or touch non-summary
jobs. Safe to run twice: the second run finds nothing to update.

To undo: the output lists every changed mention and job; restore the old requirement /
alternative_group values or restore the fresh backup taken by `.github/workflows/repair.yml`.

    uv run python scripts/summary_skills_nice_to_have_hir993.py
    uv run python scripts/summary_skills_nice_to_have_hir993.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, extract  # noqa: E402


def changes(conn: sqlite3.Connection) -> list[dict]:
    """Every stored mention on a summary job that is not already nice-to-have and ungrouped."""
    out = []
    jobs = conn.execute(
        """
        SELECT j.id, j.title, j.description_text
        FROM job j
        WHERE j.duplicate_of IS NULL
          AND EXISTS (
              SELECT 1 FROM skill_mention sm
              WHERE sm.job_id = j.id
                AND (sm.requirement != 'nice_to_have' OR sm.alternative_group IS NOT NULL)
          )
        ORDER BY j.id
        """
    ).fetchall()
    for j in jobs:
        if not extract.is_summary(
            extract.extraction_input(j["title"] or "", j["description_text"] or "")
        ):
            continue
        rows = conn.execute(
            """
            SELECT id, skill_id, requirement, alternative_group
            FROM skill_mention
            WHERE job_id = ?
              AND (requirement != 'nice_to_have' OR alternative_group IS NOT NULL)
            ORDER BY skill_id, id
            """,
            (j["id"],),
        ).fetchall()
        for r in rows:
            out.append(
                {
                    "mention_id": r["id"],
                    "job_id": j["id"],
                    "title": j["title"] or "",
                    "skill_id": r["skill_id"],
                    "old_req": r["requirement"],
                    "old_group": r["alternative_group"],
                }
            )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    found = changes(conn)
    job_ids = {c["job_id"] for c in found}
    for c in found:
        print(
            f"job={c['job_id']} · {c['title']!r} · {c['skill_id']}: "
            f"{c['old_req']}/group={c['old_group']} → nice_to_have/group=None"
        )
        conn.execute(
            "UPDATE skill_mention SET requirement = 'nice_to_have', alternative_group = NULL WHERE id = ?",
            (c["mention_id"],),
        )
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(found)} mention(s) across {len(job_ids)} job(s) updated")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(found)} mention(s) across {len(job_ids)} job(s) would be updated;"
            " nothing written, re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
