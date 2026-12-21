"""MCP telemetry (HIR-750): how each call ended, how many results, its connection, client,
release and allowlisted filters; the background writer that never delays an answer."""

import asyncio
import json
import sqlite3
import threading
import time

import httpx2
import pytest
from fastapi.testclient import TestClient  # noqa: F401 - keeps the app's test deps importable
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import Implementation

from app import db, mcp_server, mcp_usage
from app.api import create_app
from tests.test_api import TAX
from tests.test_mcp_server import db_path  # noqa: F401 - the fixture: a small database of jobs
from tests.test_queries import NOW


@pytest.fixture
def server(db_path):  # noqa: F811
    return mcp_server.build_server(db_path, TAX, lambda: NOW)


def call(server, tool, **args):
    return asyncio.run(server.call_tool(tool, args))


def rows(path) -> list[dict]:
    mcp_usage.flush_all()
    c = db.connect(path)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM mcp_call ORDER BY id")]
    finally:
        c.close()


# --- how a call ended: one test per outcome ---------------------------------------------------


def test_a_call_with_results_is_a_success_with_its_count(server, db_path):  # noqa: F811
    call(server, "search_jobs", city=["Berlin"])
    (row,) = rows(db_path)
    assert (row["outcome"], row["error_code"]) == ("success", None)
    assert row["result_count"] > 0


def test_a_search_that_finds_nothing_is_an_empty_result_with_count_zero(server, db_path):  # noqa: F811
    call(server, "search_jobs", text="kubernetes")
    (row,) = rows(db_path)
    assert (row["outcome"], row["result_count"], row["ok"]) == ("empty_result", 0, 1)


@pytest.mark.parametrize(
    "tool, args, code",
    [
        ("search_jobs", {"skills": ["no-such-skill-xyz"]}, "unknown_skill"),
        ("search_jobs", {"limit": 500}, "limit_range"),
        ("search_jobs", {"offset": -1}, "offset_range"),
        ("get_job", {"job_id": 99999}, "unknown_job"),
        ("related_skills", {"skills": []}, "missing_skills"),
        ("match_profile", {"skills": ["python"], "since": "yesterday"}, "bad_date"),
        ("search_jobs", {"city": ["<script>alert(1)</script>"]}, "schema"),
        ("search_jobs", {"limit": "many"}, "schema"),
        ("no_such_tool", {}, "unknown_tool"),
    ],
)
def test_a_refused_request_is_a_validation_error_with_its_code(server, db_path, tool, args, code):  # noqa: F811
    with pytest.raises(ToolError):
        call(server, tool, **args)
    (row,) = rows(db_path)
    assert (row["outcome"], row["error_code"], row["result_count"]) == (
        "validation_error",
        code,
        None,
    )


def test_a_tool_that_breaks_is_a_runtime_error(server, db_path, monkeypatch):  # noqa: F811
    def broken(*a, **kw):
        raise RuntimeError("broken on purpose")

    monkeypatch.setattr(mcp_server.q, "skill_frequency", broken)
    with pytest.raises(ToolError):
        call(server, "skill_demand")
    (row,) = rows(db_path)
    assert (row["outcome"], row["error_code"]) == ("runtime_error", "crash")


def test_every_code_a_tool_raises_is_a_known_code():
    # A refusal with a code the log does not know would be stored as "refused".
    import inspect
    import re

    codes = set(re.findall(r'Refused\(\s*"(\w+)"', inspect.getsource(mcp_server)))
    assert codes and codes <= set(mcp_usage.ERROR_CODES)


def test_every_tool_has_a_result_count():
    server = mcp_server.build_server(db.Path("unused.db"), TAX, lambda: NOW)
    tools = {t.name for t in asyncio.run(server.list_tools())}
    assert tools == set(mcp_server.RESULT_COUNTS)


# --- the filters, allowlisted ------------------------------------------------------------------


def test_a_city_not_on_the_list_is_stored_as_other(server, db_path):  # noqa: F811
    with pytest.raises(ToolError):
        call(server, "search_jobs", city=["<script>alert(1)</script>"])
    (row,) = rows(db_path)
    assert json.loads(row["args_json"]) == {"bad_fields": ["city"], "city": ["(other)"]}


def test_schema_error_logs_only_known_param_names(server, db_path):  # noqa: F811
    # HIR-1270: missing required known param logs bad_fields=["skills"]; unknown param names
    # and user values never reach args_json.
    with pytest.raises(ToolError):
        call(server, "related_skills", secret_key="zz private")
    (row,) = rows(db_path)
    assert row["error_code"] == "schema"
    assert json.loads(row["args_json"]) == {"bad_fields": ["skills"]}
    assert "secret_key" not in row["args_json"] and "zz" not in json.dumps(row)
    assert tel.args_text(json.loads(row["args_json"])) == "bad schema: skills"


