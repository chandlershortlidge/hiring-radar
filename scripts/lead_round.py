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
`Status: finished` when it ends; a comment with no Status line (one written before
HIR-934) counts as working while any of its lines says `result: running`. The run
edits its comment each time a worker or a reviewer reports, so a live run's comment is
never old. A run that died leaves `Status: working` behind; once the comment is older
than `run_alive_minutes` the next start takes over, so a dead run cannot hold the work
for longer than that. `updated` is the comment's last edit as Linear gives it; the
field may also be named `updatedAt`, and `at` or `createdAt`, its creation, is read when
there is no edit time. The first `Status:` line of a comment is the one that counts, and
list, quote, bold and code marks around it are ignored: a model writing a comment adds
them unasked.

`log` must be a list of comments, and a comment that says working must carry one of the
four time fields: a state that was put together wrongly is refused, not read as "no
other run". A time that is there but cannot be read does not count as alive. Two runs at once are
wasteful but safe: a ticket's Linear state is the claim, and the picker never starts a
ticket that is under way. A run that waits for a comment nobody will ever finish is not.

`next`: the round is over; does this run start another?

    {"round": 2, "results": ["merged", "waiting", "not-started"], "repairs": [],
     "rereviews": ["unchanged"], "unstuck": [], "stop": null, "usage_limit": false}

    -> {"again": true, "why": "round 2 moved 2 tickets; reading the state again"}

`results` holds the result word of every ticket line the round wrote in its log.
`repairs`, `rereviews` and `unstuck` each hold one word per repair worker, second
reviewer, and fresh reviewer or worker on a stuck pull request the round started: what
came of it. A pull request that merges frees its area like any other, so these can be a
reason to look again, but only when something changed. `unchanged` is the word for a
pull request left exactly as it was (a reviewer whose label was refused, one that could
not open the ticket): the picker would list it again at once, and a run must not spin
on it. A repair that `failed` does not count either: its next try belongs to the next
hourly start, not to a round minutes later, because two failed repairs park a pull
request until Monday. scripts/lead_pick.py keeps that promise when other work did move
(HIR-982): it never repairs a pull request again in the run its repair failed in, nor
tries a failed fix for a red main again in that run.
`stop` is scripts/lead_pick.py's `stop` for the round. `results` must be a list of the
result words a finished round can hold (merged, merging, failed, waiting, held,
not-started), and the other three lists may also hold `repaired` and `unchanged`;
`running`, any other word, a list that is not a list, and a `round` that is not a whole
number are refused: a round that was not counted properly is not a reason to go on. The
run goes round again unless:

- the Claude plan's usage limit was reached (the next hourly start tries again);
- the picker said stop (the spending cap);
- the round moved nothing: no ticket ran (`not-started` is not a run), and no repair,
  second review or unstuck pull request changed anything. Reading the same state again would pick the same nothing;
- it was round `rounds_max` (config/lead_agent.json). A session's working memory fills
  up; the next hourly start begins with an empty one and carries on.

