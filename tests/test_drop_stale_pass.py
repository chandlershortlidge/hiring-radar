"""drop_stale_pass: new work pushed after a review pass takes `review-passed` off; a clean
update of the branch from main keeps it (HIR-1017).

The git checks run against real throwaway repositories; GitHub is a fake `gh`.
"""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "drop_stale_pass", ROOT / "scripts" / "drop_stale_pass.py"
)
dsp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dsp)


def git(cwd, *args):
    out = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def commit(cwd, path, text, msg):
    (cwd / path).write_text(text)
    git(cwd, "add", path)
    git(cwd, "commit", "-q", "-m", msg)
    return git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clone whose origin has main moved on since the PR branch was cut, and a PR branch
    whose head (`reviewed`) is the commit that passed review."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    git(work, "checkout", "-q", "-b", "main")
    commit(work, "app.py", "a = 1\n", "base")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "-b", "pr")
    reviewed = commit(work, "feature.py", "f = 1\n", "the reviewed work")
    git(work, "checkout", "-q", "main")
    commit(work, "other.py", "o = 1\n", "another PR merged on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    monkeypatch.chdir(work)
    return work, reviewed


def push(work):
    head = git(work, "rev-parse", "HEAD")
    git(work, "push", "-q", "-f", "origin", "HEAD:refs/heads/pr")
    return head


# --- the reviewer's (or the merger's) branch update keeps the pass -------------------------


def test_a_clean_update_from_main_keeps_the_pass(repo):
    work, reviewed = repo
    git(work, "merge", "-q", "--no-edit", "origin/main")
    after = push(work)
    kept, why = dsp.classify(reviewed, after)
    assert kept is True, why


def test_two_updates_in_a_row_each_keep_the_pass(repo):
    # The reviewer may update twice when another PR merges in between; each push is judged
    # against the head before it, which still carries the label.
    work, reviewed = repo
    git(work, "merge", "-q", "--no-edit", "origin/main")
    first = push(work)
    git(work, "checkout", "-q", "main")
    commit(work, "third.py", "t = 1\n", "a third PR merged on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    second = push(work)
    assert dsp.classify(reviewed, first)[0] is True
    assert dsp.classify(first, second)[0] is True


# --- anything else drops it ------------------------------------------------------------------


def test_a_new_commit_after_the_pass_drops_it(repo):
    work, reviewed = repo
    commit(work, "feature.py", "f = 2\n", "unreviewed change")
    kept, why = dsp.classify(reviewed, push(work))
    assert kept is False
    assert "merge of main" in why


def test_a_merge_of_main_with_a_hand_edit_inside_drops_it(repo):
    work, reviewed = repo
    git(work, "merge", "-q", "--no-commit", "origin/main")
    (work / "feature.py").write_text("f = 'smuggled'\n")
    git(work, "add", "feature.py")
    git(work, "commit", "-q", "--no-edit")
    kept, why = dsp.classify(reviewed, push(work))
    assert kept is False
    assert "changes of its own" in why


def test_new_work_then_a_merge_of_main_on_top_drops_it(repo):
    work, reviewed = repo
    commit(work, "feature.py", "f = 2\n", "unreviewed change")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    kept, why = dsp.classify(reviewed, push(work))
    assert kept is False
    assert "passed review" in why


def test_a_rewritten_branch_drops_it(repo):
    work, reviewed = repo
    git(work, "commit", "-q", "--amend", "-m", "rewritten")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    assert dsp.classify(reviewed, push(work))[0] is False


def test_merging_a_branch_that_is_not_main_drops_it(repo):
    work, reviewed = repo
    git(work, "checkout", "-q", "-b", "side", reviewed + "~1")
    side = commit(work, "side.py", "s = 1\n", "not on main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", side)
    kept, why = dsp.classify(reviewed, push(work))
    assert kept is False
    assert "not on main" in why


def test_a_push_that_cannot_be_read_drops_it(repo):
    _, reviewed = repo
    assert dsp.classify(reviewed, "0" * 40)[0] is False


@pytest.mark.parametrize(
    "parents, on_main, merged, tree, kept",
    [
        (["B", "M"], True, "T", "T", True),
        (["B"], True, "T", "T", False),
        (["B", "M", "X"], True, "T", "T", False),
        (["X", "M"], True, "T", "T", False),
        (["B", "M"], False, "T", "T", False),
        (["B", "M"], True, None, "T", False),  # main conflicts with the branch
        (["B", "M"], True, "T", "U", False),
    ],
)
def test_update_from_main_rule(parents, on_main, merged, tree, kept):
    assert dsp.update_from_main(parents, "B", on_main, merged, tree)[0] is kept


# --- run(): what it does on GitHub -----------------------------------------------------------


@pytest.fixture
def gh(monkeypatch):
    calls = []
    state = {"labels": ["review-passed"]}

    def fake(*args):
        calls.append(args)
        if args[:1] == ("api",) and len(args) == 2:
            return json.dumps({"labels": [{"name": n} for n in state["labels"]]})
        return ""

    monkeypatch.setattr(dsp, "_gh", fake)
    return calls, state


def removed(calls):
    return [c for c in calls if "DELETE" in c and c[-1].endswith("/labels/review-passed")]


def test_run_removes_the_label_and_says_why_on_new_work(gh):
    calls, _ = gh
    assert dsp.run("o/r", 7, "b" * 40, "a" * 40, classify=lambda b, a: (False, "x")) is True
    assert removed(calls)
    comment = [c for c in calls if c[-1].startswith("body=")]
    assert comment and "fresh review" in comment[0][-1]


def test_run_keeps_the_label_on_an_update_from_main(gh):
    calls, _ = gh
    assert dsp.run("o/r", 7, "b" * 40, "a" * 40, classify=lambda b, a: (True, "ok")) is False
    assert not removed(calls)
    assert len(calls) == 1  # read the PR, nothing written


def test_run_does_nothing_without_the_label(gh):
    calls, state = gh
    state["labels"] = ["sent-back"]

    def never(b, a):
        raise AssertionError("no label, nothing to check")

    assert dsp.run("o/r", 7, "b" * 40, "a" * 40, classify=never) is False
    assert len(calls) == 1


def test_main_exits_1_when_github_fails(monkeypatch):
    def boom(*args):
        raise subprocess.CalledProcessError(1, ["gh", *args], stderr="nope")

    monkeypatch.setattr(dsp, "_gh", boom)
    assert dsp.main(["--repo", "o/r", "--pr", "7", "--before", "b", "--after", "a"]) == 1


# --- the workflow ----------------------------------------------------------------------------


def test_the_workflow_runs_on_every_push_from_main():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "drop-stale-pass.yml").read_text())
    on = wf.get("on", wf.get(True))
    assert on["pull_request_target"]["types"] == ["synchronize"]
    (job,) = wf["jobs"].values()
    checkout = job["steps"][0]
    assert checkout["with"]["ref"] == "main"  # the rule comes from main, never the PR
    run_line = job["steps"][-1]["run"]
    assert "scripts/drop_stale_pass.py" in run_line
    assert "--before" in run_line and "--after" in run_line
    assert wf["concurrency"]["cancel-in-progress"] is False
