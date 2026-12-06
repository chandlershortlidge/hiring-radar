"""The MCP usage log: one row per tool call, and the daily and weekly totals read from it (HIR-448).

Does: say which assistant a request came from (`client_of`, from its User-Agent); time the
database part of a call (`db_timer`, `db_time`); write one `mcp_call` row per call
(`record`), with what the output checks changed in its answer, if anything (HIR-450,
app/mcp_output.py); and read the rows back as daily totals per tool for the admin page (`daily`)
and as the Monday summary's lines (`week_text`), so the two count the same way.

Does NOT: store a call's arguments or an error's message (either can hold what a person
typed: match_profile's skill list, "unknown skill 'x'"), track a person, or limit anything.
Per-user tracking is HIR-218, rate limiting app/mcp_server.py's RateLimit.

Invariants: a failure to write the log never fails the call it records (`record` warns on
stderr and carries on); the log is written on its own connection, opened read-write only
on a database that already exists, so the tools' own connection stays read-only (HIR-501)
and a test server pointed at a path with no database creates no file.
"""

import contextvars
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

CLIENTS = ("claude", "chatgpt", "gemini", "other", "unknown")
UNKNOWN_TOOL = "(unknown tool)"

# User-Agent fragments, lowercased, to the assistant they name; the first match wins. The
# assistants' own connectors say who they are; a library's default agent ("python-httpx")
# is "other", and a request with no User-Agent at all is "unknown".
_AGENTS = (
    ("claude", "claude"),
    ("anthropic", "claude"),
    ("openai", "chatgpt"),
    ("chatgpt", "chatgpt"),
    ("gemini", "gemini"),
    ("google", "gemini"),
)


def client_of(user_agent: str | None) -> str:
    """The assistant a request came from, as one of CLIENTS."""
    agent = (user_agent or "").strip().lower()
    if not agent:
        return "unknown"
    return next((client for part, client in _AGENTS if part in agent), "other")


# --- timing the database part of a call -------------------------------------------------

# The seconds the current call has spent with a database connection open. A list, so a
# tool running in a worker thread (which gets a copy of this context) adds to the same one.
_DB_SECONDS: contextvars.ContextVar[list[float] | None] = contextvars.ContextVar(
    "mcp_db_seconds", default=None
)


@contextmanager
def db_timer() -> Iterator[list[float]]:
    """Open a fresh tally for one call; `db_time` blocks inside it add to it."""
    tally: list[float] = [0.0]
    token = _DB_SECONDS.set(tally)
    try:
        yield tally
    finally:
        _DB_SECONDS.reset(token)


@contextmanager
def db_time() -> Iterator[None]:
    """Count the time inside this block as database time of the current call, if any."""
    tally = _DB_SECONDS.get()
    started = time.perf_counter()
    try:
        yield
    finally:
        if tally is not None:
            tally[0] += time.perf_counter() - started


# --- writing ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Call:
    called_at: str  # ISO 8601 UTC
    tool: str
    error: str | None  # None for a call that worked; else the kind of error
    duration_ms: float
    db_ms: float
    client: str
    output_checks: str | None = None  # what the output checks changed (HIR-450); None: nothing


def record(db_path: Path, call: Call) -> bool:
    """Write one row; True if it was written. Never raises: a call that worked must not
    turn into a failure because its log line could not be written."""
    try:
        conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=rw", uri=True, timeout=5)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO mcp_call (called_at, tool, ok, error, duration_ms, db_ms, client, output_checks)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        call.called_at,
                        call.tool,
                        int(call.error is None),
                        call.error,
                        round(call.duration_ms, 1),
                        round(call.db_ms, 1),
                        call.client if call.client in CLIENTS else "other",
                        call.output_checks,
                    ),
                )
        finally:
            conn.close()
        return True
    except Exception as e:  # noqa: BLE001 - any failure to log is a warning, never the caller's error
        print(
            f"  [mcp usage] could not record a call to {call.tool}: {type(e).__name__}: {e}",
            file=sys.stderr,
            flush=True,
        )
        return False


