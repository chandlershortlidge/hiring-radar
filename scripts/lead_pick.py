"""Which tickets the lead agent may start in this run (HIR-266, HIR-280), which of
the decisions waiting for Chandler go into Monday's comment (HIR-277), under which of its
two headings (HIR-297), which of them are decided for him instead of asked (HIR-315),
which pull requests that collide with main it may have repaired (HIR-305), and which
pull requests that were sent back and then fixed get a fresh reviewer (HIR-358),
which pull requests whose passed label was refused get one (HIR-942), which pull
requests whose check failed after their worker ended get a fresh worker (HIR-985), and
what holds each part of the code.

The lead agent (.claude/skills/lead-agent) is a model following instructions. Its hard
limits are here instead, as code with tests, so a "never" cannot be skipped
(DECISIONS 2026-11-12, HIR-266). The agent gathers the tickets and its own log from
Linear, hands them to this script, and starts exactly what it answers.

There is no fixed number of tickets per run or per day (Chandler, 2026-11-12, HIR-280):
every ticket that can run without him is started, unless one of these says no.

It answers no to:

- a ticket that is not in Todo, or is blocked by an open ticket;
- a ticket labelled `attended`, `hands-on` or `parked`;
- a ticket that has already failed twice (two failures go to Monday's summary, never a
  third try);
- a ticket that failed less than FAIL_WAIT_HOURS (12) hours ago (HIR-934, HIR-982):
  since a run goes round after round, its second try would otherwise come minutes after
  its first, against the same red check or the same overloaded machine, and two failures
  park a ticket. The hours are counted from the time of the log comment that holds the
  failure, not from the date: before HIR-982 a failure at 23:50 was tried again at 00:15.
  The repair for a red check waits less: while the main branch or the robot visitor is
  red nothing else may start, so it is only kept from a second try in the same run
  (`run_started`); the next hourly start tries again;
- a ticket whose spend is unknown, or would pass what is left of the day's cap. A ticket
  that makes the model re-read the stored jobs (`rereads`) and has no spend of its own is
  priced at the measured cost of a full re-read (`reread_cost`, HIR-1003): the most any
  one change can re-read. With no measurement from the last REREAD_COST_HOURS hours it is
  held, and the reason says the measurement is missing, which is the lead agent's to
  fix, not Chandler's;
- a ticket in a locked area (LOCKED_AREAS: how postings are read, the skill list, the
  server) where another ticket is already being worked (a worker is on it, or it has an
  open pull request not yet merged) or was picked earlier in this run: those changes
  cost money or touch the live server, so they run one after the other. A ticket under
  way that is only waiting (for a server run, a check after a deploy, or Chandler's
  answer) holds nothing (HIR-1020): on 17 Dec such tickets kept whole parts of the code
  shut for a day. Every other area runs as many tickets together as are ready;
  a clash with main is fixed afterwards by the repair step, as in Chandler's CLI sessions
  (HIR-1021);
- a ticket that names a likely file (`files`) another ticket under way, or one picked
  earlier in this run, also names (HIR-1027): two pull requests changing one file clash,
  and every merge then sends the other back through its checks. It waits for the first to
  merge; everything else starts. A ticket with no `files` shares none. The repair for a
  red check is never held by this rule: nothing else may start until it is done;
- a ticket likely to add a decision for Chandler to think about, while the decisions
  already waiting for him to think about, plus the likely ones picked in this run, are at
  the limit (10). Recommendations waiting for his yes do not count (HIR-297);
- a second ticket in one day that makes the model re-read the stored jobs;
- every ticket that is not a repair, while the main branch's checks or the robot visitor
  are red; except that a red robot visitor holds nothing back when at least one of its
  tickets is open and every one is labelled `attended`, waiting for Chandler (HIR-304):
  a break only he can unblock gains nothing from a freeze;
- every ticket that is not a fix, while fixes-only mode is on (HIR-341): the Christmas
  break, one line in config/lead_agent.json, read through app/fixes_only.py. A fix is a
  ticket labelled `Bug`, or the repair for a red check;
- everything, when the daily cap is zero or already spent.

A run that hit the Claude plan's usage limit does not stop later runs: the limit resets
within hours, so the next run simply tries again (Chandler, 26 Nov).

Order among the rest: a ticket labelled `launch-blocker` first (HIR-921: Chandler, 16 Dec,
"launch when that list is empty"), then the launch order's rule among each group:
milestone, then bugs a visitor would notice, then priority, then oldest. A launch blocker
labelled `attended` is still Chandler's and is never picked; it is only counted.

Every answer has `launch_blockers` (HIR-921): the open tickets labelled `launch-blocker`
among `tickets`, as `open`, `in_progress` (In Progress or In Review), `waiting` (labelled
`attended`: his), `ids`, and `line`, the sentence the run's log carries near its top:
"Launch blockers: N open (N in progress, N waiting for you)". The agent hands over every
open launch blocker, whatever its state, so the count is whole.

Input, one JSON object (a file path, or stdin):

    {"today": "2026-11-12",
     "decisions_waiting": 4,
     "red": ["the robot visitor"],
     "approvals_waiting": 9,
     "decisions": [{"id": "HIR-131", "kind": "think", "labels": ["attended"],
                    "answered": false, "blocks_milestone": true, "blocks_todo": false,
                    "since": "2026-11-03"}, ...],
     "log": [{"date": "2026-11-11", "body": "<a log comment's text>"}, ...],
     "tickets": [{"id": "HIR-197", "state": "Todo", "labels": ["autopilot", "Bug"],
                  "blocked": false, "milestone_rank": 0, "visitor_bug": true,
                  "priority": 2, "created": "2026-11-05", "area": "web-chart",
                  "est_eur": 0, "may_add_decision": false, "rereads": false,
                  "repair": false, "files": ["web/src/Chart.tsx"]}, ...]}

`decisions_waiting` is how many decisions are waiting for Chandler to think about now
(AGENTS.md "What Chandler is asked", "Big calls come in two kinds"); the agent counts them
(its skill says how). `approvals_waiting`, optional, is how many recommendations are
waiting for his yes: it holds nothing back and only appears in Monday's sentence. `red` names each check that is failing (the main
branch's checks, the robot visitor); empty when all are green. Both are required: a run
that did not look must not be read as "nothing waiting, nothing red".

`tickets` holds every ticket in Todo and every ticket under way (In Progress, In Review):
the ones under way are never picked, but each that is being worked holds its area
(HIR-1020). A ticket under way carries `worker` (true when a run is working on it now)
and `open_pr` (true when it has an open pull request, not yet merged). Both false: it is
only waiting, and its area and its likely files are free. Either left out or null: nobody looked, and it holds its area
as before HIR-1020, because two paid re-reads or two server changes at once cost more
than a ticket that waits one more round; `held.waited` then names it. `milestone_rank` is the
ticket's place in the launch-order document (0 = "always on", then 1, 2, ... by
milestone). `priority` is Linear's (1 Urgent ... 4 Low, 0 none). `est_eur` is the
model-call spend starting the ticket would cause; null when it cannot be known.
`reread_cost`, optional, is the newest comment the repair workflow posted for
scripts/reread_cost_live.py, as `{"posted": <its time, as Linear gives it>, "text": <its
body>}` (HIR-1003). A ticket with `rereads` true and `est_eur` null is then priced at its
figure. Left out, or older than REREAD_COST_HOURS, such a ticket is held as before.
`files`, optional, is the two or three files the ticket will most likely change, as the
lead agent wrote them on the ticket when it sorted it (HIR-1027), paths from the
repository's root. Left out or empty, the ticket shares a file with nothing.
`may_add_decision` is whether the work is likely to end on a decision for Chandler to
think about; left out, it counts as true. `rereads` is whether merging it makes the model re-read the
stored jobs. `repair` marks every open ticket that fixes what `red` names (for the
robot visitor, every one it filed), whatever its state: an `attended` one waiting for Chandler sits in Backlog and is
handed over too, so the run can see that the only fix left is his (HIR-304).

`decisions` is optional: the open `attended` tickets, handed over by every run since
HIR-315 (before it, only by the run that writes Monday's "Decisions waiting for you"
comment, HIR-277). `kind` is `think` (a big call he
works out, because doing so teaches a skill he would be hired for), `approve` (any other
big call: a recommendation he says yes or no to) or `yours` (work he does with an agent:
an eval session, a cost session). Left out, or the older `question`, it is `approve`: when
unsure, his time for thinking is not spent (HIR-297). `answered` is true once he has answered and the lead agent has
recorded it on the ticket. `blocks_milestone`: the ticket is in the launch order's current
milestone, or blocks a ticket that is. `blocks_todo`: it blocks a ticket in Todo. `since`
is the day the ticket was filed. `asked`, optional, is when the question was first put
to him: the comment that @mentions him with it, or the Monday comment that listed it,
whichever came first; a full Linear timestamp, or a bare day. Left out, it has not been
put to him yet. `needs_him`, optional, is true for a recommendation that is never taken
without his yes: a spend above his limit, or real money outside the daily cap (AGENTS.md
"What Chandler is asked", item 5). Left out altogether, the answer has no
`monday_decisions`: a run that did not look must not be read as "No decisions waiting".

Not every waiting decision is asked (HIR-315). A recommendation to approve is decided by
the senior agent on its own recommendation, unless it `needs_him` or `deletes_jobs`. A
decision to think about is his for 24 hours (HIR-826): once it has been listed for him
(`asked`, a day or a full Linear timestamp) and 24 hours have passed with no answer, it is
decided the same way. `deletes_jobs`, optional, is true for a question about deleting
stored jobs: like a spend that `needs_him`, it is never decided for him. The state may
carry `now`, the moment of the run; left out, the script reads the clock when `today` is
today, and otherwise counts from the start of `today`. The script only says which; the
senior agent does the deciding and may still say a call is his.

`answers` is optional too: one entry per open `attended` ticket that carries a question
an agent put to Chandler, as `{"id", "question_at", "comments": [{"at", "body"}, ...]}`.
`question_at` is when the newest such question was posted (the comment that @mentions
him, or the Monday comment that listed the ticket), `at` when each comment was; both as
Linear gives them. The answer then has `answer_candidates`: per ticket, the comments
that are newer than the question and are not an agent's own. None means he has not
answered; one or more means the agent reads them and judges.

`collided` is optional as well: the open pull requests GitHub reports as conflicted with
main (HIR-305), each as `{"pr": 186, "ticket": "HIR-232", "labels": [the ticket's],
"pr_labels": [the pull request's], "rules": false, "live": false}`. `rules` is whether
the pull request changes the agents' own rules (a fact for the log; since HIR-610 it is
not a reason to wait for Chandler); `live` is whether a run may still be
working on it (a push in the last hour, or a log line still `running`); left out, it
counts as true. The answer then has `repairs`: `start`, the pull requests a repair worker
may be started on, each with `review` (false when the pull request is waiting for
Chandler, so no reviewer follows the repair), and `skipped`, each with why. It says no to:

- a pull request whose repair has already failed twice (Monday's, never a third try);
- a pull request whose repair failed earlier in this run (HIR-982): the next hourly start
  tries again, not a round minutes later, even when other tickets moved in between;
- a ticket labelled `hands-on` or `parked`, and one labelled `attended` unless its pull
  request is waiting for Chandler (labelled `needs-chandler`): he is working in the first
  kind, and cannot merge the second while it collides;
- a pull request with no ticket, or one a run may still be working on;
- everything, when `stop` is set (the cap).

A red check does not hold a repair back: it is not new work, and it spends nothing.
Fixes-only mode does not hold one back either, but then no reviewer follows the repair of
a pull request whose ticket is not a fix (`review` false): it is brought up to date and
left open.

`sent_back` is optional too: the open pull requests labelled `sent-back` and not
`review-passed` (HIR-358), each as `{"pr": 196, "ticket": "HIR-246", "labels": [the
ticket's], "pr_labels": [the pull request's], "rules": false, "live": false,
"sent_back_at": "2026-11-17T05:57:00Z", "last_commit_at": "2026-11-17T06:04:00Z",
"repair_at": null}`. `sent_back_at` is when it was last sent back: the newest of the time
the `sent-back` label was added and the time of its newest `**Review: sent back**`
comment (the label stays on after a fix, so the label alone would make a second send-back
look answered). `last_commit_at` is the committer date of the branch's last commit;
`repair_at` is the time of its newest comment starting `**Repair:`, null when it has
none. `rules` and `live` are as for `collided`. The answer then has `rereviews`: `start`,
the pull requests a fresh reviewer is started on because something was done to them
after the send-back, and `skipped`, each with why. It says no to:

- a pull request with no commit and no repair comment newer than its send-back: the
  fixes are still its author's to do;
- one whose send-back time cannot be read: in doubt it is not reviewed, because a review
  of unfixed work uses up one of its three;
- one that is waiting for Chandler (labelled `needs-chandler`), and a ticket labelled
  `attended`, `hands-on` or `parked`;
- one with no ticket (a reviewer checks the work against the ticket), or one a run may
  still be working on: that run starts its own reviewer, and two on one pull request is
  worse than none;
- one whose ticket is not a fix, while fixes-only mode is on;
- everything, when `stop` is set (the cap).

A red check does not hold a second review back: it is not new work.

`label_refused` is optional too: the open pull requests with no `review-passed` label
that carry at least one comment starting `**Lead agent: label refused**` (HIR-942), each
as `{"pr": 636, "ticket": "HIR-881", "labels": [the ticket's], "pr_labels": [the pull
request's], "live": false, "refusals": 1, "told": false}`. Such a comment is the lead
agent's record that a reviewer passed the pull request but the session's safety check
refused its `review-passed` label. `refusals` is how many of those comments it carries;
`told` is whether it carries one starting `**Lead agent: told Chandler**`. `live` is as
for `collided`. The answer then has `label_refused`: `start`, the pull requests a fresh
reviewer is started on now, with no 12-hour idle wait; `ping`, the ones Chandler gets
one phone message about; and `skipped`, each with why. A pull request is:

- in `ping` once its label was refused twice and he has not been told: no third reviewer
  is ever started on it, by this or any later run, and once `told` it is only skipped;
  neither the cap nor a live run holds the message back;
- in `start` after one refusal, unless it is waiting for Chandler (labelled
  `needs-chandler`), its ticket is labelled `attended`, `hands-on` or `parked`, it has no
  ticket, a run may still be working on it, its ticket is not a fix while fixes-only mode
  is on, or `stop` is set (the cap);
- skipped when it carries `review-passed` after all (it waits to merge), or when no
  refusal is counted: the 12-hour rule for unreviewed pull requests is the lead agent's.

`failing` is optional too: the open pull requests whose head commit has at least one
failed check, with or without a `review-passed` label (HIR-985): one that passed review
and went red after it cannot merge either, each as `{"pr": 641, "ticket":
"HIR-920", "labels": [the ticket's], "pr_labels": [the pull request's], "live": false,
"checks": ["eval"], "told": false}`. `checks` names the failed checks; `told` is whether
it carries a comment starting `**Lead agent: failed check, told Chandler**`. `live` is
as for `collided`. The answer then has `check_fixes`: `start`, the pull requests a fresh
worker is started on to fix the branch, each with `review` (false when fixes-only mode
leaves it open after the fix); `ping`, the ones two fixes could not mend, which Chandler
is told about once; and `skipped`, each with why. A pull request is:

- in `ping` once two of its fixes ended `failed` and he has not been told; once `told`
  it is only skipped. Either way no third fix is started, and its ticket no longer holds
  its area: the pull request stays open, and other work in that part of the code starts;
- skipped when its last fix failed less than FAIL_WAIT_HOURS hours ago (HIR-982), like a
  ticket: two fixes minutes apart would meet the same cause;
- skipped when its pull request is waiting for Chandler (`needs-chandler`), its ticket
  is labelled `attended`, `hands-on` or `parked`, it was sent back and its fixes are
  its ticket's, it also collides with main (the repair comes first), a run may still be
  working on it, it has no ticket, or `stop` is set (the cap);
- otherwise in `start`.

Every answer has `held` (HIR-985): `areas`, one entry per part of the code a ticket under
way holds, with what holds it, and `line`, the sentence the log carries every round:
"Parts of the code held: charts by HIR-881 (pull request #636 has a failed check); ...".
Since HIR-1020 also `released`, one entry per locked part with a ticket under way that is
only waiting and so holds nothing, and `waited`: null, or the sentence the log's "Waited"
line carries, naming every locked part that has a ticket only waiting on it, released or
(when nobody looked) still held, so such a ticket can never quietly hold a part again.
And `idle`: null when anything starts in this run or nothing waits in Todo; otherwise
the sentence for the log's "Needs you", "Nothing started with N tickets in Todo." and
why: the stop, a red check, or the `held` line.

`log` holds every comment on the log issue, each with `date` and `body`, and with
`updated` (its last edit, as Linear gives it) or `at` (its creation); `updatedAt` and
`createdAt` are read too (HIR-982). A failure happened by the time its comment was last
written, so that time is what the waits above count from. A comment with no time is read
as the start of its `date`; the command line refuses one that holds a `failed` line,
because a failure whose time is a guess can be retried too soon or held a day.
`run_started`, optional, is when this run began, as Linear writes times: the time its first
round's log comment was posted. A failure in a comment written since then is this run's.
Left out, a failure in the hour before `now` counts as this run's (RUN_FALLBACK_MINUTES).

The log lines it reads, one per ticket, written by the lead agent:

    - HIR-197 | picked: always on; a bug a visitor would notice | result: merged | spend: €0.00

one per repair of a collided pull request, which is counted apart from its ticket:

    - repair #186 (HIR-232) | collided with main | result: merging | spend: €0.00

and one per fix of a pull request's failed check, counted apart from both:

    - check-fix #641 (HIR-920) | eval failed and no worker is on it | result: failed | spend: €0.00

Output: JSON with `stop` (null, or why nothing may start), `picked` and `skipped`, each
entry with the ticket id and a plain-words reason, plus `spent_eur`, `cap_eur`,
`decisions_waiting`, `fixes_only` (null, or the sentence saying fixes-only mode is on),
`queue` (how many tickets that can run alone are in Todo, how many
of those are still there after this pick, and how many more to pull into Todo to keep 5
waiting) and, when `today` is a Monday, `monday`: the three numbers for the weekly
summary as plain sentences, after that sentence when the mode is on. When the state has `decisions`, also `monday_decisions`:
`think` (the ticket ids for the heading "To think about", in order, at most 3), `approve`
(the ids for "To approve", in order: the rest of the 10), `ask` (the two together),
`more` (how many did not fit, with `more_think` and `more_approve` saying which kind),
`yours` (the ids for "Yours this week", at most 3) and `text` (the line that follows the
questions: how many more are waiting, or "No decisions waiting") and `decide` (the ids
the lead agent hands to the senior agent to be decided on its recommendation, in the same
order; none of them is in `ask`). When the state has `collided`, also `repairs` (above).
When it has `sent_back`, also `rereviews` (above). When it has `label_refused`, also
`label_refused` (above). When it has `failing`, also `check_fixes` (above).

Does NOT: talk to Linear or GitHub, start anything, write anything, or call a model. It
does not judge what a ticket's area, milestone or spend is, whether it may add a
decision, how many decisions are waiting or which kind each is; the agent supplies those
(the kind is the senior agent's to say). It does not write
the questions either: it only says which tickets, in what order, and how many. Standard
library only (app/fixes_only.py is too).

    python scripts/lead_pick.py state.json            # limits from config/lead_agent.json
    python scripts/lead_pick.py state.json --cap 0    # the "cap set to zero" check
"""

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import fixes_only as fixes  # noqa: E402

