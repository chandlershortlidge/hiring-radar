"""The lead agent's part of the Monday summary (HIR-274): what it started last week, which
tickets failed twice and will not be tried again, and its "needs you" lines that no open
pull request already carries.

Does:
  - read the comments on the Linear issue titled "Lead agent log" (one comment per round
    since HIR-934, which also means one per hourly start that found nothing to do; in
    the shape .claude/skills/lead-agent/SKILL.md step 7 fixes), read-only, with the key the
    caretaker posts with;
  - write one short Markdown section for app/merged_work.py to put after "Sent back and
    fixed".

Does NOT: write to Linear, decide what fails twice (scripts/lead_pick.py does, and never
picks such a ticket again), change what the lead agent logs, or call a model.

Invariants:
  - A ticket line, a repair line and a check-fix line (HIR-1018) are read with the same
    patterns scripts/lead_pick.py reads them with; tests/test_lead_log_week.py fails if
    they drift apart.
  - "Failed twice" counts failures over the whole log, and lists a ticket only when its
    second (or later) failure fell in the week: one listed last Monday is not listed again.
  - A "needs you" line is dropped only when it names a pull request (by number) or a
    ticket (by id) that is already listed under "Needs you" from the open pull requests.
  - If Linear cannot be read, or there is no key, the section says so in one line instead
    of raising: the rest of the Monday post must still go out.
"""

import re

LINEAR_URL = "https://api.linear.app/graphql"
LOG_TITLE = "Lead agent log"
HEADING = "# The lead agent's week"
FAILED = "failed"
MAX_PAGES = 20  # 2,000 comments; since HIR-934 the log grows by up to a few dozen a day
MAX_NEEDS = 10

# The same three patterns as scripts/lead_pick.py (LOG_LINE, REPAIR_LINE, CHECK_FIX_LINE).
LOG_LINE = re.compile(
    r"^\s*[-*]\s*(HIR-\d+)\s*\|(.*?)\|\s*result:\s*([a-z-]+)\s*\|\s*spend:\s*€\s*([0-9]+(?:\.[0-9]+)?)",
    re.MULTILINE,
)
REPAIR_LINE = re.compile(
    r"^\s*[-*]\s*repair\s+#(\d+)\b[^|\n]*\|.*?\|\s*result:\s*([a-z-]+)", re.MULTILINE
)
# A fix of a pull request whose check failed after its worker ended (HIR-985).
CHECK_FIX_LINE = re.compile(
    r"^\s*[-*]\s*check-fix\s+#(\d+)\b[^|\n]*\|.*?\|\s*result:\s*([a-z-]+)", re.MULTILINE
)
# How failed_twice names a check fix: "check-fix #n", apart from a repair's "#n".
FIX_KEY = "check-fix "
# A line of the log comment that starts one of its named fields ("Held:", "Queue:", ...).
FIELD = re.compile(r"^\s*\**([A-Z][A-Za-z ]{1,30}):\**\s*(.*)$")
TICKET = re.compile(r"\bHIR-\d+\b", re.I)
PR_NUMBER = re.compile(r"(?:#|/pull/)(\d+)\b")


# --- pure --------------------------------------------------------------------------------


def _in(day: str, start: str, end: str) -> bool:
    return start <= day <= end


def runs(log: list[dict], start: str, end: str) -> list[dict]:
    return [c for c in log if _in(c["date"], start, end)]


def _when(c: dict) -> tuple[str, str]:
    """Oldest first by the comment's full time, not its day (HIR-981): Linear may return
    the log newest first, and two rounds on one day must still be read in order."""
    return (c["date"], c.get("at") or "")


def last_results(log: list[dict], start: str, end: str) -> dict[str, str]:
    """Each ticket the week's runs started, with the result its last line in the week gave."""
    out: dict[str, str] = {}
    for c in sorted(runs(log, start, end), key=_when):
        for ticket, _, result, _ in LOG_LINE.findall(c["body"] or ""):
            if result != "running":
                out[ticket] = result
    return out


def failed_twice(log: list[dict], start: str, end: str) -> list[str]:
    """Tickets (`HIR-n`), repairs (`#n`) and check fixes (`check-fix #n`) whose second or
    later failure was in the week."""
    seen: dict[str, list[str]] = {}
    for c in log:
        body = c["body"] or ""
        for ticket, _, result, _ in LOG_LINE.findall(body):
            if result == FAILED:
                seen.setdefault(ticket, []).append(c["date"])
        for number, result in REPAIR_LINE.findall(body):
            if result == FAILED:
                seen.setdefault(f"#{number}", []).append(c["date"])
        for number, result in CHECK_FIX_LINE.findall(body):
            if result == FAILED:
                seen.setdefault(f"{FIX_KEY}#{number}", []).append(c["date"])
    out = []
    for key, days in seen.items():
        days.sort()
        if len(days) >= 2 and any(_in(d, start, end) for d in days[1:]):
            out.append(key)
    return sorted(out, key=lambda k: (_kind(k), int(re.sub(r"\D", "", k))))


def _kind(key: str) -> int:
    """Tickets first, then repairs, then check fixes."""
    return 2 if key.startswith(FIX_KEY) else 1 if key.startswith("#") else 0


