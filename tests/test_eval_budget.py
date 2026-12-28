"""Tests for scripts/eval_budget.py (HIR-1289, Rule 1)."""

import sys
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import eval_budget as eb  # noqa: E402


def test_constants_match_rule_1_limits():
    assert eb.DAILY_CAP_EUR == 25.0
    assert eb.DAILY_MAX_RUNS == 40
    assert eb.ESTIMATED_RUN_EUR == 0.50
    assert eb.QUEUED_LABEL == "eval-queued"


def test_check_budget_allows_under_both_caps():
    status = eb.check_budget(runs_today=3, spend_today_eur=1.25)
    assert status["allowed"] is True
    assert status["runs_today"] == 3
    assert status["spend_today_eur"] == 1.25
    assert status["remaining_runs"] == 37
    assert status["remaining_eur"] == 23.75
    assert "remaining" in status["reason"]


def test_check_budget_blocks_at_run_cap():
    status = eb.check_budget(runs_today=40, spend_today_eur=2.00)
    assert status["allowed"] is False
    assert status["remaining_runs"] == 0
    assert "40/40" in status["reason"]


def test_check_budget_blocks_at_eur_cap():
    status = eb.check_budget(runs_today=4, spend_today_eur=25.00)
    assert status["allowed"] is False
    assert status["remaining_eur"] == 0.0
    assert "€25.00" in status["reason"]


def test_count_run_units_zero_one_and_two():
    assert eb.count_run_units([]) == 0
    assert (
        eb.count_run_units(
            [
                {
                    "steps": [
                        {"name": eb.RUN_STEP_NAME, "status": "completed", "conclusion": "skipped"}
                    ]
                }
            ]
        )
        == 0
    )
    assert (
        eb.count_run_units(
            [
                {
                    "steps": [
                        {"name": eb.RUN_STEP_NAME, "status": "completed", "conclusion": "success"}
                    ]
                }
            ]
        )
        == 1
    )
    assert (
        eb.count_run_units(
            [
                {
                    "steps": [
                        {"name": eb.RUN_STEP_NAME, "status": "completed", "conclusion": "success"},
                        {
                            "name": eb.CONFIRM_STEP_NAME,
                            "status": "completed",
                            "conclusion": "failure",
                        },
                    ]
                }
            ]
        )
        == 2
    )
    # In-progress first run counts too.
    assert (
        eb.count_run_units(
            [{"steps": [{"name": eb.RUN_STEP_NAME, "status": "in_progress", "conclusion": None}]}]
        )
        == 1
    )


def test_parse_cost_from_comment():
    single = "<!-- eval-run -->\nverdict\n_Run by workflow: `20261224T100000Z_dev_x`, cost €0.42._"
    both = "<!-- eval-run -->\nverdict\n_Run twice: `20261224T100000Z_dev_x` and `20261224T110000Z_dev_x`, cost €0.84 for both._"
    unknown = "<!-- eval-run -->\n_Run by workflow: `20261224T100000Z_dev_x`, cost unknown._"
    assert eb.parse_cost_from_comment(single) == 0.42
    assert eb.parse_cost_from_comment(both) == 0.84
    assert eb.parse_cost_from_comment(unknown) is None
    assert eb.parse_cost_from_comment("cost €1.23 without marker") is None


def test_usage_for_runs_uses_actual_comment_cost_and_falls_back_to_estimate():
    today = "2026-12-24"
    runs = [
        {"id": 1, "created_at": "2026-12-24T01:00:00Z", "pull_requests": [{"number": 10}]},
        {"id": 2, "created_at": "2026-12-24T02:00:00Z", "pull_requests": [{"number": 11}]},
        {"id": 3, "created_at": "2026-12-24T03:00:00Z", "pull_requests": [{"number": 12}]},
        {"id": 4, "created_at": "2026-12-23T23:59:00Z", "pull_requests": [{"number": 13}]},
    ]
    jobs = {
        1: [{"steps": [{"name": eb.RUN_STEP_NAME, "conclusion": "success"}]}],
        2: [
            {
                "steps": [
                    {"name": eb.RUN_STEP_NAME, "conclusion": "success"},
                    {"name": eb.CONFIRM_STEP_NAME, "conclusion": "success"},
                ]
            }
        ],
        3: [{"steps": [{"name": eb.RUN_STEP_NAME, "conclusion": "skipped"}]}],
    }
    comments = {
        10: [
            {
                "id": 100,
                "body": "<!-- eval-run -->\n`20261224T010500Z_dev_a`, cost €0.40.",
            }
        ],
        11: [],
    }
    count, spend = eb.usage_for_runs(
        runs,
        today,
        lambda rid: jobs[rid],
        lambda pr_num: comments.get(pr_num, []),
    )
    assert count == 3  # 1 + 2 (confirm) + 0 (skipped)
    assert spend == 1.40  # 0.40 actual + 2 * 0.50 estimated


