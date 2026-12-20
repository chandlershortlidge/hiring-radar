"""When the lead agent is woken between its hourly starts (HIR-1015)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from lead_wake import decide, main  # noqa: E402

NOW = "2026-12-17T14:00:00Z"
FINISHED = {"body": "**Lead agent log**\n\nStatus: finished", "updatedAt": "2026-12-17T13:00:00Z"}
WORKING = {"body": "**Lead agent log**\n\nStatus: working", "updatedAt": "2026-12-17T13:50:00Z"}


def ticket(n, updated, labels=()):
    return {
        "identifier": f"HIR-{n}",
        "updatedAt": updated,
        "createdAt": updated,
        "labels": list(labels),
    }


def test_new_ticket_and_no_run_wakes_it():
    out = decide([FINISHED], [ticket(5, "2026-12-17T13:30:00Z", ["feeds"])], NOW, 90)
    assert out["fire"] and out["tickets"] == ["HIR-5"]


def test_a_live_run_is_never_woken_again():
    out = decide([WORKING], [ticket(5, "2026-12-17T13:55:00Z")], NOW, 90)
    assert not out["fire"]
    assert "working" in out["line"]


def test_a_run_whose_log_went_quiet_long_ago_counts_as_dead():
    stale = {**WORKING, "updatedAt": "2026-12-17T10:00:00Z"}
    assert decide([stale], [ticket(5, "2026-12-17T13:00:00Z")], NOW, 90)["fire"]


def test_tickets_seen_by_the_last_run_do_not_wake_it():
    out = decide([FINISHED], [ticket(5, "2026-12-17T12:00:00Z")], NOW, 90)
    assert not out["fire"]


@pytest.mark.parametrize("label", ["attended", "hands-on", "parked", "not-ready", "Attended"])
def test_tickets_agents_may_not_run_never_wake_it(label):
    assert not decide([FINISHED], [ticket(5, "2026-12-17T13:30:00Z", [label])], NOW, 90)["fire"]


def test_tickets_are_named_in_number_order():
    todo = [ticket(12, "2026-12-17T13:30:00Z"), ticket(9, "2026-12-17T13:31:00Z")]
    assert decide([FINISHED], todo, NOW, 90)["tickets"] == ["HIR-9", "HIR-12"]


def test_missing_secret_fails_with_a_plain_message(monkeypatch, capsys):
    for name in ("LINEAR_API_KEY", "LEAD_AGENT_FIRE_URL", "LEAD_AGENT_FIRE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LINEAR_API_KEY", "x")
    assert main([]) == 1
    assert "LEAD_AGENT_FIRE_URL, LEAD_AGENT_FIRE_TOKEN" in capsys.readouterr().out


def test_the_log_is_read_from_its_newest_end(monkeypatch):
    """HIR-1095: `last: 20` read the oldest twenty comments, so a working run was never
    seen. The query asks for the most recently updated, and with more than 20 comments
    the working one among the newest stops the wake-up."""
    from lead_wake import LOG_QUERY, read_log

    assert "first: 20" in LOG_QUERY and "orderBy: updatedAt" in LOG_QUERY
    assert "last:" not in LOG_QUERY
    old = [
        {
            "body": "**Lead agent log**\n\nStatus: finished",
            "updatedAt": f"2026-11-{d:02d}T10:00:00Z",
        }
        for d in range(1, 26)
    ]
    newest_first = [WORKING] + old[:19]

    def fake(key, query, **variables):
        return {
            "issue": {"comments": {"nodes": newest_first if "first: 20" in query else old[:20]}}
        }

    log = read_log("key", linear=fake)
    assert len(old) + 1 > 20 and WORKING in log
    out = decide(log, [ticket(5, "2026-12-17T13:55:00Z")], NOW, 90)
    assert not out["fire"]
    assert "Another lead agent run is working" in out["line"]


PAUSE = {"title": "AGENTS PAUSED", "state": {"type": "unstarted"}}


@pytest.mark.parametrize("when", ["2026-12-17T13:55:00Z", "2026-12-17T10:05:00Z"])
def test_nothing_is_woken_while_agents_are_paused(when):
    """HIR-1095: during a pause every changed ticket woke a session that only found the
    pause and stopped."""
    out = decide([FINISHED], [ticket(5, when)], NOW, 90, [PAUSE])
    assert not out["fire"] and out["tickets"] == []
    assert "Agents are paused" in out["line"]


@pytest.mark.parametrize("state", ["completed", "canceled"])
def test_a_closed_pause_ticket_does_not_stop_the_wake_up(state):
    closed = {**PAUSE, "state": {"type": state}}
    assert decide([FINISHED], [ticket(5, "2026-12-17T13:30:00Z")], NOW, 90, [closed])["fire"]


def test_main_reads_the_pause_and_does_not_fire(monkeypatch, capsys):
    import lead_wake

    monkeypatch.setenv("LINEAR_API_KEY", "x")
    monkeypatch.setenv("LEAD_AGENT_FIRE_URL", "u")
    monkeypatch.setenv("LEAD_AGENT_FIRE_TOKEN", "t")
    monkeypatch.setattr(lead_wake, "read_log", lambda key: [FINISHED])
    monkeypatch.setattr(lead_wake, "read_todo", lambda key: [ticket(5, "2099-01-01T00:00:00Z")])
    monkeypatch.setattr(lead_wake.Linear, "open_issues", lambda self, title: [PAUSE])
    monkeypatch.setattr(lead_wake, "fire", lambda *a: pytest.fail("woken during a pause"))
    # Not the quiet hours, whatever the real clock says (HIR-1149).
    monkeypatch.setattr(lead_wake, "pace", lambda now, config: {"workers": 3, "quiet": None})
    assert main([]) == 0
    assert "Agents are paused" in capsys.readouterr().out


def test_main_wakes_nothing_in_the_quiet_hours(monkeypatch, capsys):
    """HIR-1149: before the plan resets, no wake-up between 23:00 and 07:00 Berlin."""
    import lead_wake

    monkeypatch.setenv("LINEAR_API_KEY", "x")
    monkeypatch.setenv("LEAD_AGENT_FIRE_URL", "u")
    monkeypatch.setenv("LEAD_AGENT_FIRE_TOKEN", "t")
    monkeypatch.setattr(
        lead_wake, "pace", lambda now, config: {"workers": 3, "quiet": "Quiet hours"}
    )
    monkeypatch.setattr(
        lead_wake, "read_log", lambda key: pytest.fail("read Linear in the quiet hours")
    )
    monkeypatch.setattr(lead_wake, "fire", lambda *a: pytest.fail("woken in the quiet hours"))
    assert main([]) == 0
    assert "Quiet hours" in capsys.readouterr().out
