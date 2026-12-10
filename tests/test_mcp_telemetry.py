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
    assert json.loads(row["args_json"]) == {"city": ["(other)"]}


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
