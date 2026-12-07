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
    assert set(triggers) == {"pull_request", "workflow_dispatch"}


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
