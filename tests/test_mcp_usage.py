"""The MCP usage log (HIR-448): one row per tool call, with the tool, worked or failed, how
long, and which assistant, and never anything the person typed; read back as the admin
page's daily totals and the Monday summary's lines."""

import asyncio
import contextlib
import json
import re
import sqlite3

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver.exceptions import ToolError

from app import admin, db, ingest, langsmith_live, mcp_server, mcp_usage
from app import caretaker_run as run
from app.api import create_app
from tests.test_api import TAX
from tests.test_mcp_server import db_path  # noqa: F401 - the fixture: a small database of jobs
from tests.test_queries import NOW

TODAY = NOW[:10]


@pytest.fixture
def server(db_path):  # noqa: F811
    return mcp_server.build_server(db_path, TAX, lambda: NOW)


def calls(path) -> list[dict]:
    mcp_usage.flush_all()  # the log is written by a background writer (HIR-750)
    c = db.connect(path)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM mcp_call ORDER BY id")]
    finally:
        c.close()


def call(server, tool, **args):
    return asyncio.run(server.call_tool(tool, args))


# --- which assistant ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "agent, client",
    [
        ("Claude-User", "claude"),
        ("claude-ai/1.0 (+https://claude.ai)", "claude"),
        ("Anthropic/MCP", "claude"),
        ("openai-mcp/1.0", "chatgpt"),
        ("ChatGPT-User/1.0", "chatgpt"),
        ("Google-Gemini", "gemini"),
        ("Gemini-CLI/0.1", "gemini"),
        ("python-httpx/0.28", "other"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_the_assistant_is_read_from_the_user_agent(agent, client):
    assert mcp_usage.client_of(agent) == client


# --- one row per call ---------------------------------------------------------------------


def test_a_call_that_works_is_one_row_with_its_tool_and_timing(server, db_path):  # noqa: F811
    call(server, "search_jobs", skills=["rag"], city=["Berlin"])
    (row,) = calls(db_path)
    assert (row["called_at"], row["tool"], row["ok"], row["error"], row["client"]) == (
        NOW,
        "search_jobs",
        1,
        None,
        "unknown",
    )
    assert row["duration_ms"] > 0 and 0 < row["db_ms"] <= row["duration_ms"]


def test_a_refused_request_is_an_error_row_and_not_a_crash(server, db_path):  # noqa: F811
    with pytest.raises(ToolError, match="unknown skill"):
        call(server, "search_jobs", skills=["no-such-skill-xyz"])
    (row,) = calls(db_path)
    assert (row["tool"], row["ok"], row["error"]) == ("search_jobs", 0, "ToolError")
    (day,) = mcp_usage.daily(db.connect(db_path), TODAY, TODAY)
    assert (day.calls, day.errors, day.crashes, day.error_rate) == (1, 1, 0, 1.0)


def test_a_tool_broken_on_purpose_is_a_crash_row(server, db_path, monkeypatch):  # noqa: F811
    # The ticket's "done when": a tool that breaks shows up as an error, and as a crash.
    def broken(*a, **kw):
        raise RuntimeError("broken on purpose")

    monkeypatch.setattr(mcp_server.q, "skill_frequency", broken)
    with pytest.raises(ToolError):
        call(server, "skill_demand")
    call(server, "get_job", job_id=1)
    rows = calls(db_path)
    assert [(r["tool"], r["ok"], r["error"]) for r in rows] == [
        ("skill_demand", 0, "UnexpectedToolError"),
        ("get_job", 1, None),
    ]
    days = {d.tool: d for d in mcp_usage.daily(db.connect(db_path), TODAY, TODAY)}
    assert (days["skill_demand"].errors, days["skill_demand"].crashes) == (1, 1)
    assert (days["get_job"].errors, days["get_job"].crashes) == (0, 0)


def test_a_tool_name_we_do_not_have_is_not_stored_as_sent(server, db_path):  # noqa: F811
    with pytest.raises(ToolError):
        call(server, "my name is Jane Doe")
    (row,) = calls(db_path)
    assert (row["tool"], row["ok"]) == (mcp_usage.UNKNOWN_TOOL, 0)


def test_nothing_the_person_typed_is_stored(server, db_path):  # noqa: F811
    # match_profile's skills are a person's profile; an error message repeats what was sent.
    # Since HIR-750 the filters are stored through an allowlist (city, seniority, …), but a
    # skill list, search text, company name or error message never is.
    call(server, "match_profile", skills=["python", "rag"], seniority="mid", city=["Berlin"])
    with pytest.raises(ToolError):
        call(server, "match_profile", skills=["zzsecretskillzz"])
    call(server, "search_postings", text="zzprivatephrasezz")
    call(server, "search_jobs", company_or_title="zzacmecorpzz")
    stored = json.dumps(calls(db_path))
    for typed in ("python", "rag", "zzsecretskillzz", "zzprivatephrasezz", "zzacmecorpzz"):
        assert typed not in stored
    first = calls(db_path)[0]
    assert json.loads(first["args_json"]) == {"skills_n": 2, "seniority": "mid", "city": ["Berlin"]}
    # Clean postings: the output checks (HIR-450) changed nothing, so recorded nothing.
    assert {c["output_checks"] for c in calls(db_path)} == {None}


def test_a_log_that_cannot_be_written_never_fails_the_call(tmp_path, capsys):
    # A database from before the log existed: the call still answers, with a warning.
    path = tmp_path / "old.db"
    sqlite3.connect(path).execute("CREATE TABLE job (id INTEGER)").connection.close()
    assert not mcp_usage.record(path, mcp_usage.Call(NOW, "get_job", None, 1.0, 0.5, "claude"))
    assert "could not record a call to get_job" in capsys.readouterr().err
    # And a path with no database at all is not created by the log.
    missing = tmp_path / "none.db"
    assert not mcp_usage.record(missing, mcp_usage.Call(NOW, "get_job", None, 1.0, 0.5, "claude"))
    assert not missing.exists()


def test_the_log_is_append_only(db_path):  # noqa: F811
    # For 30 days (HIR-750): a call younger than that may not be changed or deleted.
    server = mcp_server.build_server(db_path, TAX, ingest.now_iso)
    call(server, "get_job", job_id=1)
    calls(db_path)
    c = db.connect(db_path)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        c.execute("UPDATE mcp_call SET ok = 0")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        c.execute("DELETE FROM mcp_call")


def test_a_real_client_over_http_is_logged_with_its_assistant(db_path):  # noqa: F811
    """End to end through the whole app, as an assistant's connector calls it."""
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
                    streamable_http_client("http://hiring-radar.test/mcp", http_client=http)
                ) as client,
            ):
                await client.list_tools()
                ok = await client.call_tool("skill_demand", {"city": ["Berlin"]})
                bad = await client.call_tool("get_job", {"job_id": 99999})
                return ok, bad

    ok, bad = asyncio.run(go())
    assert not ok.is_error and bad.is_error
    rows = calls(db_path)
    assert [(r["tool"], r["ok"], r["error"], r["client"]) for r in rows] == [
        ("skill_demand", 1, None, "claude"),
        ("get_job", 0, "ToolError", "claude"),
    ]


