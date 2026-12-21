"""Tests for automated VM disk/memory/OOM health checks in caretaker (HIR-1264)."""

from pathlib import Path

from app import caretaker as ct
from app import caretaker_run as cr
from app import db


def test_judge_server_health_healthy_returns_empty():
    health = ct.ServerHealth(
        disk_used_pct=52.3,
        disk_free_gb=9.4,
        mem_total_mb=2048.0,
        mem_avail_mb=920.0,
        oom_kills_24h=0,
    )
    assert ct.judge_server_health(health) == []
    assert ct.judge_server_health(None) == []


def test_judge_server_health_disk_threshold_is_urgent():
    health = ct.ServerHealth(disk_used_pct=84.2, disk_free_gb=1.6)
    findings = ct.judge_server_health(health)
    assert len(findings) == 1
    assert findings[0].finding == "disk_full"
    assert findings[0].subject == "server"
    assert "84%" in findings[0].detail
    assert "1.6 GB free" in findings[0].detail
    urgent = ct.urgent(findings, [])
    assert len(urgent) == 1
    assert "84%" in urgent[0]


def test_judge_server_health_memory_low_by_pct_or_mb():
    by_pct = ct.judge_server_health(
        ct.ServerHealth(mem_total_mb=2048.0, mem_avail_mb=250.0)  # 12.2% <= 15%
    )
    assert [f.finding for f in by_pct] == ["memory_low"]
    assert ct.urgent(by_pct, [])

    by_mb = ct.judge_server_health(
        ct.ServerHealth(mem_total_mb=800.0, mem_avail_mb=140.0)  # 17.5% but <= 150 MB
    )
    assert [f.finding for f in by_mb] == ["memory_low"]


def test_judge_server_health_oom_kill_is_urgent():
    one = ct.judge_server_health(ct.ServerHealth(oom_kills_24h=1))
    assert [f.finding for f in one] == ["oom_kill"]
    assert "1 process was" in one[0].detail
    assert ct.urgent(one, [])

    many = ct.judge_server_health(ct.ServerHealth(oom_kills_24h=3))
    assert "3 processes were" in many[0].detail


def test_read_server_health_parses_meminfo_and_handles_missing(tmp_path: Path):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(
        "MemTotal:        2048000 kB\nMemFree:          102400 kB\nMemAvailable:     512000 kB\n"
    )
    health = cr.read_server_health(
        disk_path=tmp_path,
        meminfo_path=meminfo,
        oom_reader=lambda: 2,
    )
    assert health.disk_used_pct is not None
    assert 0.0 <= health.disk_used_pct <= 100.0
    assert health.mem_total_mb == 2000.0
    assert health.mem_avail_mb == 500.0
    assert health.oom_kills_24h == 2

    missing = cr.read_server_health(
        disk_path=tmp_path / "nonexistent",
        meminfo_path=tmp_path / "nonexistent-meminfo",
        oom_reader=lambda: 0,
    )
    assert missing.disk_used_pct is None
    assert missing.mem_total_mb is None
    assert missing.oom_kills_24h == 0


def test_morning_logs_server_health_finding_and_triggers_urgent_now(tmp_path: Path):
    conn = db.connect(tmp_path / "test.db")
    db.migrate(conn)
    found = cr.morning(
        conn,
        "2026-12-21",
        {"feeds": []},
        set(),
        search=None,
        server_health=ct.ServerHealth(disk_used_pct=91.0, disk_free_gb=0.9, oom_kills_24h=1),
    )
    names = {f.finding for f in found}
    assert "disk_full" in names
    assert "oom_kill" in names
    urgent_items = cr.urgent_now(conn, "2026-12-21")
    assert any("91%" in item for item in urgent_items)
    assert any("OOM killer" in item for item in urgent_items)
