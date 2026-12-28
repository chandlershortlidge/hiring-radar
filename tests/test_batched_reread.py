"""Tests for Rule 3 — Batched live re-reads (HIR-1289)."""

from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app import __main__ as cli
from app import reread_cost

ROOT = Path(__file__).resolve().parent.parent


def _fake_poll_env(monkeypatch, stale_count=5):
    calls = {"read_new": 0, "extract": 0}
    monkeypatch.setattr(cli, "require_anthropic_key", lambda: None)
    monkeypatch.setattr(cli, "load_feeds", lambda: [])
    monkeypatch.setattr(cli, "select_region", lambda feeds, r: feeds)
    monkeypatch.setattr(cli, "select_feeds", lambda feeds, only: feeds)
    monkeypatch.setattr(cli, "open_db", lambda: object())
    monkeypatch.setattr(cli, "poll_feeds", lambda conn, feeds: SimpleNamespace(line=lambda: "ok"))
    monkeypatch.setattr(cli, "print_held", lambda conn: None)
    monkeypatch.setattr(cli, "fill_full_texts", lambda conn: None)
    monkeypatch.setattr(cli, "current_version", lambda: "v-test")
    monkeypatch.setattr(
        cli, "read_new_jobs", lambda conn: calls.__setitem__("read_new", calls["read_new"] + 1)
    )
    monkeypatch.setattr(
        cli,
        "run_extraction",
        lambda *a, **k: calls.__setitem__("extract", calls["extract"] + 1),
    )
    import app.pipeline as pipeline

    monkeypatch.setattr(pipeline, "pending_count", lambda *a, **k: stale_count)
    return calls


def test_poll_first_reads_only_skips_rereads(monkeypatch, capsys):
    calls = _fake_poll_env(monkeypatch, stale_count=42)
    args = Namespace(
        no_extract=False,
        region="europe",
        only=[],
        launch=None,
        first_reads_only=True,
    )
    cli.cmd_poll(args)
    assert calls["read_new"] == 1
    assert calls["extract"] == 0
    assert "deferred to batched re-read" in capsys.readouterr().out


def test_extract_stale_only_skips_without_key_when_none_waiting(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(cli, "open_db", lambda: object())
    monkeypatch.setattr(cli, "print_held", lambda conn: None)
    monkeypatch.setattr(cli, "current_version", lambda: "v-test")
    monkeypatch.setattr(cli, "require_anthropic_key", lambda: pytest.fail("should not need key"))
    monkeypatch.setattr(cli, "run_extraction", lambda *a, **k: called.append(True))

    import app.pipeline as pipeline

    monkeypatch.setattr(pipeline, "pending_jobs", lambda *a, **k: [])

    cli.cmd_extract(Namespace(limit=None, stale_only=True, cap=10.0))
    assert called == []
    assert "re-reads: none waiting" in capsys.readouterr().out


def _cost(eur_total: float, jobs: int = 100) -> reread_cost.RereadCost:
    return reread_cost.RereadCost(
        jobs=jobs,
        tokens=reread_cost.Tokens(input=1000, output=100),
        readings=25,
        found=25,
        model="claude-haiku-5-5",
        eur_per_reading=eur_total / jobs if jobs else 0.0,
        eur_total=eur_total,
    )


def test_extract_cap_refuses_when_over_budget(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(cli, "open_db", lambda: object())
    monkeypatch.setattr(cli, "print_held", lambda conn: None)
    monkeypatch.setattr(cli, "current_version", lambda: "v-test")
    monkeypatch.setattr(cli, "run_extraction", lambda *a, **k: called.append(True))
    monkeypatch.setattr(reread_cost, "cost_of_reading", lambda conn, n: _cost(12.50, n))

    import app.pipeline as pipeline

    monkeypatch.setattr(pipeline, "pending_jobs", lambda *a, **k: [{"id": i} for i in range(100)])

    with pytest.raises(SystemExit) as exc:
        cli.cmd_extract(Namespace(limit=None, stale_only=True, cap=10.0))
    assert exc.value.code == 2
    assert called == []
    assert "REFUSED" in capsys.readouterr().out


def test_extract_cap_runs_when_under_budget(monkeypatch):
    called = []
    priced = []
    monkeypatch.setattr(cli, "open_db", lambda: object())
    monkeypatch.setattr(cli, "print_held", lambda conn: None)
    monkeypatch.setattr(cli, "current_version", lambda: "v-test")
    monkeypatch.setattr(cli, "run_extraction", lambda *a, **k: called.append(k.get("job_ids")))
    monkeypatch.setattr(
        reread_cost, "cost_of_reading", lambda conn, n: priced.append(n) or _cost(4.25, n)
    )
    monkeypatch.setattr(
        reread_cost,
        "reread_cost",
        lambda conn: pytest.fail("must not price all live jobs when --stale-only is set"),
    )

    import app.pipeline as pipeline

    monkeypatch.setattr(pipeline, "pending_jobs", lambda *a, **k: [{"id": 7}, {"id": 19}])

    cli.cmd_extract(Namespace(limit=None, stale_only=True, cap=10.0))
    assert priced == [2]
    assert called == [[7, 19]]


def test_poll_systemd_units_pass_first_reads_only():
    for name in ("hiring-radar-poll.service", "hiring-radar-poll-us.service"):
        text = (ROOT / "deploy" / name).read_text(encoding="utf-8")
        assert "--first-reads-only" in text


def test_reread_systemd_units_are_configured_safely():
    svc = (ROOT / "deploy" / "hiring-radar-reread.service").read_text(encoding="utf-8")
    timer = (ROOT / "deploy" / "hiring-radar-reread.timer").read_text(encoding="utf-8")
    assert "Type=oneshot" in svc
    assert "Nice=10" in svc
    assert "User=hiring-radar" in svc
    assert "ExecCondition=" in svc
    for u in ("hiring-radar-poll", "hiring-radar-poll-us", "hiring-radar-caretaker"):
        assert u in svc
    assert "extract --stale-only --cap 10" in svc
    assert "OnCalendar=Sun *-*-* 03:00:00 Europe/Berlin" in timer
    assert "Persistent=true" in timer


def test_batched_reread_workflow_is_manual_and_defaults_to_dry_run():
    raw = (ROOT / ".github" / "workflows" / "batched-reread.yml").read_text()
    wf = yaml.safe_load(raw)
    triggers = wf[True]
    assert set(triggers) == {"workflow_dispatch"}
    assert "schedule" not in triggers
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] is True
    assert inputs["cap_eur"]["default"] == "10"
    # Both dry-run and apply must cd into /opt/hiring-radar/app before `python -m app`.
    run_cmd = wf["jobs"]["reread"]["steps"][-1]["run"]
    assert run_cmd.count("cd /opt/hiring-radar/app") == 2
    # Apply must reset HOME from /root to hiring-radar's home before `sudo -E` (HIR-1334).
    assert "HOME=\\$(getent passwd hiring-radar | cut -d: -f6)" in run_cmd
    assert run_cmd.index("HOME=\\$(getent passwd hiring-radar") < run_cmd.index(
        "sudo -E -u hiring-radar"
    )