# --- the trace ----------------------------------------------------------------------------


@pytest.fixture
def traced(monkeypatch):
    trees = []

    class Tree:
        def __init__(self, kw):
            self.kw, self.outputs = kw, {}

        def add_outputs(self, outputs):
            self.outputs.update(outputs)

    @contextlib.contextmanager
    def fake_trace(what, **kw):
        trees.append(Tree(kw))
        yield trees[-1]

    monkeypatch.setattr(langsmith_live, "enabled", lambda: True)
    monkeypatch.setattr(langsmith_live, "_trace", fake_trace)
    return trees


def test_each_call_is_one_trace_with_no_arguments_in_it(server, traced):
    call(server, "match_profile", skills=["python", "rag"], seniority="mid")
    with pytest.raises(ToolError):
        call(server, "search_jobs", skills=["zzsecretskillzz"])
    assert len(traced) == 2
    first, second = traced
    assert first.kw["name"] == "mcp match_profile" and first.kw["inputs"] == {
        "tool": "match_profile"
    }
    assert first.kw["project_name"] == langsmith_live.project_name()
    assert first.kw["tags"] == ["mcp", "match_profile"] and first.kw["metadata"] == {
        "client": "unknown"
    }
    assert (
        first.outputs["ok"] is True
        and first.outputs["db_ms"] > 0
        and first.outputs["output_checks"] == []
    )
    assert (second.outputs["ok"], second.outputs["error"]) == (False, "ToolError")
    sent = json.dumps([t.kw for t in traced] + [t.outputs for t in traced])
    assert "python" not in sent and "zzsecretskillzz" not in sent


