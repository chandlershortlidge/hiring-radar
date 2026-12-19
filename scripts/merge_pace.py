"""Merges into main per hour, and how many merged without their checks being run again.

HIR-1035. The merger (scripts/merge_reviewed.py) merges a reviewed pull request that is
behind main as it is when it shares no file with what main changed since it branched off,
and re-checks only the ones that do. This script shows whether that pays: how many merges
landed in each hour, and how many of them skipped a re-check. The lead agent copies its
line into the run's log, every round (.claude/skills/lead-agent/SKILL.md, step 7).

Read from main's own history, so nothing new is stored: a merge commit's first parent is
main as it was, its second the pull request's head. When main as it was is an ancestor of
the head, the branch had been brought up to date, and its checks ran on what merged. When
it is not, the pull request merged as it was: a re-check skipped.

    python3 scripts/merge_pace.py [--ref origin/main] [--hours 24]

Prints one JSON object, {"line": ...}. Does NOT fetch, merge, or call GitHub or a model.
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone


def pace(merges, now, hours=24):
    """{"merges", "skipped", "by_hour", "line"} for `merges`, a list of (when, skipped):
    an aware datetime and whether that merge skipped its re-check. Only the last `hours`
    before `now` count; `by_hour` maps "HH" (UTC) to a count, in time order."""
    since = now - timedelta(hours=hours)
    recent = sorted((w.astimezone(timezone.utc), s) for w, s in merges if since < w <= now)
    by_hour = Counter(w.strftime("%H") for w, _ in recent)
    order = list(dict.fromkeys(w.strftime("%H") for w, _ in recent))
    skipped = sum(1 for _, s in recent if s)
    if not recent:
        line = f"Merges into main, last {hours} hours: none."
    else:
        busiest = max(order, key=lambda h: by_hour[h])
        line = (
            f"Merges into main, last {hours} hours: {len(recent)}, about "
            f"{round(len(recent) / hours, 1):g} an hour (busiest: {by_hour[busiest]} at "
            f"{busiest}:00 UTC). {skipped} of them merged without their checks being run "
            "again, because nothing they changed had changed on main."
        )
    return {
        "merges": len(recent),
        "skipped": skipped,
        "by_hour": {h: by_hour[h] for h in order},
        "line": line,
    }


def _git(*args, check=True):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=check)


def read_merges(ref, hours, now):
    """(when, skipped) for each merge on `ref`'s first-parent line in the window."""
    since = (now - timedelta(hours=hours)).isoformat()
    out = _git("log", ref, "--first-parent", "--merges", f"--since={since}", "--format=%H %P %cI")
    merges = []
    for row in out.stdout.splitlines():
        parts = row.split()
        if len(parts) < 4:
            continue
        main_before, head, when = parts[1], parts[2], parts[-1]
        up_to_date = _git("merge-base", "--is-ancestor", main_before, head, check=False)
        merges.append((datetime.fromisoformat(when), up_to_date.returncode != 0))
    return merges


def main(argv=None, now=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--hours", type=int, default=24)
    args = ap.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    print(json.dumps(pace(read_merges(args.ref, args.hours, now), now, args.hours)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
