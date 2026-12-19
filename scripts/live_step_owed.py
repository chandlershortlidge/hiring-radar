"""Keep a ticket open when its code merged but a live step it asks for is still owed (HIR-1093).

Run by .github/workflows/live-step-owed.yml when a pull request merges into main. The Linear
GitHub link moves the pull request's ticket to Done on the merge, seconds after it. On
17-18 December twenty tickets closed that way although their "Done when" still asked for a
repair run on the live database, a dry run, or a report posted on a ticket, and nobody
noticed for a day.

Does:
1. Read the ticket (from the branch name, else the title) and its "Done when" list.
2. Find the items that need the live site or a posted result: a repair or dry run, a check
   "on the live site" or "on the live database", a list or report "posted here" or "on
   this ticket" / "on HIR-n", "a comment on ...". A ticked box ("- [x]") counts as met.
   A bold status line ("**Status (17 Dec):** ...") saying such a step is still to do
   after the merge ("Not Done until", "Left after merge") counts too, when the "Done
   when" has no live item; one that says "nothing left after the merge", or names no
   live step, does not.
3. If one is owed: wait until Linear has moved the ticket to Done (it does so a few
   seconds after the merge; waiting first stops it from overwriting this step), then move
   it back to In Progress, add the label `live-step-owed`, and comment the owed items.
   The lead agent lists those tickets first each round and starts their step
   (`.claude/skills/lead-agent/SKILL.md`, step 3a).

Does NOT: run any repair, judge whether the step was already done elsewhere, or touch a
ticket that is Cancelled. A ticket with nothing owed is left exactly as Linear left it.

The ticket closes when whoever does the live step ticks its box, removes the label and sets
it to Done (`.claude/skills/work-issue/SKILL.md`, "A ticket whose live step is owed").

    python3 scripts/live_step_owed.py --ticket HIR-964 --print     # show, change nothing
    python3 scripts/live_step_owed.py --branch chandlershortlidge/hir-964-x --title "..." --pr 731
"""

import argparse
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

LABEL = "live-step-owed"
LABEL_COLOR = "#f2994a"
BACK_TO = "In Progress"
WAIT_SECONDS = 180
POLL_SECONDS = 10

TICKET = re.compile(r"\bhir-(\d+)\b", re.IGNORECASE)
# Merges that cannot carry a ticket's live step: an undo, or a drafted bug-memory note.
SKIP_TITLE = re.compile(r"^(HIR-\d+\W+)?(undo #\d+|revert(s|ed)?\b)", re.IGNORECASE)
SKIP_BRANCH = ("bug-memory/",)

# "## Done when", "**Done when:** ...", "Done when (this ticket)", "What should be true when
# this is done". The section runs to the next heading, collapsible block or "Likely files".
DONE_HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?\**\s*(done when\b|what should be true when this is done)",
    re.IGNORECASE,
)
# Also a bold label ("**Out of scope:** ...", "**Status (17 Dec):**") and a rule ("---").
SECTION_END = re.compile(
    r"^\s*(#{1,6}\s|>>>|\+\+\+|likely files:|\*\*[^*\n]+:\s*\*\*|\*\*[^*\n]+\*\*:|(?:-\s*){3,}$|(?:\*\s*){3,}$|(?:_\s*){3,}$)",
    re.IGNORECASE,
)

# An item that needs the live site, the server, or a result posted on a ticket.
LIVE = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\blive (site|database|data|server)\b",
        r"\bon the server\b",
        r"\bdry[- ]run\b",
        r"\brepair (workflow|run)\b",
        r"\bposted (here|on (this|the|its|that) (parent )?ticket|on HIR-\d+)\b",
        r"\b(is|are) (posted |written |listed )?on (this|the parent) ticket\b",
        r"\b(written|listed|reported) (here|on (this ticket|HIR-\d+))\b",
        r"\bis posted on HIR-\d+\b",
        r"^\W*a comment (on|here|lists|gives)\b",
    )
]
# A status line that says the ticket is not finished at merge.
OWED_STATUS = re.compile(
    r"(not (mark )?done until|do not mark done|(still to do|remaining|left) after (the )?(merge|it merges))",
    re.IGNORECASE,
)
# Only a bold "Status" label starts a status line: "**Status (17 Dec):**" or "**Status**:".
STATUS_LINE = re.compile(
    r"^\s*\*\*\s*(status\b[^*:\n]*?)\s*(?::\s*\*\*|\*\*\s*:)\s*", re.IGNORECASE
)
# "nothing left after the merge", "no step remaining after merge": the clause says the opposite.
NEGATED = re.compile(r"\b(nothing|no|none)\b[^.;:]*$", re.IGNORECASE)