def test_mcp_traces_have_their_own_off_switch(server, traced, monkeypatch, db_path):  # noqa: F811
    monkeypatch.setenv(langsmith_live.MCP_SWITCH, "off")
    call(server, "get_job", job_id=1)
    assert traced == [] and len(calls(db_path)) == 1  # still logged, just not traced


def test_mcp_calls_are_not_traced_without_a_key(monkeypatch):
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    with langsmith_live.mcp_call("get_job", "claude") as trace:
        assert trace.run_tree is None


# --- the admin page and the Monday summary ------------------------------------------------


def seed(path, rows):
    for r in rows:
        assert mcp_usage.record(path, mcp_usage.Call(*r))


def test_the_admin_page_shows_each_days_calls_error_rate_and_slowest_call(db_path, monkeypatch):  # noqa: F811
    seed(
        db_path,
        [
            (f"{TODAY}T08:00:00Z", "search_jobs", None, 120.0, 30.0, "claude"),
            (f"{TODAY}T09:00:00Z", "search_jobs", "ToolError", 15.0, 0.0, "chatgpt"),
            (f"{TODAY}T10:00:00Z", "search_jobs", None, 2400.0, 2000.0, "claude"),
            (f"{TODAY}T11:00:00Z", "skill_demand", "UnexpectedToolError", 40.0, 10.0, "other"),
            ("2026-10-16T23:59:59Z", "get_job", None, 10.0, 5.0, "unknown"),
            (
                "2026-09-01T00:00:00Z",
                "get_job",
                None,
                10.0,
                5.0,
                "unknown",
            ),  # older than the table goes
        ],
    )
    html = TestClient(create_app(db_path, TAX, skill_added={})).get("/admin").text
    section = html[html.index("MCP use, last 14 days") :]
    rows = [
        [re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", section, re.S)
    ]
    assert [r for r in rows if r] == [
        [TODAY, "search_jobs", "3", "1", "33%", "0", "2.40 s"],
        [TODAY, "skill_demand", "1", "1", "100%", "1", "0.04 s"],
        ["2026-10-16", "get_job", "1", "0", "0%", "0", "0.01 s"],
    ]
    assert (
        "<tr class=incubating><td>" + TODAY + "</td><td>skill_demand" in section
    )  # a crash stands out


def test_the_admin_page_says_so_when_nothing_was_called(db_path):  # noqa: F811
    assert (
        "No tool calls in these days."
        in TestClient(create_app(db_path, TAX, skill_added={})).get("/admin").text
    )
    assert admin.mcp_use(sqlite3.connect(":memory:"), NOW) == []  # a database from before the log


def test_the_monday_summary_has_the_weeks_calls_per_tool(db_path):  # noqa: F811
    seed(
        db_path,
        [
            ("2026-11-10T08:00:00Z", "search_jobs", None, 120.0, 30.0, "claude"),
            ("2026-11-12T08:00:00Z", "search_jobs", "ToolError", 15.0, 0.0, "claude"),
            (
                "2026-11-15T23:00:00Z",
                "match_profile",
                "UnexpectedToolError",
                1500.0,
                900.0,
                "chatgpt",
            ),
            ("2026-11-16T00:00:01Z", "get_job", None, 10.0, 5.0, "claude"),  # the next week
        ],
    )
    text = mcp_usage.week_text(db.connect(db_path), "2026-11-09", "2026-11-15")
    assert text == (
        "# MCP use (2026-11-09 to 2026-11-15)\n\n"
        "3 tool calls; by assistant: claude 2, chatgpt 1.\n\n"
        "- search_jobs: 2 calls, 50% failed, slowest 0.1 s\n"
        "- match_profile: 1 call, 100% failed (1 crashed), slowest 1.5 s\n"
    )
    assert mcp_usage.week_text(db.connect(db_path), "2026-01-05", "2026-01-11").endswith(
        "No tool calls this week.\n"
    )
    assert mcp_usage.week_text(sqlite3.connect(":memory:"), "2026-01-05", "2026-01-11").endswith(
        "No usage log yet.\n"
    )


def test_the_monday_summary_post_carries_the_mcp_part(db_path, monkeypatch):  # noqa: F811
    seed(db_path, [("2026-11-10T08:00:00Z", "search_jobs", None, 120.0, 30.0, "claude")])
    monkeypatch.setattr(run, "weekly_due", lambda c, d: ("2026-11-09", "2026-11-15"))
    monkeypatch.setattr(run, "pending_count", lambda c: 0)
    posted = []
    c = db.connect(db_path)
    run.report(
        c, "2026-11-16", lambda t, b: posted.append((t, b)) or None, log=lambda *_: None, feeds=[]
    )
    (body,) = [b for t, b in posted if t.startswith("Monday summary")]
    assert (
        "# MCP use (2026-11-09 to 2026-11-15)" in body
        and "- search_jobs: 1 call, 0% failed" in body
    )


# --- a number too large for the database (HIR-973) ---------------------------------------

HUGE = 10**20  # past SQLite's 64-bit integers; a scanner sent one to the website (HIR-907)


@pytest.mark.parametrize(
    "tool, args, message",
    [
        ("get_job", {"job_id": HUGE}, f"no job with id {HUGE}"),
        ("search_jobs", {"offset": HUGE}, "offset must be"),
        ("search_jobs", {"min_salary": HUGE}, "min_salary must be"),
        ("search_postings", {"text": "rag", "offset": HUGE}, "offset must be"),
        ("search_postings", {"text": "rag", "min_salary": HUGE}, "min_salary must be"),
    ],
)
def test_a_number_too_large_is_refused_not_a_crash(server, db_path, tool, args, message):  # noqa: F811
    with pytest.raises(ToolError, match=message):
        call(server, tool, **args)
    (row,) = calls(db_path)
    assert (row["tool"], row["ok"]) == (tool, 0)
    (day,) = mcp_usage.daily(db.connect(db_path), TODAY, TODAY)
    assert (day.errors, day.crashes) == (1, 0)


@pytest.mark.parametrize(
    "tool, args",
    [
        ("get_job", {"job_id": 2**63 - 1}),
        ("search_jobs", {"offset": 2**63 - 1}),
        ("search_jobs", {"min_salary": 2**63 - 1}),
        ("search_postings", {"text": "rag", "offset": 2**63 - 1}),
        ("search_postings", {"text": "rag", "min_salary": 2**63 - 1}),
    ],
)
def test_the_largest_number_the_database_holds_still_works(server, db_path, tool, args):  # noqa: F811
    # The line sits exactly at the database's limit: one below it is an ordinary request.
    if tool == "get_job":
        with pytest.raises(ToolError, match="no job with id"):
            call(server, tool, **args)
    else:
        call(server, tool, **args)
    (row,) = calls(db_path)
    assert row["error"] in (None, "ToolError")
