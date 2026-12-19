"""MCP telemetry read back for the admin page, and the 30-day prune (HIR-750).

Does: read the usage log's per-call rows (app/mcp_usage.py writes them) as the admin
page's MCP section: summary cards with the refusals' reasons (`summary`), per-tool time and
outcomes (`per_tool`), retry loops (`retry_loops`), clients (`clients`), the searches that
come back empty (`empty_answers`), 12 weeks of trend (`weekly_trend`, `deploys`), the robot
visitor's benchmark across releases (`robot_benchmark`) and the current release against the
one before (`before_after`); the last poll (`last_poll`). `prune` rolls calls older than 30
days up into one row per day, tool, client and release, then deletes them.

Does NOT: write a call, or count the robot visitor (our own health check, which names itself
mcp_usage.ROBOT) anywhere but its own benchmark. It reads no skill list, search text or
error message: none is stored.

Invariants: every number but the benchmark leaves the robot out, through the one filter
`_HUMAN`. A row written before migration 042 has no outcome; it is read as success, refused
or broken from its old columns (`_OUTCOME`), so old and new rows count the same way. Times
are compared as stored, "YYYY-MM-DDTHH:MM:SSZ".
"""

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from app import mcp_usage

RETENTION_DAYS = 30
RETRY_CALLS = 3  # bad answers in a row, on one connection and tool, that make a retry loop
RETRY_MINUTES = 15  # the longest pause between two of them before the loop counts as over
MIN_CALLS = 50  # per tool and release, before a before/after difference is flagged
TREND_WEEKS = 12
BENCHMARK_RELEASES = 5
P95_WORSE = 1.25  # the 95th-percentile time is flagged when it grows by a quarter or more
RATE_WORSE = 2.0  # a share of calls (empty, refused, crashed) is flagged at +2 points


# How a call ended, for old rows too: before migration 042 only ok/error were stored.
def _outcome(table: str = "") -> str:
    t = f"{table}." if table else ""
    return (
        f"COALESCE({t}outcome, CASE WHEN {t}ok = 1 THEN 'success'"
        f" WHEN {t}error = '{mcp_usage.REFUSED}' THEN 'validation_error' ELSE 'runtime_error' END)"
    )


_OUTCOME = _outcome()


def _own_or_connection(column: str) -> str:
    """The call's own `column`, else the one its connection wrote down (via LEFT JOIN _s)."""
    return f"COALESCE(mcp_call.{column}, _s.{column})"


# Who made a call: its own client name, else the one its connection gave when it opened. A
# call written a moment before the other process wrote down its connection has no name of
# its own (HIR-847); this still knows it, so the robot is never counted as a person.
# Version and protocol fall back the same way, for the list of assistants (HIR-976).
_NAME = _own_or_connection("client_name")
_HUMAN = f"COALESCE({_NAME}, '') != :robot"  # every number but the benchmark
_ROBOT = f"{_NAME} = :robot"


def _calls(where: str) -> str:
    """The rows of one period as a subquery, with `oc` the outcome of every row and `who`,
    `who_version`, `who_protocol` its client as `_NAME` reads it (HIR-976)."""
    return (
        f"(SELECT mcp_call.*, {_OUTCOME} AS oc, {_NAME} AS who,"
        f" {_own_or_connection('client_version')} AS who_version,"
        f" {_own_or_connection('protocol_version')} AS who_protocol"
        f" FROM mcp_call LEFT JOIN mcp_session _s ON _s.id = mcp_call.session_id"
        f" WHERE mcp_call.called_at >= :since AND mcp_call.called_at < :until AND {where})"
    )


def _params(since: str, until: str) -> dict:
    return {"since": since, "until": until, "robot": mcp_usage.ROBOT}


def day_start(day: str) -> str:
    return f"{day}T00:00:00Z"