CONFIG = Path(__file__).resolve().parent.parent / "config" / "lead_agent.json"

# Labels that take a ticket away from the lead agent, whatever else is true of it.
NEVER_LABELS = ("attended", "hands-on", "parked")
# A ticket is tried at most this many times; after that it is Monday's, not a retry.
MAX_FAILURES = 2
FAILED = "failed"
# A ticket, or a fix of a pull request's failed check, that failed is tried again only
# this many hours later (HIR-982; the ticket's "about 12 hours"): a second try minutes
# after the first meets the same cause, and two failures park it.
FAIL_WAIT_HOURS = 12
# With no `run_started`, a failure this recent counts as this run's (HIR-982): about one
# hourly start ago.
RUN_FALLBACK_MINUTES = 60
# Where a log comment's time may be: its last edit first, then its creation.
LOG_TIME_FIELDS = ("updated", "updatedAt", "at", "createdAt")
# A ticket in one of these states is being worked: it is never picked, and it holds its
# area until it merges.
UNDER_WAY = ("In Progress", "In Review")
# The only areas that run one ticket at a time (HIR-1021, Chandler 17 Dec): a second change
# to how postings are read or to the skill list sets off a second paid re-read, and two
# server changes at once can break the live site. Every other area runs in parallel.
LOCKED_AREAS = ("extractor", "skill-list", "deploy")
# A log line with this result was held back before any work began; the ticket did not run.
NOT_STARTED = "not-started"
# What a pick reason says when merging the ticket re-reads the stored jobs. The day's log
# is searched for it, so the wording is fixed.
REREAD = "sets off a re-read of the stored jobs"
# The name the run gives the live-site check in `red`: the one check that can be red
# while its only fix waits for Chandler (HIR-304).
ROBOT = "the robot visitor"

