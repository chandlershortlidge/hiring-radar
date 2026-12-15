"""Give the open jobs stored with only a job board's summary their full posting text (HIR-667).

What a match needs, and what is kept to undo it: app/full_text.py. This is the way to run it
over the stored jobs, through the repair workflow (.github/workflows/repair.yml).

Without --apply (the dry run) it sends the searches, at most two per job and newest first, keeps each
answer on the server's disk, changes nothing in the database, and prints one line per job: the
match with its evidence, or why there is none, and last the reasons counted, the boards that
still sent summaries and the hit rate. With --apply it sends
no search at all: it stores the matches from the kept answers. So the workflow's dry run, its
trial on a copy and the live run share the same requests, and what is applied is
what the dry run printed. A job not looked up yet is left alone.

Searches stop at --limit, after --minutes (the workflow has 17 for everything), or when this
month's allowance is used up. Running the dry run again continues with the rest.

Needs JSEARCH_API_KEY and JSEARCH_HOST for the dry run, as the daily poll does. Deletes no job,
merges none, calls no model: a job with a new text is read by the next hourly catch-up.

    uv run python scripts/fill_full_texts.py                     # dry run
    uv run python scripts/fill_full_texts.py --apply
    uv run python scripts/fill_full_texts.py --undo 123 --apply  # put a summary back
"""

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, full_text, poll  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="store the matches already looked up")
    ap.add_argument("--limit", type=int, default=700, help="most searches this run sends")
    ap.add_argument("--minutes", type=float, default=9, help="stop searching after this long")
    ap.add_argument("--undo", type=int, metavar="JOB", help="put this job's summary back")
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    if args.undo is not None:
        if not args.apply:
            print(f"would put the summary of job {args.undo} back; add --apply to do it")
            return 0
        done = full_text.restore(conn, args.undo, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        print(f"job {args.undo}: " + ("summary put back" if done else "nothing to undo"))
        return 0 if done else 1
    allowed = poll.full_text_allowance(conn, now.strftime("%Y-%m"))
    ask = 0 if args.apply else min(args.limit, allowed)
    if not args.apply:
        print(f"this month still allows {allowed} searches; this run sends at most {ask}")
        if ask and not os.environ.get("JSEARCH_API_KEY"):
            print("STOPPED: JSEARCH_API_KEY is not set here, so nothing can be looked up")
            return 1
    result = full_text.run(conn, max_requests=ask, write=args.apply, minutes=args.minutes)
    if not args.apply:
        print("publishers left out of the searches: " + ", ".join(result.excluded or ["none"]))
        sent = ", ".join(f"{name} {n}" for name, n in result.summaries_from.most_common(12))
        print("short texts still came from: " + (sent or "nobody"))
    print("without a safe match, by reason: " + result.reasons())
    print(("applied: " if args.apply else "dry run, nothing stored: ") + result.line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