def _pick(values: list[float], share: int) -> float | None:
    """The value at `share` percent of the sorted list, as SQL's ROW_NUMBER picks it."""
    if not values:
        return None
    values = sorted(values)
    n = len(values)
    i = (n + 1) // 2 if share == 50 else (share * n + 99) // 100
    return values[max(i, 1) - 1]


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


# --- the summary cards ------------------------------------------------------------------------


@dataclass(frozen=True)
class Summary:
    calls: int
    connections: int
    empty: int
    refused: int
    crashed: int
    robot_calls: int
    robot_connections: int
    reasons: list[tuple[str, int]]  # refusals by error code, most first

    def share(self, n: int) -> float:
        return _pct(n, self.calls)


def summary(conn: sqlite3.Connection, since: str, until: str) -> Summary:
    p = _params(since, until)
    calls, connections, empty, refused, crashed = conn.execute(
        "SELECT count(*), count(DISTINCT session_id), sum(oc = 'empty_result'),"
        " sum(oc = 'validation_error'), sum(oc = 'runtime_error')"
        f" FROM {_calls(_HUMAN)}",
        p,
    ).fetchone()
    robot_calls, robot_connections = conn.execute(
        f"SELECT count(*), count(DISTINCT session_id) FROM {_calls(_ROBOT)}", p
    ).fetchone()
    reasons = conn.execute(
        # A call from before tracking began (migration 042) has no reason stored: say so,
        # rather than file it under a code it was never given (HIR-767).
        "SELECT CASE WHEN outcome IS NULL THEN 'not recorded'"
        " ELSE COALESCE(error_code, 'refused') END AS code, count(*) AS n"
        f" FROM {_calls(_HUMAN)} WHERE oc = 'validation_error' GROUP BY code ORDER BY n DESC, code",
        p,
    ).fetchall()
    return Summary(
        calls,
        connections,
        empty or 0,
        refused or 0,
        crashed or 0,
        robot_calls,
        robot_connections,
        [(r[0], r[1]) for r in reasons],
    )


# --- the four tables --------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolRow:
    tool: str
    calls: int
    avg_ms: float
    p50_ms: float
    p95_ms: float
    empty_pct: float
    refused_pct: float
    crashed_pct: float


def per_tool(conn: sqlite3.Connection, since: str, until: str) -> list[ToolRow]:
    rows = conn.execute(
        "WITH c AS (SELECT tool, duration_ms, oc,"
        " ROW_NUMBER() OVER (PARTITION BY tool ORDER BY duration_ms) AS rn,"
        " COUNT(*) OVER (PARTITION BY tool) AS n"
        f" FROM {_calls(_HUMAN)})"
        " SELECT tool, MAX(n) AS calls, ROUND(AVG(duration_ms), 1),"
        " MAX(CASE WHEN rn = (n + 1) / 2 THEN duration_ms END),"
        " MAX(CASE WHEN rn = (95 * n + 99) / 100 THEN duration_ms END),"
        " ROUND(100.0 * AVG(oc = 'empty_result'), 1),"
        " ROUND(100.0 * AVG(oc = 'validation_error'), 1),"
        " ROUND(100.0 * AVG(oc = 'runtime_error'), 1)"
        " FROM c GROUP BY tool ORDER BY calls DESC, tool",
        _params(since, until),
    ).fetchall()
    return [ToolRow(*r) for r in rows]


@dataclass(frozen=True)
class RetryLoop:
    session_id: str
    tool: str
    client: str | None
    bad_calls: int
    empties: int
    refused: int
    error_codes: list[str]
    first_at: str
    last_at: str
    last_args: dict
    recovered: bool


