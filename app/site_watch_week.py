"""The robot visitor's part of the Monday summary (HIR-260): what broke on the live site
last week, what was rolled back, what was fixed, and what broke again after two fixes.

Does:
  - read the robot visitor's own tickets from Linear (scripts/site_watch_ticket.py files
    them; HIR-258), one read-only request a week with the key the caretaker posts with;
  - write two pieces of Markdown for app/caretaker_run.py: a short "needs you" block that
    goes at the very top of the Monday post, and the week's report that goes after the
    pull requests.

Does NOT: file, label, close or comment on a ticket, decide what counts as "after two
fixes" (the ticket script does, and marks such a ticket `attended`), touch the site, or
call a model.

Invariants:
  - Only the robot's tickets are read: the fixed titles the ticket script writes. Any other
    ticket whose title happens to start with "Site watch" (HIR-258 itself) is ignored.
  - "Needs you" is every *open* robot ticket labelled `attended`, plus an open ticket that
    went straight to Chandler: "site down and rollback failed", or a deploy whose rollback
    did not run (HIR-970). The label is the whole test; this module never recounts fixes.
  - A failed deploy that was rolled back has its own ticket (HIR-760); it is listed like
    any other break, and after two fixes it is `attended` like any other (HIR-970).
  - "Rolled back" is read from the sentence the ticket script puts in a deploy ticket
    (ROLLED_BACK); tests/test_site_watch_week.py fails if that wording drifts.
  - If Linear cannot be read, or there is no key, `week_text` says so in one line instead
    of raising: the rest of the Monday post must still go out.

DECISIONS 2026-11-15 (HIR-260).
"""

import re

LINEAR_URL = "https://api.linear.app/graphql"
PATH_TITLE = re.compile(r'^Site watch: "(.*)" fails$')
UPTIME_TITLE = "Site watch: the site does not answer"
DOWN_TITLE = "Site down and rollback failed"
# scripts/site_watch_ticket.py's titles for a failed release (HIR-760, HIR-317, HIR-970).
DEPLOY_FAILED_TITLE = "Site watch: a deploy failed and was rolled back"
NOT_DONE_TITLES = (
    "Deploy failed the robot visitor and the rollback did not run",
    "Deploy failed and the rollback did not run",
)
# Filed straight to Chandler, Urgent: listed for him whatever their labels.
TO_YOU_AT_ONCE = (DOWN_TITLE, *NOT_DONE_TITLES)
ROLLED_BACK = "The deploy was rolled back"  # scripts/site_watch_ticket.py, WHAT_HAPPENED["deploy"]
# The same script's per-page tickets when the page failed on the rolled-back version too
# (WHAT_HAPPENED "still-failing" and "still-failing-deploy"; HIR-1094).
FAILS_ON_OLD_TOO = "failed on that version too"
DEPLOY_NEVER_CHECKED = "A deploy failed before the robot visitor could check it"
ATTENDED = "attended"
HEADING = "# The robot visitor"


# --- pure --------------------------------------------------------------------------------


def is_robot_ticket(title: str) -> bool:
    return bool(PATH_TITLE.match(title)) or title in (
        UPTIME_TITLE,
        DEPLOY_FAILED_TITLE,
        *TO_YOU_AT_ONCE,
    )


def what(title: str) -> str:
    """What a visitor would have seen, from the ticket's title."""
    if title == UPTIME_TITLE:
        return "The site did not answer"
    if title == DOWN_TITLE:
        return "The site went down and the automatic rollback did not fix it"
    if title == DEPLOY_FAILED_TITLE:
        return "A change failed to go live"
    if title == NOT_DONE_TITLES[0]:
        # The robot ran on it, so it went live; the rollback did not undo it (HIR-1094).
        return (
            "A change went live, failed the robot visitor's check, and the automatic "
            "rollback did not run"
        )
    if title in NOT_DONE_TITLES:
        return "A change failed to go live and the automatic rollback did not run"
    name = PATH_TITLE.match(title).group(1)
    if name == "the robot visitor itself":
        return "The robot visitor itself could not finish its run"
    return f'"{name}" stopped working'


def is_open(i: dict) -> bool:
    return not (i.get("completed") or i.get("canceled"))


def what_now(i: dict) -> str:
    """`what`, plus "still live" for an open ticket whose broken change nobody undid. A
    closed ticket makes no claim about the present (HIR-1094)."""
    if i["title"] == NOT_DONE_TITLES[0] and is_open(i):
        return what(i["title"]) + ", so it is still live"
    return what(i["title"])


def _ref(i: dict) -> str:
    return f"[{i['id']}]({i['url']})" if i.get("url") else i["id"]


def _day(stamp: str) -> str:
    return stamp[:10]


def waits_for_you(i: dict) -> bool:
    return ATTENDED in i["labels"] or i["title"] in TO_YOU_AT_ONCE


def how(i: dict) -> str:
    """The second half of a "what broke" line: how it was found and what was done at once."""
    if i["title"] in TO_YOU_AT_ONCE:
        return "this went to you at once"
    if i["title"] == DEPLOY_FAILED_TITLE:
        return "it was rolled back, so the site kept the version that worked"
    if i["title"] == UPTIME_TITLE:
        return "found by the outside check that runs every five minutes"
    text = i.get("description") or ""
    if DEPLOY_NEVER_CHECKED in text:
        return (
            "after a change failed to go live; the site was put back on the version before, "
            "and this page fails there too"
        )
    if FAILS_ON_OLD_TOO in text:
        return (
            "right after a change went live; the change was rolled back, but this page fails "
            "on the version before too, so the change is probably not the cause"
        )
    if ROLLED_BACK in text:
        return (
            "right after a change went live; the change was rolled back, so the site kept working"
        )
    return (
        "found on the morning check; nothing was rolled back, because no change had just gone live"
    )


