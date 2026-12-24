"""Tests for scripts/eval_pr.py and the "Eval run" workflow it serves (HIR-696).

No model, no network: the decision is eval_gate's with a forced switch, the wording is
string work, and the workflow is checked as a file for the guards that keep the model key
away from code outside this repository.
"""

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import eval_pr  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "eval-run.yml"
EXTRACTOR = [("modified", "app/extract.py")]
RESULT = ("added", "evals/results/20261207T100000Z_dev_x2-abc/summary.json")
TABLE = "## Eval (dev)\n\n| metric | baseline | this run |\n|---|---|---|\n| f1 | 0.8 | 0.81 |\n"


# ---------------------------------------------------------------- when it runs


def test_runs_when_the_gate_would_fail():
    run, reason = eval_pr.should_run(EXTRACTOR, version_match=False)
    assert run and "needs a dev run" in reason


def test_skips_when_the_pr_already_adds_a_result():
    # The workflow's own push lands here: it must not start a second run.
    run, _ = eval_pr.should_run(EXTRACTOR + [RESULT], version_match=False)
    assert not run


def test_skips_when_the_baseline_already_measured_this_extractor():
    run, _ = eval_pr.should_run(EXTRACTOR, version_match=True)
    assert not run


def test_skips_a_pr_that_touches_neither_file():
    run, _ = eval_pr.should_run([("modified", "app/web.py")], version_match=False)
    assert not run


def test_forced_runs_even_when_satisfied():
    run, _ = eval_pr.should_run(EXTRACTOR + [RESULT], version_match=True, forced=True)
    assert run


def test_decide_prints_the_output_line(tmp_path, capsys):
    changes = tmp_path / "changes.txt"
    changes.write_text("modified\tapp/web.py\n")
    assert eval_pr.main(["decide", "--changes-file", str(changes)]) == 0
    assert capsys.readouterr().out.strip() == "run=false"


# ---------------------------------------------------------------- the PR body


def test_section_is_added_at_the_end_when_missing():
    out = eval_pr.splice_section("## Testing\n\n500 pass\n", "## Eval (dev)\n\nnew")
    assert out == "## Testing\n\n500 pass\n\n## Eval (dev)\n\nnew\n"


def test_section_replaces_the_old_one_and_keeps_what_follows():
    body = "## Testing\n\nok\n\n## Eval (dev)\n\nold table\n### sub\nold\n\n## Risk\n\nlow\n"
    out = eval_pr.splice_section(body, "## Eval (dev)\n\nnew table")
    assert "old" not in out
    assert out == "## Testing\n\nok\n\n## Eval (dev)\n\nnew table\n\n## Risk\n\nlow\n"


def test_section_replaces_one_at_the_end():
    out = eval_pr.splice_section("intro\n\n## Eval (dev)\n\nskipped: MATCH\n", "## Eval (dev)\n\nT")
    assert out == "intro\n\n## Eval (dev)\n\nT\n"


def test_empty_body_gets_just_the_section():
    assert eval_pr.splice_section("", "## Eval (dev)\n\nT") == "## Eval (dev)\n\nT\n"


def test_section_names_run_cost_and_commit():
    text = eval_pr.section_text(TABLE, "RUN1", 0.394, sha="682a067e9f65")
    assert text.startswith("## Eval (dev)")
    assert "`RUN1`" in text and "€0.39" in text and "`682a067`" in text
    assert "evals/results/RUN1/" in text
    assert "cost unknown" in eval_pr.section_text(TABLE, "RUN1", None)


def test_comment_says_plainly_whether_it_stops_the_merge():
    ok = eval_pr.comment_text(TABLE, "RUN1", 0.4, stopped=False)
    bad = eval_pr.comment_text(TABLE, "RUN1", 0.4, stopped=True)
    assert ok.startswith(eval_pr.COMMENT_MARK) and bad.startswith(eval_pr.COMMENT_MARK)
    assert "nothing fell past" in ok
    assert "does not merge" in bad


def test_report_writes_body_and_comment(tmp_path):
    (tmp_path / "t.md").write_text(TABLE)
    (tmp_path / "b.md").write_text("## Testing\n\nok\n")
    eval_pr.main(
        [
            "report",
            "--run-id",
            "NO_SUCH_RUN",
            "--table-file",
            str(tmp_path / "t.md"),
            "--body-file",
            str(tmp_path / "b.md"),
            "--out-body",
            str(tmp_path / "nb.md"),
            "--out-comment",
            str(tmp_path / "c.md"),
            "--stopped",
        ]
    )
    body = (tmp_path / "nb.md").read_text()
    assert body.startswith("## Testing") and "| f1 | 0.8 | 0.81 |" in body
    assert "does not merge" in (tmp_path / "c.md").read_text()