def test_skills_text_and_company_are_counted_never_stored(server, db_path):  # noqa: F811
    call(server, "search_jobs", skills=["rag"], text="zz private words", company_or_title="zzacme")
    (row,) = rows(db_path)
    assert json.loads(row["args_json"]) == {
        "skills_n": 1,
        "text_words": 3,
        "company_or_title_given": True,
    }
    assert "zz" not in json.dumps(row) and "rag" not in row["args_json"]


def test_values_are_capped_and_lists_cut():
    choices = {"city": frozenset({"Berlin"})}
    stored = json.loads(mcp_usage.allowed_args({"city": ["Berlin"] * 25}, choices))
    assert stored == {"city": ["Berlin"] * mcp_usage.MAX_LIST}
    long = "x" * 500
    assert json.loads(mcp_usage.allowed_args({"city": long}, choices)) == {"city": "(other)"}
    assert len(mcp_usage._choice(long, frozenset({long}))) == mcp_usage.MAX_VALUE_CHARS


def test_numbers_and_dates_are_kept_only_if_they_are_one():
    stored = mcp_usage.allowed_args(
        {"limit": 5, "offset": True, "job_id": "1; drop", "since": "2026-11-22", "zz": "x"}, {}
    )
    assert json.loads(stored) == {
        "limit": 5,
        "offset": "(other)",
        "job_id": "(other)",
        "since": "2026-11-22",
    }
    assert mcp_usage.allowed_args({"since": "last tuesday"}, {}) == '{"since": "(other)"}'


def test_every_tool_argument_is_classified_by_the_allowlist():
    # A tool that gains an argument fails here until the argument is placed: a fixed list,
    # a number or date, or counted. Anything unplaced would silently not be stored.
    server = mcp_server.build_server(db.Path("unused.db"), TAX, lambda: NOW)
    placed = (
        set(mcp_server.ARG_CHOICES)
        | set(mcp_usage.WHOLE_NUMBERS)
        | set(mcp_usage.DATES)
        | set(mcp_usage.COUNTED)
    )
    for tool in asyncio.run(server.list_tools()):
        assert set(tool.input_schema["properties"]) <= placed, tool.name


def test_the_fixed_lists_match_the_tools_schemas():
    server = mcp_server.build_server(db.Path("unused.db"), TAX, lambda: NOW)
    for tool in asyncio.run(server.list_tools()):
        for name, prop in tool.input_schema["properties"].items():
            if name in mcp_server.ARG_CHOICES and "enum" in json.dumps(prop):
                enum = json.dumps(prop)
                for value in mcp_server.ARG_CHOICES[name]:
                    if value in enum:
                        break
                else:
                    pytest.fail(f"{tool.name}.{name}: no allowed value appears in its schema")


# --- release -----------------------------------------------------------------------------------


def test_every_row_has_the_release_it_ran_on(server, db_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mcp_usage, "_RELEASE", ["abc1234"])
    call(server, "get_job", job_id=1)
    (row,) = rows(db_path)
    assert row["release"] == "abc1234"


def test_the_release_comes_from_the_environment_first(monkeypatch):
    monkeypatch.setattr(mcp_usage, "_RELEASE", [])
    monkeypatch.setenv("HR_RELEASE", "f00dcafe")
    assert mcp_usage.release() == "f00dcafe"


# --- the writer never delays an answer ---------------------------------------------------------


def test_a_locked_database_does_not_slow_the_call(db_path):  # noqa: F811
    server = mcp_server.build_server(db_path, TAX, lambda: NOW)
    call(server, "get_job", job_id=1)  # warm up: imports, the writer thread
    rows(db_path)
    started = time.perf_counter()
    call(server, "get_job", job_id=1)
    unlocked = time.perf_counter() - started

    lock = sqlite3.connect(db_path, timeout=5)
    lock.execute("BEGIN IMMEDIATE")  # holds the write lock: the writer now waits up to 5 s
    try:
        started = time.perf_counter()
        call(server, "get_job", job_id=1)
        locked = time.perf_counter() - started
    finally:
        lock.rollback()
        lock.close()
    assert locked < unlocked + 0.5  # nowhere near the writer's 5 s wait
    assert len(rows(db_path)) == 3  # and the row was still written once the lock went


def test_a_full_queue_drops_the_row_and_counts_it(tmp_path):
    writer = mcp_usage.Writer(tmp_path / "none.db", size=1)
    gate = threading.Event()
    writer._start = lambda: None  # no thread: nothing drains the queue
    call_ = mcp_usage.Call(NOW, "get_job", None, 1.0, 0.5, "claude")
    assert writer.submit(call_) and not writer.submit(call_)
    assert writer.dropped == 1
    gate.set()


