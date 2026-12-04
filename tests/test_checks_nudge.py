"""checks_nudge: pull requests whose checks never start get an empty commit, twice at
most per real commit, then go to Chandler (HIR-586). Tested with a fake PR list."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("checks_nudge", ROOT / "scripts" / "checks_nudge.py")
cn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cn)

NOW = "2026-12-04T06:00:00Z"
NUDGE = "Re-run checks: none started"


def pr(n, minutes_ago, check_runs=0, subjects=("HIR-1 step 1: a change",), labels=()):
    pushed = {15: "2026-12-04T05:45:00Z", 14: "2026-12-04T05:46:00Z", 30: "2026-12-04T05:30:00Z"}[
        minutes_ago
    ]
    return {
        "pr": n,
        "ticket": f"HIR-{n}",
        "labels": list(labels),
        "pushed_at": pushed,
        "check_runs": check_runs,
        "subjects": list(subjects),
    }


def numbers(answer, key):
    return [item["pr"] for item in answer[key]]


def test_no_checks_for_15_minutes_or_more_is_nudged():
    answer = cn.decide([pr(1, 15), pr(2, 30)], NOW)
    assert numbers(answer, "nudge") == [1, 2]
    assert answer["nudge"][0]["try"] == 1


def test_no_checks_for_under_15_minutes_is_left():
    answer = cn.decide([pr(1, 14)], NOW)
    assert numbers(answer, "nudge") == [] and numbers(answer, "leave") == [1]


def test_checks_queued_or_running_are_left_alone():
    answer = cn.decide([pr(1, 30, check_runs=3)], NOW)
    assert numbers(answer, "nudge") == [] and numbers(answer, "label") == []
    assert "started" in answer["leave"][0]["why"]


def test_second_nudge_is_allowed():
    answer = cn.decide([pr(1, 30, subjects=(NUDGE, "HIR-1 step 1: a change"))], NOW)
    assert numbers(answer, "nudge") == [1] and answer["nudge"][0]["try"] == 2


def test_a_third_time_gets_the_label_instead():
    answer = cn.decide([pr(1, 30, subjects=(NUDGE, NUDGE, "HIR-1 step 1: a change"))], NOW)
    assert numbers(answer, "nudge") == []
    assert numbers(answer, "label") == [1]
    assert "GitHub isn't starting its checks" in answer["label"][0]["line"]


def test_a_new_real_commit_resets_the_count():
    answer = cn.decide([pr(1, 30, subjects=("HIR-1 fix", NUDGE, NUDGE))], NOW)
    assert numbers(answer, "nudge") == [1] and answer["nudge"][0]["try"] == 1


def test_already_waiting_for_chandler_is_not_labelled_again():
    answer = cn.decide([pr(1, 30, subjects=(NUDGE, NUDGE), labels=("needs-chandler",))], NOW)
    assert numbers(answer, "label") == [] and numbers(answer, "leave") == [1]


def test_main_refuses_a_state_without_now(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"prs": [pr(1, 30)]}))
    with pytest.raises(SystemExit):
        cn.main([str(path)])


def test_main_prints_the_answer(tmp_path, capsys):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"now": NOW, "prs": [pr(1, 30), pr(2, 30, check_runs=1)]}))
    assert cn.main([str(path)]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert numbers(answer, "nudge") == [1] and numbers(answer, "leave") == [2]


def test_the_lead_agent_runs_the_check_every_run():
    text = " ".join((ROOT / ".claude" / "skills" / "lead-agent" / "SKILL.md").read_text().split())
    assert "scripts/checks_nudge.py" in text
    assert NUDGE in text
