"""The Monday summary's first section (HIR-921): how many launch blockers are left, and
which.

Chandler, 16 Dec 2026: every open bug that shows visitors wrong job data, leaks private
data or is a security hole, or stops collection or breaks a main page gets the Linear
label `launch-blocker`; agents work those first; the site launches when the list is
empty. This module says where that list stands, at the top of the Monday post.

Does:
  - read the open tickets labelled `launch-blocker` from Linear, one read-only request,
    with the key the caretaker posts with;
  - write one short Markdown section for app/caretaker_run.py to put first.

Does NOT: label, file or close a ticket, decide what is a launch blocker (AGENTS.md says
which bugs get the label; the agent that files them adds it), or call a model.

Invariants:
  - The count line is the same sentence the lead agent's log carries
    (scripts/lead_pick.py `launch_blockers`): "Launch blockers: N open (N in progress,
    N waiting for you)". "Waiting for you" is a ticket labelled `attended`; "in progress"
    is one In Progress or In Review and not waiting for you, so no ticket is in both
    (HIR-981). A ticket closed as a duplicate is not open. tests/test_launch_blockers.py
    fails if they drift.
  - If Linear cannot be read, or there is no key, the section says so in one line instead
    of raising: the rest of the Monday post must still go out.
"""

LINEAR_URL = "https://api.linear.app/graphql"
LABEL = "launch-blocker"
HEADING = "# Launch blockers"
UNDER_WAY = ("In Progress", "In Review")
MANUAL = "manual"
WAITING_STATES = ("Backlog", "Triage")
CLOSED = ("Done", "Canceled", "Cancelled", "Duplicate")  # as scripts/lead_pick.py


# --- pure --------------------------------------------------------------------------------


def _waiting(issue: dict) -> bool:
    return MANUAL in {str(n).lower() for n in issue.get("labels") or []} or (
        issue.get("state") in WAITING_STATES
    )


def line(issues: list[dict]) -> str:
    under_way = sum(1 for i in issues if i.get("state") in UNDER_WAY and not _waiting(i))
    waiting = sum(1 for i in issues if _waiting(i))
    return (
        f"Launch blockers: {len(issues)} open ({under_way} in progress, {waiting} waiting for you)"
    )


def section(issues: list[dict]) -> str:
    """The section, from the open launch-blocker tickets: the count, then one line per
    ticket with its title, what is happening to it, and its link."""
    if not issues:
        return f"{HEADING}\n\n{line(issues)}. Nothing labelled as blocking the launch is open.\n"

    def status(i: dict) -> str:
        if _waiting(i):
            return "waiting for you"
        if i.get("state") in UNDER_WAY:
            return "an agent is on it"
        return "queued for the agents"

    rows = "\n".join(
        f"- {i['title']} ({status(i)}): {i.get('url') or i['id']}"
        for i in sorted(issues, key=lambda i: (not _waiting(i), i.get("state") not in UNDER_WAY))
    )
    return f"{HEADING}\n\n{line(issues)}. The site launches when this list is empty.\n\n{rows}\n"


# --- reading Linear ----------------------------------------------------------------------


def fetch(key: str, team_id: str, post_json) -> list[dict]:
    """The team's open tickets labelled `launch-blocker`. One request. post_json(url,
    payload, headers) is injected so tests never reach Linear."""
    q = """query($team: ID!, $label: String!) { issues(first: 250, filter: {
             team: {id: {eq: $team}}, labels: {some: {name: {eqIgnoreCase: $label}}},
             state: {type: {nin: ["completed", "canceled", "duplicate"]}}})
             { nodes { identifier title url state { name } labels { nodes { name } } } } }"""
    r = post_json(
        LINEAR_URL,
        {"query": q, "variables": {"team": team_id, "label": LABEL}},
        {"Authorization": key, "Content-Type": "application/json"},
    )
    if r.get("errors") or "data" not in r:
        raise RuntimeError(f"Linear: {str(r.get('errors') or r)[:200]}")
    nodes = [
        n for n in r["data"]["issues"]["nodes"] if (n.get("state") or {}).get("name") not in CLOSED
    ]
    return [
        {
            "id": n["identifier"],
            "title": n["title"],
            "url": n.get("url"),
            "state": (n.get("state") or {}).get("name"),
            "labels": [x["name"] for x in (n.get("labels") or {}).get("nodes", [])],
        }
        for n in nodes
    ]


def week_text(key: str | None, team_id: str, post_json) -> str:
    """The section for the top of the Monday post. Never raises: a Monday without Linear
    still gets its post."""
    if not key:
        return f"{HEADING}\n\nNot read: there is no Linear key on the server.\n"
    try:
        return section(fetch(key, team_id, post_json))
    except Exception as e:  # noqa: BLE001 - any failure here must not stop the Monday post
        return (
            f"{HEADING}\n\nLinear could not be read this morning ({type(e).__name__}: "
            f'{str(e)[:120]}), so the launch blockers are not counted. They carry the label "{LABEL}".\n'
        )