def retry_loops(conn: sqlite3.Connection, since: str, until: str) -> list[RetryLoop]:
    """One connection, one tool, RETRY_CALLS or more answers in a row that were empty or refused
    or broke, each within RETRY_MINUTES of the one before. A good answer, or a longer pause,
    ends the loop, so a stray bad answer hours later never hides one (HIR-862). A call on the
    newest protocol has no connection: none here."""
    rows = conn.execute(
        # Every call of a connection and tool in order; a bad one starts a new run when the
        # call before it was good, or came more than RETRY_MINUTES earlier, or there was none.
        "WITH c AS (SELECT *, CASE WHEN LAG(oc) OVER w IS NULL OR LAG(oc) OVER w = 'success'"
        # Milliseconds, rounded: julianday's float error put pauses of exactly RETRY_MINUTES
        # on either side of the line at random (HIR-1193).
        " OR ROUND((julianday(called_at) - julianday(LAG(called_at) OVER w)) * 86400000)"
        " > :minutes * 60000"
        " THEN 1 ELSE 0 END AS starts"
        f" FROM {_calls(_HUMAN)} WHERE session_id IS NOT NULL"
        " WINDOW w AS (PARTITION BY session_id, tool ORDER BY called_at, id)),"
        " r AS (SELECT *, SUM(starts) OVER (PARTITION BY session_id, tool"
        " ORDER BY called_at, id) AS run FROM c WHERE oc != 'success'),"
        # The run's last bad call by its id, not its second: a good answer in the same
        # second as it is not the last call's filters, and does count as recovering (HIR-1193).
        " l AS (SELECT *, FIRST_VALUE(id) OVER (PARTITION BY session_id, tool, run"
        " ORDER BY called_at DESC, id DESC) AS last_id FROM r),"
        " bad AS (SELECT session_id, tool, MAX(who) AS client, COUNT(*) AS bad_calls,"
        " SUM(oc = 'empty_result') AS empties, SUM(oc = 'validation_error') AS refused,"
        " GROUP_CONCAT(DISTINCT error_code) AS error_codes,"
        " MIN(called_at) AS first_at, MAX(called_at) AS last_at, MAX(last_id) AS last_id"
        " FROM l GROUP BY session_id, tool, run HAVING COUNT(*) >= :n)"
        " SELECT bad.session_id, bad.tool, bad.client, bad.bad_calls, bad.empties,"
        " bad.refused, bad.error_codes, bad.first_at, bad.last_at,"
        " (SELECT s.args_json FROM mcp_call s WHERE s.id = bad.last_id),"
        " EXISTS (SELECT 1 FROM mcp_call s WHERE s.session_id = bad.session_id"
        "  AND s.tool = bad.tool AND (s.called_at > bad.last_at"
        "  OR (s.called_at = bad.last_at AND s.id > bad.last_id))"
        f"  AND {_outcome('s')} = 'success')"
        " FROM bad ORDER BY bad_calls DESC, last_at DESC",
        {**_params(since, until), "n": RETRY_CALLS, "minutes": RETRY_MINUTES},
    ).fetchall()
    return [
        RetryLoop(
            r[0],
            r[1],
            r[2],
            r[3],
            r[4],
            r[5],
            sorted(set((r[6] or "").split(","))) if r[6] else [],
            r[7],
            r[8],
            json.loads(r[9]) if r[9] else {},
            bool(r[10]),
        )
        for r in rows
    ]


def args_text(args: dict) -> str:
    """A call's stored filters as the admin page writes them: "city=Munich · 2 skills"."""
    parts = []
    for key, value in sorted(args.items(), key=lambda kv: (kv[0] != "city", kv[0])):
        if key == "skills_n":
            parts.append(f"{value} skill{'s' if value != 1 else ''}")
        elif key == "text_words":
            parts.append(f"{value} search word{'s' if value != 1 else ''}")
        elif key == "company_or_title_given":
            if value:
                parts.append("company or title given")
        else:
            shown = ", ".join(map(str, value)) if isinstance(value, list) else value
            parts.append(f"{key}={shown}")
    return " · ".join(parts)


@dataclass(frozen=True)
class ClientRow:
    client: str
    from_user_agent: bool  # the client gave no name; this is the User-Agent guess
    version: str | None
    protocol: str | None
    calls: int
    connections: int
    not_success_pct: float