# A bullet is "- ", "* " or "1. " with a space after: "**bold" and "---" are not bullets.
CHECKED = re.compile(r"^\s*[-*]\s+\[[xX]\]")
BULLET = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(?:\[[ xX]\]\s*)?")


def plain(text):
    """The description as words: Linear's issue tags and links become their labels."""
    text = re.sub(r"<(issue|pull-request)\b[^>]*\blabel=\"([^\"]*)\"[^>]*/?>", r"\2", text or "")
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https://linear\.app/[^/\s]+/issue/(HIR-\d+)\S*", r"\1", text)
    return text


def body_without_notes(text):
    """Everything before the collapsible "Agent notes": what the ticket asks, not hints."""
    m = re.search(r"^\s*(>>>|\+\+\+)\s*agent notes", text, re.IGNORECASE | re.MULTILINE)
    return text[: m.start()] if m else text


def done_when_items(description):
    """The items of the ticket's "Done when" list, each as (text, ticked)."""
    lines = body_without_notes(plain(description)).splitlines()
    items, inside, after_blank = [], False, False
    for line in lines:
        blank = not line.strip()
        head = DONE_HEADING.match(line)
        if head:
            inside = True
            rest = line[head.end() :]
            rest = re.sub(r"^[^\w]*", "", re.sub(r"^\s*\([^)]*\)", "", rest))
            if rest.strip():  # "**Done when:** a pull request that ..." on one line
                items.append((rest.strip(), False))
            continue
        if inside and SECTION_END.match(line):
            inside = False
            continue
        if (
            inside
            and not blank
            and items
            and after_blank
            and not BULLET.match(line)
            and not line[0].isspace()
        ):
            inside = False  # a paragraph after the list is not part of it; an indented one is
        if inside and not blank:
            if BULLET.match(line) or not items:
                items.append((BULLET.sub("", line).strip(), bool(CHECKED.match(line))))
            else:  # a wrapped line belongs to the item above
                text, ticked = items[-1]
                items[-1] = (f"{text} {line.strip()}", ticked)
        after_blank = blank
    return items


def owed(description):
    """What the ticket still asks of the live site after its code merges: a list of lines."""
    live = [
        (text, ticked)
        for text, ticked in done_when_items(description)
        if any(p.search(text) for p in LIVE)
    ]
    if live:  # every live item ticked: met, whatever an old status line still says
        return [text for text, ticked in live if not ticked]
    for line in body_without_notes(plain(description)).splitlines():
        label = STATUS_LINE.match(line)
        if not label:
            continue
        rest = line[label.end() :].strip()
        m = OWED_STATUS.search(rest)
        if m and not NEGATED.search(rest[: m.start()]) and any(p.search(rest) for p in LIVE):
            return [f"{label.group(1).strip()}: {rest}"]
    return []


def ticket_of(branch, title):
    for text in (branch or "", title or ""):
        m = TICKET.search(text)
        if m:
            return f"HIR-{m.group(1)}"
    return None


def comment(found, pr):
    merged = f"The code merged in #{pr}" if pr else "The code merged"
    lines = "\n".join(f"* {f}" for f in found)
    return (
        "**Live step owed.** "
        f"{merged}, but this ticket still asks for something on the live site or a posted "
        f"result:\n\n{lines}\n\n"
        f"Moved back to {BACK_TO} with the label `{LABEL}`. The lead agent starts the step. "
        "Whoever does it ticks the item above, removes the label and sets the ticket to Done."
    )


# --- Linear --------------------------------------------------------------------------------


