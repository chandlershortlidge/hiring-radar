"""New jobs are always read: the poll reads what it stored even when it crashes, and the
hourly catch-up reads what is left and fails loudly if a job stays unread (8 Dec: a US
poll crashed on "database is locked" and a day of postings showed "not read yet")."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import __main__ as cli
from app import db

DEPLOY = Path(__file__).parent.parent / "deploy"


def _conn(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    monkeypatch.setattr(cli, "open_db", lambda: conn)
    monkeypatch.setattr(cli, "require_anthropic_key", lambda: None)
    monkeypatch.setattr(cli, "current_version", lambda: "x2-test")
    return conn


def _job(conn, hours_ago, version=None):
    """One stored job, with every required column filled generically."""
    when = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cols = conn.execute("PRAGMA table_info(job)").fetchall()
    values = {}
    for c in cols:
        if c["pk"] or (not c["notnull"]) or c["dflt_value"] is not None:
            continue
        values[c["name"]] = when if "seen" in c["name"] else "x"
    values.update(first_seen=when, extracted_version=version)
    if "family" in {c["name"] for c in cols}:
        values["family"] = "ai-engineer"
    names = ", ".join(values)
    cur = conn.execute(
        f"INSERT INTO job ({names}) VALUES ({', '.join('?' * len(values))})", list(values.values())
    )
    conn.commit()
    return cur.lastrowid


def test_a_poll_that_crashes_while_storing_still_reads_what_it_stored(tmp_path, monkeypatch):
    _conn(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "select_feeds", lambda feeds, only: [])

    def crash(conn, feeds):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(cli, "poll_feeds", crash)
    calls = []
    monkeypatch.setattr(cli, "run_extraction", lambda conn, **kw: calls.append(kw))
    with pytest.raises(RuntimeError, match="database is locked"):
        cli.main(["poll"])
    assert len(calls) == 1 and calls[0]["first_reads_only"] is True


def test_catch_up_reads_new_jobs_only_and_is_quiet_when_nothing_waits(
    tmp_path, monkeypatch, capsys
):
    conn = _conn(tmp_path, monkeypatch)
    _job(conn, hours_ago=1)  # stored an hour ago, not read yet: no alarm
    _job(conn, hours_ago=48, version="x2-test")  # read
    calls = []
    monkeypatch.setattr(cli, "run_extraction", lambda conn, **kw: calls.append(kw))
    cli.main(["catch-up"])
    assert calls[0]["first_reads_only"] is True and calls[0]["wait_open_batches"] is False
    assert "no job has been waiting unread" in capsys.readouterr().out


def test_only_the_catch_up_skips_the_trace_of_an_empty_run(tmp_path, monkeypatch):
    """HIR-1112: the hourly catch-up asks for no trace when nothing waits; the daily poll's
    first read keeps the default and is traced as before."""
    _conn(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(cli, "run_extraction", lambda conn, **kw: calls.append(kw))
    cli.main(["catch-up"])
    assert calls[-1]["trace_idle"] is False
    cli.read_new_jobs(None)
    assert calls[-1]["trace_idle"] is True


def test_catch_up_fails_when_a_job_is_still_unread_after_six_hours(tmp_path, monkeypatch):
    conn = _conn(tmp_path, monkeypatch)
    old = _job(conn, hours_ago=cli.UNREAD_ALARM_HOURS + 1)
    monkeypatch.setattr(cli, "run_extraction", lambda conn, **kw: None)  # the read failed
    with pytest.raises(cli.JobsLeftUnread, match=str(old)):
        cli.main(["catch-up"])


def test_a_crashing_command_starts_error_reports_first(tmp_path, monkeypatch):
    _conn(tmp_path, monkeypatch)
    started = []
    from app import error_reports

    monkeypatch.setattr(error_reports, "start", lambda env=None: started.append(1) or True)
    monkeypatch.setattr(cli, "run_extraction", lambda conn, **kw: None)
    cli.main(["catch-up"])
    assert started == [1]


def test_the_catch_up_runs_hourly_and_never_during_a_poll():
    timer = (DEPLOY / "hiring-radar-catch-up.timer").read_text()
    service = (DEPLOY / "hiring-radar-catch-up.service").read_text()
    assert "OnCalendar=*-*-* *:30:00" in timer
    assert "python -m app catch-up" in service
    assert "ExecCondition=" in service
    assert "hiring-radar-poll hiring-radar-poll-us" in service


def test_the_test_alarm_command_crashes_on_purpose(monkeypatch):
    with pytest.raises(cli.TestAlarm, match="Nothing is wrong"):
        cli.main(["test-alarm"])
