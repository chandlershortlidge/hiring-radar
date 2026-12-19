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

HIR-750 adds, per call: how it ended (`classify`: success, empty answer, refused, broke)
with a fixed error code, how many results it had (`result_count` blocks), its connection,
the client's own name and version, the protocol version, its filters through an allowlist
(`allowed_args`: values from a fixed list, numbers and dates; skills, search text and
company names only counted), and the release that answered (`release`). Rows go through a
queue to one background writer (`Writer`), so a slow or locked database never delays the
answer. Reading those columns back, and the 30-day prune, is app/mcp_telemetry.py.
"""

import asyncio
import contextvars
import json
import os
import queue
import re
import sqlite3
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

CLIENTS = ("claude", "chatgpt", "gemini", "other", "unknown")
UNKNOWN_TOOL = "(unknown tool)"
# Our own health check (web/e2e/mcp-watch.spec.js) connects under this name. Its calls are
# left out of the admin page's assistant-call section but the robot benchmark; the daily
# usage table and the Monday summary still count them (HIR-750).
ROBOT = "hiring-radar robot visitor"
OUTCOMES = ("success", "empty_result", "validation_error", "runtime_error")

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
    # HIR-750; each None on a row written the old way (`record` in a test, say).
    outcome: str | None = None  # one of OUTCOMES
    error_code: str | None = None  # one of ERROR_CODES, for a refused or broken call
    result_count: int | None = None
    session_id: str | None = None
    client_name: str | None = None
    client_version: str | None = None
    protocol_version: str | None = None
    args_json: str | None = None
    release: str | None = None


@dataclass(frozen=True)
class SessionSeen:
    """A client said who it is when it connected (an `initialize` request, HIR-750)."""

    session_id: str
    seen_at: str
    client_name: str | None
    client_version: str | None
    protocol_version: str | None


_INSERT_CALL = (
    "INSERT INTO mcp_call (called_at, tool, ok, error, duration_ms, db_ms, client, output_checks,"
    " outcome, error_code, result_count, session_id, client_name, client_version,"
    " protocol_version, args_json, release)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_CALL_OLD = (
    "INSERT INTO mcp_call (called_at, tool, ok, error, duration_ms, db_ms, client, output_checks)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
# A connection seen again: count the call, keep the client's name once it is known.
_UPSERT_SESSION = (
    "INSERT INTO mcp_session (id, first_seen, last_seen, client_name, client_version,"
    " protocol_version, calls) VALUES (?, ?, ?, ?, ?, ?, ?)"
    " ON CONFLICT(id) DO UPDATE SET last_seen = max(last_seen, excluded.last_seen),"
    " calls = calls + excluded.calls,"
    " client_name = coalesce(excluded.client_name, client_name),"
    " client_version = coalesce(excluded.client_version, client_version),"
    " protocol_version = coalesce(excluded.protocol_version, protocol_version)"
)


def _old_values(call: Call) -> tuple:
    return (
        call.called_at,
        call.tool,
        int(call.error is None),
        call.error,
        round(call.duration_ms, 1),
        round(call.db_ms, 1),
        call.client if call.client in CLIENTS else "other",
        call.output_checks,
    )


def _values(call: Call) -> tuple:
    return (
        *_old_values(call),
        call.outcome,
        call.error_code,
        call.result_count,
        call.session_id,
        call.client_name,
        call.client_version,
        call.protocol_version,
        call.args_json,
        call.release,
    )


def _open_rw(db_path: Path) -> sqlite3.Connection:
    """The log's own connection: read-write, on a database that must already exist."""
    return sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=rw", uri=True, timeout=5)


_SCHEMA_CACHE: dict[tuple[str, int], tuple[bool, bool]] = {}


def _schema_flags(conn: sqlite3.Connection, db_path: Path | None = None) -> tuple[bool, bool]:
    """Cached `(has_session_table, has_telemetry_columns)` per (path, inode) so batches do
    not run two `PRAGMA table_info()` queries on every write."""
    key = None
    if db_path is not None:
        try:
            resolved = os.fspath(Path(db_path).resolve())
            key = (resolved, os.stat(resolved).st_ino)
        except OSError:
            key = None
    if key is not None and key in _SCHEMA_CACHE:
        return _SCHEMA_CACHE[key]
    flags = (_has_session_table(conn), _has_telemetry_columns(conn))
    if key is not None:
        _SCHEMA_CACHE[key] = flags
    return flags


