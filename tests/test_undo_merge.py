"""undo_merge: the refusal on a migration and the undo PR's text (HIR-597).

The git and GitHub calls live in `main` and are checked by the drill, not here.
"""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("undo_merge", ROOT / "scripts" / "undo_merge.py")
um = importlib.util.module_from_spec(spec)
spec.loader.exec_module(um)

BACKUP = "gs://b/db/hiring-radar-2026-12-03T100000Z.db.gz"
TAG = {
    "merged": "2026-12-03T10:00:00+00:00", "change": "Faster charts", "ticket": "HIR-7",
    "pr": "#12 https://github.com/o/r/pull/12", "rules": "no", "migration": "no", "site": "up",
    "backup": BACKUP, "undo": "gh workflow run undo-merge.yml -f pr=12",
}
CODE = ["app/ingest.py"]


def test_a_code_only_merge_may_be_undone():
    assert um.refusal(TAG, CODE, allow_migrations=False) is None


def test_a_merge_with_a_migration_is_refused_and_the_refusal_names_the_backup():
    tag = {**TAG, "migration": "yes (app/migrations/014_add_column.sql)"}
    why = um.refusal(tag, CODE, allow_migrations=False)
    assert why and "database layout" in why
    assert "014_add_column.sql" in why
    assert BACKUP in why
    assert "allow_migrations=true" in why


def test_the_flag_lets_a_migration_merge_be_undone():
    tag = {**TAG, "migration": "yes (app/migrations/014_add_column.sql)"}
    assert um.refusal(tag, CODE, allow_migrations=True) is None


def test_without_a_tag_the_migration_flag_comes_from_the_file_list():
    assert um.refusal({}, CODE, allow_migrations=False) is None
    why = um.refusal({}, CODE + ["app/migrations/015_x.sql"], allow_migrations=False)
    assert why and "015_x.sql" in why and "unknown" in why  # no tag, so no backup name


def test_the_undo_pr_title_names_the_pr_and_its_title():
    assert um.undo_title(12, "Faster charts") == "Undo #12: Faster charts"


def test_the_undo_pr_body_has_the_facts_who_and_why():
    body = um.pr_body(12, TAG, "chandler", "chart is blank", allow_migrations=False)
    assert "git revert -m 1" in body
    for k, v in TAG.items():
        assert f"- {k}: {v}" in body
    assert "Started by: chandler" in body
    assert "Why: chart is blank" in body
    assert "Undoes: #12" in body
    assert "allow_migrations" not in body


def test_the_body_says_when_there_was_no_tag_and_when_migrations_were_allowed():
    body = um.pr_body(12, {}, "worker/HIR-600", "", allow_migrations=True)
    assert "No `merge/pr-12` tag" in body
    assert "Why: (no reason given)" in body
    assert "allow_migrations=true" in body


def test_the_workflow_takes_the_inputs_the_ticket_names():
    workflow = (ROOT / ".github" / "workflows" / "undo-merge.yml").read_text()
    assert "workflow_dispatch:" in workflow
    for inp in ("pr:", "reason:", "allow_migrations:"):
        assert inp in workflow
    assert "scripts/undo_merge.py" in workflow
    assert "name: Undo a merge" in workflow


# --- the undo job starts the checks and the merger itself (drill of 3 Dec 2026) -------------

def _runs(*names, pending=()):
    runs = [{"name": n, "status": "completed"} for n in names]
    runs += [{"name": n, "status": "in_progress"} for n in pending]
    return {"check_runs": runs}


def test_checks_finished_needs_every_required_check():
    assert um.checks_finished(_runs("Python tests", "Frontend build", "Rules gate"))
    assert not um.checks_finished(_runs("Python tests", "Frontend build", pending=["Rules gate"]))
    assert not um.checks_finished(_runs("Python tests", "Frontend build"))  # never started


def test_wait_for_checks_polls_until_done():
    answers = iter([_runs("Python tests"), _runs("Python tests", "Frontend build"),
                    _runs("Python tests", "Frontend build", "Rules gate")])
    slept = []
    assert um.wait_for_checks(lambda: next(answers), sleep=slept.append, limit=600, poll=30)
    assert slept == [30, 30]


def test_wait_for_checks_gives_up_at_the_limit():
    slept = []
    assert not um.wait_for_checks(lambda: _runs("Python tests"), sleep=slept.append, limit=90, poll=30)
    assert slept == [30, 30, 30]


def test_undo_job_starts_rules_gate_and_merger():
    script = (ROOT / "scripts" / "undo_merge.py").read_text()
    assert '"rules-gate.yml"' in script and '"merge-reviewed.yml"' in script
    gate = (ROOT / ".github" / "workflows" / "rules-gate.yml").read_text()
    assert "workflow_dispatch:" in gate and "inputs.pr" in gate


def test_bot_email_is_the_real_github_actions_account():
    # 41898282 is github-actions[bot]'s user id; any other number makes the commit unattributed
    # and the ruleset blocks the undo PR (drill of 3 Dec 2026).
    assert um.BOT_EMAIL == "41898282+github-actions[bot]@users.noreply.github.com"


def test_approve_waiting_runs_approves_each_held_run():
    posted = []
    ids = um.approve_waiting_runs("o/r", "undo/pr-9",
                                  lambda p: {"workflow_runs": [{"id": 1}, {"id": 2}]} if "action_required" in p else {},
                                  posted.append)
    assert ids == [1, 2]
    assert posted == ["repos/o/r/actions/runs/1/approve", "repos/o/r/actions/runs/2/approve"]


def test_watch_pr_reports_merged_behind_or_the_settled_state():
    assert um.watch_pr(lambda: {"merged": True}, sleep=lambda s: None) == "merged"
    assert um.watch_pr(lambda: {"merged": False, "mergeable_state": "behind"}, sleep=lambda s: None) == "behind"
    slept = []
    assert um.watch_pr(lambda: {"merged": False, "mergeable_state": "blocked"},
                       sleep=slept.append, limit=40, poll=20) == "blocked"
    assert slept == [20, 20]


def test_undo_job_redoes_the_revert_when_main_moved():
    script = (ROOT / "scripts" / "undo_merge.py").read_text()
    assert "fell behind main" in script and "ATTEMPTS = 3" in script