# --- reading ------------------------------------------------------------------------------

REFUSED = "ToolError"  # the one error kind that is a refused request, not a crash


@dataclass(frozen=True)
class Day:
    day: str  # YYYY-MM-DD
    tool: str
    calls: int
    errors: int  # every call that failed: refused or crashed
    crashes: int  # of which the tool itself broke, not a refused request
    slowest_ms: float

    @property
    def error_rate(self) -> float:
        return self.errors / self.calls if self.calls else 0.0


_TOTALS = (
    "count(*) AS calls, sum(ok = 0) AS errors,"
    f" sum(ok = 0 AND error != '{REFUSED}') AS crashes, max(duration_ms) AS slowest_ms"
)


def daily(conn: sqlite3.Connection, start: str, end: str) -> list[Day]:
    """One row per day and tool with at least one call, from `start` to `end` (days, both
    included); newest day first, then most calls first."""
    rows = conn.execute(
        f"SELECT substr(called_at, 1, 10) AS day, tool, {_TOTALS} FROM mcp_call"
        " WHERE called_at >= ? AND called_at < ? GROUP BY day, tool ORDER BY day DESC, calls DESC, tool",
        _range(start, end),
    ).fetchall()
    return [Day(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows]


def by_tool(conn: sqlite3.Connection, start: str, end: str) -> list[Day]:
    """Totals per tool over `start` to `end` (both included), most calls first; `day` holds
    the range's first day."""
    rows = conn.execute(
        f"SELECT tool, {_TOTALS} FROM mcp_call WHERE called_at >= ? AND called_at < ?"
        " GROUP BY tool ORDER BY calls DESC, tool",
        _range(start, end),
    ).fetchall()
    return [Day(start, r[0], r[1], r[2], r[3], r[4]) for r in rows]


def by_client(conn: sqlite3.Connection, start: str, end: str) -> dict[str, int]:
    """Calls per assistant over `start` to `end`, most first."""
    rows = conn.execute(
        "SELECT client, count(*) AS n FROM mcp_call WHERE called_at >= ? AND called_at < ?"
        " GROUP BY client ORDER BY n DESC, client",
        _range(start, end),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _range(start: str, end: str) -> tuple[str, str]:
    return f"{start}T00:00:00", (date.fromisoformat(end) + timedelta(days=1)).isoformat()


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%" if x == 0 or x >= 0.01 else "under 1%"


def week_text(conn: sqlite3.Connection, start: str, end: str) -> str:
    """The Monday summary's part: the week's calls per tool, errors and slowest call."""
    head = f"# MCP use ({start} to {end})\n\n"
    try:
        tools = by_tool(conn, start, end)
    except sqlite3.OperationalError:  # a database from before the log existed
        return head + "No usage log yet.\n"
    if not tools:
        return head + "No tool calls this week.\n"
    calls = sum(t.calls for t in tools)
    clients = ", ".join(f"{c} {n:,}" for c, n in by_client(conn, start, end).items())
    lines = [
        f"- {t.tool}: {t.calls:,} call{'s' if t.calls != 1 else ''}, {_pct(t.error_rate)} failed"
        + (f" ({t.crashes:,} crashed)" if t.crashes else "")
        + f", slowest {t.slowest_ms / 1000:.1f} s"
        for t in tools
    ]
    checked = changed_answers(conn, start, end)
    changed = (
        (
            f"\n{checked:,} answer{'s' if checked != 1 else ''} changed by the output checks"
            " (hidden text removed, or cut to size).\n"
        )
        if checked
        else ""
    )
    return (
        head
        + f"{calls:,} tool calls; by assistant: {clients}.\n\n"
        + "\n".join(lines)
        + "\n"
        + changed
    )


def changed_answers(conn: sqlite3.Connection, start: str, end: str) -> int:
    """Calls over `start` to `end` whose answer the output checks changed (HIR-450)."""
    return conn.execute(
        "SELECT count(*) FROM mcp_call WHERE called_at >= ? AND called_at < ?"
        " AND output_checks IS NOT NULL",
        _range(start, end),
    ).fetchone()[0]