def _twice_line(key: str) -> str:
    if key.startswith(FIX_KEY):
        return f"- The fix of the failed check on pull request {key[len(FIX_KEY) :]}"
    if key.startswith("#"):
        return f"- The repair of pull request {key}"
    return f"- {key}"


def needs_items(body: str) -> list[str]:
    """The items under one log comment's "Needs you:" field; [] when it says nothing."""
    items, on = [], False
    for line in (body or "").splitlines():
        m = FIELD.match(line)
        if m:
            on = m.group(1).strip().lower() == "needs you"
            line = m.group(2) if on else ""
        if not on:
            continue
        line = line.strip().lstrip("-*> ").strip()
        if line and line.lower().rstrip(".") not in ("nothing", "none"):
            items.append(line[:300])
    return items


def covered(item: str, waiting: list[dict]) -> bool:
    """True when the item names a pull request, or the ticket of one, that is open and
    already listed under "Needs you"."""
    numbers = {str(p.get("number")) for p in waiting}
    tickets = set()
    for p in waiting:
        tickets |= {t.upper() for t in TICKET.findall(p.get("title") or "")}
        tickets |= {t.upper() for t in TICKET.findall((p.get("head") or {}).get("ref") or "")}
    return any(n in numbers for n in PR_NUMBER.findall(item)) or any(
        t.upper() in tickets for t in TICKET.findall(item)
    )


def section(log: list[dict], start: str, end: str, waiting: list[dict]) -> str:
    week = runs(log, start, end)
    lines = [HEADING, ""]
    if not week:
        return f"{HEADING}\n\nThe lead agent wrote no log last week: it did not run.\n"
    results = last_results(log, start, end)
    n = len(week)
    # One log comment is one round, not one run, since HIR-934: a run is several rounds.
    head = f"It worked {n} round{'s' if n != 1 else ''}"
    if results:
        counts: dict[str, int] = {}
        for r in results.values():
            counts[r] = counts.get(r, 0) + 1
        parts = ", ".join(
            f"{c} {r}" for r, c in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
        )
        k = len(results)
        head += f" and started {k} ticket{'s' if k != 1 else ''}: {parts}."
    else:
        head += " and started no ticket."
    lines += [head, ""]
    twice = failed_twice(log, start, end)
    lines += ["## Failed twice, not tried again", ""]
    if twice:
        lines += [_twice_line(k) for k in twice]
    else:
        lines.append("Nothing failed twice.")
    lines.append("")
    items: list[str] = []
    for c in sorted(week, key=_when):
        for item in needs_items(c["body"]):
            if item not in items and not covered(item, waiting):
                items.append(item)
    lines += ['## Its "needs you" lines not listed above', ""]
    if items:
        lines += [f"- {i}" for i in items[:MAX_NEEDS]]
        if len(items) > MAX_NEEDS:
            lines.append(f"- and {len(items) - MAX_NEEDS} more in the log.")
    else:
        lines.append("Nothing beyond the pull requests above.")
    return "\n".join(lines).rstrip() + "\n"


# --- reading Linear ----------------------------------------------------------------------

QUERY = (
    """query($team: ID!, $after: String) {
  issues(first: 5, filter: {team: {id: {eq: $team}}, title: {eq: "%s"}}) {
    nodes { comments(first: 100, after: $after) {
      nodes { body createdAt } pageInfo { hasNextPage endCursor } } } } }"""
    % LOG_TITLE
)


def fetch(key: str, team_id: str, post_json) -> list[dict]:
    """Every comment on the log issue, as {"date", "at", "body"}: the day, the full time
    it was written, and its text. post_json(url, payload,
    headers) is injected so tests never reach Linear."""
    out, after = [], None
    for _ in range(MAX_PAGES):
        r = post_json(
            LINEAR_URL,
            {"query": QUERY, "variables": {"team": team_id, "after": after}},
            {"Authorization": key, "Content-Type": "application/json"},
        )
        if r.get("errors") or "data" not in r:
            raise RuntimeError(f"Linear: {str(r.get('errors') or r)[:200]}")
        nodes = r["data"]["issues"]["nodes"]
        if not nodes:
            raise RuntimeError(f'no issue titled "{LOG_TITLE}"')
        page = nodes[0]["comments"]
        out += [
            {"date": n["createdAt"][:10], "at": n["createdAt"], "body": n.get("body") or ""}
            for n in page["nodes"]
        ]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return out


def week_text(
    start: str, end: str, waiting: list[dict], key: str | None, team_id: str, post_json
) -> str:
    """The section, or one plain line saying the log could not be read. Never raises."""
    if not key:
        return f"{HEADING}\n\nNot read: there is no Linear key on the server.\n"
    try:
        log = fetch(key, team_id, post_json)
    except Exception as e:  # noqa: BLE001 - any failure here must not stop the Monday post
        return (
            f"{HEADING}\n\nLinear could not be read this morning ({type(e).__name__}: "
            f"{str(e)[:120]}), so this week has nothing from the lead agent's log. "
            f'Its runs are the comments on the "{LOG_TITLE}" issue.\n'
        )
    return section(log, start, end, waiting)