def test_a_log_that_cannot_be_written_is_counted_and_never_raises(tmp_path, capsys):
    path = tmp_path / "broken.db"
    sqlite3.connect(path).close()  # a database with no mcp_call table
    writer = mcp_usage.Writer(path)
    writer.submit(mcp_usage.Call(NOW, "get_job", None, 1.0, 0.5, "claude"))
    assert writer.flush(5)
    assert writer.failed == 1 and "could not record" in capsys.readouterr().err


# --- connection and client, end to end ---------------------------------------------------------


def http_calls(db_path, client_name="test client", mode="legacy"):  # noqa: F811
    app = create_app(db_path, TAX)

    async def go():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url="http://hiring-radar.test",
                headers={"user-agent": "Claude-User"},
            )
            async with (
                http,
                Client(
                    streamable_http_client("http://hiring-radar.test/mcp", http_client=http),
                    client_info=Implementation(name=client_name, version="9.9"),
                    mode=mode,
                ) as client,
            ):
                await client.call_tool("skill_demand", {"city": ["Berlin"]})
                await client.call_tool("get_job", {"job_id": 99999})

    asyncio.run(go())
    return rows(db_path)


def test_calls_over_http_carry_their_connection_and_client(db_path):  # noqa: F811
    # An older protocol version: the client says who it is once, when it connects.
    first, second = http_calls(db_path, mode="legacy")
    assert first["session_id"] and first["session_id"] == second["session_id"]
    assert (first["client_name"], first["client_version"]) == ("test client", "9.9")
    assert second["client_name"] == "test client" and first["protocol_version"]
    assert (second["outcome"], second["error_code"]) == ("validation_error", "unknown_job")
    c = db.connect(db_path)
    (session,) = [dict(r) for r in c.execute("SELECT * FROM mcp_session")]
    c.close()
    assert (session["id"], session["client_name"], session["calls"]) == (
        first["session_id"],
        "test client",
        2,
    )


def test_calls_on_the_newest_protocol_name_their_client_and_have_no_connection(db_path):  # noqa: F811
    # 2026-07-28: no handshake and no connection; every request says who its client is.
    first, second = http_calls(db_path, mode="auto")
    assert first["protocol_version"] == "2026-07-28"
    assert (first["session_id"], second["session_id"]) == (None, None)
    assert {r["client_name"] for r in (first, second)} == {"test client"}


def test_the_robot_visitor_is_named_on_every_call_of_its_run(db_path):  # noqa: F811
    # The robot opens a fresh connection each run, so its name is known on every call and
    # the admin page can leave it out (HIR-750). Keep it that way.
    rows_ = http_calls(db_path, client_name=mcp_usage.ROBOT, mode="legacy")
    assert {r["client_name"] for r in rows_} == {mcp_usage.ROBOT}


class _TwoProcesses(httpx2.AsyncBaseTransport):
    """The live site's two server processes (HIR-801, HIR-847): the request that opens a
    connection reaches the first, every later one the second, which never saw it open."""

    def __init__(self, first, second):
        self.first, self.second = httpx2.ASGITransport(app=first), httpx2.ASGITransport(app=second)

    async def handle_async_request(self, request):
        if "mcp-session-id" in request.headers:
            return await self.second.handle_async_request(request)
        response = await self.first.handle_async_request(request)
        mcp_usage.flush_all()  # the first process has written down who connected
        return response


def test_a_call_answered_by_the_other_process_still_names_its_client(db_path):  # noqa: F811
    # HIR-847: the client says who it is to one process; its calls reach the other.
    first, second = create_app(db_path, TAX), create_app(db_path, TAX)

    async def go():
        async with first.router.lifespan_context(first), second.router.lifespan_context(second):
            http = httpx2.AsyncClient(
                transport=_TwoProcesses(first, second),
                base_url="http://hiring-radar.test",
                headers={"user-agent": "Claude-User"},
            )
            async with (
                http,
                Client(
                    streamable_http_client("http://hiring-radar.test/mcp", http_client=http),
                    client_info=Implementation(name=mcp_usage.ROBOT, version="9.9"),
                    mode="legacy",
                ) as client,
            ):
                await client.call_tool("skill_demand", {"city": ["Berlin"]})
                await client.call_tool("get_job", {"job_id": 99999})

    asyncio.run(go())
    rows_ = rows(db_path)
    assert len(rows_) == 2
    assert {(r["client_name"], r["client_version"]) for r in rows_} == {(mcp_usage.ROBOT, "9.9")}
    c = db.connect(db_path)
    s = tel.summary(c, rows_[0]["called_at"], "9999")  # the server's clock is the test's NOW
    c.close()
    assert (s.calls, s.robot_calls) == (0, 2)


