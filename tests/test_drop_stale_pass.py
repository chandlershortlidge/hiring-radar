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
    assert dsp.classify(reviewed, "0" * 40, sleep=lambda _: None)[0] is False


# --- HIR-1205: compare against the reviewed commit, not only the previous push ---------------


def test_two_clean_updates_against_the_original_reviewed_commit_keep_the_pass(repo):
    work, reviewed = repo
    git(work, "merge", "-q", "--no-edit", "origin/main")
    push(work)
    git(work, "checkout", "-q", "main")
    commit(work, "third.py", "t = 1\n", "a third PR merged on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    second = push(work)
    assert dsp.classify(reviewed, second)[0] is True
    # Also works when the comment recorded a 7-character short SHA.
    assert dsp.classify(reviewed[:7], second)[0] is True


def test_three_quick_pushes_with_new_work_in_the_middle_drops_the_pass(repo):
    # HIR-1205 defect 2: push A (clean update), push B (new unreviewed commit, whose pending
    # check gets replaced by C), push C (clean update on top of B). Comparing C against the
    # reviewed commit catches B even though C itself is a clean merge on top of B.
    work, reviewed = repo
    git(work, "merge", "-q", "--no-edit", "origin/main")
    push(work)
    b = commit(work, "feature.py", "f = 2\n", "unreviewed middle push")
    push(work)
    git(work, "checkout", "-q", "main")
    commit(work, "third.py", "t = 1\n", "main moves on")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    c = push(work)
    # Comparing only against B would be fooled; comparing against `reviewed` catches it.
    assert dsp.classify(b, c)[0] is True
    kept, why = dsp.classify(reviewed, c)
    assert kept is False
    assert "passed review" in why


def test_hand_edited_merge_followed_by_clean_merge_drops_the_pass(repo):
    work, reviewed = repo
    git(work, "merge", "-q", "--no-commit", "origin/main")
    (work / "feature.py").write_text("f = 'smuggled'\n")
    git(work, "add", "feature.py")
    git(work, "commit", "-q", "--no-edit")
    push(work)
    git(work, "checkout", "-q", "main")
    commit(work, "third.py", "t = 1\n", "main moves on")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    second = push(work)
    kept, why = dsp.classify(reviewed, second)
    assert kept is False
    assert "changes of its own" in why


@pytest.mark.parametrize(
    "comments, expected",
    [
        (["**Bug hunt: none found** at 1a2b3c4\n\nChecked."], ("1a2b3c4", None)),
        (["**Bug hunt: none found** at `1a2b3c4d5e6f`\n\nChecked."], ("1a2b3c4d5e6f", None)),
        (["**Review: passed** at deadbeef\n\nLGTM."], ("deadbeef", None)),
        (
            [
                {
                    "body": "**Bug hunt: none found** at 1111111\n\nOld.",
                    "created_at": "2026-12-20T10:00:00Z",
                },
                {"body": "**Review: sent back**\n\nFix bug.", "created_at": "2026-12-20T10:05:00Z"},
                {
                    "body": "**Bug hunt: none found** at 2222222\n\nNew.",
                    "created_at": "2026-12-20T11:00:00Z",
                },
                {
                    "body": "**Review: passed**\n\nLooks good.",
                    "created_at": "2026-12-20T11:10:00Z",
                },
            ],
            ("2222222", 1797765000),
        ),
        (
            [
                {
                    "body": "**Bug hunt: none found** at 1111111",
                    "created_at": "2026-12-20T10:00:00Z",
                },
                {"body": "**Review: passed** at 3333333", "created_at": "2026-12-20T10:30:00Z"},
            ],
            ("3333333", 1797762600),
        ),
        (
            [
                {
                    "body": "**Review: passed**\n\nNo sha here.",
                    "created_at": "2026-12-20T12:00:00Z",
                },
                {"body": "Just a comment.", "created_at": "2026-12-20T12:05:00Z"},
            ],
            (None, 1797768000),
        ),
        ([], (None, None)),
    ],
)
def test_reviewed_commit_from_comments(comments, expected):
    assert dsp.reviewed_commit_from_comments(comments) == expected


def _conflict_resolved_merge(work, path, resolved_text, env=None):
    """Merge origin/main into the current branch, resolving a conflict on `path`."""
    res = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "origin/main"],
        cwd=work,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0, "expected a merge conflict"
    (work / path).write_text(resolved_text)
    git(work, "add", path)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--no-edit"],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return push(work)


