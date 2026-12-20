"""Tokens a lead agent round really used, per role, from Claude Code's own usage records.

HIR-1133. Nobody knew what a merged change costs in tokens, so no saving could be
checked. Claude Code keeps a record of every model reply on the machine it runs on:

    ~/.claude/projects/<folder>/<session id>.jsonl                      the lead agent
    ~/.claude/projects/<folder>/<session id>/subagents/agent-<id>.jsonl one per helper
    ~/.claude/projects/<folder>/<session id>/subagents/agent-<id>.meta.json  its kind

Each reply entry carries `message.id`, `message.usage` and a `timestamp`. One reply is
written as several entries with the same id and the same usage, so it is counted once.
Only replies inside the round (`--since`, optionally `--until`) count. The lead agent
runs this at the end of each round and copies `line` into its log comment
(.claude/skills/lead-agent/SKILL.md, step 7).

Role of a helper: its kind (`agentType`) when that is bug-hunter, reviewer, decider or
senior; "worker" when its task name starts with Work, Fix, Check-fix or Repair; "other"
otherwise. Ticket: the first HIR-n in its task name, when there is one.

Reads numbers, ids, times and task names only. No prompt or reply text is read into the
output or stored. Never fails a round: anything missing or unreadable prints "not
measured", and the exit code is always 0.

    python3 scripts/token_report.py --since 2026-12-19T06:00:00Z [--until ...]
        [--session-id <id>] [--projects-dir <dir>]

Prints one JSON object: {"line", "measured", "roles", "tickets", "helpers_started",
"unreadable"}. Does NOT call GitHub, Linear or a model.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

KINDS = ("input", "cache_write", "cache_read", "output")
USAGE_KEYS = {
    "input": "input_tokens",
    "cache_write": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
    "output": "output_tokens",
}
ROLE_ORDER = ("lead agent", "worker", "bug hunter", "reviewer", "decider", "senior", "other")
NAMED_KINDS = {
    "bug-hunter": "bug hunter",
    "reviewer": "reviewer",
    "decider": "decider",
    "senior": "senior",
}
WORKER_TASK = re.compile(r"^\s*(work|fix|check-fix|repair)\b", re.IGNORECASE)
TICKET = re.compile(r"\bHIR-\d+\b", re.IGNORECASE)


def parse_time(text):
    """An aware UTC datetime from an ISO time such as Linear and Claude Code write."""
    when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


def role_of(meta):
    """Role of a helper from its .meta.json contents (a dict, possibly empty)."""
    kind = NAMED_KINDS.get(str(meta.get("agentType") or ""))
    if kind:
        return kind
    if WORKER_TASK.match(str(meta.get("description") or "")):
        return "worker"
    return "other"


def ticket_of(meta):
    found = TICKET.search(str(meta.get("description") or ""))
    return found.group(0).upper() if found else None


def read_replies(path, since, until, seen):
    """(totals, first reply time in the window or None) for one record file.

    `seen` holds the message ids already counted, across all files, so a reply is never
    counted twice. A line that is not JSON (a record still being written) is skipped.
    Raises OSError when the file cannot be read."""
    totals = dict.fromkeys(KINDS, 0)
    first = None
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            message = entry.get("message") if isinstance(entry, dict) else None
            if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
                continue
            try:
                when = parse_time(entry["timestamp"])
            except (KeyError, TypeError, ValueError):
                continue
            if when < since or (until is not None and when > until):
                continue
            key = message.get("id") or entry.get("requestId") or entry.get("uuid")
            if key is None or key in seen:
                continue
            seen.add(key)
            usage = message["usage"]
            for kind in KINDS:
                value = usage.get(USAGE_KEYS[kind])
                if isinstance(value, int):
                    totals[kind] += value
            if first is None or when < first:
                first = when
    return totals, first


def add(into, totals):
    for kind in KINDS:
        into[kind] = into.get(kind, 0) + totals[kind]


def short(n):
    """12 -> "12", 12_345 -> "12k", 2_140_000 -> "2.1M"."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(n)


def not_measured(reason):
    return {
        "line": f"Tokens this round: not measured ({reason}).",
        "measured": False,
        "roles": {},
        "tickets": {},
        "helpers_started": 0,
        "unreadable": 0,
    }


def find_session(projects_dir, session_id):
    matches = sorted(Path(projects_dir).glob(f"*/{session_id}.jsonl"))
    return matches[0] if matches else None


def report(projects_dir, session_id, since, until=None):
    """The round's report as a dict (see the module docstring)."""
    if not session_id:
        return not_measured("no session id")
    main = find_session(projects_dir, session_id)
    if main is None:
        return not_measured("no usage record for this session")

    seen = set()
    roles = {}
    tickets = {}
    helpers = {}
    started = 0
    unreadable = 0
    try:
        totals, first = read_replies(main, since, until, seen)
    except OSError:
        return not_measured("the lead agent's usage record could not be read")
    if first is not None:
        add(roles.setdefault("lead agent", {}), totals)

    helper_dir = main.with_suffix("") / "subagents"
    for path in sorted(helper_dir.glob("**/agent-*.jsonl")) if helper_dir.is_dir() else []:
        try:
            meta = json.loads(
                path.with_name(path.name[: -len(".jsonl")] + ".meta.json").read_text("utf-8")
            )
            if not isinstance(meta, dict):
                meta = {}
        except (OSError, ValueError):
            meta = {}
        try:
            totals, first = read_replies(path, since, until, seen)
        except OSError:
            unreadable += 1
            continue
        if first is None:
            continue
        role = role_of(meta)
        add(roles.setdefault(role, {}), totals)
        helpers[role] = helpers.get(role, 0) + 1
        ticket = ticket_of(meta)
        if ticket:
            add(tickets.setdefault(ticket, {}), totals)
        started += 1

    if not roles:
        result = not_measured("no replies recorded in this round")
        result["unreadable"] = unreadable
        return result

    parts = []
    for role in ROLE_ORDER:
        if role not in roles:
            continue
        t = roles[role]
        name = role if role == "lead agent" else f"{role} ({helpers.get(role, 0)})"
        parts.append(
            f"{name}: fresh in {short(t['input'])}, cache writes {short(t['cache_write'])}, "
            f"cache reads {short(t['cache_read'])}, out {short(t['output'])}"
        )
    line = "Tokens this round: " + "; ".join(parts) + f". Helpers started: {started}."
    if unreadable:
        line += f" {unreadable} helper record{'s' if unreadable != 1 else ''} not measured."
    return {
        "line": line,
        "measured": True,
        "roles": roles,
        "tickets": tickets,
        "helpers_started": started,
        "unreadable": unreadable,
    }


def default_projects_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", help="round start, ISO time (UTC if no zone)")
    parser.add_argument("--until", help="round end, ISO time; default: now")
    parser.add_argument("--session-id", default=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    parser.add_argument("--projects-dir", default=default_projects_dir())
    args = parser.parse_args(argv)
    try:
        if not args.since:
            raise ValueError("no round start given")
        since = parse_time(args.since)
        until = parse_time(args.until) if args.until else None
        result = report(args.projects_dir, args.session_id, since, until)
    except Exception as exc:  # never stop a round
        result = not_measured(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
