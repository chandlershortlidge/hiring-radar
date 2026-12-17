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