`gaps`: how long did a live run go without touching its log comment? (HIR-948)

    {"log": [{"body": "<a log comment's text>"}, ...]}

    -> {"rounds": [{"round": "<the comment's heading>", "edits": 7,
                    "longest_gap_minutes": 23}, ...],
        "longest_gap_minutes": 41, "over_30": 2, "not_measured": 5,
        "line": "12 rounds measured; the longest gap between two edits of a round's
                 log was 41 minutes; 2 rounds had a gap over 30 minutes."}

`run_alive_minutes` must be longer than the longest a live run goes between two edits,
or a slow run is taken for dead. Linear keeps only a comment's last edit time, so a run
writes the time of every edit into the comment itself, on the line
`Edits (UTC): 10:30 10:42 11:05`: one `HH:MM` per edit, the post that created the
comment first, the edit that sets `Status: finished` last. A time earlier than the one
before it is the next day (a round that crossed midnight). A comment with no such line
(written before HIR-948) is counted under `not_measured`; one with a time that cannot be
read is refused, so a mistyped line is fixed rather than read as a short gap. A comment
with a single time has no gap and counts as measured with a gap of 0.

Does NOT: talk to Linear or GitHub, start or stop anything, or decide which tickets run
(scripts/lead_pick.py does). Standard library only.

    python scripts/lead_round.py start state.json
    python scripts/lead_round.py next round.json
    python scripts/lead_round.py gaps log.json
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
# `Status: working`, `**Status:** working`, `**Status**: working`, `## Status: working`,
# `- Status: working`, `> Status: working`, `Status : working` and ``Status: `working` ``
# all read the same.
STATUS = re.compile(r"^[ \t*_>`#-]*Status[ \t*_`]*:[ \t*_`]*([a-z]+)", re.MULTILINE | re.IGNORECASE)
# Where a comment's time may be: its last edit first, then its creation.
TIME_FIELDS = ("updated", "updatedAt", "at", "createdAt")
# The result words a finished round's ticket lines can hold (the lead agent's step 7).
RESULT_WORDS = ("merged", "merging", "failed", "waiting", "held", "not-started")
# What may come of a repair, a second review or an unstuck pull request, besides those.
REPAIRED, UNCHANGED = "repaired", "unchanged"
OTHER_WORDS = RESULT_WORDS + (REPAIRED, UNCHANGED)
# A ticket or repair line that is still under way, in a comment written before HIR-934.
RUNNING = re.compile(r"\|\s*result:\s*running\b")
# A ticket line with this result was held back before any work began.
NOT_STARTED = "not-started"
# The line on which a run writes the time of each edit of its log comment (HIR-948).
EDITS = "Edits (UTC):"
EDITS_LINE = re.compile(r"^[ \t*_>`#-]*Edits[ \t]*\(UTC\)[ \t*_`]*:[ \t*_`]*(.*)$", re.MULTILINE)
CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
# A gap longer than this would let the limit drop to 30 minutes (HIR-948's option 2).
SHORT_LIMIT = 30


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
    status = STATUS.search(body or "")
    if status:
        return status.group(1).lower() == "working"
    return bool(RUNNING.search(body or ""))


def start(log, now, alive_minutes):
    """May this run work? `go` is false when another run's log says it is working and
    was updated less than `alive_minutes` ago."""
    moment = _when(now)
    if moment is None:
        raise ValueError(f"`now` cannot be read as a time: {now!r}")
    if not isinstance(log, list) or not all(isinstance(entry, dict) for entry in log):
        raise ValueError("`log` must be a list of comments, each an object with a body")
    youngest = None
    for entry in log:
        if not says_working(entry.get("body")):
            continue
        times = [entry[name] for name in TIME_FIELDS if entry.get(name)]
        if not times:
            raise ValueError(
                "a log comment says a run is working and carries no time "
                f"({', '.join(TIME_FIELDS)}); it cannot be told whether that run is alive"
            )
        updated = _when(times[0])
        if updated is None:
            continue  # there but unreadable: in doubt it is not alive (the module's note)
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


def edit_times(body):
    """The minutes of each edit on a comment's `Edits (UTC):` line, counted from the
    first, or None when the comment has no such line. Raises ValueError on a time that
    cannot be read."""
    found = EDITS_LINE.search(body or "")
    if not found:
        return None
    words = found.group(1).replace(",", " ").replace("`", " ").replace("*", " ").split()
    minutes, day, last = [], 0, None
    for word in words:
        clock = CLOCK.match(word)
        if not clock:
            raise ValueError(f"the line {EDITS!r} holds {word!r}, which is not a time HH:MM")
        of_day = int(clock.group(1)) * 60 + int(clock.group(2))
        if last is not None and of_day < last:
            day += 1  # earlier than the one before: the round crossed midnight
        last = of_day
        minutes.append(day * 24 * 60 + of_day)
    if not minutes:
        raise ValueError(f"the line {EDITS!r} holds no time")
    return minutes


def gaps(log):
    """For each log comment with an `Edits (UTC):` line, the longest gap between two
    edits; and the longest over all of them."""
    if not isinstance(log, list) or not all(isinstance(entry, dict) for entry in log):
        raise ValueError("`log` must be a list of comments, each an object with a body")
    rounds, not_measured = [], 0
    for entry in log:
        body = entry.get("body") or ""
        times = edit_times(body)
        if times is None:
            not_measured += 1
            continue
        longest = max((b - a for a, b in zip(times, times[1:])), default=0)
        heading = next((line.strip(" *") for line in body.splitlines() if line.strip()), "")
        rounds.append({"round": heading, "edits": len(times), "longest_gap_minutes": longest})
    longest = max((r["longest_gap_minutes"] for r in rounds), default=None)
    over = sum(1 for r in rounds if r["longest_gap_minutes"] > SHORT_LIMIT)
    if not rounds:
        line = "No round has written its edit times yet; nothing measured."
    else:
        line = (
            f"{len(rounds)} round{'' if len(rounds) == 1 else 's'} measured; the longest gap "
            f"between two edits of a round's log was {longest} minute{'' if longest == 1 else 's'}; "
            f"{over} round{'' if over == 1 else 's'} had a gap over {SHORT_LIMIT} minutes."
        )
    return {
        "rounds": rounds,
        "longest_gap_minutes": longest,
        "over_30": over,
        "not_measured": not_measured,
        "line": line,
    }


def next_round(round_number, results, repairs, rereviews, unstuck, stop, usage_limit, rounds_max):
    """Does the run start another round, and why or why not."""

    def whole(value, name, least):
        if isinstance(value, bool) or not isinstance(value, int) or value < least:
            raise ValueError(f"`{name}` must be a whole number of {least} or more: {value!r}")
        return value

    def words(value, name, allowed):
        if not isinstance(value, list) or not all(isinstance(word, str) for word in value):
            raise ValueError(f"`{name}` must be a list of result words")
        found = [word.strip().lower() for word in value]
        unknown = [word for word in found if word not in allowed]
        if unknown:
            raise ValueError(
                f"`{name}` holds {unknown[0]!r}; a finished round holds only {', '.join(allowed)}"
            )
        return found

    whole(round_number, "round", 1)
    still = (NOT_STARTED, UNCHANGED)
    ran = sum(1 for word in words(results, "results", RESULT_WORDS) if word != NOT_STARTED)
    moved = (
        ran
        # A failed repair is retried by the next hourly start, not minutes later.
        + sum(1 for w in words(repairs, "repairs", OTHER_WORDS) if w not in (*still, "failed"))
        + sum(1 for w in words(rereviews, "rereviews", OTHER_WORDS) if w not in still)
        + sum(1 for w in words(unstuck, "unstuck", OTHER_WORDS) if w not in still)
    )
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


def pace(now, config):
    """How fast may a run go now (HIR-1149)? Before `slow_until` a run uses `slow_workers`
    and starts nothing while the UTC hour is inside `quiet_hours_utc` (start inclusive, end
    exclusive, wrapping past midnight); from `slow_until` on, `workers` and no quiet hours."""
    moment = _when(now)
    if moment is None:
        raise ValueError(f"`now` cannot be read as a time: {now!r}")
    until = _when(config.get("slow_until")) if config.get("slow_until") else None
    if until is None or moment >= until:
        return {"workers": config.get("workers", 6), "quiet": None}
    begin, end = config.get("quiet_hours_utc") or (None, None)
    hour = moment.hour
    inside = begin is not None and (
        begin <= hour < end if begin < end else (hour >= begin or hour < end)
    )
    quiet = (
        f"Quiet hours until the plan resets ({config['slow_until']}): no run starts between "
        f"{begin:02d}:00 and {end:02d}:00 UTC (HIR-1149)."
        if inside
        else None
    )
    return {"workers": config.get("slow_workers", 3), "quiet": quiet}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="May a lead agent run work, does it go round again, and how long did runs go between edits of their log."
    )
    parser.add_argument("command", choices=("start", "next", "gaps"))
    parser.add_argument("state", nargs="?", default="-", help="JSON file (- = stdin)")
    args = parser.parse_args(argv)

    config = json.loads(CONFIG.read_text())
    text = sys.stdin.read() if args.state == "-" else Path(args.state).read_text()
    state = json.loads(text)
    if args.command == "gaps":
        if "log" not in state:
            parser.error("the state has no log")
        try:
            answer = gaps(state["log"])
        except ValueError as problem:
            parser.error(str(problem))
    elif args.command == "start":
        missing = [key for key in ("now", "log") if key not in state]
        if missing:
            parser.error(
                f"the state has no {' or '.join(missing)}; a run that did not read the "
                "log must not be read as no other run working"
            )
        try:
            answer = start(state["log"], state["now"], config["run_alive_minutes"])
            speed = pace(state["now"], config)
        except ValueError as problem:
            parser.error(str(problem))
        answer["workers"] = speed["workers"]
        if speed["quiet"] and answer["go"]:
            answer = {"go": False, "line": speed["quiet"], "workers": speed["workers"]}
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
        try:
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
            if "now" not in state:
                parser.error(
                    "the round has no now; a round that did not say the time must not be "
                    "read as outside the quiet hours (HIR-1149)"
                )
            quiet = pace(state["now"], config)["quiet"]
        except ValueError as problem:
            parser.error(str(problem))
        if quiet and answer.get("again"):
            answer = {**answer, "again": False, "why": quiet}
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