class Tracker:
    """The few Linear calls this script makes."""

    def __init__(self, key, post=None, sleep=time.sleep):
        from repair_report import Linear

        self.linear = Linear(key, post=post)
        self.sleep = sleep

    def issue(self, tid):
        return self.linear.q(
            """query($id: String!) { issue(id: $id) { id identifier description
                state { name type } team { id }
                labels { nodes { id name } } } }""",
            id=tid,
        )["issue"]

    def wait_for_done(self, tid, seconds=WAIT_SECONDS, every=POLL_SECONDS):
        """The issue once Linear has closed it, or as it is when the wait runs out."""
        waited = 0
        while True:
            issue = self.issue(tid)
            if issue["state"]["type"] in ("completed", "canceled") or waited >= seconds:
                return issue
            self.sleep(every)
            waited += every

    def state_id(self, team, name):
        states = self.linear.q(
            "query($id: String!) { team(id: $id) { states { nodes { id name } } } }", id=team
        )["team"]["states"]["nodes"]
        for s in states:
            if s["name"] == name:
                return s["id"]
        raise RuntimeError(f"the team has no state named {name!r}")

    def label_id(self, team):
        nodes = self.linear.q(
            """query($name: String!) { issueLabels(filter: {name: {eq: $name}}) {
                nodes { id team { id } } } }""",
            name=LABEL,
        )["issueLabels"]["nodes"]
        for n in nodes:
            if n.get("team") is None or n["team"]["id"] == team:
                return n["id"]
        return self.linear.q(
            """mutation($name: String!, $team: String!, $color: String!) {
                issueLabelCreate(input: {name: $name, teamId: $team, color: $color}) {
                issueLabel { id } } }""",
            name=LABEL,
            team=team,
            color=LABEL_COLOR,
        )["issueLabelCreate"]["issueLabel"]["id"]

    def hold_open(self, issue, body):
        team = issue["team"]["id"]
        self.linear.q(
            """mutation($id: String!, $state: String!, $labels: [String!]) {
                issueUpdate(id: $id, input: {stateId: $state, addedLabelIds: $labels}) {
                success } }""",
            id=issue["id"],
            state=self.state_id(team, BACK_TO),
            labels=[self.label_id(team)],
        )
        self.linear.q(
            """mutation($issue: String!, $body: String!) {
                commentCreate(input: {issueId: $issue, body: $body}) { success } }""",
            issue=issue["id"],
            body=body,
        )


def run(tracker, tid, pr=None, show_only=False, log=print):
    """Check one merged ticket and hold it open when a live step is owed. Returns the items."""
    issue = tracker.issue(tid)
    if issue["state"]["type"] == "canceled":
        log(f"{tid} is cancelled: left alone")
        return []
    found = owed(issue.get("description") or "")
    if not found:
        log(f"{tid}: no live step in its Done when; left as Linear has it")
        return []
    body = comment(found, pr)
    if show_only:
        log(f"{tid} would be held open:\n{body}")
        return found
    issue = tracker.wait_for_done(tid)
    if issue["state"]["type"] == "canceled":
        log(f"{tid} was cancelled meanwhile: left alone")
        return []
    if (
        any(n["name"] == LABEL for n in issue["labels"]["nodes"])
        and issue["state"]["type"] != "completed"
    ):
        log(f"{tid} already carries {LABEL} and is open: nothing to do")
        return found
    tracker.hold_open(issue, body)
    log(f"{tid} held open ({issue['state']['name']} -> {BACK_TO}), {len(found)} item(s) owed")
    return found


def main(argv=None, tracker=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticket")
    ap.add_argument("--branch", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--pr", default="")
    ap.add_argument("--print", action="store_true", help="show what would happen, change nothing")
    args = ap.parse_args(argv)
    if any(args.branch.startswith(b) for b in SKIP_BRANCH) or SKIP_TITLE.search(args.title):
        print(f"{args.branch or args.title}: an undo or a bug-memory draft, not checked")
        return 0
    tid = args.ticket or ticket_of(args.branch, args.title)
    if not tid:
        print("no ticket in the branch or the title: nothing to check")
        return 0
    if tracker is None:
        key = os.environ.get("LINEAR_API_KEY")
        if not key:
            print("LINEAR_API_KEY is not set: cannot read the ticket", file=sys.stderr)
            return 2
        tracker = Tracker(key)
    run(tracker, tid.upper(), pr=args.pr or None, show_only=args.print)
    return 0


if __name__ == "__main__":
    sys.exit(main())
