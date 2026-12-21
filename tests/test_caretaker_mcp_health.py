"""Tests for daily MCP health checks and ticket filing in caretaker (HIR-1271)."""

from datetime import datetime, timezone
from pathlib import Path

from app import caretaker as ct
from app import caretaker_run as cr
from app import db, mcp_usage
from app import mcp_telemetry as tel


def _summary(crashed: int = 0) -> tel.Summary:
    return tel.Summary(
        calls=100,
        connections=50,
        empty=0,
        refused=0,
        crashed=crashed,
        robot_calls=10,
        robot_connections=2,
        reasons=[],
    )


def _tool(tool: str, calls: int, refused_pct: float = 0.0) -> tel.ToolRow:
    return tel.ToolRow(
        tool=tool,
        calls=calls,
        avg_ms=20.0,
        p50_ms=15.0,
        p95_ms=40.0,
        empty_pct=0.0,
        refused_pct=refused_pct,
        crashed_pct=0.0,
    )


def test_judge_mcp_health_clean_returns_empty():
    bench = tel.Benchmark(
        releases=["r1"],
        tools={"search_jobs": {"r1": tel.BenchCell(p50_ms=45.0, result_count=100, calls=2)}},
    )
    ba = tel.BeforeAfter(before="r0", after="r1", tools=[])
    assert ct.judge_mcp_health(_summary(0), [_tool("search_jobs", 50, 1.0)], bench, ba) == []


def test_judge_mcp_health_crashes_and_refusal_spikes_are_urgent():
    tools = [
        _tool("related_skills", 10, 100.0),  # hits threshold -> urgent
        _tool("rising_skills", 5, 80.0),  # under MIN_CALLS -> ignored
        _tool("(unknown tool)", 20, 100.0),  # unknown tool -> ignored
    ]
    findings = ct.judge_mcp_health(_summary(crashed=2), tools, None, None)
    assert [(f.subject, f.finding) for f in findings] == [
        ("mcp", "mcp_crash"),
        ("mcp:related_skills", "mcp_refusal_spike"),
    ]
    urgent = ct.urgent(findings, [])
    assert len(urgent) == 2
    assert any("2 runtime crashes" in u for u in urgent)
    assert any("related_skills refused 100.0%" in u for u in urgent)


def test_judge_mcp_health_regressions_and_benchmark_issues_are_ticketable():
    side_b = tel.Side(60, 50.0, 100.0, 0.0, 0.0, 0.0)
    side_a = tel.Side(60, 90.0, 200.0, 5.0, 0.0, 0.0)
    ba = tel.BeforeAfter(
        before="r1",
        after="r2",
        tools=[tel.Compare("search_jobs", side_b, side_a, True, ["p95", "empty"], [])],
    )
    bench = tel.Benchmark(
        releases=["r1", "r2"],
        tools={
            "skill_demand": {
                "r1": tel.BenchCell(p50_ms=100.0, result_count=190, calls=2),
                "r2": tel.BenchCell(p50_ms=1850.0, result_count=188, calls=2, changed=True),
            },
        },
    )
    findings = ct.judge_mcp_health(_summary(0), [], bench, ba)
    assert [(f.subject, f.finding, f.action) for f in findings] == [
        ("mcp:search_jobs", "mcp_regression", "report"),
        ("mcp:skill_demand", "mcp_bench_changed", "report"),
        ("mcp:skill_demand", "mcp_bench_slow", "report"),
    ]
    assert all(f.finding in ct.MCP_TICKET_FINDINGS for f in findings)
    assert ct.urgent(findings, []) == []


def test_morning_and_mcp_ticket_file_and_dedupe_over_quiet_days(tmp_path: Path):
    db_path = tmp_path / "test.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    now = datetime(2026, 12, 21, 8, 0, 0, tzinfo=timezone.utc)
    # 1) A crash in the last 24h -> urgent.
    mcp_usage.record(
        db_path,
        mcp_usage.Call(
            "2026-12-21T07:00:00Z",
            "search_jobs",
            "UnexpectedToolError",
            50.0,
            10.0,
            "claude",
            outcome="runtime_error",
            error_code="crash",
            release="r2",
        ),
    )
    # 2) Slow robot benchmark call (> 500 ms) -> mcp_ticket.
    mcp_usage.record(
        db_path,
        mcp_usage.Call(
            "2026-12-21T07:10:00Z",
            "skill_demand",
            None,
            1900.0,
            1800.0,
            "other",
            outcome="success",
            result_count=190,
            client_name=mcp_usage.ROBOT,
            release="r2",
        ),
    )
    found = cr.morning(conn, "2026-12-21", {"feeds": []}, set(), search=None, now=now)
    assert {"mcp_crash", "mcp_bench_slow"} <= {f.finding for f in found}
    assert any("runtime crash" in u for u in cr.urgent_now(conn, "2026-12-21"))

    posted: list[tuple[str, str]] = []

    def fake_post(title: str, body: str) -> str:
        posted.append((title, body))
        return "HIR-9999"

    # Dry run does not block the real ticket.
    assert cr.mcp_ticket(conn, "2026-12-21", post=None, log=lambda _: None, dry_run=True)
    title = cr.mcp_ticket(conn, "2026-12-21", post=fake_post, log=lambda _: None)
    assert title == "Caretaker: MCP health issues for 2026-12-21"
    assert len(posted) == 1 and "skill_demand" in posted[0][1]

    # Running again the same day or the next day (within FIX_QUIET_DAYS) does not re-file.
    assert cr.mcp_ticket(conn, "2026-12-21", post=fake_post, log=lambda _: None) is None
    cr.morning(
        conn,
        "2026-12-22",
        {"feeds": []},
        set(),
        search=None,
        now=datetime(2026, 12, 22, 8, 0, 0, tzinfo=timezone.utc),
    )
    assert cr.mcp_ticket(conn, "2026-12-22", post=fake_post, log=lambda _: None) is None
    assert len(posted) == 1