# --- reading it back, and the prune --------------------------------------------------------------

from datetime import datetime, timedelta, timezone  # noqa: E402

from app import mcp_telemetry as tel  # noqa: E402


def at(days_ago: float = 0, minutes: float = 0) -> str:
    t = datetime.now(timezone.utc) - timedelta(days=days_ago, minutes=minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def put(path, **kw):
    base = dict(
        called_at=at(),
        tool="search_jobs",
        error=None,
        duration_ms=100.0,
        db_ms=50.0,
        client="claude",
        outcome="success",
        result_count=5,
        release="r1",
    )
    base.update(kw)
    called_at, tool, error, duration_ms, db_ms, client = (
        base.pop(k) for k in ("called_at", "tool", "error", "duration_ms", "db_ms", "client")
    )
    assert mcp_usage.record(
        path, mcp_usage.Call(called_at, tool, error, duration_ms, db_ms, client, **base)
    )


def window():
    return tel.day_start((datetime.now(timezone.utc) - timedelta(days=7)).date().isoformat()), at(
        -1
    )


def test_the_robot_is_left_out_of_every_number(db_path):  # noqa: F811
    put(db_path, session_id="s1", client_name="claude-ai")
    put(db_path, session_id="s1", client_name="claude-ai", outcome="empty_result", result_count=0)
    for _ in range(3):
        put(
            db_path,
            session_id="r1",
            client_name=mcp_usage.ROBOT,
            outcome="empty_result",
            result_count=0,
        )
    put(
        db_path,
        session_id="r1",
        client_name=mcp_usage.ROBOT,
        outcome="validation_error",
        error="ToolError",
        error_code="unknown_skill",
        result_count=None,
    )
    c = db.connect(db_path)
    since, until = window()
    s = tel.summary(c, since, until)
    assert (s.calls, s.connections, s.empty, s.refused, s.robot_calls, s.robot_connections) == (
        2,
        1,
        1,
        0,
        4,
        1,
    )
    assert s.reasons == []
    assert [t.calls for t in tel.per_tool(c, since, until)] == [2]
    assert tel.retry_loops(c, since, until) == []
    assert [r.client for r in tel.clients(c, since, until)] == ["claude-ai"]
    assert [e.empties for e in tel.empty_answers(c, since, until)] == [1]


def test_a_robot_call_logged_before_its_connection_is_still_the_robots(db_path):  # noqa: F811
    # HIR-847: the other process wrote the call before the first wrote down who connected.
    put(db_path, session_id="r1", outcome="empty_result", result_count=0)
    put(db_path, session_id="s1", client_name="claude-ai")
    c = db.connect(db_path)
    mcp_usage._write(c, [mcp_usage.SessionSeen("r1", at(), mcp_usage.ROBOT, "1", "2025-06-18")])
    since, until = window()
    s = tel.summary(c, since, until)
    assert (s.calls, s.empty, s.robot_calls) == (1, 0, 1)
    assert [r.client for r in tel.clients(c, since, until)] == ["claude-ai"]
    assert [g.client for g in tel.groups(c, since[:10], robot=True)] == [mcp_usage.ROBOT]
    c.close()


def test_refusals_are_counted_by_reason_and_add_up(db_path):  # noqa: F811
    for code, n in (("unknown_skill", 3), ("schema", 2), ("limit_range", 1)):
        for _ in range(n):
            put(
                db_path,
                outcome="validation_error",
                error="ToolError",
                error_code=code,
                result_count=None,
            )
    c = db.connect(db_path)
    s = tel.summary(c, *window())
    assert s.reasons == [("unknown_skill", 3), ("schema", 2), ("limit_range", 1)]
    assert sum(n for _, n in s.reasons) == s.refused == 6


def test_a_retry_loop_shows_the_last_calls_filters_and_whether_it_recovered(db_path):  # noqa: F811
    args = '{"city": ["Munich"], "family": ["ml-platform"], "skills_n": 2}'
    for m in (10, 9, 8):
        put(
            db_path,
            called_at=at(minutes=m),
            session_id="s1",
            client_name="claude-ai",
            outcome="empty_result",
            result_count=0,
            args_json=args,
        )
    put(
        db_path,
        called_at=at(minutes=7),
        session_id="s1",
        client_name="claude-ai",
        outcome="validation_error",
        error="ToolError",
        error_code="unknown_skill",
        result_count=None,
        args_json='{"skills_n": 3}',
    )
    put(db_path, called_at=at(minutes=5), session_id="s1", client_name="claude-ai")
    c = db.connect(db_path)
    (loop,) = tel.retry_loops(c, *window())
    assert (loop.bad_calls, loop.empties, loop.refused, loop.error_codes, loop.recovered) == (
        4,
        3,
        1,
        ["unknown_skill"],
        True,
    )
    assert tel.args_text(loop.last_args) == "3 skills"
    assert tel.args_text(json.loads(args)) == "city=Munich · family=ml-platform · 2 skills"


def _bad(path, minutes, outcome="validation_error", session="s1"):
    refused = outcome == "validation_error"
    put(
        path,
        called_at=at(minutes=minutes),
        session_id=session,
        client_name="claude-ai",
        outcome=outcome,
        error="ToolError" if refused else None,
        error_code="unknown_skill" if refused else None,
        result_count=None if refused else 0,
    )


def test_a_loop_still_shows_when_the_connection_has_another_bad_answer_hours_later(db_path):  # noqa: F811
    # HIR-862: five refusals within five minutes, five hours ago; one empty answer just now.
    for m in (300, 299, 298, 297, 296):
        _bad(db_path, m)
    _bad(db_path, 5, outcome="empty_result")
    c = db.connect(db_path)
    (loop,) = tel.retry_loops(c, *window())
    assert (loop.bad_calls, loop.refused, loop.empties) == (5, 5, 0)


def test_only_bad_answers_in_a_row_make_a_loop(db_path):  # noqa: F811
    # HIR-862: a good answer between them breaks the run, even within the minutes allowed.
    _bad(db_path, 10)
    _bad(db_path, 9)
    put(db_path, called_at=at(minutes=8), session_id="s1", client_name="claude-ai")
    _bad(db_path, 7)
    _bad(db_path, 6)
    c = db.connect(db_path)
    assert tel.retry_loops(c, *window()) == []
    _bad(db_path, 5)
    (loop,) = tel.retry_loops(c, *window())
    assert (loop.bad_calls, loop.recovered) == (3, False)


def test_two_runs_on_one_connection_are_two_loops(db_path):  # noqa: F811
    for m in (200, 199, 198):
        _bad(db_path, m)
    put(db_path, called_at=at(minutes=150), session_id="s1", client_name="claude-ai")
    for m in (30, 29, 28, 27):
        _bad(db_path, m, outcome="empty_result")
    c = db.connect(db_path)
    loops = tel.retry_loops(c, *window())
    assert [(lp.bad_calls, lp.empties, lp.recovered) for lp in loops] == [
        (4, 4, False),
        (3, 0, True),
    ]


def test_calls_logged_before_their_connection_take_its_name_in_every_table(db_path):  # noqa: F811
    # HIR-976: two calls written before the other process wrote down the connection carry
    # only the User-Agent guess; the third carries the name. One assistant, one row.
    for m in (10, 9):
        put(
            db_path,
            called_at=at(minutes=m),
            session_id="s1",
            outcome="empty_result",
            result_count=0,
        )
    put(
        db_path,
        called_at=at(minutes=8),
        session_id="s1",
        client_name="Claude Desktop",
        client_version="1.2",
        protocol_version="2025-06-18",
        outcome="empty_result",
        result_count=0,
    )
    c = db.connect(db_path)  # the named call wrote down its connection
    (row,) = tel.clients(c, *window())
    assert (row.client, row.from_user_agent, row.version, row.protocol, row.calls) == (
        "Claude Desktop",
        False,
        "1.2",
        "2025-06-18",
        3,
    )
    (loop,) = tel.retry_loops(c, *window())
    assert (loop.client, loop.bad_calls) == ("Claude Desktop", 3)
    assert {g.client for g in tel.groups(c, window()[0][:10])} == {"Claude Desktop"}


def test_old_rows_without_an_outcome_count_the_same_way(db_path):  # noqa: F811
    put(db_path, outcome=None, result_count=None)
    put(db_path, outcome=None, error="ToolError", result_count=None)
    put(db_path, outcome=None, error="UnexpectedToolError", result_count=None)
    s = tel.summary(db.connect(db_path), *window())
    assert (s.calls, s.refused, s.crashed) == (3, 1, 1)


def test_the_prune_keeps_a_daily_summary_and_deletes_only_old_calls(db_path):  # noqa: F811
    for ms in (100, 200, 300):
        put(db_path, called_at=at(days_ago=40), duration_ms=ms, client_name="claude-ai")
    put(db_path, called_at=at(days_ago=40), outcome="empty_result", result_count=0)
    put(db_path, called_at=at(days_ago=1))
    c = db.connect(db_path)
    c.execute("INSERT INTO mcp_session VALUES ('old', ?, ?, NULL, NULL, NULL, 1)", (at(40), at(40)))
    c.execute("INSERT INTO mcp_session VALUES ('new', ?, ?, NULL, NULL, NULL, 1)", (at(1), at(1)))
    c.commit()
    r = tel.prune(c, at())
    assert (r.calls, r.sessions) == (4, 1)
    assert c.execute("SELECT count(*) FROM mcp_call").fetchone()[0] == 1
    daily = {row["client"]: dict(row) for row in c.execute("SELECT * FROM mcp_call_daily")}
    assert daily["claude-ai"]["calls"] == 3 and daily["claude-ai"]["p50_ms"] == 200
    assert daily["claude"]["empty_result"] == 1 and daily["claude"]["release"] == "r1"
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        c.execute("DELETE FROM mcp_call")  # the call from yesterday is still protected
    # Run again the same day: nothing left to roll up, nothing counted twice.
    assert tel.prune(c, at()).calls == 0
    assert c.execute("SELECT sum(calls) FROM mcp_call_daily").fetchone()[0] == 4


def test_the_weekly_trend_reads_summary_rows_and_kept_calls_alike(db_path):  # noqa: F811
    put(db_path, called_at=at(days_ago=40))
    put(
        db_path,
        called_at=at(days_ago=40),
        outcome="runtime_error",
        error="UnexpectedToolError",
        error_code="crash",
        result_count=None,
    )
    put(db_path, called_at=at())
    c = db.connect(db_path)
    tel.prune(c, at())
    weeks = tel.weekly_trend(c, at()[:10])
    assert len(weeks) == tel.TREND_WEEKS and weeks[-1].calls == 1
    old = [w for w in weeks if w.calls == 2]
    assert len(old) == 1 and old[0].crashed_pct == 50.0
    assert [r for r, _ in tel.deploys(c, weeks[0].start)] == ["r1"]


def test_the_robot_benchmark_flags_a_count_that_moved_with_no_poll_between(db_path):  # noqa: F811
    robot = dict(client_name=mcp_usage.ROBOT, tool="search_jobs")
    put(db_path, called_at=at(minutes=50), release="r1", result_count=14, **robot)
    put(db_path, called_at=at(minutes=40), release="r2", result_count=14, **robot)
    put(db_path, called_at=at(minutes=30), release="r3", result_count=9, **robot)
    c = db.connect(db_path)
    bench = tel.robot_benchmark(c)
    assert bench.releases == ["r1", "r2", "r3"]
    cells = bench.tools["search_jobs"]
    assert (cells["r2"].changed, cells["r3"].changed) == (False, True)
    # A poll between the two runs explains a moved count: noted, not flagged.
    c.execute(
        "INSERT INTO feed_run (day, ran_at, label, kind, ok) VALUES (?, ?, 'x', 'board', 1)",
        (at()[:10], at(minutes=35)),
    )
    c.commit()
    cell = tel.robot_benchmark(c).tools["search_jobs"]["r3"]
    assert (cell.changed, cell.poll_between) == (False, True)


def test_same_day_releases_sort_chronologically_not_by_sha(db_path):  # noqa: F811
    # HIR-1268: releases on the same day whose SHAs sort opposite to deploy order must still
    # appear in deploy order, and a poll between them must not trigger false "count changed".
    robot = dict(client_name=mcp_usage.ROBOT, tool="search_jobs")
    put(db_path, called_at="2026-12-21T08:00:00Z", release="f47a9ee0", result_count=114, **robot)
    put(db_path, called_at="2026-12-21T09:00:00Z", release="f13794e7", result_count=114, **robot)
    put(db_path, called_at="2026-12-21T11:00:00Z", release="ec9cb018", result_count=116, **robot)
    put(db_path, called_at="2026-12-21T12:00:00Z", release="eb72451c", result_count=116, **robot)
    c = db.connect(db_path)
    c.execute(
        "INSERT INTO feed_run (day, ran_at, label, kind, ok) VALUES (?, ?, 'x', 'board', 1)",
        ("2026-12-21", "2026-12-21T10:00:00Z"),
    )
    c.commit()
    bench = tel.robot_benchmark(c)
    assert bench.releases == ["f47a9ee0", "f13794e7", "ec9cb018", "eb72451c"]
    cells = bench.tools["search_jobs"]
    assert not any(cell.changed for cell in cells.values())
    assert cells["ec9cb018"].poll_between and not cells["eb72451c"].poll_between
    # before_after uses the same chronological order for human calls on the same day.
    put(db_path, called_at="2026-12-21T08:30:00Z", release="f47a9ee0", client_name="claude-ai")
    put(db_path, called_at="2026-12-21T12:30:00Z", release="eb72451c", client_name="claude-ai")
    ba = tel.before_after(c, "2026-12-21")
    assert (ba.before, ba.after) == ("f47a9ee0", "eb72451c")
    # Singular "1 result" in the rendered benchmark table.
    put(
        db_path,
        called_at="2026-12-21T12:00:00Z",
        release="eb72451c",
        client_name=mcp_usage.ROBOT,
        tool="get_job",
        result_count=1,
    )
    html_ = section(db_path)
    assert "1 result<" in html_ and "1 results" not in html_


def test_before_after_flags_only_with_enough_calls(db_path):  # noqa: F811
    for i in range(tel.MIN_CALLS):
        put(db_path, called_at=at(days_ago=3, minutes=i), release="r1", duration_ms=100)
        put(
            db_path,
            called_at=at(days_ago=1, minutes=i),
            release="r2",
            duration_ms=200,
            outcome="empty_result" if i % 5 == 0 else "success",
            result_count=0 if i % 5 == 0 else 5,
        )
    put(db_path, called_at=at(days_ago=3), tool="get_job", release="r1")
    put(db_path, called_at=at(days_ago=1), tool="get_job", release="r2", duration_ms=900)
    c = db.connect(db_path)
    ba = tel.before_after(c, at(days_ago=10)[:10])
    assert (ba.before, ba.after) == ("r1", "r2")
    by = {t.tool: t for t in ba.tools}
    assert by["search_jobs"].enough and set(by["search_jobs"].worse) == {"p95", "empty"}
    assert not by["get_job"].enough and by["get_job"].worse == []


def test_the_last_poll_is_read_from_the_feed_runs(db_path):  # noqa: F811
    c = db.connect(db_path)
    c.executemany(
        "INSERT INTO feed_run (day, ran_at, label, kind, ok) VALUES (?, ?, ?, 'board', ?)",
        [
            ("2026-12-09", "2026-12-09T06:05:00Z", "a", 1),
            ("2026-12-10", "2026-12-10T06:04:00Z", "a", 1),
            ("2026-12-10", "2026-12-10T06:09:00Z", "b", 0),
        ],
    )
    c.commit()
    assert tel.last_poll(c) == ("2026-12-10T06:09:00Z", 1)


# --- the admin page's MCP calls section ----------------------------------------------------------

from app import admin  # noqa: E402


def section(path, **kw) -> str:
    c = db.connect(path)
    t = admin.mcp_telemetry(c, at(), **kw)
    return admin._mcp_telemetry_html(t)


def test_the_section_renders_every_table_and_leaves_the_robot_out(db_path):  # noqa: F811
    put(
        db_path,
        session_id="s1",
        client_name="claude-ai",
        args_json='{"city": ["Berlin"]}',
        outcome="empty_result",
        result_count=0,
    )
    put(db_path, session_id="r1", client_name=mcp_usage.ROBOT, tool="get_job")
    html_ = section(db_path)
    for heading in (
        "Per tool",
        "Retry loops",
        "Clients",
        "Empty answers",
        "Robot benchmark",
        "Before and after the last release",
    ):
        assert heading in html_
    assert "claude-ai" in html_
    assert "robot visitor left out of every number\n(1 call, 1 connection)" in html_
    clients_table = html_.split("<h2>Clients</h2>")[1].split("<h2>")[0]
    assert mcp_usage.ROBOT not in clients_table


def test_crashed_is_red_only_above_zero(db_path):  # noqa: F811
    put(db_path)
    assert "big alarm" not in section(db_path) and "no runtime errors" in section(db_path)
    put(
        db_path,
        outcome="runtime_error",
        error="UnexpectedToolError",
        error_code="crash",
        result_count=None,
    )
    assert "big alarm'>50.0%" in section(db_path)


def test_the_refused_card_lists_its_reasons(db_path):  # noqa: F811
    for code in ("unknown_skill", "unknown_skill", "schema"):
        put(
            db_path,
            outcome="validation_error",
            error="ToolError",
            error_code=code,
            result_count=None,
        )
    html_ = section(db_path)
    assert "3 refused, by reason:" in html_
    assert "<code>unknown_skill</code><b>2</b>" in html_ and "<code>schema</code><b>1</b>" in html_


def test_the_header_has_the_last_poll_and_sentry_only_when_configured(db_path):  # noqa: F811
    c = db.connect(db_path)
    c.execute(
        "INSERT INTO feed_run (day, ran_at, label, kind, ok) VALUES ('2026-12-10',"
        " '2026-12-10T06:04:00Z', 'a', 'board', 1)"
    )
    c.commit()
    html_ = section(db_path)
    assert "Last poll: 2026-12-10 06:04 UTC · every feed answered" in html_
    assert "Sentry issues" not in html_
    assert 'href="https://sentry.example/issues/"' in section(
        db_path, sentry_url="https://sentry.example/issues/"
    )


def test_the_thirty_day_view_is_a_link_and_other_periods_fall_back(db_path):  # noqa: F811
    assert '<a href="?days=30" class=btn>30 days</a>' in section(db_path)
    assert "Last 30 days" in section(db_path, days=30)
    assert "Last 7 days" in section(db_path, days=9999)


def test_nothing_stored_is_printed_unescaped(db_path):  # noqa: F811
    put(db_path, client_name="<b>x</b>", session_id="s1")
    assert "<b>x</b>" not in section(db_path) and "&lt;b&gt;x&lt;/b&gt;" in section(db_path)


def test_the_section_has_its_own_admin_page(db_path, monkeypatch):  # noqa: F811
    # HIR-762: /admin/mcp shows the section; /admin only links to it.
    from fastapi.testclient import TestClient as Client_

    monkeypatch.setenv("SENTRY_ISSUES_URL", "https://sentry.example/issues/")
    put(db_path)
    with Client_(create_app(db_path, TAX)) as http:
        page = http.get("/admin/mcp?days=30").text
        main = http.get("/admin").text
    assert "Last 30 days" in page and "Sentry issues" in page
    assert '<a href="/admin">' in page
    assert '<a href="/admin/mcp">MCP calls →</a>' in main
    assert "Last 30 days" not in main and "Robot benchmark" not in main


def test_refusals_from_before_tracking_are_not_recorded(db_path):  # noqa: F811
    # HIR-767: a call from before the reason was stored is not filed under "refused".
    put(db_path, outcome=None, error="ToolError", result_count=None)
    put(
        db_path,
        outcome="validation_error",
        error="ToolError",
        error_code="schema",
        result_count=None,
    )
    s = tel.summary(db.connect(db_path), *window())
    assert s.reasons == [("not recorded", 1), ("schema", 1)]


def test_a_success_in_the_same_second_as_the_last_bad_answer_counts_as_recovered(db_path):  # noqa: F811
    # HIR-1193: the good answer shares the last bad one's second; its filters are not the loop's.
    when = at(minutes=7)
    for m in (10, 9):
        put(
            db_path,
            called_at=at(minutes=m),
            session_id="s1",
            client_name="claude-ai",
            outcome="empty_result",
            result_count=0,
            args_json='{"city": "BAD"}',
        )
    put(
        db_path,
        called_at=when,
        session_id="s1",
        client_name="claude-ai",
        outcome="empty_result",
        result_count=0,
        args_json='{"city": "BAD"}',
    )
    put(
        db_path,
        called_at=when,
        session_id="s1",
        client_name="claude-ai",
        args_json='{"city": "GOOD"}',
    )
    c = db.connect(db_path)
    (loop,) = tel.retry_loops(c, *window())
    assert (loop.bad_calls, loop.last_args, loop.recovered) == (3, {"city": "BAD"}, True)


def test_pauses_of_exactly_the_limit_always_keep_the_loop_together(db_path):  # noqa: F811
    # HIR-1193: julianday's rounding dropped about two in three of these at random.
    start = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    for s in range(200):
        base = start + timedelta(seconds=37 * s)
        for k in range(tel.RETRY_CALLS):
            t = base + timedelta(minutes=tel.RETRY_MINUTES * k)
            put(
                db_path,
                called_at=t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                session_id=f"s{s}",
                client_name="claude-ai",
                outcome="empty_result",
                result_count=0,
            )
    c = db.connect(db_path)
    assert len(tel.retry_loops(c, "2026-07-01", "2026-07-02")) == 200


def test_a_pause_one_second_past_the_limit_ends_the_loop(db_path):  # noqa: F811
    for m, sec in ((40, 0), (25, -1), (10, -2)):
        t = datetime.now(timezone.utc) - timedelta(minutes=m, seconds=sec)
        put(
            db_path,
            called_at=t.strftime("%Y-%m-%dT%H:%M:%SZ"),
            session_id="s1",
            client_name="claude-ai",
            outcome="empty_result",
            result_count=0,
        )
    c = db.connect(db_path)
    assert tel.retry_loops(c, *window()) == []


def test_a_loop_that_ends_on_another_day_shows_the_end_date():
    from app.admin import loop_when

    assert loop_when("2026-07-01T09:00:00Z", "2026-07-01T09:50:00Z") == "07-01 09:00–09:50"
    assert loop_when("2026-07-01T09:00:00Z", "2026-07-02T09:50:00Z") == "07-01 09:00–07-02 09:50"
