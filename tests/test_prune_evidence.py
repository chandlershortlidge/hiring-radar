"""prune_evidence: collapse the screenshot branch's history without losing a picture (HIR-217).

Run against real throwaway git repositories: a bare "GitHub" and a working clone that
plays the screenshot job.
"""

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "prune_evidence", ROOT / "scripts" / "prune_evidence.py"
)
pe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pe)

ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def git(*args, cwd):
    return subprocess.run(
        ["git", *ID, *args], cwd=cwd, check=True, text=True, capture_output=True
    ).stdout.strip()


def make_remote(tmp_path, runs):
    """A bare repo whose pr-evidence branch got one commit per screenshot run."""
    bare = tmp_path / "remote.git"
    git("init", "-q", "--bare", str(bare), cwd=tmp_path)
    work = tmp_path / "work"
    git("init", "-q", "-b", "pr-evidence", str(work), cwd=tmp_path)
    git("remote", "add", "origin", str(bare), cwd=work)
    for i in range(runs):
        # Each run replaces its PR's folder, as pr-demo.yml does, so old copies live only
        # in history.
        d = work / "pr-7"
        if d.exists():
            for f in d.iterdir():
                f.unlink()
        d.mkdir(exist_ok=True)
        (d / f"shot-{i}.png").write_bytes(bytes([i]) * 100)
        (work / "site-watch").mkdir(exist_ok=True)
        (work / "site-watch" / f"run-{i}.png").write_bytes(b"x" * (i + 1))
        git("add", "-A", cwd=work)
        git("commit", "-qm", f"run {i}", cwd=work)
    if runs:
        git("push", "-q", "origin", "pr-evidence", cwd=work)
    return bare, work


def remote_state(bare):
    tip = git("rev-parse", "pr-evidence", cwd=bare)
    return (
        tip,
        git("rev-list", "--count", tip, cwd=bare),
        git("rev-parse", f"{tip}^{{tree}}", cwd=bare),
    )


def test_history_collapses_to_one_commit_with_the_same_files(tmp_path):
    bare, _ = make_remote(tmp_path, runs=4)
    _, count, tree = remote_state(bare)
    assert count == "4"

    assert pe.prune(f"file://{bare}") == "pruned"

    _, count_after, tree_after = remote_state(bare)
    assert count_after == "1"
    assert tree_after == tree  # every current picture keeps its path, so its URL


def test_running_again_changes_nothing(tmp_path):
    bare, _ = make_remote(tmp_path, runs=3)
    pe.prune(f"file://{bare}")
    tip, _, _ = remote_state(bare)

    assert pe.prune(f"file://{bare}") == "already-one-commit"
    assert remote_state(bare)[0] == tip


def test_a_push_in_between_is_not_overwritten(tmp_path):
    bare, work = make_remote(tmp_path, runs=3)

    def screenshot_run_pushes():
        (work / "pr-9.png").write_bytes(b"new")
        git("add", "-A", cwd=work)
        git("commit", "-qm", "PR 9", cwd=work)
        git("push", "-q", "origin", "pr-evidence", cwd=work)

    assert pe.prune(f"file://{bare}", before_push=screenshot_run_pushes) == "moved"
    _, count, _ = remote_state(bare)
    assert count == "4"  # the new run's commit is still there
    assert "pr-9.png" in git("ls-tree", "--name-only", "pr-evidence", cwd=bare)


def test_no_branch_yet_is_not_an_error(tmp_path):
    bare, _ = make_remote(tmp_path, runs=0)
    assert pe.prune(f"file://{bare}") == "missing"
    assert pe.main(["--remote", f"file://{bare}"]) == 0
