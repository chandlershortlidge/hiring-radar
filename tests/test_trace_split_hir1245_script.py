"""scripts/trace_split_hir1245.py (HIR-1245): counts 1–9 Dec's LangSmith traces by kind of
run, splits MCP traces by caller from the server's usage log, stands in for days LangSmith
no longer returns, and stops without the key."""

import importlib.util
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from app import db, mcp_usage

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import repair_guard  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location("split1245", "scripts/trace_split_hir1245.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["split1245"] = mod
    spec.loader.exec_module(mod)
    return mod


S = _load_script()
LIVE = "hiring-radar-live"


def _t(day, hour=12):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


class FakeClient:
    """LangSmith's list_projects/list_runs, from {project: [(name, start_time)]}."""

    def __init__(self, runs, broken=()):
        self.runs, self.broken = runs, set(broken)
        self.asked = []

    def list_projects(self):
        for name, runs in self.runs.items():
            last = max((t for _, t in runs), default=_t(1))
            yield SimpleNamespace(id=name, name=name, start_time=_t(1, 0), last_run_start_time=last)

    def list_runs(self, project_id, is_root, start_time, filter, select):
        self.asked.append((project_id, is_root, start_time, filter))
        if project_id in self.broken:
            raise RuntimeError("boom")
        for name, t in self.runs[project_id]:
            yield SimpleNamespace(name=name, start_time=t)


def _db(tmp_path):
    p = tmp_path / "db.sqlite"
    c = db.connect(str(p))
    db.migrate(c)
    return p, c


def _call(c, day, name, ok=True, session=None):
    c.execute(
        "INSERT INTO mcp_call (called_at, tool, ok, error, duration_ms, db_ms, client,"
        " client_name, session_id) VALUES (?, 'get_job', ?, ?, 1, 1, 'claude', ?, ?)",
        (f"2026-12-0{day}T10:00:00Z", int(ok), None if ok else "ToolError", name, session),
    )


def test_the_repair_workflow_accepts_it_and_it_never_deletes_jobs():
    assert repair_guard.check("trace_split_hir1245.py") is None
    text = Path("scripts/trace_split_hir1245.py").read_text()
    assert "DELETE" not in text.upper().replace("DELETED", "")


def test_without_the_key_it_says_so_and_stops(monkeypatch, capsys):
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.setenv("HIRING_RADAR_DB", "/nonexistent/never-opened.db")
    assert S.main([]) == 1
    assert "LANGSMITH_API_KEY is not set" in capsys.readouterr().out


def test_apply_reads_nothing(monkeypatch, capsys):
    monkeypatch.setenv("LANGSMITH_API_KEY", "k")
    monkeypatch.setenv("HIRING_RADAR_DB", "/nonexistent/never-opened.db")
    assert S.main(["--apply"]) == 0
    assert "read-only" in capsys.readouterr().out


def test_each_trace_name_lands_on_its_line():
    assert S.kind_of_trace(LIVE, "mcp get_job") == "mcp"
    assert S.kind_of_trace(LIVE, "mcp refused") == "mcp"
    assert S.kind_of_trace(LIVE, "poll") == S.POLL
    assert S.kind_of_trace(LIVE, "re-read") == S.REREAD
    assert S.kind_of_trace(LIVE, "add") == S.OTHER_LIVE
    assert S.kind_of_trace("eval-exp-1", "poll") == S.OTHER_PROJECTS


def test_callers_by_client_name():
    assert S.caller_of(mcp_usage.ROBOT) == S.ROBOT
    assert S.caller_of("claude-code") == S.OWN
    assert S.caller_of("Claude-Code-Agent") == S.OWN
    assert S.caller_of("claude-ai") == S.VISITORS
    assert S.caller_of(None) == S.VISITORS


def test_langsmith_counts_only_the_window_and_reports_a_broken_project():
    client = FakeClient(
        {
            LIVE: [
                ("poll", _t(1)),
                ("mcp get_job", _t(2)),
                ("mcp get_job", _t(2)),
                ("re-read", _t(9, 23)),
                ("poll", datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)),  # outside
            ],
            "eval-x": [("run", _t(3))],
            "broken": [("poll", _t(3))],
        },
        broken=["broken"],
    )
    by_day, by_project, problems = S.langsmith_counts(client)
    assert by_day["2026-12-01"] == Counter({S.POLL: 1})
    assert by_day["2026-12-02"] == Counter({"mcp": 2})
    assert by_day["2026-12-09"] == Counter({S.REREAD: 1})
    assert by_day["2026-12-03"] == Counter({S.OTHER_PROJECTS: 1})
    assert "2026-12-10" not in by_day
    assert by_project == Counter({LIVE: 4, "eval-x": 1})
    assert len(problems) == 1 and "broken" in problems[0]
    assert all(is_root for _, is_root, _, _ in client.asked)


def test_usage_log_splits_callers_and_uses_the_connections_name(tmp_path):
    p, c = _db(tmp_path)
    c.execute(
        "INSERT INTO mcp_session (id, first_seen, last_seen, client_name)"
        " VALUES ('s1', '2026-12-01', '2026-12-01', ?)",
        (mcp_usage.ROBOT,),
    )
    _call(c, 1, "claude-code")
    _call(c, 1, "claude-code", ok=False)
    _call(c, 1, None, session="s1")  # the robot, known only from its connection
    _call(c, 1, "claude-ai")
    c.execute(
        "INSERT INTO mcp_call (called_at, tool, ok, duration_ms, db_ms, client)"
        " VALUES ('2026-11-30T23:59:59Z', 'get_job', 1, 1, 1, 'claude')"
    )
    c.commit()
    calls, failed, names = S.usage_log(c)
    assert calls["2026-12-01"] == Counter({S.OWN: 2, S.ROBOT: 1, S.VISITORS: 1})
    assert failed["2026-12-01"] == Counter({S.OWN: 1})
    assert names["claude-code"] == 2 and names[mcp_usage.ROBOT] == 1
    assert "2026-11-30" not in calls


