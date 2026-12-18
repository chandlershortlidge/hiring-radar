"""Which pull requests the lead agent tells Chandler about on his phone, now (HIR-819).

From 13 to 15 Dec one pull request clashed with main and held back every ticket the lead
agent picked that touched the same files. Every run wrote it under "Needs you" in the
log, and every run also wrote "Not a 'tell Chandler now' case". Nothing reached his
phone; he found out two days later by asking why a ticket had not moved. This script is
the rule that would have told him, as code with tests, for the same reason
scripts/lead_pick.py holds the picking rules: the lead agent is a model following
instructions, and "tell him" must not be skippable.

One JSON object in (a file path, or stdin), one out:

    {"now": "2026-12-14T13:40:00Z",
     "held": {"574": ["HIR-791", "HIR-766"]},
     "log": [{"createdAt": "2026-12-14T09:37:25Z", "body": "<a log comment's text>"}, ...]}

    -> {"ping": [{"pr": 574, "since": "2026-12-12T17:35:10+00:00", "hours": 44,
                  "tickets": ["HIR-791", "HIR-766"]}],
        "skipped": [],
        "line": "Pinged Chandler: #574 (sent 2026-12-14 14:40 Berlin time)"}

`held` is this round's: for each open pull request, the tickets this round picked that
were held back (`not-started`) because they change files that pull request changes. A
pull request that held back nothing is left out, or given an empty list. `log` is the
earlier comments on the "Lead agent log" issue; this round's own comment may be in it
and is ignored, as is any other comment that still says `Status: working`.

A pull request is pinged when all three hold:

- it holds back at least one picked ticket in this round;
- it has been in the log as a problem for 24 hours or more: the oldest finished log
  comment that names it (`#574`) as a problem is at least 24 hours old. As a problem
  means under "Needs you" (that line, or the list that follows it), on the "Held back
  by:" line, or on a repair or check-fix line whose result is `failed` or `waiting`. A
  mention anywhere else (opened, repaired, unstuck, "Decided for you … (PR #574)") is
  not one: the pull request was not stuck then (HIR-1101, review). The clock starts
  when the pull request first became a problem the log had to mention, not when the
  first ticket happened to be picked behind it. That is how the
  13–15 Dec log gives a ping on 14 Dec: the clash began on 13 Dec, the first ticket held
  behind it was picked at 02:30 on 14 Dec. A log comment that does not name it as a problem
  does not start the clock again (HIR-1101): a round that only ran a repair, or wrote "Held back
  by: nothing", says nothing about a pull request that is open and holding work back
  now. A pull request number is never reused, so one that holds work back now has been
  open since the log first named it as a problem (only a closed and reopened one is counted from its
  first opening);
- no message for it has gone out today (Europe/Berlin): no log comment holds a
  `Pinged Chandler:` line naming `#574` that was sent today. The line this script
  writes carries the Berlin day and time it was decided, which is when the message goes
  out, so a round that began before midnight and sent after it counts for the new day
  (HIR-1101). An older line with no date counts for the day the comment was created and
  for the day it was last edited (`updatedAt`), whichever applies: a message from a
  round that crossed midnight is never sent twice.

`hours` is how long the pull request has been in the log as a problem (stuck), not how
long it has held work back: it may have held nothing back for most of that time. The message says so.

`line` is that log line for this round, or null when nothing is to be sent. The run
writes it only once the message has gone out.

Does NOT: send anything, talk to Linear or GitHub, or write the message (the lead-agent
skill, "Telling Chandler now", fixes its shape). Standard library only.

    python scripts/lead_ping.py state.json
"""

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_round import says_working  # noqa: E402  (the same reading of `Status:`)

BERLIN = ZoneInfo("Europe/Berlin")
HOURS = 24
# Where a comment's creation time may be; its last edit only when there is no other.
TIME_FIELDS = ("createdAt", "at", "updated", "updatedAt")
# Where a comment's last edit time may be.
EDIT_FIELDS = ("updatedAt", "updated")
TICKET = re.compile(r"^HIR-\d+$")
PING_LINE = re.compile(r"^[ \t*_>`-]*Pinged Chandler[ \t*_`]*:", re.IGNORECASE)
SENT_DAY = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
# The log's "Needs you" section: its line, and the list under it until the next line the
# log format starts with a heading of its own (the lead-agent skill, step 7).
NEEDS_YOU = re.compile(r"^[ \t*_]*Needs you[ \t*_]*:", re.IGNORECASE)
NEXT_SECTION = re.compile(
    r"^[ \t*_]*(?:(?:Status|Edits|Launch blockers|Parts of the code held|Held|Waited"
    r"|Decided for you|Sorted|Queue|Unstuck|Held back by|Pinged Chandler|Usage limit"
    r"|Design review|Notes for the next run|Paused)[ \t*_]*(?:\([^)]*\))?[ \t*_]*:"
    r"|-[ \t]*(?:HIR-\d|repair\b|check-fix\b)|\*\*Lead agent log)",
    re.IGNORECASE,
)
HELD_BACK_BY = re.compile(r"^[ \t*_]*Held back by[ \t*_]*:", re.IGNORECASE)
STUCK_REPAIR = re.compile(
    r"^[ \t]*-[ \t]*(?:repair|check-fix)\b.*\|[ \t]*result:[ \t]*(?:failed|waiting)\b",
    re.IGNORECASE,
)