def clients(conn: sqlite3.Connection, since: str, until: str) -> list[ClientRow]:
    rows = conn.execute(
        "SELECT COALESCE(who, client), who IS NULL, who_version,"
        " who_protocol, COUNT(*) AS calls, COUNT(DISTINCT session_id),"
        " ROUND(100.0 * AVG(oc != 'success'), 1)"
        f" FROM {_calls(_HUMAN)} GROUP BY 1, 2, 3, 4 ORDER BY calls DESC, 1",
        _params(since, until),
    ).fetchall()
    return [ClientRow(r[0], bool(r[1]), r[2], r[3], r[4], r[5], r[6]) for r in rows]


@dataclass(frozen=True)
class EmptyRow:
    tool: str
    city: list | str | None
    family: list | str | None
    calls: int
    empties: int


def empty_answers(
    conn: sqlite3.Connection, since: str, until: str, limit: int = 20
) -> list[EmptyRow]:
    rows = conn.execute(
        "SELECT tool, json_extract(args_json, '$.city') AS city,"
        " json_extract(args_json, '$.family') AS family,"
        " COUNT(*) AS calls, SUM(oc = 'empty_result') AS empties"
        f" FROM {_calls(_HUMAN)} WHERE oc IN ('success', 'empty_result')"
        " GROUP BY 1, 2, 3 HAVING empties > 0 ORDER BY empties DESC, calls, tool LIMIT :limit",
        {**_params(since, until), "limit": limit},
    ).fetchall()

    def value(v):
        if v is None:
            return None
        try:
            return json.loads(v)
        except ValueError:
            return v

    return [EmptyRow(r[0], value(r[1]), value(r[2]), r[3], r[4]) for r in rows]


