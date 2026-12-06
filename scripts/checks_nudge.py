"""Which open pull requests the lead agent nudges because their checks never started
(HIR-586).

On 2 Dec a pull request's checks never started after two branch updates; reopening it did
not start them, an empty commit did. A pull request with no checks cannot merge, and
nothing noticed. GitHub's service that starts the checks has had several slow-start
incidents this year, so the lead agent looks on every run (.claude/skills/lead-agent,
step 3) and this script decides, so the limits are code with tests.

For each open pull request it answers one of:

- `nudge`: its newest commit has no check runs at all and was pushed 15 or more minutes
  ago. The lead agent pushes an empty commit titled "Re-run checks: none started" to its
  branch. Reopening the pull request is not enough (2 Dec).
- `label`: the same, but two such empty commits already sit on top of the real change and
  checks still have not started. The lead agent labels it `needs-chandler` and logs the
  one-line `line`; no third empty commit.
- `leave`: anything else, with why: checks exist (queued, in progress or done: slow is not
  stuck), the push is under 15 minutes old, or it is already labelled `needs-chandler`.

"At most twice per commit" is counted from the branch itself, so no run has to remember
another: the number of nudge commits stacked on top of the newest real commit. A new real
commit resets the count.

Input, one JSON object (a file path, or stdin):

    {"now": "2026-12-04T06:00:00Z",
     "prs": [{"pr": 340, "ticket": "HIR-550", "labels": ["sent-back"],
              "pushed_at": "2026-12-04T05:30:00Z", "check_runs": 0,
              "subjects": ["Re-run checks: none started", "HIR-550 step 2: ..."]}, ...]}

`pushed_at` is the committer date of the newest commit; `check_runs` the `total_count`
GitHub gives for that commit's check runs; `subjects` the first lines of the branch's
newest commits, newest first (three are enough). `now` is required: a run that did not
say when it looked must not be read as "everything is old".

Output: {"nudge": [{"pr", "ticket", "try"}], "label": [{"pr", "ticket", "line"}],
"leave": [{"pr", "why"}]}.
"""

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

NUDGE_TITLE = "Re-run checks: none started"
WAIT = timedelta(minutes=15)
MAX_NUDGES = 2


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def nudges_on_top(subjects: list[str]) -> int:
    """How many nudge commits sit on top of the newest real commit."""
    count = 0
    for subject in subjects:
        if subject.strip() != NUDGE_TITLE:
            break
        count += 1
    return count


def decide(prs: list[dict], now: str) -> dict:
    when = _time(now)
    answer = {"nudge": [], "label": [], "leave": []}
    for pr in prs:
        n = pr["pr"]
        if pr.get("check_runs", 0) > 0:
            answer["leave"].append({"pr": n, "why": "its checks have started (slow is not stuck)"})
            continue
        if when - _time(pr["pushed_at"]) < WAIT:
            answer["leave"].append({"pr": n, "why": "pushed under 15 minutes ago"})
            continue
        if "needs-chandler" in pr.get("labels", []):
            answer["leave"].append({"pr": n, "why": "already waiting for Chandler"})
            continue
        done = nudges_on_top(pr.get("subjects", []))
        if done >= MAX_NUDGES:
            answer["label"].append(
                {
                    "pr": n,
                    "ticket": pr.get("ticket"),
                    "line": f"#{n}: GitHub isn't starting its checks; two empty commits did not start them.",
                }
            )
        else:
            answer["nudge"].append({"pr": n, "ticket": pr.get("ticket"), "try": done + 1})
    return answer


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Which open pull requests to nudge because their checks never started."
    )
    parser.add_argument(
        "state", nargs="?", default="-", help="JSON file with now and prs (- = stdin)"
    )
    args = parser.parse_args(argv)
    text = sys.stdin.read() if args.state == "-" else Path(args.state).read_text()
    state = json.loads(text)
    if "now" not in state:
        parser.error(
            "the state has no now; a run that did not say when it looked must not be "
            "read as everything being old"
        )
    print(json.dumps(decide(state.get("prs", []), state["now"]), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