def _write(conn: sqlite3.Connection, items: list, db_path: Path | None = None) -> None:
    """Write a batch of calls and connections seen, in one transaction.

    Connections first, then calls: a call on the handshake protocol versions whose process
    did not see its connection open carries no client name (the site runs two processes,
    HIR-847), and takes it here from the connection's row, which whichever process saw the
    `initialize` wrote."""
    with conn:
        sessions, new = _schema_flags(conn, db_path)
        if sessions:
            seen_rows = [
                (
                    i.session_id,
                    i.seen_at,
                    i.seen_at,
                    i.client_name,
                    i.client_version,
                    i.protocol_version,
                    0,
                )
                for i in items
                if isinstance(i, SessionSeen)
            ]
            if seen_rows:
                conn.executemany(_UPSERT_SESSION, seen_rows)
        calls = [i for i in items if isinstance(i, Call)]
        if sessions:
            calls = [_named(conn, c) for c in calls]
        if calls:
            conn.executemany(
                _INSERT_CALL if new else _INSERT_CALL_OLD,
                [_values(c) if new else _old_values(c) for c in calls],
            )
        if not sessions:
            return
        # Aggregate per-session increments across the batch into one upsert per session.
        agg: dict[str, list] = {}
        for c in calls:
            if not c.session_id:
                continue
            row = agg.get(c.session_id)
            if row is None:
                agg[c.session_id] = [
                    c.session_id,
                    c.called_at,
                    c.called_at,
                    c.client_name,
                    c.client_version,
                    c.protocol_version,
                    1,
                ]
            else:
                if c.called_at < row[1]:
                    row[1] = c.called_at
                if c.called_at > row[2]:
                    row[2] = c.called_at
                row[3] = row[3] or c.client_name
                row[4] = row[4] or c.client_version
                row[5] = row[5] or c.protocol_version
                row[6] += 1
        if agg:
            conn.executemany(_UPSERT_SESSION, [tuple(v) for v in agg.values()])


def _named(conn: sqlite3.Connection, call: Call) -> Call:
    """The call with its client's name, version and protocol from its connection's row, when
    the call itself has no name and the row has one."""
    if not call.session_id or call.client_name:
        return call
    row = conn.execute(
        "SELECT client_name, client_version, protocol_version FROM mcp_session WHERE id = ?",
        (call.session_id,),
    ).fetchone()
    if not row or not row[0]:
        return call
    return replace(
        call,
        client_name=row[0],
        client_version=call.client_version or row[1],
        protocol_version=call.protocol_version or row[2],
    )


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _has_telemetry_columns(conn: sqlite3.Connection) -> bool:
    """False on a database from before migration 042 (a test fixture built by hand)."""
    return "outcome" in _columns(conn, "mcp_call")


def _has_session_table(conn: sqlite3.Connection) -> bool:
    return bool(_columns(conn, "mcp_session"))


def record(db_path: Path, call: Call) -> bool:
    """Write one row now; True if it was written. Never raises: a call that worked must not
    turn into a failure because its log line could not be written. The server itself goes
    through `Writer`; this is the same write, synchronous, for scripts and tests."""
    try:
        conn = _open_rw(db_path)
        try:
            _write(conn, [call])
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


# --- the background writer (HIR-750) --------------------------------------------------------

QUEUE_SIZE = 5_000  # rows waiting to be written; past this, a row is dropped and counted
BATCH = 50  # rows per write at most

_WRITERS: "weakref.WeakSet[Writer]" = weakref.WeakSet()