def test_run_cost_reads_a_committed_run():
    runs = sorted(p.parent.name for p in (ROOT / "evals/results").glob("*_dev_*/summary.json"))
    cost = eval_pr.run_cost_eur(runs[-1])
    assert cost is not None and cost > 0


# ---------------------------------------------------------------- the workflow's guards


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def test_workflow_never_runs_on_pull_request_target():
    # pull_request_target hands secrets to a run on code a fork controls.
    triggers = _workflow()[True]  # YAML reads the key `on` as True
    assert "pull_request_target" not in triggers
    assert set(triggers) == {"pull_request", "workflow_dispatch", "schedule"}


def test_workflow_refuses_forks_both_ways():
    wf = WORKFLOW.read_text()
    job = _workflow()["jobs"]["eval"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in job["if"]
    # A manual start names a PR number, so the job checks the head repository itself.
    first = job["steps"][0]["run"]
    assert '"$head_repo" = "$REPO"' in first
    assert "secrets.ANTHROPIC_API_KEY" in wf


def test_workflow_only_runs_for_the_gated_files():
    paths = _workflow()[True]["pull_request"]["paths"]
    assert sorted(paths) == sorted(eval_pr.eval_gate.GATED_FILES)


def test_workflow_commit_names_its_agent():
    # Every agent commit carries an Agent trailer (HIR-483); an unnamed one reads as a person's.
    steps = {s.get("name"): s for s in _workflow()["jobs"]["eval"]["steps"]}
    run = steps["Commit the result to the branch"]["run"]
    commit = next(line for line in run.splitlines() if "git commit" in line)
    assert '-m "Agent: eval-run-workflow"' in commit


def test_workflow_commits_before_it_fails_on_a_stop():
    names = [s.get("name") or "" for s in _workflow()["jobs"]["eval"]["steps"]]
    commit = names.index("Commit the result to the branch")
    post = names.index("Put the table in the PR body and a comment")
    stop = names.index("Fail on a drop past a stop line")
    assert commit < post < stop


# ---------------------------------------------------------------- a second run confirms a stop (HIR-1034)


def _steps():
    return {s.get("name"): s for s in _workflow()["jobs"]["eval"]["steps"]}


def test_workflow_runs_the_second_run_only_when_the_first_one_stopped():
    confirm = _steps()["Run the dev eval a second time to confirm the stop"]
    assert confirm["if"] == "steps.table.outputs.needs_confirm == 'true'"
    assert "scripts/run_eval.py" in confirm["run"]
    assert '--confirms "$FIRST"' in confirm["run"]


def test_workflow_runs_the_second_run_after_the_first_table_and_before_the_commit():
    names = [s.get("name") or "" for s in _workflow()["jobs"]["eval"]["steps"]]
    table = names.index("Build the score table")
    confirm = names.index("Run the dev eval a second time to confirm the stop")
    commit = names.index("Commit the result to the branch")
    assert table < confirm < commit


def test_workflow_commits_both_runs():
    run = _steps()["Commit the result to the branch"]["run"]
    assert 'git add "evals/results/$RUN_ID"' in run
    assert 'git add "evals/results/$SECOND_RUN_ID"' in run


def test_workflow_stops_on_the_confirmed_verdict_when_there_is_one():
    steps = _steps()
    fail = steps["Fail on a drop past a stop line"]["if"]
    assert "steps.confirm.outputs.stopped || steps.table.outputs.stopped" in fail
    post = steps["Put the table in the PR body and a comment"]["run"]
    assert "steps.confirm.outputs.stopped || steps.table.outputs.stopped" in post
    assert "--second-run-id" in post


def test_a_failed_second_run_leaves_the_first_runs_stop_standing():
    confirm = _steps()["Run the dev eval a second time to confirm the stop"]
    assert confirm.get("continue-on-error") is True
    # Outputs come last, so a failure part-way leaves the first run's verdict in force.
    lines = confirm["run"].strip().splitlines()
    assert lines[-2].startswith('echo "run_id=')
    assert lines[-1].startswith('echo "stopped=')


def test_comment_says_a_second_run_was_made_and_cleared_the_stop():
    text = eval_pr.comment_text(TABLE, "RUN1", 0.8, stopped=False, second_run_id="RUN2")
    assert text.startswith(eval_pr.COMMENT_MARK)
    assert "ran twice: nothing is stopped" in text
    assert "second run did not show the same drop" in text
    assert "`RUN1`" in text and "`RUN2`" in text and "€0.80 for both" in text
    assert "evals/results/RUN2/" in text


def test_comment_says_a_second_run_was_made_and_confirmed_the_stop():
    text = eval_pr.comment_text(TABLE, "RUN1", 0.8, stopped=True, second_run_id="RUN2")
    assert "does not merge as it is" in text
    assert "second run showed the same drop" in text
    assert "`RUN2`" in text


def test_total_cost_adds_both_runs_and_is_unknown_if_one_is():
    runs = sorted(p.parent.name for p in (ROOT / "evals/results").glob("*_dev_*/summary.json"))
    one = eval_pr.run_cost_eur(runs[-1])
    assert eval_pr.total_cost_eur([runs[-1], None]) == one
    assert eval_pr.total_cost_eur([runs[-1], runs[-1]]) == 2 * one
    assert eval_pr.total_cost_eur([runs[-1], "NO_SUCH_RUN"]) is None


# ---------------------------------------------------------------- the red-team set rides along (HIR-1049)

RT_SUMMARY = (
    "# Red-team run RT1\n\n- postings: 41, extractor: `x2-abc`\n\n"
    "| score | overall |\n|---|---|\n| Reader injection | 3 of 30 (10%) |\n"
)


def test_redteam_section_replaces_the_runs_title_and_says_it_never_stops():
    text = eval_pr.redteam_section_text(RT_SUMMARY, "RT1", sha="abcdef1234")
    assert text.startswith(eval_pr.REDTEAM_HEADING + "\n")
    assert "# Red-team run" not in text
    assert "| Reader injection | 3 of 30 (10%) |" in text
    assert "never stops the merge" in text
    assert "`abcdef1`" in text and "evals/redteam/results/RT1/" in text


def test_redteam_section_goes_right_after_the_eval_table():
    body = "## Testing\n\nok\n\n## Eval (dev)\n\ntable\n\n## Risk\n\nlow\n"
    out = eval_pr.splice_section(
        body, "## Red-team (reader)\n\nrt\n", "## Red-team (reader)", after="## Eval (dev)"
    )
    assert out.index("## Eval (dev)") < out.index("## Red-team (reader)") < out.index("## Risk")
    assert out.count("## Red-team (reader)") == 1


def test_redteam_section_replaces_its_old_one_and_leaves_the_eval_table_alone():
    body = "## Eval (dev)\n\ntable\n\n## Red-team (reader)\n\nold\n\n## Risk\n\nlow\n"
    out = eval_pr.splice_section(
        body, "## Red-team (reader)\n\nnew\n", "## Red-team (reader)", after="## Eval (dev)"
    )
    assert "old" not in out and "new" in out and "table" in out and "## Risk" in out


def test_redteam_section_without_an_eval_table_goes_at_the_end():
    out = eval_pr.splice_section(
        "## Testing\n\nok\n",
        "## Red-team (reader)\n\nrt\n",
        "## Red-team (reader)",
        after="## Eval (dev)",
    )
    assert out == "## Testing\n\nok\n\n## Red-team (reader)\n\nrt\n"


def test_redteam_command_writes_the_body(tmp_path):
    (tmp_path / "s.md").write_text(RT_SUMMARY)
    (tmp_path / "b.md").write_text("## Eval (dev)\n\ntable\n\n## Risk\n\nlow\n")
    assert (
        eval_pr.main(
            [
                "redteam",
                "--run-id",
                "RT1",
                "--summary-file",
                str(tmp_path / "s.md"),
                "--body-file",
                str(tmp_path / "b.md"),
                "--out-body",
                str(tmp_path / "o.md"),
            ]
        )
        == 0
    )
    out = (tmp_path / "o.md").read_text()
    assert out.index("## Eval (dev)") < out.index("Reader injection") < out.index("## Risk")


def test_workflow_runs_the_redteam_set_wherever_the_eval_runs():
    need = _steps()["Does this PR need a run?"]["run"]
    assert "sed 's/^run=/redteam=/'" in need
    rt = _steps()["Run the red-team set (a report, never a stop)"]
    assert (
        rt["if"]
        == "steps.need.outputs.redteam == 'true' && steps.budget.outputs.allowed != 'false'"
    )
    assert "scripts/run_redteam.py --reader" in rt["run"]


def test_workflow_redteam_never_fails_the_job():
    steps = _steps()
    assert steps["Run the red-team set (a report, never a stop)"]["continue-on-error"] is True
    assert steps["Put the red-team table in the PR body"]["continue-on-error"] is True
    assert "redteam" not in steps["Fail on a drop past a stop line"]["if"]


def test_workflow_redteam_runs_after_the_eval_and_is_committed_with_it():
    names = [s.get("name") or "" for s in _workflow()["jobs"]["eval"]["steps"]]
    confirm = names.index("Run the dev eval a second time to confirm the stop")
    rt = names.index("Run the red-team set (a report, never a stop)")
    commit = names.index("Commit the result to the branch")
    post = names.index("Put the table in the PR body and a comment")
    rt_post = names.index("Put the red-team table in the PR body")
    assert confirm < rt < commit < post < rt_post
    run = _steps()["Commit the result to the branch"]["run"]
    assert 'git add "evals/redteam/results/$REDTEAM_RUN_ID"' in run


def test_workflow_redteam_only_start_skips_the_goldens_eval():
    inputs = _workflow()[True]["workflow_dispatch"]["inputs"]
    assert inputs["redteam_only"]["default"] is False
    need = _steps()["Does this PR need a run?"]["run"]
    head = need[: need.index("eval_pr.py decide")]
    assert 'echo "run=false"' in head and 'echo "redteam=true"' in head


def test_workflow_commit_sets_its_own_git_identity():
    # A red-team-only start skips "Bring main in", where the identity was set; the first
    # such run failed at `git commit` with "empty ident name" (HIR-1049).
    run = _steps()["Commit the result to the branch"]["run"]
    assert run.index("git config user.name") < run.index("git commit")


# ---------------------------------------------------------------- time for both runs (HIR-1196)


def _minutes(step_name):
    return _steps()[step_name].get("timeout-minutes")


def test_the_job_has_time_for_two_runs_and_the_redteam_set():
    """HIR-1196: at 90 minutes the second run (each one 50 to 55 minutes) was cut off with
    the whole job, and both paid runs were lost. The job's limit must cover setup, a first
    run at its slowest seen, the capped second run and red-team set, and the commit."""
    job = _workflow()["jobs"]["eval"]["timeout-minutes"]
    second = _minutes("Run the dev eval a second time to confirm the stop")
    redteam_cap = _minutes("Run the red-team set (a report, never a stop)")
    assert second is not None and redteam_cap is not None
    assert 55 < second  # a normal second run is not cut off
    assert 5 + 60 + second + redteam_cap + 10 <= job


def test_the_first_run_is_kept_as_a_download_before_anything_can_lose_it():
    names = [s.get("name") or "" for s in _workflow()["jobs"]["eval"]["steps"]]
    keep = _steps()["Keep the first run's result as a download"]
    assert names.index("Run the dev eval") < names.index(keep["name"])
    assert names.index(keep["name"]) < names.index(
        "Run the dev eval a second time to confirm the stop"
    )
    assert keep["if"].startswith("always()")
    assert keep["with"]["path"] == "evals/results/${{ steps.run.outputs.run_id }}"


# ---------------------------------------------------------------- HIR-1289 rules 1 & 2


def test_parse_target_metric_reads_pr_body():
    assert eval_pr.parse_target_metric("Target metric: recall\n") == "recall"
    assert eval_pr.parse_target_metric("**Target metric:** `precision`") == "precision"
    assert eval_pr.parse_target_metric("No target declared here") is None


def test_workflow_has_schedule_drain_job_and_budget_guard():
    wf = _workflow()
    assert wf[True]["schedule"] == [{"cron": "5 0 * * *"}]
    drain = wf["jobs"]["drain-queued"]
    assert drain["if"] == "github.event_name == 'schedule'"
    assert drain["permissions"]["actions"] == "write"
    assert drain["permissions"]["issues"] == "write"
    assert drain["permissions"]["pull-requests"] == "write"
    assert wf["jobs"]["eval"]["permissions"]["issues"] == "write"
    assert "scripts/eval_budget.py drain" in drain["steps"][1]["run"]
    assert "github.event_name == 'pull_request'" in wf["jobs"]["eval"]["if"]
    assert "Check daily eval budget" in _steps()
    assert "Queue eval when daily budget is reached" in _steps()
    assert "Mark stopped eval PR as needs-chandler" in _steps()
    stopped = eval_pr.comment_text(TABLE, "RUN1", 0.4, stopped=True)
    assert "needs-chandler" in stopped and "trade-off decision" in stopped