def needs_you(issues: list[dict]) -> str:
    """The block for the top of the Monday post, or "" when nothing waits for Chandler."""
    waiting = [i for i in issues if is_open(i) and waits_for_you(i)]
    if not waiting:
        return ""
    lines = ["# The live site: needs you", ""]
    for i in sorted(waiting, key=lambda i: i["created"]):
        if i["title"] in TO_YOU_AT_ONCE:
            lines.append(f"- {what_now(i)}. Open since {_day(i['created'])}: {_ref(i)}.")
        else:
            lines.append(
                f"- {what(i['title'])} again after two fixes in 30 days, so no agent is "
                f"working on it. Open since {_day(i['created'])}: {_ref(i)}."
            )
    return "\n".join(lines) + "\n"


def report(issues: list[dict], start: str, end: str) -> str:
    """What broke, what was fixed and what is still open, for `start`..`end` (dates)."""
    in_week = lambda stamp: bool(stamp) and start <= _day(stamp) <= end  # noqa: E731
    broke = sorted((i for i in issues if in_week(i["created"])), key=lambda i: i["created"])
    fixed = sorted((i for i in issues if in_week(i.get("completed"))), key=lambda i: i["completed"])
    still = sorted((i for i in issues if is_open(i)), key=lambda i: i["created"])
    if not (broke or fixed or still):
        return f"{HEADING}\n\nNothing broke on the live site all week.\n"
    lines = [HEADING, ""]
    if broke:
        lines += ["## What broke", ""]
        lines += [f"- {_day(i['created'])}: {what_now(i)}, {how(i)} ({_ref(i)})." for i in broke]
        lines.append("")
    if fixed:
        lines += ["## What was fixed", ""]
        for i in fixed:
            again = [
                j for j in issues if j["title"] == i["title"] and j["created"] > i["completed"]
            ]
            tail = (
                f"it broke again on {_day(min(j['created'] for j in again))}"
                if again
                else "the robot visitor has not seen it break since"
            )
            lines.append(
                f"- {_day(i['completed'])}: the fix for {_ref(i)} went in "
                f"({what(i['title'])} on {_day(i['created'])}); {tail}."
            )
        lines.append("")
    if still:
        lines += ["## Still open", ""]
        for i in still:
            who = "waiting for you" if waits_for_you(i) else "for an agent to fix"
            lines.append(
                f"- {what(i['title'])}, open since {_day(i['created'])}, {who} ({_ref(i)})."
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --- reading Linear ----------------------------------------------------------------------


def fetch(start: str, key: str, team_id: str, post_json) -> list[dict]:
    """The robot's tickets touched since `start` (a date) or still open. One request.
    post_json(url, payload, headers) is injected so tests never reach Linear. Titles start
    with "Site " or, for a deploy whose rollback did not run, "Deploy failed" (HIR-970)."""
    q = (
        """query($team: ID!) { issues(first: 250, filter: {team: {id: {eq: $team}},
             and: [{or: [{title: {startsWith: "Site "}}, {title: {startsWith: "Deploy failed"}}]},
                   {or: [{updatedAt: {gte: "%sT00:00:00.000Z"}}, {state: {type: {nin: ["completed", "canceled"]}}}]}]})
             { nodes { identifier title description url createdAt completedAt canceledAt
                       labels { nodes { name } } } } }"""
        % start
    )
    r = post_json(
        LINEAR_URL,
        {"query": q, "variables": {"team": team_id}},
        {"Authorization": key, "Content-Type": "application/json"},
    )
    if r.get("errors") or "data" not in r:
        raise RuntimeError(f"Linear: {str(r.get('errors') or r)[:200]}")
    return [
        {
            "id": n["identifier"],
            "title": n["title"],
            "description": n.get("description") or "",
            "url": n.get("url"),
            "created": n["createdAt"],
            "completed": n.get("completedAt"),
            "canceled": n.get("canceledAt"),
            "labels": [x["name"] for x in (n.get("labels") or {}).get("nodes", [])],
        }
        for n in r["data"]["issues"]["nodes"]
        if is_robot_ticket(n["title"])
    ]


def week_text(start: str, end: str, key: str | None, team_id: str, post_json) -> tuple[str, str]:
    """(the "needs you" block for the top of the post or "", the week's report). Never
    raises: a Monday without Linear still gets its post."""
    if not key:
        return "", f"{HEADING}\n\nNot read: there is no Linear key on the server.\n"
    try:
        issues = fetch(start, key, team_id, post_json)
    except Exception as e:  # noqa: BLE001 - any failure here must not stop the Monday post
        return "", (
            f"{HEADING}\n\nLinear could not be read this morning ({type(e).__name__}: "
            f"{str(e)[:120]}), so this week has no list of what broke on the live site. "
            'The robot visitor\'s tickets all start with "Site watch".\n'
        )
    return needs_you(issues), report(issues, start, end)