def last_poll(conn: sqlite3.Connection) -> tuple[str, int] | None:
    """(when the last poll ran, how many of its feeds failed), or None before any poll."""
    try:
        row = conn.execute(
            "SELECT MAX(ran_at), SUM(ok = 0) FROM feed_run"
            " WHERE day = (SELECT MAX(day) FROM feed_run)"
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    return (row[0], row[1] or 0) if row and row[0] else None


# --- groups: the shape both the kept calls and the daily summary share ------------------------


@dataclass
class Group:
    day: str
    tool: str
    client: str
    release: str
    calls: int = 0
    success: int = 0
    empty_result: int = 0
    validation_error: int = 0
    runtime_error: int = 0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    result_count: int | None = None
    durations: list[float] = field(default_factory=list, repr=False)
    counts: list[int] = field(default_factory=list, repr=False)


def _raw_groups(conn: sqlite3.Connection, where: str, params: dict) -> list[Group]:
    """The kept calls matching `where`, grouped by day, tool, client and release."""
    groups: dict[tuple, Group] = {}
    for r in conn.execute(
        f"SELECT substr(mcp_call.called_at, 1, 10), mcp_call.tool,"
        f" COALESCE({_NAME}, mcp_call.client),"
        f" COALESCE(mcp_call.release, 'unknown'), {_OUTCOME},"
        f" mcp_call.duration_ms, mcp_call.result_count"
        f" FROM mcp_call LEFT JOIN mcp_session _s ON _s.id = mcp_call.session_id"
        f" WHERE {where}",
        params,
    ):
        key = (r[0], r[1], r[2], r[3])
        g = groups.get(key) or groups.setdefault(key, Group(*key))
        g.calls += 1
        setattr(g, r[4], getattr(g, r[4]) + 1)
        g.durations.append(r[5])
        if r[6] is not None:
            g.counts.append(r[6])
    for g in groups.values():
        g.p50_ms = _pick(g.durations, 50) or 0.0
        g.p95_ms = _pick(g.durations, 95) or 0.0
        g.result_count = int(_pick(g.counts, 50)) if g.counts else None
    return list(groups.values())


def _daily_groups(conn: sqlite3.Connection, where: str, params: dict) -> list[Group]:
    try:
        rows = conn.execute(
            "SELECT day, tool, client, release, calls, success, empty_result, validation_error,"
            f" runtime_error, p50_ms, p95_ms, result_count FROM mcp_call_daily WHERE {where}",
            params,
        ).fetchall()
    except sqlite3.OperationalError:  # a database from before migration 042
        return []
    return [Group(*r) for r in rows]


def groups(conn: sqlite3.Connection, since_day: str, robot: bool = False) -> list[Group]:
    """Every group from `since_day` on, from the summary rows and the calls still kept."""
    who = "client = :robot" if robot else "client != :robot"
    raw_who = _ROBOT if robot else _HUMAN
    p = {"since": day_start(since_day), "day": since_day, "robot": mcp_usage.ROBOT}
    return _daily_groups(conn, f"day >= :day AND {who}", p) + _raw_groups(
        conn, f"mcp_call.called_at >= :since AND {raw_who}", p
    )


def _weighted_p95(gs: list[Group]) -> float | None:
    """The 95th-percentile time of several groups: each group's, weighted by its calls. Exact
    within one group; across groups an estimate, the same for kept and summarised days."""
    total = sum(g.calls for g in gs)
    return round(sum(g.p95_ms * g.calls for g in gs) / total, 1) if total else None


# --- trends -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Week:
    start: str  # the Monday
    calls: int
    empty_pct: float
    refused_pct: float
    crashed_pct: float
    p95_ms: float | None


def _monday(day: str) -> str:
    d = date.fromisoformat(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def _trend_start(today: str, weeks: int = TREND_WEEKS) -> str:
    return (date.fromisoformat(_monday(today)) - timedelta(weeks=weeks - 1)).isoformat()


def weekly_trend(
    conn: sqlite3.Connection,
    today: str,
    weeks: int = TREND_WEEKS,
    *,
    gs: list[Group] | None = None,
) -> list[Week]:
    """One point per week, oldest first, ending with this week; a week with no calls is 0."""
    first = _trend_start(today, weeks)
    by_week: dict[str, list[Group]] = defaultdict(list)
    for g in gs if gs is not None else groups(conn, first):
        by_week[_monday(g.day)].append(g)
    out = []
    for i in range(weeks):
        start = (date.fromisoformat(first) + timedelta(weeks=i)).isoformat()
        wgs = by_week.get(start, [])
        calls = sum(g.calls for g in wgs)
        out.append(
            Week(
                start,
                calls,
                _pct(sum(g.empty_result for g in wgs), calls),
                _pct(sum(g.validation_error for g in wgs), calls),
                _pct(sum(g.runtime_error for g in wgs), calls),
                _weighted_p95(wgs),
            )
        )
    return out


def deploys(
    conn: sqlite3.Connection,
    since_day: str,
    *,
    human_groups: list[Group] | None = None,
) -> list[tuple[str, str]]:
    """(release, first day it answered a call), oldest first, from `since_day` on; the robot
    counts here, since it calls right after every deploy."""
    first: dict[str, str] = {}
    human = human_groups if human_groups is not None else groups(conn, since_day)
    for g in human + groups(conn, since_day, robot=True):
        if g.release not in first or g.day < first[g.release]:
            first[g.release] = g.day
    return sorted(first.items(), key=lambda kv: (kv[1], kv[0]))


# --- the robot benchmark ----------------------------------------------------------------------


@dataclass(frozen=True)
class BenchCell:
    p50_ms: float
    result_count: int | None
    calls: int
    changed: bool = False  # the result count moved with no poll in between: the code did it
    poll_between: bool = False  # it moved, but a poll ran in between: the data may explain it


@dataclass(frozen=True)
class Benchmark:
    releases: list[str]  # oldest first
    tools: dict[str, dict[str, BenchCell]]  # tool -> release -> cell


def _release_order(gs: list[Group]) -> list[str]:
    first: dict[str, str] = {}
    for g in gs:
        if g.release not in first or g.day < first[g.release]:
            first[g.release] = g.day
    return [r for r, _ in sorted(first.items(), key=lambda kv: (kv[1], kv[0]))]


def robot_benchmark(conn: sqlite3.Connection, n: int = BENCHMARK_RELEASES) -> Benchmark:
    """The robot visitor's calls per tool for the last `n` releases: the same example calls
    every time, so a change between releases comes from the code, not from what people
    asked. A result count that moved between the last call on one release and the first on
    the next is flagged, unless a poll ran in between (new jobs are reason enough)."""
    gs = groups(conn, "0000-00-00", robot=True)
    releases = _release_order(gs)[-n:]
    tools: dict[str, dict[str, BenchCell]] = defaultdict(dict)
    merged: dict[tuple[str, str], list[Group]] = defaultdict(list)
    for g in gs:
        if g.release in releases:
            merged[(g.tool, g.release)].append(g)
    for (tool, release), parts in merged.items():
        durations = [d for g in parts for d in g.durations] or [g.p50_ms for g in parts]
        counts = [c for g in parts for c in g.counts] or [
            g.result_count for g in parts if g.result_count is not None
        ]
        tools[tool][release] = BenchCell(
            _pick(durations, 50) or 0.0,
            int(_pick(counts, 50)) if counts else None,
            sum(g.calls for g in parts),
        )
    for tool, cells in tools.items():
        for before, after in zip(releases, releases[1:]):
            if before not in cells or after not in cells:
                continue
            edge = _edge(conn, tool, before, after)
            if edge is None:
                continue
            (a_at, a_n), (b_at, b_n) = edge
            if a_n == b_n:
                continue
            polled = _poll_between(conn, a_at, b_at)
            cells[after] = BenchCell(
                cells[after].p50_ms,
                cells[after].result_count,
                cells[after].calls,
                changed=not polled,
                poll_between=polled,
            )
    return Benchmark(releases, dict(tools))


def _edge(conn, tool: str, before: str, after: str):
    """(last robot call on `before`, first on `after`) for `tool`: (called_at, result_count)."""
    q = (
        f"SELECT mcp_call.called_at, mcp_call.result_count"
        f" FROM mcp_call LEFT JOIN mcp_session _s ON _s.id = mcp_call.session_id"
        f" WHERE {_NAME} = ? AND mcp_call.tool = ?"
        " AND mcp_call.release = ? AND mcp_call.result_count IS NOT NULL"
        " ORDER BY mcp_call.called_at {} LIMIT 1"
    )
    a = conn.execute(q.format("DESC"), (mcp_usage.ROBOT, tool, before)).fetchone()
    b = conn.execute(q.format("ASC"), (mcp_usage.ROBOT, tool, after)).fetchone()
    return (tuple(a), tuple(b)) if a and b else None


def _poll_between(conn, start: str, end: str) -> bool:
    try:
        return bool(
            conn.execute(
                "SELECT 1 FROM feed_run WHERE ran_at > ? AND ran_at < ? LIMIT 1", (start, end)
            ).fetchone()
        )
    except sqlite3.OperationalError:
        return False


# --- before and after one release -------------------------------------------------------------


@dataclass(frozen=True)
class Side:
    calls: int
    p50_ms: float | None
    p95_ms: float | None
    empty_pct: float
    refused_pct: float
    crashed_pct: float


@dataclass(frozen=True)
class Compare:
    tool: str
    before: Side
    after: Side
    enough: bool  # both sides have MIN_CALLS calls: only then is a difference flagged
    worse: list[str]  # which measures got worse: "p95", "empty", "refused", "crashed"
    better: list[str]


@dataclass(frozen=True)
class BeforeAfter:
    before: str | None
    after: str | None
    tools: list[Compare]


def _side(gs: list[Group]) -> Side:
    calls = sum(g.calls for g in gs)
    p50 = round(sum(g.p50_ms * g.calls for g in gs) / calls, 1) if calls else None
    return Side(
        calls,
        p50,
        _weighted_p95(gs),
        _pct(sum(g.empty_result for g in gs), calls),
        _pct(sum(g.validation_error for g in gs), calls),
        _pct(sum(g.runtime_error for g in gs), calls),
    )


def _moves(before: Side, after: Side) -> tuple[list[str], list[str]]:
    worse, better = [], []
    if before.p95_ms and after.p95_ms:
        if after.p95_ms >= before.p95_ms * P95_WORSE:
            worse.append("p95")
        elif before.p95_ms >= after.p95_ms * P95_WORSE:
            better.append("p95")
    for name in ("empty", "refused", "crashed"):
        b, a = getattr(before, f"{name}_pct"), getattr(after, f"{name}_pct")
        if a - b >= RATE_WORSE:
            worse.append(name)
        elif b - a >= RATE_WORSE:
            better.append(name)
    return worse, better


def before_after(
    conn: sqlite3.Connection,
    since_day: str,
    *,
    gs: list[Group] | None = None,
) -> BeforeAfter:
    """The release answering now against the one before it, per tool, over the people's
    calls (not the robot's) since `since_day`."""
    gs = gs if gs is not None else groups(conn, since_day)
    order = _release_order(gs)
    if len(order) < 2:
        return BeforeAfter(None, order[-1] if order else None, [])
    before, after = order[-2], order[-1]
    by: dict[tuple[str, str], list[Group]] = defaultdict(list)
    for g in gs:
        by[(g.tool, g.release)].append(g)
    tools = sorted({g.tool for g in gs if g.release in (before, after)})
    out = []
    for tool in tools:
        b, a = _side(by[(tool, before)]), _side(by[(tool, after)])
        enough = b.calls >= MIN_CALLS and a.calls >= MIN_CALLS
        worse, better = _moves(b, a) if enough else ([], [])
        out.append(Compare(tool, b, a, enough, worse, better))
    out.sort(key=lambda c: -(c.before.calls + c.after.calls))
    return BeforeAfter(before, after, out)


# --- the prune --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Pruned:
    groups: int
    calls: int
    sessions: int


def prune(conn: sqlite3.Connection, today: str, days: int = RETENTION_DAYS) -> Pruned:
    """Roll every call from before the day `days` days ago up into mcp_call_daily, then
    delete those calls, and the connections not seen since; one transaction, so a failure
    leaves the calls where they were. Run daily by `python -m app prune-telemetry`."""
    bound = day_start((date.fromisoformat(today[:10]) - timedelta(days=days)).isoformat())
    # Aggregate rows older than `bound` (30 days ago) outside the write lock; no new call
    # can land in that window, and BEGIN IMMEDIATE avoids lock-upgrade SQLITE_BUSY errors.
    gs = _raw_groups(conn, "mcp_call.called_at < :bound", {"bound": bound})
    rows = [
        (
            g.day,
            g.tool,
            g.client,
            g.release,
            g.calls,
            g.success,
            g.empty_result,
            g.validation_error,
            g.runtime_error,
            g.p50_ms,
            g.p95_ms,
            g.result_count,
        )
        for g in gs
    ]
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        if rows:
            conn.executemany(
                "INSERT INTO mcp_call_daily (day, tool, client, release, calls, success,"
                " empty_result, validation_error, runtime_error, p50_ms, p95_ms, result_count)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(day, tool, client, release) DO UPDATE SET"
                " calls = calls + excluded.calls, success = success + excluded.success,"
                " empty_result = empty_result + excluded.empty_result,"
                " validation_error = validation_error + excluded.validation_error,"
                " runtime_error = runtime_error + excluded.runtime_error,"
                " p50_ms = max(p50_ms, excluded.p50_ms), p95_ms = max(p95_ms, excluded.p95_ms),"
                " result_count = COALESCE(excluded.result_count, result_count)",
                rows,
            )
        calls = conn.execute("DELETE FROM mcp_call WHERE called_at < ?", (bound,)).rowcount
        sessions = conn.execute("DELETE FROM mcp_session WHERE last_seen < ?", (bound,)).rowcount
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return Pruned(len(gs), calls, sessions)