def test_pre_review_conflict_resolved_merge_keeps_pass_on_clean_update(repo, gh):
    # Bug-hunter defect on PR #997: 1-parent commit A -> pre-review conflict-resolved merge
    # M0 -> bug-hunter stamps A, reviewer posts **Review: passed** after M0 -> post-review
    # clean update M1 must KEEP review-passed rather than looping forever.
    work, reviewed_a = repo
    # Create a conflict on feature.py on main, then resolve it on the PR branch BEFORE review.
    git(work, "checkout", "-q", "main")
    commit(work, "feature.py", "f = 'from-main'\n", "conflicting change on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    m0 = _conflict_resolved_merge(work, "feature.py", "f = 'resolved-before-review'\n")
    m0_ts = dsp._commit_timestamp(m0)
    assert m0_ts is not None
    reviewed_at = m0_ts + 60

    # After review, main advances cleanly and merge_reviewed pushes clean update M1.
    git(work, "checkout", "-q", "main")
    commit(work, "clean.py", "c = 1\n", "non-conflicting change on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    m1 = push(work)

    kept, why = dsp.classify(reviewed_a, m1, reviewed_at=reviewed_at)
    assert kept is True, why

    # End-to-end through run() using real PR comments (bug-hunter at A + Review: passed).
    calls, state = gh
    from datetime import datetime, timezone

    passed_iso = datetime.fromtimestamp(reviewed_at, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state["comments"] = [
        {
            "body": f"**Bug hunt: none found** at {reviewed_a[:7]}\n\nChecked.",
            "created_at": passed_iso,
        },
        {"body": "**Review: passed**\n\nLooks good.", "created_at": passed_iso},
    ]
    assert dsp.run("o/r", 7, m0, m1) is False
    assert not removed(calls)


def test_post_review_conflict_resolved_merge_still_drops_pass(repo):
    # A conflict-resolved merge committed AFTER **Review: passed** must still drop the pass,
    # both immediately and if followed by a clean merge.
    work, reviewed_a = repo
    a_ts = dsp._commit_timestamp(reviewed_a)
    assert a_ts is not None
    reviewed_at = a_ts - 1  # strictly before M2 will be committed

    git(work, "checkout", "-q", "main")
    commit(work, "feature.py", "f = 'from-main'\n", "conflicting change on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    m2 = _conflict_resolved_merge(work, "feature.py", "f = 'resolved-after-review'\n")

    # Directly on M2: drops pass.
    kept, why = dsp.classify(reviewed_a, m2, reviewed_at=reviewed_at)
    assert kept is False
    assert "changes of its own" in why

    # Followed by a clean merge M3: M2 is post-review, so M3 still drops pass.
    git(work, "checkout", "-q", "main")
    commit(work, "clean.py", "c = 1\n", "non-conflicting change on main")
    git(work, "push", "-q", "origin", "main")
    git(work, "checkout", "-q", "pr")
    git(work, "merge", "-q", "--no-edit", "origin/main")
    m3 = push(work)

    kept, why = dsp.classify(reviewed_a, m3, reviewed_at=reviewed_at)
    assert kept is False
    assert "changes of its own" in why


# --- HIR-1205: retry transient git fetch errors and log stderr -------------------------------


def test_transient_fetch_error_retries_and_keeps_valid_pass(repo, monkeypatch, capsys):
    work, reviewed = repo
    git(work, "merge", "-q", "--no-edit", "origin/main")
    after = push(work)

    real_git = dsp._git
    attempts = {"fetch": 0}

    def flaky_git(*args):
        if args and args[0] == "fetch":
            attempts["fetch"] += 1
            if attempts["fetch"] <= 2:
                return subprocess.CompletedProcess(
                    ["git", *args], 128, "", "fatal: unable to access: Could not connect"
                )
        return real_git(*args)

    monkeypatch.setattr(dsp, "_git", flaky_git)
    waits = []
    kept, why = dsp.classify(reviewed, after, sleep=waits.append)
    assert kept is True, why
    assert attempts["fetch"] == 3
    assert waits == [dsp.FETCH_BACKOFF_S, dsp.FETCH_BACKOFF_S * 2]
    err = capsys.readouterr().err
    assert "Could not connect" in err and "attempt 1/3" in err and "attempt 2/3" in err


def test_persistent_fetch_error_logs_stderr_and_drops_pass(repo, monkeypatch, capsys):
    _, reviewed = repo
    real_git = dsp._git

    def failing_fetch(*args):
        if args and args[0] == "fetch":
            return subprocess.CompletedProcess(
                ["git", *args], 128, "", "fatal: Failed to connect to github.com port 443"
            )
        return real_git(*args)

    monkeypatch.setattr(dsp, "_git", failing_fetch)
    waits = []
    kept, why = dsp.classify(reviewed, "a" * 40, sleep=waits.append)
    assert kept is False
    assert "could not be read" in why
    assert waits == [dsp.FETCH_BACKOFF_S, dsp.FETCH_BACKOFF_S * 2]
    err = capsys.readouterr().err
    assert "Failed to connect to github.com port 443" in err
    assert "attempt 3/3" in err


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
    state = {"labels": ["review-passed"], "comments": []}

    def fake(*args):
        calls.append(args)
        if args[:1] == ("api",) and len(args) == 2:
            return json.dumps({"labels": [{"name": n} for n in state["labels"]]})
        if args[:1] == ("api",) and "/comments" in args[1] and "-X" not in args:
            return "\n".join(json.dumps(b) for b in state["comments"])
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
    assert len(calls) == 2  # read the PR and its comments, nothing written


def test_run_compares_against_reviewed_commit_from_comments_and_falls_back_to_before(gh):
    _, state = gh
    seen = []

    def record(base, after):
        seen.append((base, after))
        return True, "ok"

    state["comments"] = ["**Bug hunt: none found** at deadbeef\n\nChecked."]
    dsp.run("o/r", 7, "b" * 40, "a" * 40, classify=record)
    assert seen == [("deadbeef", "a" * 40)]

    seen.clear()
    state["comments"] = ["Just a note without a sha."]
    dsp.run("o/r", 7, "b" * 40, "a" * 40, classify=record)
    assert seen == [("b" * 40, "a" * 40)]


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
