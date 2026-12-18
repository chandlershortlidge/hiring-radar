"""Wake the lead agent when new work reaches Todo and no run is going (HIR-1015).

The lead agent's scheduled task starts hourly and on every merge into main. Nothing
started it when a new ticket arrived, so new work could wait up to an hour. A GitHub
workflow runs this on a 15-minute schedule that GitHub keeps hours late (HIR-1095), so it
only sometimes shortens that wait; the hourly start remains the promise. It reads Linear
and starts the task through its API trigger only when all three hold:

1. agents are not paused: no open `AGENTS PAUSED` issue, read the way the merger reads
   it (`merge_reviewed.paused`, HIR-1095). A run started during a pause only finds the
   pause and stops, so waking one is a wasted session each time;
2. no run is going: the same rule a run uses to stop a second start
   (`lead_round.start`, `run_alive_minutes` in config/lead_agent.json);
3. a Todo ticket agents may run was created or changed after the lead agent last wrote
   its log. Tickets labelled attended, hands-on, parked or not-ready never count.

`decide` is pure and tested; `main` does the reading and the one POST.
"""

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_round import _when, pace, start  # noqa: E402
from merge_reviewed import PAUSE_TITLE, Linear, paused  # noqa: E402

LINEAR_URL = "https://api.linear.app/graphql"
TEAM_ID = "536d7e60-8726-44aa-9e3a-b273910d72d5"  # Hiring-radar
LOG_ISSUE = "HIR-281"  # "Lead agent log"
CONFIG = Path(__file__).resolve().parent.parent / "config" / "lead_agent.json"
NOT_FOR_AGENTS = {"attended", "hands-on", "parked", "not-ready"}
FIRE_BETA = "experimental-cc-routine-2026-04-01"


def decide(log, todo, now, alive_minutes, pause=()):
    """Should the lead agent be woken? `log` is the log issue's comments (body,
    updatedAt); `todo` is the Todo tickets (identifier, labels, createdAt, updatedAt);
    `pause` is the open issues titled AGENTS PAUSED (title, state.type)."""
    if paused(pause):
        return {
            "fire": False,
            "tickets": [],
            "line": f"Agents are paused ({PAUSE_TITLE} is open); nothing to wake.",
        }
    running = start(log, now, alive_minutes)
    if not running["go"]:
        return {"fire": False, "tickets": [], "line": running["line"]}
    seen = [t for t in (_when(c.get("updatedAt") or c.get("createdAt")) for c in log) if t]
    last = max(seen) if seen else None
    new = []
    for t in todo:
        if NOT_FOR_AGENTS & {label.lower() for label in t.get("labels", [])}:
            continue
        changed = _when(t.get("updatedAt") or t.get("createdAt"))
        if last is None or (changed is not None and changed > last):
            new.append(t["identifier"])
    if not new:
        return {
            "fire": False,
            "tickets": [],
            "line": "No new Todo ticket since the last run; nothing to wake for.",
        }
    return {
        "fire": True,
        "tickets": sorted(new, key=lambda i: int(i.split("-")[1])),
        "line": f"No run is going and {len(new)} Todo ticket(s) are new or changed since the last run.",
    }


def _linear(key, query, **variables):
    req = urllib.request.Request(
        LINEAR_URL,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"content-type": "application/json", "authorization": key},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if out.get("errors"):
        raise RuntimeError(f"Linear: {out['errors']}")
    return out["data"]


# The log's most recently updated comments (HIR-1095). Linear lists newest first, so
# `first` is the newest end; `last: 20` read the oldest twenty, never saw a working run,
# and woke a second session on every run. Ordered by updatedAt, not the default
# createdAt, because a working run keeps editing its one comment.
LOG_QUERY = (
    "query($id: String!) { issue(id: $id) {"
    " comments(first: 20, orderBy: updatedAt) { nodes { body createdAt updatedAt } } } }"
)


def read_log(key, linear=None):
    data = (linear or _linear)(key, LOG_QUERY, id=LOG_ISSUE)
    return data["issue"]["comments"]["nodes"]


def read_todo(key):
    tickets, after = [], None
    while True:
        data = _linear(
            key,
            "query($team: ID!, $after: String) { issues(first: 100, after: $after, filter: {"
            ' team: {id: {eq: $team}}, state: {type: {eq: "unstarted"}}}) {'
            " pageInfo { hasNextPage endCursor }"
            " nodes { identifier createdAt updatedAt labels { nodes { name } } } } }",
            team=TEAM_ID,
            after=after,
        )["issues"]
        for n in data["nodes"]:
            tickets.append({**n, "labels": [label["name"] for label in n["labels"]["nodes"]]})
        if not data["pageInfo"]["hasNextPage"]:
            return tickets
        after = data["pageInfo"]["endCursor"]


def fire(url, token, text):
    req = urllib.request.Request(
        url,
        data=json.dumps({"text": text}).encode(),
        headers={
            "authorization": f"Bearer {token}",
            "anthropic-beta": FIRE_BETA,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="decide and print, never fire")
    args = ap.parse_args(argv)
    names = ["LINEAR_API_KEY"] + (
        [] if args.dry_run else ["LEAD_AGENT_FIRE_URL", "LEAD_AGENT_FIRE_TOKEN"]
    )
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"::error::Not set: {', '.join(missing)}. Add them as repository secrets (HIR-1015).")
        return 1
    key = os.environ["LINEAR_API_KEY"]
    alive = json.loads(CONFIG.read_text())["run_alive_minutes"]
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    quiet = pace(now, json.loads(CONFIG.read_text()))["quiet"]
    if quiet:
        print(quiet)  # HIR-1149: no wake-up in the quiet hours before the plan resets
        return 0
    verdict = decide(
        read_log(key),
        read_todo(key),
        now,
        alive,
        Linear(key).open_issues(PAUSE_TITLE),
    )
    print(verdict["line"], " ".join(verdict["tickets"]))
    if verdict["fire"] and not args.dry_run:
        status = fire(
            os.environ["LEAD_AGENT_FIRE_URL"],
            os.environ["LEAD_AGENT_FIRE_TOKEN"],
            "Woken because new Todo tickets arrived: " + ", ".join(verdict["tickets"]),
        )
        print(f"Lead agent woken (HTTP {status}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