def test_usage_for_runs_does_not_double_count_same_comment():
    today = "2026-12-24"
    runs = [
        {"id": 1, "created_at": "2026-12-24T01:00:00Z", "pull_requests": [{"number": 10}]},
        {"id": 2, "created_at": "2026-12-24T05:00:00Z", "pull_requests": [{"number": 10}]},
    ]
    jobs = {
        1: [{"steps": [{"name": eb.RUN_STEP_NAME, "conclusion": "success"}]}],
        2: [{"steps": [{"name": eb.RUN_STEP_NAME, "conclusion": "success"}]}],
    }
    comments = {
        10: [
            {
                "id": 101,
                "body": "<!-- eval-run -->\n`20261224T010500Z_dev_a`, cost €0.35.",
            }
        ]
    }
    count, spend = eb.usage_for_runs(runs, today, lambda rid: jobs[rid], lambda pr: comments[pr])
    assert count == 2
    assert spend == 0.85  # 0.35 actual + 0.50 estimated for second run


def test_cmd_check_writes_stdout_and_output_file(tmp_path, monkeypatch, capsys):
    out_file = tmp_path / "budget.txt"
    monkeypatch.setattr(eb, "_fetch_today_runs", lambda repo, today: [])
    rc = eb.cmd_check(Namespace(repo="o/r", today="2026-12-24", output=str(out_file)))
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "allowed=true" in stdout
    assert "runs_today=0" in stdout
    assert "spend_today_eur=0.00" in stdout
    assert out_file.read_text(encoding="utf-8") == stdout


def test_cmd_drain_handles_zero_queued_prs(monkeypatch, capsys):
    monkeypatch.setattr(eb, "_list_queued_prs", lambda repo: [])
    rc = eb.cmd_drain(Namespace(repo="o/r", today="2026-12-24", dry_run=False))
    assert rc == 0
    assert "No open PRs" in capsys.readouterr().out


def test_cmd_drain_dispatches_oldest_first_within_budget(monkeypatch, capsys):
    queued = [
        {"number": 101, "created_at": "2026-12-23T01:00:00Z"},
        {"number": 102, "created_at": "2026-12-23T02:00:00Z"},
        {"number": 103, "created_at": "2026-12-23T03:00:00Z"},
    ]
    removed, dispatched = [], []
    monkeypatch.setattr(eb, "_list_queued_prs", lambda repo: queued)
    monkeypatch.setattr(eb, "_fetch_today_runs", lambda repo, today: [])
    # Start at 38 runs / €24.00 used -> 2 runs / €1.00 left, enough for exactly 1 worst-case PR.
    monkeypatch.setattr(eb, "usage_for_runs", lambda *a, **k: (38, 24.00))
    monkeypatch.setattr(eb, "_remove_queued_label", lambda repo, pr: removed.append(pr))
    monkeypatch.setattr(eb, "_dispatch_eval", lambda repo, pr: dispatched.append(pr))

    rc = eb.cmd_drain(Namespace(repo="o/r", today="2026-12-24", dry_run=False))
    assert rc == 0
    assert removed == [101]
    assert dispatched == [101]
    assert "Drained 1/3" in capsys.readouterr().out


def test_format_queued_comment_is_idempotent_and_names_cap():
    status = eb.check_budget(40, 25.0)
    text = eb.format_queued_comment(status)
    assert text.startswith(eb.QUEUED_COMMENT_MARK)
    assert "00:05 UTC" in text
    assert eb.QUEUED_LABEL in text
    assert "€25.00/day" in text and "40 runs/day" in text


def test_check_budget_blocks_when_remaining_eur_below_estimated_run_cost():
    status = eb.check_budget(runs_today=0, spend_today_eur=24.99)
    assert status["allowed"] is False
    assert "€0.01" in status["reason"]
    assert "€0.50" in status["reason"]