LOG_LINE = re.compile(
    r"^\s*[-*]\s*(HIR-\d+)\s*\|(.*?)\|\s*result:\s*([a-z-]+)\s*\|\s*spend:\s*€\s*([0-9]+(?:\.[0-9]+)?)",
    re.MULTILINE,
)
# A repair of a pull request that collided with main (HIR-305). It starts with "repair",
# not a ticket id, so LOG_LINE never reads it: a failed repair is not a failed ticket.
REPAIR_LINE = re.compile(
    r"^\s*[-*]\s*repair\s+#(\d+)\b[^|\n]*\|.*?\|\s*result:\s*([a-z-]+)", re.MULTILINE
)
# A fix of a pull request whose check failed after its worker ended (HIR-985), counted
# apart from its ticket's tries and from collision repairs, like REPAIR_LINE.
CHECK_FIX_LINE = re.compile(
    r"^\s*[-*]\s*check-fix\s+#(\d+)\b[^|\n]*\|.*?\|\s*result:\s*([a-z-]+)", re.MULTILINE
)
# A pull request with one of these is waiting for Chandler, not for an agent.
NEEDS_CHANDLER = "needs-chandler"
# After this many refused `review-passed` labels on one pull request, no reviewer is
# started on it again; Chandler is told once instead (HIR-942).
REFUSALS_MAX = 2
PRIORITY_NAME = {1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}
# A ticket with this label is started before every other (HIR-921). The pick reason starts
# with LAUNCH_REASON so the log shows why a Low ticket went first.
LAUNCH_BLOCKER = "launch-blocker"
LAUNCH_REASON = "a launch blocker"
# States a ticket handed over may be in that are no longer open.
CLOSED = ("Done", "Canceled", "Cancelled", "Duplicate")


def likely_files(ticket):
    """The ticket's likely files (HIR-1027), as one spelling each: no backticks, no
    leading "./" or "/", no blanks. A path written two ways is still one file."""
    out = []
    for name in ticket.get("files") or []:
        path = str(name).strip().strip("`'\"").strip()
        while path.startswith(("./", "/")):
            path = path[2:] if path.startswith("./") else path[1:]
        if path and path not in out:
            out.append(path)
    return out


def _lines(log):
    """[(date, ticket id, pick reason, result, spend)] for every ticket line in the log."""
    lines = []
    for entry in log:
        for ticket, why, result, spend in LOG_LINE.findall(entry.get("body") or ""):
            lines.append((entry.get("date"), ticket, why.strip(), result, float(spend)))
    return lines


def read_log(log):
    """[(date, ticket id, result, spend)] for every ticket line in the log comments."""
    return [(date, ticket, result, spend) for date, ticket, _, result, spend in _lines(log)]


def failures(log):
    """How many runs of each ticket ended `failed`, over the whole log."""
    counts = {}
    for _, ticket, result, _ in read_log(log):
        if result == FAILED:
            counts[ticket] = counts.get(ticket, 0) + 1
    return counts


def logged_time(entry):
    """When a log comment was last written, as Linear gave it (HIR-982), or None when it
    carries no readable time."""
    for name in LOG_TIME_FIELDS:
        moment = _moment(entry[name]) if entry.get(name) else None
        if moment is not None:
            return moment
    return None


def logged_at(entry):
    """The moment a failure in this log comment is counted from: its time, else the
    start of its `date`. None when it has neither."""
    moment = logged_time(entry)
    if moment is None and entry.get("date"):
        moment = _moment(entry["date"])
    return moment