def test_a_day_rolled_up_comes_from_the_summary(tmp_path):
    p, c = _db(tmp_path)
    c.execute(
        "INSERT INTO mcp_call_daily (day, tool, client, release, calls, success, empty_result,"
        " validation_error, runtime_error, p50_ms, p95_ms) VALUES"
        " ('2026-12-03', 'get_job', 'claude-code', 'r', 10, 8, 0, 1, 1, 1, 1)"
    )
    c.commit()
    calls, failed, _ = S.usage_log(c)
    assert calls["2026-12-03"] == Counter({S.OWN: 10})
    assert failed["2026-12-03"] == Counter({S.OWN: 2})


def test_split_prefers_langsmith_and_divides_mcp_by_the_log():
    ls = {"2026-12-01": Counter({"mcp": 10, S.POLL: 1})}
    calls = {
        "2026-12-01": Counter({S.OWN: 6, S.ROBOT: 3, S.VISITORS: 1}),
        "2026-12-02": Counter({S.OWN: 4}),
    }
    runs = {"2026-12-01": Counter({S.POLL: 5}), "2026-12-02": Counter({S.POLL: 1})}
    table, source = S.split(ls, calls, runs)
    assert table["2026-12-01"] == Counter({S.OWN: 6, S.ROBOT: 3, S.VISITORS: 1, S.POLL: 1})
    assert source["2026-12-01"] == "LangSmith"
    assert table["2026-12-02"] == Counter({S.OWN: 4, S.POLL: 1})
    assert source["2026-12-02"] == "server's own log"


def test_divided_parts_add_up():
    parts = S._divide(10, Counter({S.OWN: 1, S.ROBOT: 1, S.VISITORS: 1}))
    assert sum(parts.values()) == 10
    assert S._divide(5, Counter()) == Counter({S.VISITORS: 5})


def test_january_counts_a_tenth_of_visitors_and_every_failure():
    days = S.DAYS
    table = {d: Counter({S.POLL: 2}) for d in days}
    source = {d: "LangSmith" for d in days}
    calls = {d: Counter({S.VISITORS: 100, S.OWN: 50}) for d in days}
    failed = {d: Counter({S.VISITORS: 10}) for d in days}
    j = S.january(table, source, calls, failed)
    assert j["extraction runs"] == 2
    assert j["server, our agents marked"] == 2 + 90 * 0.1 + 10
    assert j["server, our agents not marked"] == j["server, our agents marked"] + 5


def test_report_runs_end_to_end(tmp_path, monkeypatch, capsys):
    p, c = _db(tmp_path)
    _call(c, 4, "claude-code")
    c.commit()
    c.close()
    monkeypatch.setenv("LANGSMITH_API_KEY", "k")
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    import langsmith

    monkeypatch.setattr(langsmith, "Client", lambda: FakeClient({LIVE: [("poll", _t(1))]}))
    assert S.main([]) == 0
    out = capsys.readouterr().out
    assert "== Total, 1–9 Dec ==" in out
    assert "8 of 9 days are from the server's own log" in out
    assert "January under today's rules" in out
    # it opened the database read-only
    with sqlite3.connect(p) as again:
        assert again.execute("SELECT count(*) FROM mcp_call").fetchone()[0] == 1


def test_a_day_with_only_eval_traces_comes_from_the_servers_log_plus_the_evals():
    """Review of PR #972: eval traces outlive the live ones, so a day LangSmith returns
    only evals for must not read as a LangSmith day with no calls or collections."""
    ls = {"2026-12-03": Counter({S.OTHER_PROJECTS: 40})}
    calls = {"2026-12-03": Counter({S.VISITORS: 50})}
    runs = {"2026-12-03": Counter({S.POLL: 1})}
    table, source = S.split(ls, calls, runs)
    assert table["2026-12-03"] == Counter({S.VISITORS: 50, S.POLL: 1, S.OTHER_PROJECTS: 40})
    assert source["2026-12-03"] != "LangSmith"


class _BreaksPartway(FakeClient):
    """Yields the project's runs newest first, then fails as a timed-out page would."""

    def list_runs(self, project_id, is_root, start_time, filter, select):
        yield from super().list_runs(project_id, is_root, start_time, filter, select)
        raise ConnectionError("read timed out")


def test_a_project_that_breaks_off_partway_counts_nothing():
    """Review of PR #972: a read that fails after some pages must not leave a part-day
    labelled LangSmith; every day comes from the server's log instead."""
    client = _BreaksPartway({LIVE: [("mcp.get_job", _t(9))] * 3 + [("mcp.get_job", _t(8))] * 2})
    ls, projects, problems = S.langsmith_counts(client)
    assert ls == {}
    assert LIVE not in projects
    assert problems == [f"project {LIVE!r} could not be read: ConnectionError: read timed out"]
    calls = {d: Counter({S.VISITORS: 100}) for d in S.DAYS}
    table, source = S.split(ls, calls, {})
    for d in S.DAYS:
        assert source[d] == "server's own log"
        assert table[d] == Counter({S.VISITORS: 100})