def _when(text):
    try:
        when = datetime.datetime.fromisoformat(str(text or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)


def _names(body, pr):
    return re.search(rf"#{pr}(?!\d)", body or "") is not None


def _names_as_problem(body, pr):
    """Whether this log comment names `pr` as stuck: under "Needs you", on the "Held
    back by:" line, or on a repair or check-fix line that failed or waits."""
    needs_you = False
    for line in (body or "").splitlines():
        if NEEDS_YOU.match(line):
            needs_you = True
        elif NEXT_SECTION.match(line):
            needs_you = False
        if not _names(line, pr):
            continue
        if needs_you or HELD_BACK_BY.match(line) or STUCK_REPAIR.match(line):
            return True
    return False


def _ping_days(body, pr, created, edited):
    """The Berlin days on which a message about `pr` went out, by this comment's
    `Pinged Chandler:` lines. A line with its date gives that day; one without (written
    before HIR-1101) gives the day the comment was created and the day it was last edited."""
    days = set()
    for line in (body or "").splitlines():
        if not PING_LINE.match(line) or not _names(line, pr):
            continue
        dated = SENT_DAY.search(line)
        if dated:
            try:
                days.add(datetime.date.fromisoformat(dated.group(1)))
                continue
            except ValueError:
                pass
        days.update(when.astimezone(BERLIN).date() for when in (created, edited) if when)
    return days


def _comments(log):
    if not isinstance(log, list) or not all(isinstance(entry, dict) for entry in log):
        raise ValueError("`log` must be a list of comments, each an object with a body")
    read = []
    for entry in log:
        times = [entry[name] for name in TIME_FIELDS if entry.get(name)]
        if not times:
            raise ValueError(
                f"a log comment carries no time ({', '.join(TIME_FIELDS)}); "
                "it cannot be told how long a pull request has been in the log"
            )
        when = _when(times[0])
        if when is None:
            raise ValueError(f"a log comment's time cannot be read: {times[0]!r}")
        edits = [entry[name] for name in EDIT_FIELDS if entry.get(name)]
        edited = _when(edits[0]) if edits else None
        read.append((when, edited, entry.get("body") or ""))
    return sorted(read, key=lambda pair: pair[0])


def _held(held):
    if not isinstance(held, dict):
        raise ValueError("`held` must map each pull request number to the tickets it held back")
    out = {}
    for key, tickets in held.items():
        pr = str(key).lstrip("#")
        if not pr.isdigit():
            raise ValueError(f"`held` has {key!r}; a pull request is given by its number")
        if not isinstance(tickets, list) or not all(
            isinstance(t, str) and TICKET.match(t) for t in tickets
        ):
            raise ValueError(f"`held` for #{pr} must be a list of ticket ids (HIR-n)")
        if tickets:
            out[int(pr)] = tickets
    return out


def decide(now, held, log):
    """The pull requests to tell Chandler about now, and the log line that records it."""
    moment = _when(now)
    if moment is None:
        raise ValueError(f"`now` cannot be read as a time: {now!r}")
    holding = _held(held)
    comments = [(when, edited, body) for when, edited, body in _comments(log) if when <= moment]
    finished = [(when, body) for when, _, body in comments if not says_working(body)]
    today = moment.astimezone(BERLIN).date()
    ping, skipped = [], []
    for pr in sorted(holding):
        named = [when for when, body in finished if _names_as_problem(body, pr)]
        since = named[0] if named else moment
        hours = int((moment - since).total_seconds() // 3600)
        if any(today in _ping_days(body, pr, when, edited) for when, edited, body in comments):
            skipped.append({"pr": pr, "why": "already pinged today"})
        elif moment - since < datetime.timedelta(hours=HOURS):
            skipped.append({"pr": pr, "why": f"in the log for {hours} hours, under {HOURS}"})
        else:
            ping.append(
                {"pr": pr, "since": since.isoformat(), "hours": hours, "tickets": holding[pr]}
            )
    sent = moment.astimezone(BERLIN).strftime("%Y-%m-%d %H:%M")
    line = (
        "Pinged Chandler: " + ", ".join(f"#{p['pr']}" for p in ping) + f" (sent {sent} Berlin time)"
        if ping
        else None
    )
    return {"ping": ping, "skipped": skipped, "line": line}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Which pull requests holding back work the lead agent tells Chandler about now."
    )
    parser.add_argument("state", nargs="?", default="-", help="JSON file (- = stdin)")
    args = parser.parse_args(argv)
    text = sys.stdin.read() if args.state == "-" else Path(args.state).read_text()
    state = json.loads(text)
    missing = [key for key in ("now", "held", "log") if key not in state]
    if missing:
        parser.error(
            f"the state has no {' or '.join(missing)}; a round that did not look must "
            "not be read as nothing to tell"
        )
    try:
        answer = decide(state["now"], state["held"], state["log"])
    except ValueError as problem:
        parser.error(str(problem))
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