def has_failure(entry):
    """Does this log comment hold a `failed` ticket, repair or check-fix line?"""
    body = entry.get("body") or ""
    return (
        any(result == FAILED for _, _, result, _ in LOG_LINE.findall(body))
        or any(result == FAILED for _, result in REPAIR_LINE.findall(body))
        or any(result == FAILED for _, result in CHECK_FIX_LINE.findall(body))
    )


def last_failed(log, pattern=LOG_LINE):
    """{ticket id, or pull request number for REPAIR_LINE and CHECK_FIX_LINE: the moment
    of its newest failure} over the log (HIR-982)."""
    last = {}
    for entry in log:
        moment = logged_at(entry)
        if moment is None:
            continue
        for found in pattern.findall(entry.get("body") or ""):
            if pattern is LOG_LINE:
                name, result = found[0], found[2]
            else:
                name, result = int(found[0]), found[1]
            if result == FAILED and (name not in last or moment > last[name]):
                last[name] = moment
    return last


def _retry_at(failed_at):
    """When a failure at `failed_at` may be tried again, in words (HIR-982)."""
    when = failed_at + datetime.timedelta(hours=FAIL_WAIT_HOURS)
    return when.astimezone(datetime.timezone.utc).strftime("%d %b %H:%M UTC")


def waits(failed_at, moment):
    """Is a failure at `failed_at` less than FAIL_WAIT_HOURS before `moment`?"""
    return failed_at is not None and moment - failed_at < datetime.timedelta(hours=FAIL_WAIT_HOURS)


def run_start(run_started, moment):
    """When this run began (HIR-982): `run_started`, or RUN_FALLBACK_MINUTES before
    `moment` when it was not handed over. Raises ValueError on one that cannot be read."""
    if run_started:
        start = _moment(run_started)
        if start is None:
            raise ValueError(f"`run_started` cannot be read as a time: {run_started!r}")
        return start
    return moment - datetime.timedelta(minutes=RUN_FALLBACK_MINUTES)


def repair_failures(log):
    """How many repairs of each pull request (by number) ended `failed`, over the whole log."""
    counts = {}
    for entry in log:
        for number, result in REPAIR_LINE.findall(entry.get("body") or ""):
            if result == FAILED:
                counts[int(number)] = counts.get(int(number), 0) + 1
    return counts


def repairs(collided, log, stop=None, fixes_only=False, run_from=None):
    """Which pull requests that collide with main may be given a repair worker in this
    run (HIR-305), and why the others may not. The worker only brings main into the
    branch; what it may resolve alone is scripts/collision.py's to say, not this.
    `fixes_only`: the mode is on (HIR-341), so only a fix is reviewed after its repair.
    `run_from`: when this run began (`run_start`); a repair that failed since then is not
    tried again in it (HIR-982). None: not looked at."""
    failed = repair_failures(log)
    newest = last_failed(log, REPAIR_LINE)
    start, skipped = [], []
    for item in sorted(collided, key=lambda item: item["pr"]):
        labels = {str(name).lower() for name in item.get("labels") or []}
        pr_labels = {str(name).lower() for name in item.get("pr_labels") or []}
        waiting = NEEDS_CHANDLER in pr_labels  # a rule change is not a wait since HIR-610
        his = [name for name in ("hands-on", "parked") if name in labels]
        if stop:
            why = stop
        elif not item.get("ticket"):
            why = "no ticket could be found for its branch"
        elif his:
            why = f"its ticket is labelled {his[0]}; that work is Chandler's"
        elif "attended" in labels and not waiting:
            why = "its ticket is labelled attended and it is not waiting for his answer; he is working in it"
        elif failed.get(item["pr"], 0) >= MAX_FAILURES:
            why = "its repair failed twice already; it goes to Monday's summary, not a third try"
        elif run_from is not None and newest.get(item["pr"]) and newest[item["pr"]] >= run_from:
            why = "its repair failed earlier in this run; the next hourly start tries again"
        elif item.get("live", True):
            why = "a run may still be working on it; the next run looks again"
        else:
            held = bool(fixes_only) and not waiting and not fixes.is_fix(item.get("labels"))
            start.append(
                {
                    "pr": item["pr"],
                    "ticket": item["ticket"],
                    "review": not waiting and not held,
                    "why": "collides with main"
                    + (
                        "; waiting for Chandler, so it is repaired and left for him"
                        if waiting
                        else "; not a fix, so in fixes-only mode it is repaired and left open"
                        if held
                        else ""
                    ),
                }
            )
            continue
        skipped.append({"pr": item["pr"], "ticket": item.get("ticket"), "why": why})
    return {"start": start, "skipped": skipped}