class Writer:
    """One background thread that writes the usage log in batches.

    A call hands its row over with `submit`, which never waits: the answer goes back to the
    assistant whatever the database is doing (a poll holding the write lock, a slow disk).
    When the queue is full the row is dropped and counted in `dropped`, which the admin page
    shows; a batch the database refuses is counted in `failed` and warned about on stderr.
    The thread starts with the first row, so a server that is never called starts none.
    `flush` waits for every row handed over so far (tests, and the app's shutdown)."""

    def __init__(
        self,
        db_path: Path,
        size: int = QUEUE_SIZE,
        batch: int = BATCH,
    ):
        self.db_path = Path(db_path)
        self.batch = batch
        self.queue: queue.Queue = queue.Queue(maxsize=size)
        self.dropped = 0
        self.failed = 0
        self._started = False
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._ino: int | None = None
        _WRITERS.add(self)

    def submit(self, item: Call | SessionSeen) -> bool:
        """Hand a row over; False (and counted) if the queue is full. Never blocks."""
        self._start()
        try:
            self.queue.put_nowait(item)
            return True
        except queue.Full:
            with self._lock:
                self.dropped += 1
            return False

    def flush(self, timeout: float = 10.0) -> bool:
        """Wait until every row handed over so far is written (or failed); False on timeout."""
        deadline = time.monotonic() + timeout
        with self.queue.all_tasks_done:
            while self.queue.unfinished_tasks:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self.queue.all_tasks_done.wait(left)
        return True

    def _start(self) -> None:
        if self._started:
            return
        with self._lock:
            if not self._started:
                threading.Thread(target=self._run, name="mcp-usage-writer", daemon=True).start()
                self._started = True

    def _run(self) -> None:
        # Write as soon as there is something to write; whatever arrived meanwhile goes in
        # the same batch, so a busy server writes in batches and a quiet one at once.
        while True:
            items = [self.queue.get()]
            while len(items) < self.batch:
                try:
                    items.append(self.queue.get_nowait())
                except queue.Empty:
                    break
            try:
                self._write(items)
            finally:
                for _ in items:
                    self.queue.task_done()

    def _write(self, items: list) -> None:
        if not self.db_path.exists():  # a test server pointed at no database
            return
        try:
            ino = os.stat(self.db_path).st_ino
            if self._conn is not None and ino != self._ino:
                self._conn.close()
                self._conn = None
            if self._conn is None:
                self._conn = _open_rw(self.db_path)
                self._ino = ino
            _write(self._conn, items, self.db_path)
        except Exception as e:  # noqa: BLE001 - a log that cannot be written is a warning
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None
                self._ino = None
            with self._lock:
                self.failed += len(items)
            print(
                f"  [mcp usage] could not record {len(items)} row(s): {type(e).__name__}: {e}",
                file=sys.stderr,
                flush=True,
            )


def flush_all(timeout: float = 10.0) -> None:
    """Flush every writer in this process (tests read the table right after a call)."""
    for w in list(_WRITERS):
        w.flush(timeout)


# --- how a call ended (HIR-750) -------------------------------------------------------------

# The fixed codes a refused or broken call is stored with: never the error's message, which
# can repeat what was typed. A refusal raised by our own tools carries its code
# (app/mcp_server.py's `Refused`); the others are the MCP library's.
ERROR_CODES = (
    "schema",  # the arguments did not fit the tool's schema (a wrong type, an unknown value)
    "unknown_tool",
    "unknown_skill",
    "unknown_job",
    "missing_skills",
    "missing_text",
    "limit_range",
    "offset_range",
    "salary_range",
    "bad_date",
    "bad_filter",  # the filters as a whole were refused (app/queries.py's make_filters)
    "refused",  # a refusal with no code of its own
    "crash",  # the tool itself broke
    "cancelled",  # the call was stopped before it finished (the client hung up)
)


def classify(error: BaseException | None, tool_known: bool, result_count: int | None):
    """(outcome, error_code) for a call that ended with `error`, or returned `result_count`
    results. A refusal (the library's ToolError, which wraps ours) is `validation_error`; the
    library's UnexpectedToolError, or any other exception, is `runtime_error`."""
    if error is None:
        return ("empty_result" if result_count == 0 else "success"), None
    name = type(error).__name__
    if name == "UnexpectedToolError":
        return "runtime_error", "crash"
    if name == "ToolError":
        if not tool_known:
            return "validation_error", "unknown_tool"
        cause = error.__cause__
        code = getattr(cause, "code", None)
        if code in ERROR_CODES:
            return "validation_error", code
        if type(cause).__name__ == "ValidationError":
            return "validation_error", "schema"
        return "validation_error", "refused"
    if isinstance(error, asyncio.CancelledError) or "Cancel" in name:
        return "runtime_error", "cancelled"
    return "runtime_error", "crash"


# How many results a call's answer holds, set by the tool's wrapper in a worker thread and
# read after it returns: a one-element list, as with `db_timer`.
_RESULTS: contextvars.ContextVar[list[int | None] | None] = contextvars.ContextVar(
    "mcp_result_count", default=None
)


