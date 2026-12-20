"""Count the missed-job reasons on the live database, and split "other" (HIR-295).

Why: HIR-295 asks whether copies of a job on a job board or recruiter site are still most
of the "other" reason, four weeks after HIR-290 started recording reasons. If they are,
they get a reason of their own. The answer is in the live database's check log, which an
agent's session cannot reach. The repair workflow (.github/workflows/repair.yml) can reach
a copy of it and posts a script's output on a ticket; this is that script.

Does: open the database read-only, print the `python -m app miss-reasons` report for the
checks since SINCE (the day HIR-295 was filed), then the "other" records split into job
board or recruiter copies and the rest, with the hosts and details, and, last, one line:

    OTHER-SPLIT: since=2026-11-13 other=14 job_board=9

Does NOT: write anything, call the model, or touch the network. The `--apply` switch is
there only because the repair workflow sends no script without one (scripts/repair_guard.py,
its dry-run rule); with or without it, this script does exactly the same read-only thing.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/miss_reasons_live.py
"""

import argparse
import os
import sqlite3
import sys
import urllib.parse
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, misses  # noqa: E402
from app.check import JOB_BOARD, OTHER  # noqa: E402
from app.inbox import NO_COMPANY_LINK  # noqa: E402

SINCE = "2026-11-13"  # HIR-295 filed; the four weeks it waits for start here
LINE_PREFIX = "OTHER-SPLIT:"


# The details a job board or recruiter copy is saved with: the link checker's own wording,
# and the inbox scan's (an alert's job with no company link found).
BOARD_COPY_DETAILS = ("posted on a job board or recruiter site", NO_COMPANY_LINK)


def board_copy(m: misses.Miss) -> bool:
    """Pure: whether an "other" record is a copy on a job board or recruiter site.

    The site alone is not enough (HIR-1186): every job from an Indeed alert is saved under
    an Indeed address, so one saved with its own detail ("closed or re-posted ...") would
    otherwise be counted as a copy."""
    return m.careers_system == JOB_BOARD and (
        not m.detail or m.detail.startswith(BOARD_COPY_DETAILS)
    )


def other_split(records: list[misses.Miss]) -> tuple[list[misses.Miss], list[misses.Miss]]:
    """Pure: the "other" records, as (job board or recruiter copies, the rest)."""
    other = [m for m in records if m.reason == OTHER]
    return [m for m in other if board_copy(m)], [m for m in other if not board_copy(m)]


def split_lines(records: list[misses.Miss], since: str) -> list[str]:
    """Pure: the "other" section and the machine line, for records already read."""
    board, rest = other_split(records)
    n = len(board) + len(rest)
    lines = [
        "",
        f'"Other" since {since}: {n} records, {len(board)} of them copies on a job board or '
        f"recruiter site, {len(rest)} something else.",
    ]
    if board:
        hosts = Counter(urllib.parse.urlsplit(m.url).hostname or "?" for m in board)
        lines += ["", "Job board or recruiter copies, by site:"]
        lines += [f"- {h}: {k}" for h, k in hosts.most_common()]
    if rest:
        lines += ["", 'The rest of "other", by detail:']
        lines += [
            f"- {d or '(none)'}: {k}" for d, k in Counter(m.detail for m in rest).most_common()
        ]
    lines += ["", f"{LINE_PREFIX} since={since} other={n} job_board={len(board)}"]
    return lines


def measure(path: str, since: str) -> list[str]:
    conn = db.connect_readonly(path)
    try:
        recs = misses.records(conn, since, None)
    finally:
        conn.close()
    return misses.report_lines(recs, since, None) + split_lines(recs, since)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument(
        "--apply",
        action="store_true",
        help="accepted for the repair workflow; changes nothing (this script only reads)",
    )
    ap.add_argument("--since", default=SINCE, metavar="YYYY-MM-DD")
    args = ap.parse_args(argv)
    path = os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db")
    if not Path(path).exists():
        print(f"no database at {path}; nothing counted")
        return 2
    try:
        lines = measure(path, args.since)
    except sqlite3.OperationalError as e:
        print(f"the database at {path} could not be read ({e}); nothing counted")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