def _when(text):
    """A time as GitHub or Linear writes it, or None when it cannot be read. One with no
    zone is read as UTC, so every time compares with every other."""
    try:
        when = datetime.datetime.fromisoformat(str(text or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)


def rereviews(sent_back, stop=None, fixes_only=False):
    """Which pull requests that a reviewer sent back get a fresh reviewer in this run
    (HIR-358), and why the others do not. One is picked when its author did something
    after the send-back: a commit, or a comment saying a collision was repaired. Until
    this, a fixed pull request whose author's run was gone was nobody's turn.
    `fixes_only`: the mode is on (HIR-341), so only a fix is reviewed."""
    start, skipped = [], []
    for item in sorted(sent_back, key=lambda item: item["pr"]):
        labels = {str(name).lower() for name in item.get("labels") or []}
        pr_labels = {str(name).lower() for name in item.get("pr_labels") or []}
        his = [name for name in NEVER_LABELS if name in labels]
        sent = _when(item.get("sent_back_at"))
        commit, repair = _when(item.get("last_commit_at")), _when(item.get("repair_at"))
        if stop:
            why = stop
        elif "review-passed" in pr_labels:
            why = "it has passed review since; it is waiting to merge, not for a review"
        elif NEEDS_CHANDLER in pr_labels:
            why = "it is waiting for Chandler, not for a reviewer"
        elif not item.get("ticket"):
            why = "no ticket could be found for its branch"
        elif his:
            why = f"its ticket is labelled {his[0]}; that work is Chandler's"
        elif sent is None:
            why = "when it was sent back cannot be read, so it cannot be told whether it was fixed"
        elif not ((commit and commit > sent) or (repair and repair > sent)):
            why = "nothing new since it was sent back; the fixes are still its author's to do"
        elif item.get("live", True):
            why = "a run may still be working on it; the next run looks again"
        elif fixes_only and not fixes.is_fix(item.get("labels")):
            why = "not a fix, so in fixes-only mode it stays open and unreviewed"
        else:
            start.append(
                {
                    "pr": item["pr"],
                    "ticket": item["ticket"],
                    "why": "sent back, then "
                    + (
                        "changed by a new commit"
                        if commit and commit > sent
                        else "repaired after a collision with main"
                    ),
                }
            )
            continue
        skipped.append({"pr": item["pr"], "ticket": item.get("ticket"), "why": why})
    return {"start": start, "skipped": skipped}


def label_refused(refused, stop=None, fixes_only=False):
    """What happens to each pull request a reviewer passed but could not label (HIR-942):
    the session's safety check refused its `review-passed` command. After one refusal it
    gets one fresh reviewer now (`start`), with none of the 12 idle hours a pull request
    with no review label otherwise waits. After two, nobody tries a third time: Chandler
    is told once (`ping`), and after that it is only `skipped`."""
    start, ping, skipped = [], [], []
    for item in sorted(refused, key=lambda item: item["pr"]):
        labels = {str(name).lower() for name in item.get("labels") or []}
        pr_labels = {str(name).lower() for name in item.get("pr_labels") or []}
        his = [name for name in NEVER_LABELS if name in labels]
        count = item.get("refusals")
        entry = {"pr": item["pr"], "ticket": item.get("ticket")}
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            why = "no refused label is recorded on it; the 12-hour rule for unreviewed pull requests applies"
        elif "review-passed" in pr_labels:
            why = "it carries review-passed now; it is waiting to merge, not for a review"
        elif count >= REFUSALS_MAX:
            if item.get("told"):
                why = (
                    f"its label was refused {count} times and Chandler has been told; "
                    "no third reviewer"
                )
            else:
                ping.append(
                    {
                        **entry,
                        "why": f"its label was refused {count} times; no third reviewer, "
                        "Chandler is told once",
                    }
                )
                continue
        elif stop:
            why = stop
        elif NEEDS_CHANDLER in pr_labels:
            why = "it is waiting for Chandler, not for a reviewer"
        elif not item.get("ticket"):
            why = "no ticket could be found for its branch"
        elif his:
            why = f"its ticket is labelled {his[0]}; that work is Chandler's"
        elif item.get("live", True):
            why = "a run may still be working on it; the next run looks again"
        elif fixes_only and not fixes.is_fix(item.get("labels")):
            why = "not a fix, so in fixes-only mode it stays open and unreviewed"
        else:
            start.append(
                {
                    **entry,
                    "why": "passed review but its label was refused once; one fresh reviewer, no idle wait",
                }
            )
            continue
        skipped.append({**entry, "why": why})
    return {"start": start, "ping": ping, "skipped": skipped}


def check_fix_failures(log):
    """How many fixes of each pull request's failed check (by number) ended `failed`, over
    the whole log (HIR-985). Counted apart from a ticket's tries and a collision's repairs."""
    counts = {}
    for entry in log:
        for number, result in CHECK_FIX_LINE.findall(entry.get("body") or ""):
            if result == FAILED:
                counts[int(number)] = counts.get(int(number), 0) + 1
    return counts


def given_up(failing, log):
    """{ticket id: pull request} for each pull request in `failing` whose failed check two
    fixes could not mend (HIR-985). It is Chandler's now, and its ticket no longer holds
    its area: the pull request stays open, but other work in that part of the code starts."""
    failed = check_fix_failures(log)
    return {
        item["ticket"]: item["pr"]
        for item in failing or []
        if item.get("ticket") and failed.get(item["pr"], 0) >= MAX_FAILURES
    }


def check_fixes(failing, log, stop=None, fixes_only=False, collided=None, moment=None):
    """Which open pull requests with a failed check and no worker alive get a fresh worker
    to fix the branch in this run (HIR-985), which are told to Chandler, and why the rest
    are neither. Until this a pull request whose check failed after its worker ended was
    nobody's turn, and it held its part of the code for good: on 16-17 Dec three of them
    kept the lead agent from starting anything for 13 hours.

    `start`: a worker is started, with `review` false when fixes-only mode leaves the
    pull request open after the fix. `ping`: two fixes failed; no third, Chandler is told
    once, and its area is free (`given_up`). `skipped`: each with why. `moment`: the time
    of the run; a fix that failed less than FAIL_WAIT_HOURS before it waits (HIR-982).
    None: not looked at."""
    failed = check_fix_failures(log)
    newest = last_failed(log, CHECK_FIX_LINE)
    colliding = {item["pr"] for item in collided or []}
    start, ping, skipped = [], [], []
    for item in sorted(failing, key=lambda item: item["pr"]):
        labels = {str(name).lower() for name in item.get("labels") or []}
        pr_labels = {str(name).lower() for name in item.get("pr_labels") or []}
        his = [name for name in NEVER_LABELS if name in labels]
        entry = {"pr": item["pr"], "ticket": item.get("ticket")}
        if not item.get("ticket"):
            why = "no ticket could be found for its branch"
        elif failed.get(item["pr"], 0) >= MAX_FAILURES:
            if item.get("told"):
                why = (
                    "two fixes of its failed check failed and Chandler has been told; "
                    "no third try, and its part of the code is free"
                )
            else:
                ping.append(
                    {
                        **entry,
                        "why": "two fixes of its failed check failed; no third try, Chandler "
                        "is told once and its part of the code is freed",
                    }
                )
                continue
        elif stop:
            why = stop
        elif NEEDS_CHANDLER in pr_labels:
            why = "it is waiting for Chandler, not for a worker"
        elif his:
            why = f"its ticket is labelled {his[0]}; that work is Chandler's"
        elif "sent-back" in pr_labels and "review-passed" not in pr_labels:
            why = "it was sent back; its fixes go to a worker through its ticket"
        elif item["pr"] in colliding:
            why = "it collides with main; the repair comes first, and the check runs again after it"
        elif moment is not None and waits(newest.get(item["pr"]), moment):
            why = (
                f"its last fix failed less than {FAIL_WAIT_HOURS} hours ago; it is tried "
                f"again from {_retry_at(newest[item['pr']])}, not minutes later"
            )
        elif item.get("live", True):
            why = "a run may still be working on it; the next run looks again"
        else:
            held = bool(fixes_only) and not fixes.is_fix(item.get("labels"))
            names = ", ".join(str(name) for name in item.get("checks") or []) or "a check"
            start.append(
                {
                    **entry,
                    "review": not held,
                    "why": f"{names} failed and no worker is on it"
                    + (
                        "; not a fix, so in fixes-only mode it is fixed and left open"
                        if held
                        else ""
                    ),
                }
            )
            continue
        skipped.append({**entry, "why": why})
    return {"start": start, "ping": ping, "skipped": skipped}


def being_worked(ticket):
    """Whether a ticket under way is being worked, and so holds its area (HIR-1020): True
    when a worker is on it or it has an open pull request, False when it is only waiting
    (for a server run, a check after a deploy, Chandler's answer), None when the state
    says neither, because nobody looked. None holds the area, as before HIR-1020. Only
    waiting needs both fields explicitly false: a field left out or null means nobody
    looked for that one, so the ticket may still have a worker or an open pull request."""
    worker, open_pr = ticket.get("worker"), ticket.get("open_pr")
    if worker or open_pr:
        return True
    if worker is False and open_pr is False:
        return False
    return None


def holds_area(ticket, freed=None):
    """Does this ticket keep every other ticket out of its area in this run?"""
    return (
        ticket.get("state") in UNDER_WAY
        and ticket.get("area") in LOCKED_AREAS
        and ticket["id"] not in (freed or {})
        and being_worked(ticket) is not False
    )


def held_areas(tickets, freed=None, failing=None, collided=None):
    """What holds each part of the code at the start of this run (HIR-985): one entry per
    area with a ticket under way, and the sentence the log carries every round, so an idle
    night shows its cause in one line. An area whose pull request was given up on
    (`freed`) is named as free. A ticket only waiting holds nothing and is named in
    `released`; `waited` is the "Waited" line's sentence about such tickets (HIR-1020)."""
    freed = freed or {}
    prs = {}
    for item in collided or []:
        if item.get("ticket"):
            prs[item["ticket"]] = f"pull request #{item['pr']} collides with main"
    for item in failing or []:
        if item.get("ticket"):
            prs.setdefault(item["ticket"], f"pull request #{item['pr']} has a failed check")
    held, free, released, waited = [], [], [], []
    under_way = [
        t
        for t in sorted(tickets, key=lambda t: (str(t.get("area")), t["id"]))
        if t.get("state") in UNDER_WAY and t.get("area") in LOCKED_AREAS
    ]
    # First who holds each area, then who only waits in it: a waiting ticket frees its
    # area only when no other ticket holds it, or one log would say both "held" and "free".
    holder = {}
    for ticket in under_way:
        if ticket["id"] not in freed and being_worked(ticket) is not False:
            holder.setdefault(ticket.get("area"), ticket["id"])
    for ticket in under_way:
        area = ticket.get("area")
        if ticket["id"] in freed:
            free.append(
                f"{area} ({ticket['id']}'s pull request #{freed[ticket['id']]} is Chandler's)"
            )
            continue
        worked = being_worked(ticket)
        if worked is False:
            if area in holder:
                waited.append(
                    f"{area}: {ticket['id']} is only waiting; the part is held by {holder[area]}"
                )
            else:
                released.append({"area": area, "ticket": ticket["id"]})
                waited.append(f"{area}: {ticket['id']} is only waiting, so the part is free")
            continue
        if holder.get(area) != ticket["id"]:
            continue
        if worked is None:
            waited.append(
                f"{area}: {ticket['id']} may be only waiting (nobody looked for a worker or "
                "a pull request), so the part stays held"
            )
        how = prs.get(ticket["id"])
        if how is None:
            if ticket.get("worker"):
                how = "a worker is on it"
            elif ticket.get("open_pr"):
                how = "its pull request is open"
            else:
                how = ticket.get("state", "").lower()
        held.append({"area": area, "ticket": ticket["id"], "how": how})
    line = "Parts of the code held: " + (
        "; ".join(f"{h['area']} by {h['ticket']} ({h['how']})" for h in held) or "none"
    )
    if free:
        line += ". Freed after two failed fixes: " + "; ".join(free)
    return {
        "areas": held,
        "line": line + ".",
        "released": released,
        "waited": "Parts of the code with a ticket only waiting: " + "; ".join(waited) + "."
        if waited
        else None,
    }


def idle(result, tickets):
    """The sentence for the log's "Needs you" when this run starts nothing at all while
    tickets wait in Todo (HIR-985): why, in one line. None when anything starts, or
    nothing waits. Nothing started means no ticket picked and no worker or reviewer
    started on a pull request."""
    waiting = sum(1 for t in tickets if t.get("state") == "Todo")
    started = result["picked"] or any(
        (result.get(key) or {}).get("start")
        for key in ("repairs", "rereviews", "label_refused", "check_fixes")
    )
    if started or not waiting:
        return None
    red = next((s["why"] for s in result["skipped"] if "must be green first" in s["why"]), None)
    if result["stop"]:
        cause = result["stop"] + "."
    else:
        cause = (red + ". " if red else "") + result["held"]["line"]
    plural = "" if waiting == 1 else "s"
    return f"Nothing started with {waiting} ticket{plural} in Todo. {cause[0].upper()}{cause[1:]}"


def spent_on(log, today):
    """Model-call spend the log records for `today`, over every run of that day."""
    return round(sum(spend for date, _, _, spend in read_log(log) if date == today), 2)


def reread_started_on(log, today):
    """Did a run today already start a ticket that re-reads the stored jobs?"""
    return any(
        date == today and REREAD in why and result != NOT_STARTED
        for date, _, why, result, _ in _lines(log)
    )


def ran_between(log, start, end):
    """How many different tickets were started from `start` to `end` (days, inclusive)."""
    return len(
        {
            ticket
            for date, ticket, result, _ in read_log(log)
            if date and start <= date <= end and result != NOT_STARTED
        }
    )


def runs_alone(ticket, failed):
    """Could an agent take this ticket with nobody asked: no label that bars it, nothing
    open blocking it, not failed twice. Says nothing about whether its turn has come."""
    labels = {str(name).lower() for name in ticket.get("labels") or []}
    return (
        not any(name in labels for name in NEVER_LABELS)
        and not ticket.get("blocked")
        and failed.get(ticket["id"], 0) < MAX_FAILURES
    )


def monday_text(log, today, tickets, decisions_waiting, queue_min=5, approvals_waiting=None):
    """The weekly summary's three numbers as plain sentences, for the seven days up to
    yesterday: tickets run, tickets left that can run alone (in Todo or Backlog), decisions
    waiting for him to think about and, when the run counted them, recommendations waiting
    for his yes (HIR-297). Says so plainly when fewer than `queue_min` are left."""
    day = datetime.date.fromisoformat(today)
    start = (day - datetime.timedelta(days=7)).isoformat()
    end = (day - datetime.timedelta(days=1)).isoformat()
    ran = ran_between(log, start, end)
    failed = failures(log)
    left = sum(
        1 for t in tickets if t.get("state") in ("Todo", "Backlog") and runs_alone(t, failed)
    )

    def n(count, noun):
        return f"{count} {noun}{'' if count == 1 else 's'}"

    text = (
        f"Agents ran {n(ran, 'ticket')} last week ({start} to {end}). "
        f"{n(left, 'ticket')} left can run without you. "
        f"{n(decisions_waiting, 'decision')} to think about "
        f"{'is' if decisions_waiting == 1 else 'are'} waiting for you"
    )
    text += "." if approvals_waiting is None else f", and {approvals_waiting} to approve."
    if left < queue_min:
        text += (
            " The queue of tickets that can run without you is nearly empty: the project is"
            " now waiting on your decisions, not on agents."
        )
    return text


# How an agent's own comment on a ticket starts (the brief, a small call, a review, the
# lead agent's notes and Monday comments, the mark that an answer was recorded). Linear
# shows every agent's comment under Chandler's name, so the first line is what tells them
# apart. A comment an agent session wrote down for him, "Decision (Chandler, <date>)", is
# not in this list on purpose: it is his answer.
AGENT_HEADING = re.compile(
    r"^(brief|doing:|decided for you|review:|lead agent|hands-on brief|answered|pace|"
    r"decisions waiting for you|needs chandler|follow-ups|"
    # the two headings a question is put to him under (HIR-297)
    r"to approve|to think about)(?![a-z])",
    re.IGNORECASE,
)
# The comment a worker leaves when its pull request is open.
PR_LINK = re.compile(r"github\.com/[^\s/]+/[^\s/]+/pull/\d+")


def answer_candidates(question_at, comments):
    """The comments on a ticket that may be Chandler's answer to the question an agent put
    to him at `question_at` (HIR-277): newer than the question and not an agent's own.

    A ticket nobody asked him about (`question_at` empty) has none, whatever its comments
    say: its `attended` label is his own and no agent lifts it. This only rules comments
    out; whether a candidate really settles the question is the lead agent's reading."""
    if not question_at:
        return []
    found = []
    for comment in comments or []:
        body = (comment.get("body") or "").strip()
        if not body or (comment.get("at") or "") <= question_at:
            continue
        first_line = body.splitlines()[0].lstrip("*#`>_ ")
        if AGENT_HEADING.match(first_line) or PR_LINK.search(body):
            continue
        found.append(comment)
    return found


# Labels that mean a ticket is not a question for Chandler, whatever else it carries.
NOT_A_QUESTION = ("hands-on", "parked")


# The kinds of waiting ticket. Anything else, or nothing, is APPROVE: when it is not known
# whether working a call out teaches a career skill, his thinking time is not spent on it.
THINK, APPROVE, YOURS = "think", "approve", "yours"

# How long a decision to think about stays his after it was first listed for him
# (HIR-315). After that the recommendation is taken, and reported. A week until HIR-826
# (Chandler, 15 Dec 2026): while he is away a week stopped every ticket that asked him
# something, so it is 24 hours.
THINK_HOURS = 24
# A re-read cost measured this long ago or less is used (HIR-1003): once a day, with room
# for a measurement that started late.
REREAD_COST_HOURS = 26
# The line scripts/reread_cost_live.py prints last; the repair workflow posts it.
MEASURED_LINE = re.compile(
    r"^\s*REREAD-COST:\s*eur=(\d+(?:\.\d+)?)\s+jobs=(\d+)\s+measured=(yes|no)\s*$", re.M
)


def _moment(text):
    """`text` as a moment in UTC: a full Linear timestamp, or a bare day read as the start
    of that day. None when it cannot be read."""
    try:
        when = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    return when


def _now(today, now):
    """The moment the waits are counted to: `now` when the caller gave it, else the start
    of `today`, which never counts a wait as longer than it was."""
    return _moment(now) if now else _moment(today)


def measured_reread(reread_cost, moment):
    """The euro figure for a full re-read of the stored jobs, and why there is none.

    `reread_cost` is `{"posted": <when the comment was posted>, "text": <its body>}`, the
    newest comment the repair workflow posted for scripts/reread_cost_live.py, or None.
    Answers `(eur, None)` when it carries a measured figure posted in the last
    REREAD_COST_HOURS hours before `moment`, and `(None, reason)` otherwise."""
    if not reread_cost:
        return None, "no re-read cost has been measured on the live database yet"
    posted = _moment(reread_cost.get("posted"))
    if posted is None or moment is None:
        return None, "the re-read cost's date cannot be read"
    hours = (moment - posted).total_seconds() / 3600
    if hours > REREAD_COST_HOURS:
        return None, f"the re-read cost was last measured {int(hours)} hours ago"
    found = MEASURED_LINE.findall(str(reread_cost.get("text") or ""))
    if not found:
        return None, "the last re-read cost measurement printed no figure (it may have failed)"
    eur, _jobs, measured = found[-1]
    if measured != "yes":
        return None, "the last re-read cost was a guess, not measured from paid readings"
    return float(eur), None


def _decision_order(item):
    return (
        0 if item.get("blocks_milestone") else 1,
        0 if item.get("blocks_todo") else 1,
        item.get("since") or "9999",
        item["id"],
    )


def to_decide(decisions, today, now=None):
    """Splits the waiting decisions into the ones decided for him and the ones still his
    (HIR-315). Answers `(decide, his)`: `decide` is the ticket ids, in Monday's order, that
    the senior agent decides on its own recommendation; `his` is every other item,
    unchanged, for `monday_decisions`.

    Decided for him: a recommendation to approve, unless it `needs_him` (a spend above his
    limit, or one outside the daily cap) or `deletes_jobs`; and a decision to think about
    that was listed for him (`asked`) `THINK_HOURS` or more before `now` and he has not
    answered (HIR-826). Never decided, however long it waits: work that is his to do, a
    ticket he answered, a `hands-on` or `parked` ticket, a spend that `needs_him`, a
    deletion of stored jobs, and a decision to think about that was never listed for him
    or whose `asked` cannot be read as a day or a moment."""
    moment = _now(today, now)
    decide, his = [], []
    for item in decisions:
        labels = {str(name).lower() for name in item.get("labels") or []}
        kind = item.get("kind")
        if (
            item.get("answered")
            or item.get("needs_him")
            or item.get("deletes_jobs")
            or kind == YOURS
            or any(name in labels for name in NOT_A_QUESTION)
        ):
            his.append(item)
        elif kind == THINK:
            asked = _moment(item.get("asked") or "")
            overdue = (  # in doubt, it is still his
                asked is not None
                and moment is not None
                and moment - asked >= datetime.timedelta(hours=THINK_HOURS)
            )
            (decide if overdue else his).append(item)
        else:
            decide.append(item)
    return [item["id"] for item in sorted(decide, key=_decision_order)], his


def monday_decisions(decisions, max_questions=10, max_yours=3, max_think=3):
    """Which waiting decisions Monday's comment asks, under which heading, in what order
    (HIR-277, HIR-297).

    At most `max_questions` in all, so the list can be answered in one sitting. Under "To
    think about" at most `max_think` a week: those are the ones he works out. Under "To
    approve" the rest of the `max_questions`: each is three lines and a yes or no. Within
    a heading: first what blocks the current launch milestone, then what blocks a ticket
    in Todo, then the oldest. A ticket he has already answered is never asked again;
    `hands-on` and `parked` tickets are not questions. Work he does with an agent is not a
    question either: up to `max_yours` of those go under "Yours this week", in the same
    order."""
    waiting = []
    for item in decisions:
        labels = {str(name).lower() for name in item.get("labels") or []}
        if item.get("answered") or any(name in labels for name in NOT_A_QUESTION):
            continue
        waiting.append(item)
    waiting.sort(key=_decision_order)
    yours = [item["id"] for item in waiting if item.get("kind") == YOURS]
    thinking = [item["id"] for item in waiting if item.get("kind") == THINK]
    approving = [item["id"] for item in waiting if item.get("kind") not in (THINK, YOURS)]
    think = thinking[: min(max_think, max_questions)]
    approve = approving[: max_questions - len(think)]
    more_think, more_approve = len(thinking) - len(think), len(approving) - len(approve)
    ask, more = think + approve, more_think + more_approve
    if not ask:
        text = "No decisions waiting"
    elif more:
        text = f"{more} more {'is' if more == 1 else 'are'} waiting for you."
    else:
        text = "That is every decision waiting for you."
    return {
        "think": think,
        "approve": approve,
        "ask": ask,
        "more": more,
        "more_think": more_think,
        "more_approve": more_approve,
        "yours": yours[:max_yours],
        "text": text,
    }


def _labels(ticket):
    return {str(name).lower() for name in ticket.get("labels") or []}


def is_launch_blocker(ticket):
    return LAUNCH_BLOCKER in _labels(ticket)


def launch_blockers(tickets):
    """The count the run's log carries near its top (HIR-921): every open ticket labelled
    `launch-blocker`, how many are under way and how many wait for Chandler (`attended`)."""
    open_ = [t for t in tickets if is_launch_blocker(t) and t.get("state") not in CLOSED]
    waiting = sum(1 for t in open_ if "attended" in _labels(t))
    # One group per ticket (HIR-981): one waiting for Chandler is not also "in progress".
    under_way = sum(
        1 for t in open_ if t.get("state") in UNDER_WAY and "attended" not in _labels(t)
    )
    return {
        "open": len(open_),
        "in_progress": under_way,
        "waiting": waiting,
        "ids": list(dict.fromkeys(t["id"] for t in open_)),
        "line": (
            f"Launch blockers: {len(open_)} open ({under_way} in progress, "
            f"{waiting} waiting for you)"
        ),
    }


def _order(ticket):
    priority = ticket.get("priority") or 0
    return (
        0 if is_launch_blocker(ticket) else 1,  # before every other rule (HIR-921)
        ticket.get("milestone_rank", 99),
        0 if ticket.get("visitor_bug") else 1,
        priority if priority else 5,  # "no priority" sorts after Low
        ticket.get("created") or "9999",
        ticket["id"],
    )


def _why(ticket):
    rank = ticket.get("milestone_rank", 99)
    parts = [LAUNCH_REASON] if is_launch_blocker(ticket) else []
    parts.append("always on" if rank == 0 else f"milestone {rank}")
    if ticket.get("visitor_bug"):
        parts.append("a bug a visitor would notice")
    parts.append(f"priority {PRIORITY_NAME.get(ticket.get('priority') or 0, 'none')}")
    parts.append(f"filed {ticket.get('created') or 'date unknown'}")
    if ticket.get("rereads"):
        parts.append(REREAD)
    return "; ".join(parts)


def pick(
    tickets,
    log,
    today,
    cap_eur,
    decisions_waiting=0,
    red=(),
    max_decisions=10,
    queue_min=5,
    decisions=None,
    max_questions=10,
    max_yours=3,
    answers=None,
    max_think=3,
    approvals_waiting=None,
    collided=None,
    fixes_only=None,
    sent_back=None,
    now=None,
    reread_cost=None,
    refused=None,
    failing=None,
    run_started=None,
    open_pr_files=None,
):
    """The run's answer: what may start, what may not and why. `fixes_only` is the
    setting from config/lead_agent.json (HIR-341); None means there is no such mode. `now`
    is the moment of the run, as Linear writes it; left out, the start of `today`.
    `reread_cost` is the newest re-read cost measurement (`measured_reread`). `failing`:
    the open pull requests with a failed check (HIR-985); left out, none is looked at and
    no area is freed. `run_started`: when this run began (HIR-982); left out, an hour
    before `now`."""
    frozen = fixes.sentence(fixes_only, today)
    freed = given_up(failing, log)
    spent = spent_on(log, today)
    failed = failures(log)
    moment = _now(today, now)
    run_from = run_start(run_started, moment)
    newest = last_failed(log)
    alone = [t for t in tickets if t.get("state") == "Todo" and runs_alone(t, failed)]
    result = {
        "stop": None,
        "picked": [],
        "skipped": [],
        "spent_eur": spent,
        "cap_eur": cap_eur,
        "decisions_waiting": decisions_waiting,
        "launch_blockers": launch_blockers(tickets),
        "held": held_areas(tickets, freed, failing, collided),
        "fixes_only": frozen,
        "queue": {
            "run_alone_in_todo": len(alone),
            "left_after_pick": len(alone),
            "pull": max(0, queue_min - len(alone)),
        },
    }
    if datetime.date.fromisoformat(today).weekday() == 0:
        result["monday"] = (frozen + " " if frozen else "") + monday_text(
            log, today, tickets, decisions_waiting, queue_min, approvals_waiting
        )
    if decisions is not None:
        decide, his = to_decide(decisions, today, now)
        result["monday_decisions"] = monday_decisions(his, max_questions, max_yours, max_think)
        result["monday_decisions"]["decide"] = decide
    if answers is not None:
        result["answer_candidates"] = [
            {
                "id": item["id"],
                "candidates": answer_candidates(item.get("question_at"), item.get("comments")),
            }
            for item in answers
        ]

    def done():
        if collided is not None:
            result["repairs"] = repairs(collided, log, result["stop"], bool(frozen), run_from)
        if sent_back is not None:
            result["rereviews"] = rereviews(sent_back, result["stop"], bool(frozen))
        if refused is not None:
            result["label_refused"] = label_refused(refused, result["stop"], bool(frozen))
        if failing is not None:
            result["check_fixes"] = check_fixes(
                failing, log, result["stop"], bool(frozen), collided, moment
            )
        result["idle"] = idle(result, tickets)
        return result

    if cap_eur <= 0:
        result["stop"] = "the daily spending cap is set to zero, so nothing is started"
        return done()
    if spent >= cap_eur:
        result["stop"] = f"today's spending cap of €{cap_eur:.2f} is reached (€{spent:.2f} spent)"
        return done()

    red = [str(name) for name in red or []]
    # A red robot visitor whose only open tickets wait for Chandler holds nothing back
    # (HIR-304); a red main branch, or a robot ticket an agent could still work, does.
    repair_tickets = [t for t in tickets if t.get("repair")]
    waiting = bool(repair_tickets) and all(
        "attended" in {str(n).lower() for n in t.get("labels") or []} for t in repair_tickets
    )
    holding = [name for name in red if not (name == ROBOT and waiting)]
    if holding != red:
        result["red_waiting"] = (
            f"{ROBOT} is red, but its only open tickets "
            f"({', '.join(t['id'] for t in repair_tickets)}) wait for "
            "Chandler; other work continues"
        )
    left = cap_eur - spent
    reread_eur, reread_missing = measured_reread(reread_cost, moment)
    reread_today = reread_started_on(log, today)
    # Each locked area holds one ticket at a time: the one being worked (a worker on it, or
    # an open pull request; HIR-1020), or the first picked here.
    busy = {}
    for ticket in tickets:
        if holds_area(ticket, freed):
            busy.setdefault(ticket["area"], ticket["id"])
    # Each likely file holds one ticket at a time, in every area: the one being worked, or
    # the first picked here (HIR-1020, HIR-1027). Also claim actual changed files from any
    # open pull request handed over in `open_pr_files` (HIR-1250), unifying collision checks
    # with the orchestrator so picked tickets do not immediately end `not-started`.
    claimed = {}
    for ticket in tickets:
        if (
            ticket.get("state") in UNDER_WAY
            and ticket["id"] not in freed
            and being_worked(ticket) is not False
        ):
            for path in likely_files(ticket):
                claimed.setdefault(path, ticket["id"])
    for pr_entry in open_pr_files or []:
        if not isinstance(pr_entry, dict):
            continue
        pr_ticket = pr_entry.get("ticket")
        if pr_ticket and pr_ticket in freed:
            continue
        pr_num = pr_entry.get("pr")
        holder = (
            f"PR #{pr_num} ({pr_ticket})"
            if pr_num and pr_ticket
            else (f"PR #{pr_num}" if pr_num else (pr_ticket or "an open PR"))
        )
        for path in likely_files({"files": pr_entry.get("files") or []}):
            claimed.setdefault(path, holder)
    likely = 0  # picked in this run and likely to add a decision for Chandler

    def skip(ticket, why):
        result["skipped"].append({"id": ticket["id"], "why": why})

    for ticket in sorted(tickets, key=_order):
        labels = {str(name).lower() for name in ticket.get("labels") or []}
        barred = [name for name in NEVER_LABELS if name in labels]
        area = ticket.get("area") or ticket["id"]  # no area given: it shares one with nothing
        est = ticket.get("est_eur")
        if est is None and ticket.get("rereads") and reread_eur is not None:
            est = reread_eur  # the most its re-read can cost (HIR-1003)
        may_decide = ticket.get("may_add_decision", True)  # in doubt, it may
        files = likely_files(ticket)
        shared = [path for path in files if path in claimed]
        if ticket.get("state") != "Todo":
            skip(ticket, f"not in Todo ({ticket.get('state')})")
        elif barred:
            skip(ticket, f"labelled {barred[0]}")
        elif ticket.get("blocked"):
            skip(ticket, "blocked by an open ticket")
        elif failed.get(ticket["id"], 0) >= MAX_FAILURES:
            skip(ticket, "failed twice already; it goes to Monday's summary, not a third try")
        elif ticket.get("repair") and newest.get(ticket["id"]) and newest[ticket["id"]] >= run_from:
            skip(
                ticket,
                "its last try failed earlier in this run; the next hourly start tries again, "
                "not a round minutes later",
            )
        elif not ticket.get("repair") and waits(newest.get(ticket["id"]), moment):
            skip(
                ticket,
                f"failed less than {FAIL_WAIT_HOURS} hours ago; it is tried again from "
                f"{_retry_at(newest[ticket['id']])}, not minutes later",
            )
        elif frozen and not fixes.is_fix(labels, ticket.get("repair")):
            skip(
                ticket,
                "fixes-only mode is on; only a ticket labelled Bug, or the repair "
                "for a red check, is started",
            )
        elif holding and not ticket.get("repair"):
            skip(ticket, f"{' and '.join(holding)} must be green first; only the repair is started")
        elif est is None and ticket.get("rereads"):
            skip(
                ticket,
                f"its re-read of the stored jobs cannot be priced: {reread_missing}; "
                "the lead agent measures it through the repair workflow",
            )
        elif est is None:
            skip(
                ticket,
                "its model-call spend cannot be known from here; a spend question for Chandler",
            )
        elif est > left + 1e-9:
            skip(ticket, f"would spend €{est:.2f} with €{left:.2f} left under today's cap")
        elif area in busy:
            skip(
                ticket,
                f"{busy[area]} is changing the same area ({area}); this one waits for it to merge",
            )
        elif shared and not ticket.get("repair"):
            holder = claimed[shared[0]]
            same = ", ".join(path for path in shared if claimed[path] == holder)
            skip(
                ticket,
                f"{holder} is likely to change the same file ({same}); "
                "this one waits for it to merge",
            )
        elif may_decide and decisions_waiting + likely >= max_decisions:
            skip(
                ticket,
                f"likely to add a decision for Chandler to think about, and "
                f"{decisions_waiting + likely} are already waiting or under way "
                f"(the limit is {max_decisions})",
            )
        elif ticket.get("rereads") and reread_today:
            skip(ticket, "a re-read of the stored jobs was already started today; one a day")
        else:
            left -= est
            if area in LOCKED_AREAS:
                busy[area] = ticket["id"]
            for path in files:
                claimed.setdefault(path, ticket["id"])
            likely += 1 if may_decide else 0
            reread_today = reread_today or bool(ticket.get("rereads"))
            result["picked"].append({"id": ticket["id"], "why": _why(ticket), "est_eur": est})

    picked = {entry["id"] for entry in result["picked"]}
    still = sum(1 for t in alone if t["id"] not in picked)
    result["queue"]["left_after_pick"] = still
    result["queue"]["pull"] = max(0, queue_min - still)
    return done()


def _run_moment(today):
    """The clock's moment, when the state is about today; None for a state about another
    day, so a replayed state counts its waits from the start of its own day."""
    clock = datetime.datetime.now(datetime.timezone.utc)
    return clock.isoformat() if clock.date().isoformat() == today else None


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Which tickets the lead agent may start in this run."
    )
    parser.add_argument(
        "state",
        nargs="?",
        default="-",
        help="JSON file with today, decisions_waiting, red, log and tickets (- = stdin)",
    )
    parser.add_argument(
        "--cap",
        type=float,
        default=None,
        help="daily cap in euros (default: config/lead_agent.json)",
    )
    args = parser.parse_args(argv)

    config = json.loads(CONFIG.read_text())
    cap = config["daily_cap_eur"] if args.cap is None else args.cap
    text = sys.stdin.read() if args.state == "-" else Path(args.state).read_text()
    state = json.loads(text)
    missing = [key for key in ("today", "decisions_waiting", "red") if key not in state]
    if missing:
        parser.error(
            f"the state has no {' or '.join(missing)}; a run that did not look must not "
            "be read as nothing waiting and nothing red"
        )
    undated = [
        n
        for n, entry in enumerate(state.get("log", []), 1)
        if isinstance(entry, dict) and has_failure(entry) and logged_time(entry) is None
    ]
    if undated:
        parser.error(
            f"log comment {undated[0]} holds a failed line and no time ({', '.join(LOG_TIME_FIELDS)}); "
            "a failure whose time is a guess can be tried again too soon (HIR-982)"
        )
    try:
        run_start(state.get("run_started"), datetime.datetime.now(datetime.timezone.utc))
    except ValueError as problem:
        parser.error(str(problem))
    answer = pick(
        state.get("tickets", []),
        state.get("log", []),
        state["today"],
        cap,
        decisions_waiting=state["decisions_waiting"],
        red=state["red"],
        max_decisions=config["max_decisions_waiting"],
        queue_min=config["queue_min"],
        decisions=state.get("decisions"),
        answers=state.get("answers"),
        max_questions=config["monday_questions_max"],
        max_yours=config["monday_yours_max"],
        max_think=config["monday_think_max"],
        approvals_waiting=state.get("approvals_waiting"),
        collided=state.get("collided"),
        sent_back=state.get("sent_back"),
        refused=state.get("label_refused"),
        failing=state.get("failing"),
        fixes_only=config.get(fixes.KEY),
        now=state.get("now") or _run_moment(state["today"]),
        reread_cost=state.get("reread_cost"),
        run_started=state.get("run_started"),
        open_pr_files=state.get("open_pr_files"),
    )
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
