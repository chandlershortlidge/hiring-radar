"""Tidy every stored job title the way a new job's title is tidied (HIR-580).

The repair workflow (`.github/workflows/repair.yml`, HIR-574) runs only scripts under
`scripts/`, and the title repair was an app command (`python -m app repair-titles`), so
the workflow could not run it. This is that command as a script.

Does: re-tidy every stored title under today's rule (`app.repair.repair_titles`, the
rule in `app/titles.py`): places, salaries, "View role", requisition numbers, a lost "(",
link labels, quotes around the title. When a title changes, its duplicate key and its job
family (worked out from the title) change with it. One line per changed title, then the
count. Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, move a job to another place (a piece of the title the place
rules read stays), call a model, or decide whether it may run: through the repair workflow
it may run at any count (AGENTS.md "What Chandler is asked", item 4).

Safe to run twice: the second run finds nothing, because a tidied title tidies to itself.

To undo one title: the dry run on the ticket shows every old title;
`UPDATE job SET title = '<old>' WHERE id = <id>` puts one back, and the fresh backup the
workflow took before applying has every row as it was.

    uv run python scripts/repair_titles.py            # dry run: the changes and the count
    uv run python scripts/repair_titles.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db
from app.repair import repair_titles


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    lines = repair_titles(conn)
    for line in lines:
        print(line.line())
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(lines)} title(s) tidied")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(lines)} title(s) would change, nothing written; re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