def test_cmd_drain_dispatches_before_removing_label_and_keeps_label_on_error(monkeypatch):
    events = []
    queued = [{"number": 101, "created_at": "2026-12-23T01:00:00Z"}]
    monkeypatch.setattr(eb, "_list_queued_prs", lambda repo: queued)
    monkeypatch.setattr(eb, "_fetch_today_runs", lambda repo, today: [])
    monkeypatch.setattr(eb, "usage_for_runs", lambda *a, **k: (0, 0.0))

    def fake_dispatch(repo, pr):
        events.append(("dispatch", pr))

    def fake_remove(repo, pr):
        events.append(("remove", pr))

    monkeypatch.setattr(eb, "_dispatch_eval", fake_dispatch)
    monkeypatch.setattr(eb, "_remove_queued_label", fake_remove)
    assert eb.cmd_drain(Namespace(repo="o/r", today="2026-12-24", dry_run=False)) == 0
    assert events == [("dispatch", 101), ("remove", 101)]

    # When dispatch fails, eval-queued label must NOT be removed.
    events.clear()

    def failing_dispatch(repo, pr):
        events.append(("dispatch-fail", pr))
        raise RuntimeError("boom")

    monkeypatch.setattr(eb, "_dispatch_eval", failing_dispatch)
    assert eb.cmd_drain(Namespace(repo="o/r", today="2026-12-24", dry_run=False)) == 0
    assert events == [("dispatch-fail", 101)]


def test_format_outputs_sanitizes_newlines():
    out = eb.format_outputs(
        {
            "allowed": True,
            "runs_today": 1,
            "spend_today_eur": 0.5,
            "remaining_runs": 9,
            "remaining_eur": 4.5,
            "reason": "ok\ninjected=evil\rline",
        }
    )
    lines = out.splitlines()
    assert len(lines) == 6
    assert lines[-1] == "reason=ok injected=evil line"


def test_usage_for_runs_reserves_two_runs_for_in_flight_and_excludes_self():
    today = "2026-12-24"
    runs = [
        {"id": 10, "created_at": "2026-12-24T01:00:00Z", "status": "queued"},
        {"id": 11, "created_at": "2026-12-24T02:00:00Z", "status": "in_progress"},
        {
            "id": 12,
            "created_at": "2026-12-24T02:05:00Z",
            "status": "in_progress",
            "event": "schedule",
        },
        {"id": 99, "created_at": "2026-12-24T03:00:00Z", "status": "in_progress"},
    ]
    count, spend = eb.usage_for_runs(
        runs,
        today,
        lambda rid: [],
        lambda pr: [],
        exclude_run_id=99,
    )
    assert count == 4  # 2 + 2; schedule run 12 and self run 99 excluded
    assert spend == 2.00


def test_cmd_drain_stops_when_less_than_two_runs_remain(monkeypatch):
    queued = [{"number": 201, "created_at": "2026-12-23T01:00:00Z"}]
    dispatched = []
    monkeypatch.setattr(eb, "_list_queued_prs", lambda repo: queued)
    monkeypatch.setattr(eb, "_fetch_today_runs", lambda repo, today: [])
    monkeypatch.setattr(eb, "usage_for_runs", lambda *a, **k: (39, 24.50))
    monkeypatch.setattr(eb, "_dispatch_eval", lambda repo, pr: dispatched.append(pr))
    monkeypatch.setattr(eb, "_remove_queued_label", lambda repo, pr: None)
    assert eb.cmd_drain(Namespace(repo="o/r", today="2026-12-24", dry_run=False)) == 0
    assert dispatched == []


def test_cmd_check_blocks_without_two_run_reserve(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(eb, "_fetch_today_runs", lambda repo, today: [])
    # 39 runs / €24.50 used -> only 1 run / €0.50 left, not enough for worst-case confirmation.
    monkeypatch.setattr(eb, "usage_for_runs", lambda *a, **k: (39, 24.50))
    rc = eb.cmd_check(Namespace(repo="o/r", today="2026-12-24", output=None))
    assert rc == 0
    out = capsys.readouterr().out
    assert "allowed=false" in out
    assert "reserve" in out

    # 38 runs / €24.50 used -> 2 runs left, but only €0.50 EUR left (< €1.00 reserve).
    monkeypatch.setattr(eb, "usage_for_runs", lambda *a, **k: (38, 24.50))
    rc = eb.cmd_check(Namespace(repo="o/r", today="2026-12-24", output=None))
    assert rc == 0
    out = capsys.readouterr().out
    assert "allowed=false" in out
    assert "€1.00" in out