@contextmanager
def counting_results() -> Iterator[list[int | None]]:
    holder: list[int | None] = [None]
    token = _RESULTS.set(holder)
    try:
        yield holder
    finally:
        _RESULTS.reset(token)


def note_result_count(n: int | None) -> None:
    holder = _RESULTS.get()
    if holder is not None:
        holder[0] = n


# --- the filters a call used, allowlisted (HIR-750) -----------------------------------------

OTHER = "(other)"
MAX_VALUE_CHARS = 40
MAX_LIST = 10
WHOLE_NUMBERS = ("limit", "offset", "min_salary", "job_id")
DATES = ("since",)
COUNTED = {"skills": "skills_n", "text": "text_words", "company_or_title": "company_or_title_given"}
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _choice(value, allowed: frozenset[str]) -> str | bool:
    if isinstance(value, bool):  # match_profile's german and production are yes/no
        return value
    if isinstance(value, str) and value in allowed:
        return value[:MAX_VALUE_CHARS]
    return OTHER


def allowed_args(arguments: Mapping | None, choices: Mapping[str, frozenset[str]]) -> str | None:
    """The call's filters as stored: JSON, or None when there are none.

    `choices` maps each argument whose values come from a fixed list to that list; a value
    not on it is stored as "(other)", whatever was sent, so no text a person typed can get
    in through it. Whole numbers and ISO dates are kept only if they are one. `skills`,
    `text` and `company_or_title` are counted, never stored. Any other argument is dropped.
    """
    if not isinstance(arguments, Mapping):
        return None
    out: dict = {}
    for key, value in arguments.items():
        if key in choices:
            allowed = choices[key]
            if isinstance(value, list):
                out[key] = [_choice(v, allowed) for v in value[:MAX_LIST]]
            elif value is not None:
                out[key] = _choice(value, allowed)
        elif key in WHOLE_NUMBERS:
            if value is not None:
                ok = isinstance(value, int) and not isinstance(value, bool)
                out[key] = value if ok else OTHER
        elif key in DATES:
            if value is not None:
                ok = isinstance(value, str) and _ISO_DATE.fullmatch(value)
                out[key] = value if ok else OTHER
        elif key == "skills":
            out["skills_n"] = len(value) if isinstance(value, list) else 0
        elif key == "text":
            out["text_words"] = len(value.split()) if isinstance(value, str) else 0
        elif key == "company_or_title":
            out["company_or_title_given"] = bool(value)
    return json.dumps(out, sort_keys=True) if out else None


# --- which release answered (HIR-750) -------------------------------------------------------

_RELEASE: list[str] = []


def release() -> str:
    """The short git commit of the running code: `HR_RELEASE` if set, else what git says in
    the app's own folder, else "unknown". Read once per process."""
    if _RELEASE:
        return _RELEASE[0]
    value = os.environ.get("HR_RELEASE", "").strip()
    if not value:
        try:
            value = subprocess.run(
                ["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            ).stdout.strip()
        except Exception:  # noqa: BLE001 - no git, not a checkout: the release is unknown
            value = ""
    _RELEASE.append(value or "unknown")
    return _RELEASE[0]


# --- what a client said about itself, per connection (HIR-750) ------------------------------

_MAX_SESSIONS = 10_000


class Sessions:
    """What each connection's client said when it connected: name, version, protocol.

    On the protocol versions with a handshake the client says who it is once, in its
    `initialize` request, and later calls on the connection carry only its id. This keeps
    that, in memory, so each call's row can name its client. A call this process has no
    memory of (the other process saw the connection open, or a deploy came between) is
    named when it is written, from the connection's row in the log (`_named`, HIR-847)."""

    def __init__(self):
        self._seen: dict[str, tuple[str | None, str | None, str | None]] = {}
        self._lock = threading.Lock()

    def remember(self, session_id: str, name, version, protocol) -> None:
        with self._lock:
            if len(self._seen) >= _MAX_SESSIONS:
                self._seen.pop(next(iter(self._seen)))
            self._seen[session_id] = (_short(name), _short(version), _short(protocol))

    def get(self, session_id: str | None) -> tuple[str | None, str | None, str | None]:
        if not session_id:
            return None, None, None
        with self._lock:
            return self._seen.get(session_id, (None, None, None))


def _short(value) -> str | None:
    """A client's self-description, as stored: text only, at most MAX_VALUE_CHARS."""
    return value[:MAX_VALUE_CHARS] if isinstance(value, str) and value else None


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
