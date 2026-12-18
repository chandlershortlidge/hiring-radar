"""Every agent commit is named, even when HR_AGENT did not survive to the commit (HIR-1077).

An agent's tool runs each command in a fresh shell, so `export HR_AGENT=...` in one
command is gone by the `git commit` or `git merge` in the next. Five repair merges went
out as `Agent: unnamed-claude-session` that way, and each cost a send-back. The commit-msg
hook now also reads the name from a gitignored AGENT file at the worktree root.

These run the real hook in a throwaway repository.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".githooks" / "commit-msg"


def git(repo: Path, *args: str, env: dict) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    ).stdout


def agent_of(repo: Path, env: dict, rev: str = "HEAD") -> str:
    return git(repo, "log", "-1", "--format=%(trailers:key=Agent,valueonly)", rev, env=env).strip()


@pytest.fixture
def env():
    e = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "HR_AGENT"))}
    e.update(
        CLAUDECODE="1",  # a Claude session, as in every agent run
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.com",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.com",
    )
    return e


@pytest.fixture
def repo(tmp_path, env):
    r = tmp_path / "repo"
    r.mkdir()
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    shutil.copy(HOOK, hooks / "commit-msg")
    (hooks / "commit-msg").chmod(0o755)
    git(r, "init", "-q", "-b", "main", env=env)
    git(r, "config", "core.hooksPath", str(hooks), env=env)
    (r / "a.txt").write_text("a\n")
    git(r, "add", "a.txt", env=env)
    git(r, "commit", "-q", "-m", "start", env=env)
    return r


def commit_file(repo: Path, name: str, env: dict) -> None:
    (repo / name).write_text(name + "\n")
    git(repo, "add", name, env=env)
    git(repo, "commit", "-q", "-m", f"add {name}", env=env)


def test_agent_file_names_the_commit_when_hr_agent_is_unset(repo, env):
    (repo / "AGENT").write_text("repair/HIR-1\n")
    commit_file(repo, "b.txt", env)
    assert agent_of(repo, env) == "repair/HIR-1"


def test_hr_agent_wins_over_the_file(repo, env):
    (repo / "AGENT").write_text("repair/HIR-1\n")
    commit_file(repo, "b.txt", env={**env, "HR_AGENT": "fixcheck/HIR-1"})
    assert agent_of(repo, env) == "fixcheck/HIR-1"


def test_repair_merge_commit_is_named_from_the_file(repo, env):
    """The repair worker's own commit is a merge of main into the branch."""
    git(repo, "switch", "-q", "-c", "hir-1-work", env=env)
    commit_file(repo, "branch.txt", env)
    git(repo, "switch", "-q", "main", env=env)
    commit_file(repo, "main.txt", env)
    git(repo, "switch", "-q", "hir-1-work", env=env)
    (repo / "AGENT").write_text("repair/HIR-1\n")
    git(repo, "merge", "-q", "--no-ff", "-m", "HIR-1: bring main in", "main", env=env)
    assert agent_of(repo, env) == "repair/HIR-1"
    # `git merge -m` gives the hook a message with no final newline; the trailer must
    # still land on its own paragraph, not glued to the subject.
    assert git(repo, "log", "-1", "--format=%s", env=env).strip() == "HIR-1: bring main in"


def test_each_worktree_uses_its_own_agent_file(repo, env, tmp_path):
    """A repair worker that rebuilds the merge in a worktree of its own is named by that
    worktree's file, not by the file an earlier worker left in another one."""
    (repo / "AGENT").write_text("worker/HIR-1\n")
    git(repo, "switch", "-q", "-c", "hir-1-work", env=env)
    wt = tmp_path / "repair-wt"
    git(repo, "worktree", "add", "-q", "-b", "hir-1-repair", str(wt), env=env)
    (wt / "AGENT").write_text("repair/HIR-1\n")
    commit_file(wt, "c.txt", env)
    assert agent_of(wt, env) == "repair/HIR-1"


def test_no_name_anywhere_is_still_flagged_unnamed(repo, env):
    commit_file(repo, "b.txt", env)
    assert agent_of(repo, env) == "unnamed-claude-session"


def test_a_persons_commit_outside_claude_gets_no_trailer(repo, env):
    person = {
        k: v
        for k, v in env.items()
        if k not in ("CLAUDECODE", "CCR_AUTO_MODE_ENVIRONMENT", "CLAUDE_CODE_REMOTE")
    }
    commit_file(repo, "b.txt", person)
    assert agent_of(repo, person) == ""
