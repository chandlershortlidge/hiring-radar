"""Whether a lead agent run may work at all, and whether it goes round again (HIR-934).

Until HIR-934 the lead agent ran once per clock time, started one batch and ended; until
the next clock time nothing new started, whatever was waiting in Todo (Chandler, 16 Dec:
"This should not be running on any kind of a timer"). Now a run works in rounds: when a
round's batch has finished it reads the state again and starts the next batch, until
nothing can start. A clock still starts a run every hour, as a safety net only, so two
runs can meet. This script holds the two rules that keeps safe, as code with tests, for
the same reason scripts/lead_pick.py holds the picking rules: the lead agent is a model
following instructions, and a "never" must not be skippable.

Two commands, each reading one JSON object (a file path, or stdin) and printing one.

`start`: may this run work, or is another lead agent run alive?

    {"now": "2026-12-16T10:31:00Z",
     "log": [{"updated": "2026-12-16T10:05:00Z", "body": "<a log comment's text>"}, ...]}

    -> {"go": false, "line": "Another lead agent run is working (its log was last
        updated 26 minutes ago); nothing started."}

A run is alive when its log comment says it is still working and was updated less than
`run_alive_minutes` ago (config/lead_agent.json). "Still working" is the line
`Status: working`, which a run writes when it starts and replaces with
`Status: finished` when it ends (bold marks around the word or the line are read too:
a model writing a comment adds them unasked); a comment with no Status line (one written before
HIR-934) counts as working while any of its lines says `result: running`. The run
edits its comment each time a worker or a reviewer reports, so a live run's comment is
never old. A run that died leaves `Status: working` behind; once the comment is older
than `run_alive_minutes` the next start takes over, so a dead run cannot hold the work
for longer than that. `updated` is the comment's last edit as Linear gives it
(`updatedAt`; `at`, its creation, is read when there is none).

A comment whose time cannot be read does not count as alive. Two runs at once are
wasteful but safe: a ticket's Linear state is the claim, and the picker never starts a
ticket that is under way. A run that waits for a comment nobody will ever finish is not.

`next`: the round is over; does this run start another?

    {"round": 2, "results": ["merged", "waiting", "not-started"], "repairs": 0,
     "rereviews": 0, "unstuck": 0, "stop": null, "usage_limit": false}

    -> {"again": true, "why": "round 2 moved 2 tickets; reading the state again"}

`results` holds the result word of every ticket line the round wrote in its log,
`repairs` and `rereviews` how many repair workers and second reviewers it started,
`unstuck` how many fresh reviewers and workers it started on stuck pull requests (a
stuck pull request that merges frees its area like any other).
`stop` is scripts/lead_pick.py's `stop` for the round. The run goes round again unless:

- the Claude plan's usage limit was reached (the next hourly start tries again);
- the picker said stop (the spending cap);
- the round moved nothing: no ticket ran (`not-started` is not a run), no repair, no
  second review, nothing unstuck. Reading the same state again would pick the same nothing;
- it was round `rounds_max` (config/lead_agent.json). A session's working memory fills
  up; the next hourly start begins with an empty one and carries on.

Does NOT: talk to Linear or GitHub, start or stop anything, or decide which tickets run
(scripts/lead_pick.py does). Standard library only.

    python scripts/lead_round.py start state.json
    python scripts/lead_round.py next round.json
"""

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config" / "lead_agent.json"

# The line a run's log comment carries while the run is alive, and after it ended.
WORKING = "Status: working"
FINISHED = "Status: finished"
# `Status: working`, `**Status:** working` and `**Status: working**` all read the same.
STATUS = re.compile(r"^[\s*_]*Status:[\s*_]*([a-z]+)", re.MULTILINE | re.IGNORECASE)
# A ticket or repair line that is still under way, in a comment written before HIR-934.
RUNNING = re.compile(r"\|\s*result:\s*running\b")
# A ticket line with this result was held back before any work began.
NOT_STARTED = "not-started"


def _when(text):
    """A time as Linear writes it, or None when it cannot be read. One with no zone is
    read as UTC."""
    try:
        when = datetime.datetime.fromisoformat(str(text or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)


def says_working(body):
    """Does this log comment say its run is still going?"""
    status = STATUS.findall(body or "")
    if status:
        return status[-1].lower() == "working"
    return bool(RUNNING.search(body or ""))


def start(log, now, alive_minutes):
    """May this run work? `go` is false when another run's log says it is working and
    was updated less than `alive_minutes` ago."""
    moment = _when(now)
    if moment is None:
        raise ValueError(f"`now` cannot be read as a time: {now!r}")
    youngest = None
    for entry in log or []:
        if not says_working(entry.get("body")):
            continue
        updated = _when(entry.get("updated") or entry.get("at"))
        if updated is None:
            continue  # in doubt it is not alive: see the module's note
        age = (moment - updated).total_seconds() / 60
        if age < alive_minutes and (youngest is None or age < youngest):
            youngest = age
    if youngest is None:
        return {"go": True, "line": "No other lead agent run is working."}
    minutes = max(0, int(youngest))
    return {
        "go": False,
        "line": (
            "Another lead agent run is working (its log was last updated "
            f"{minutes} minute{'' if minutes == 1 else 's'} ago); nothing started."
        ),
    }


def next_round(round_number, results, repairs, rereviews, unstuck, stop, usage_limit, rounds_max):
    """Does the run start another round, and why or why not."""
    ran = sum(1 for word in results or [] if str(word).strip().lower() != NOT_STARTED)
    moved = ran + int(repairs or 0) + int(rereviews or 0) + int(unstuck or 0)
    if usage_limit:
        why = "the usage limit was reached; the next hourly start tries again"
    elif stop:
        why = f"{stop}; the next hourly start looks again"
    elif moved == 0:
        why = "the round moved nothing, so there is nothing more to start; the next hourly start looks again"
    elif round_number >= rounds_max:
        why = (
            f"round {round_number} was this run's last (the limit is {rounds_max}); "
            "the next hourly start carries on with a fresh memory"
        )
    else:
        return {
            "again": True,
            "why": f"round {round_number} moved {moved} "
            f"ticket{'' if moved == 1 else 's'} or pull request{'' if moved == 1 else 's'}; "
            "reading the state again",
        }
    return {"again": False, "why": why}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="May a lead agent run work, and does it go round again."
    )
    parser.add_argument("command", choices=("start", "next"))
    parser.add_argument("state", nargs="?", default="-", help="JSON file (- = stdin)")
    args = parser.parse_args(argv)

    config = json.loads(CONFIG.read_text())
    text = sys.stdin.read() if args.state == "-" else Path(args.state).read_text()
    state = json.loads(text)
    if args.command == "start":
        missing = [key for key in ("now", "log") if key not in state]
        if missing:
            parser.error(
                f"the state has no {' or '.join(missing)}; a run that did not read the "
                "log must not be read as no other run working"
            )
        answer = start(state["log"], state["now"], config["run_alive_minutes"])
    else:
        missing = [
            key
            for key in (
                "round",
                "results",
                "repairs",
                "rereviews",
                "unstuck",
                "stop",
                "usage_limit",
            )
            if key not in state
        ]
        if missing:
            parser.error(
                f"the round has no {' or '.join(missing)}; a round that was not counted "
                "must not be read as a reason to go on"
            )
        answer = next_round(
            state["round"],
            state["results"],
            state["repairs"],
            state["rereviews"],
            state["unstuck"],
            state["stop"],
            state["usage_limit"],
            config["rounds_max"],
        )
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
