"""Give every read job the seniority today's rule gives it (HIR-537).

Seniority comes from the model's reading, then one rule (app/seniority.py): a title that
names one level decides ("(Senior)", "Associate", "Engineer 5"), a years range is read at
its midpoint ("2–5 years" is mid, not junior), and "internal" is not "intern". New
readings get the rule when they are stored; this applies it to the jobs read before.

Does: for every job the model has read, settle its stored seniority, basis and signal with
`app.seniority.settle` and list every job whose stored seniority would change (id, title,
old → new). Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, call a model, re-read a posting, or touch skills, German,
degree or production. It does not decide whether it may run: through the repair workflow
(`.github/workflows/repair.yml`) it may run at any count (AGENTS.md "What Chandler is
asked", item 4).

Safe to run twice: the second run finds nothing, because a settled reading settles to itself.

To undo one job: the run's output on the ticket gives the old level;
`UPDATE job SET seniority = '<old>' ... WHERE id = <id>`, or restore the fresh backup the
workflow took before applying.

    uv run python scripts/reseniority_jobs.py            # dry run: the changes and the count
    uv run python scripts/reseniority_jobs.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, seniority


def changes(conn: sqlite3.Connection) -> list[dict]:
    """Every read job whose stored seniority, basis or signal the rule would change. Pure read."""
    out = []
    for r in conn.execute(
        "SELECT id, title, description_text, seniority, seniority_basis, seniority_signal"
        " FROM job WHERE read_version IS NOT NULL ORDER BY id"
    ):
        old = (r["seniority"], r["seniority_basis"], r["seniority_signal"])
        new = seniority.settle(r["title"], *old, r["description_text"])
        if new != old:
            out.append({"id": r["id"], "title": r["title"] or "", "old": old, "new": new})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    found = changes(conn)
    for c in found:
        level, basis, signal = c["new"]
        print(
            f"{c['id']} · {c['title']!r}: {c['old'][0] or 'none'} → {level or 'none'}"
            + (f" ({basis}: {signal!r})" if basis else "")
        )
        conn.execute(
            "UPDATE job SET seniority = ?, seniority_basis = ?, seniority_signal = ? WHERE id = ?",
            (level, basis, signal, c["id"]),
        )
    moved = sum(1 for c in found if c["old"][0] != c["new"][0])
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(found)} job(s) settled, {moved} with a different seniority")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(found)} job(s) would be settled, {moved} with a different seniority;"
            " nothing written, re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
