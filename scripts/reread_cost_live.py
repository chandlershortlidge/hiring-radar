"""Measure what a re-read of the stored jobs costs today, on the live database (HIR-1003).

Why: a change to how postings are read, or to the skill list, makes the model read the
stored jobs again when it merges, and that costs money. The figure comes from the live
database on the server (how many jobs a re-read would cover, and the token counts of the
readings already paid for). An agent's session cannot reach that database, so for days
the lead agent held every such ticket as "a spend question for Chandler", including eight
launch blockers. The repair workflow (.github/workflows/repair.yml) can reach a copy of
it, and posts a script's output on a ticket. This is that script: the lead agent starts it
once a day, and scripts/lead_pick.py reads the figure from the comment it posts.

Does: open the database read-only, compute the cost of re-reading every job an extractor
change would re-read (`app.reread_cost.reread_cost`, the same figure `python -m app
reread-cost` prints), print the plain-words report and, last, one line the picker reads:

    REREAD-COST: eur=4.12 jobs=2861 measured=yes

`measured=no` means too few paid readings carry token counts to average, so the figure is
a hand-made guess; the picker does not use it.

Does NOT: write anything, call the model, or touch the network. The `--apply` switch is
there only because the repair workflow sends no script without one (scripts/repair_guard.py,
its dry-run rule); with or without it, this script does exactly the same read-only thing.

The full re-read is the most any single change can cost: a change re-reads only the jobs
it can read differently (app/targeted_reread.py), never more.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/reread_cost_live.py
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.reread_cost import report_lines, reread_cost  # noqa: E402

# The line scripts/lead_pick.py looks for. Changing it means changing MEASURED_LINE there.
LINE_PREFIX = "REREAD-COST:"


def machine_line(cost) -> str:
    return (
        f"{LINE_PREFIX} eur={cost.eur_total:.2f} jobs={cost.jobs} "
        f"measured={'yes' if cost.measured else 'no'}"
    )


def measure(path: str) -> list[str]:
    """The report's lines for the database at `path`, the picker's line last."""
    conn = db.connect_readonly(path)
    try:
        cost = reread_cost(conn)
    finally:
        conn.close()
    return report_lines(cost) + ["", machine_line(cost)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (this script only reads)",
    )
    ap.parse_args(argv)
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing measured")
        return 2
    try:
        lines = measure(path)
    except sqlite3.OperationalError as e:
        print(f"the database at {path} could not be read for the figure ({e}); nothing measured")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
