"""Collapse the history of the `pr-evidence` branch into one commit (HIR-217).

Called by .github/workflows/prune-evidence.yml on the 1st of each month, or by hand from
the Actions tab. Not needed anywhere else.

Why: the PR-screenshot job (.github/workflows/pr-demo.yml) and the robot visitor's failure
report (.github/workflows/site-watch.yml) save their pictures as commits on `pr-evidence`,
because a PR comment or a ticket can only show an image that has a URL. Each run adds a
few megabytes, and the old copies stay in the branch's history for ever, so every full
clone of the repository grows by that much per run.

Does: take the branch as it is now, make one new commit with exactly the same files and no
parent, and put it in place of the branch. Every picture that is on the branch today keeps
its URL, so no PR comment or ticket loses an image; only the replaced copies behind it go,
and GitHub drops them once nothing points at them.

Safe against a run saving pictures at the same moment: the replacement only goes through if
the branch still points where it did when this script read it (git's force-with-lease). If a
screenshot job got in first, nothing is changed, the log says so, and next month's run
catches up. The writers already cope with a replaced branch: they clone it fresh each time.

Does NOT: delete any picture (not for closed PRs, not for old robot runs), touch any other
branch, or fail when the branch does not exist yet.

    GH_TOKEN=... python3 scripts/prune_evidence.py --remote https://x-access-token:$GH_TOKEN@github.com/owner/name.git

Standard library only.
"""

import argparse
import subprocess
import sys
import tempfile

BRANCH = "pr-evidence"
BOT = [
    "-c",
    "user.name=github-actions[bot]",
    "-c",
    "user.email=41898283+github-actions[bot]@users.noreply.github.com",
]


def git(*args, cwd=None, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, text=True, capture_output=True)


def prune(remote, branch=BRANCH, message=None, before_push=None):
    """Replace `branch` on `remote` with one parentless commit of its current files.

    Returns one of "missing", "already-one-commit", "pruned", "moved" (someone pushed in
    between; nothing changed). `before_push` is for tests: it runs after the branch was
    read and before the replacement is pushed, to stand in for a run pushing meanwhile.
    """
    with tempfile.TemporaryDirectory() as tmp:
        r = git("clone", "-q", "--depth", "2", "--branch", branch, remote, tmp, check=False)
        if r.returncode != 0:
            return "missing"
        old = git("rev-parse", "HEAD", cwd=tmp).stdout.strip()
        if git("rev-parse", "-q", "--verify", "HEAD^", cwd=tmp, check=False).returncode != 0:
            return "already-one-commit"
        msg = message or f"Evidence snapshot, history pruned (was {old[:7]})"
        new = git(*BOT, "commit-tree", "HEAD^{tree}", "-m", msg, cwd=tmp).stdout.strip()
        if before_push:
            before_push()
        push = git(
            "push",
            "-q",
            f"--force-with-lease={branch}:{old}",
            "origin",
            f"{new}:refs/heads/{branch}",
            cwd=tmp,
            check=False,
        )
        if push.returncode != 0:
            return "moved"
        return "pruned"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--remote", required=True, help="git URL of the repository")
    ap.add_argument("--branch", default=BRANCH)
    args = ap.parse_args(argv)
    result = prune(args.remote, args.branch)
    print(
        {
            "missing": f"No {args.branch} branch yet; nothing to prune.",
            "already-one-commit": f"{args.branch} is already a single commit; nothing to prune.",
            "pruned": f"{args.branch} history collapsed into one commit; every current file kept.",
            "moved": f"::warning::{args.branch} changed while pruning (a screenshot run saved "
            "pictures); left as it is. Next month's run will prune it.",
        }[result]
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
