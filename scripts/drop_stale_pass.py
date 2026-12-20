"""Take `review-passed` off a pull request when new work is pushed to it after the pass.

HIR-1017. The reviewer passes a PR by labelling it `review-passed`, and GitHub's merger
(scripts/merge_reviewed.py) merges it once its checks are green. Before this, a commit
pushed after the pass kept the label, so it could merge with nobody having reviewed it
(PR 636, 17 Dec 2026: merged on the old pass while the fresh review was still running).

Run by .github/workflows/drop-stale-pass.yml on every push to a PR (`synchronize`), with
the commit the branch pointed at before the push and the one it points at now. The label
stays only when the push is a branch update from main and nothing else:

- the new head is a merge commit with exactly two parents;
- its first parent is the head before the push (the one that carried the pass);
- its second parent is on main;
- its tree is exactly what a clean, automatic merge of those two parents gives
  (`git merge-tree --write-tree`), so no hand edit rode along.

That is what the merger's branch update makes (60 of 60 such commits on main matched on
17 Dec 2026; the reviewer made some of them then, and no longer updates branches, HIR-1100). Anything else drops the label, whoever
pushed it: a new commit, several commits in one push, a rewritten or force-pushed branch,
a merge with a hand-resolved conflict, or a push the script cannot read. Losing a pass by
mistake costs one more review; keeping one by mistake is the bug this fixes.

Why by content and not by who pushed: the reviewer's update and a worker's push both arrive
with a person's token, so the pusher does not tell them apart.

The check compares the new head against the reviewed commit (read from the latest
`**Review: passed** at <sha>` or `**Bug hunt: none found** at <sha>` comment on the PR,
falling back to `--before` when no comment names one; HIR-1205), walking the first-parent
chain back to it so every commit since the review must be a clean update from main. Even
if three quick pushes cause GitHub to replace a pending concurrency run, unreviewed work
cannot slip through. Transient `git fetch` errors are retried with short backoff and their
stderr is logged before treating the commit as unreadable.

Usage (from the workflow):
    python3 scripts/drop_stale_pass.py --repo OWNER/REPO --pr N --before SHA --after SHA

Exit 0 whether or not it removed the label; exit 1 only when a GitHub call failed.
Standard library only.
"""

import argparse
from datetime import datetime
import json
import re
import subprocess
import sys
import time

PASSED = "review-passed"
FETCH_RETRIES = 3
FETCH_BACKOFF_S = 2
MAX_MERGE_STEPS = 50
# Matches the commit stamped by the reviewer or bug hunter, with optional backticks:
# `**Review: passed** at <sha>` or `**Bug hunt: none found** at <sha>`.
REVIEWED_SHA = re.compile(
    r"\*\*(?:Review:\s*passed|Bug\s+hunt:\s*none\s+found)\*\*[^0-9a-f\n]{0,20}\bat\s+`?([0-9a-f]{7,40})`?\b",
    re.IGNORECASE,
)
REVIEW_PASSED = re.compile(r"\*\*Review:\s*passed\*\*", re.IGNORECASE)


def _parse_iso_timestamp(value):
    if not value or not isinstance(value, str):
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def reviewed_commit_from_comments(comments):
    """Return `(sha, reviewed_at)` from PR comments (HIR-1205).

    `sha` is the commit from the latest `**Review: passed** at <sha>` or
    `**Bug hunt: none found** at <sha>` comment (or None). `reviewed_at` is the Unix
    timestamp of the latest `**Review: passed**` comment (or None), used to distinguish
    pre-review conflict-resolved merges of `main` (which were already on the PR when the
    reviewer passed it) from post-review merges.

    Accepts comment dicts (`{"body": ..., "created_at": ...}`) or plain body strings.
    """
    sha = None
    reviewed_at = None
    for item in reversed(list(comments or ())):
        if isinstance(item, dict):
            body = item.get("body") or ""
            ts = _parse_iso_timestamp(item.get("created_at"))
        else:
            body = item or ""
            ts = None
        if sha is None:
            m = REVIEWED_SHA.search(body)
            if m:
                sha = m.group(1).lower()
        if reviewed_at is None and ts is not None and REVIEW_PASSED.search(body):
            reviewed_at = ts
        if sha is not None and reviewed_at is not None:
            break
    return sha, reviewed_at


def _same_commit(sha, target):
    sha, target = sha.lower(), target.lower()
    return sha == target if len(target) == 40 else sha.startswith(target)


def update_from_main(parents, before, second_on_main, merged_tree, after_tree):
    """(kept, why): is this push only a clean update of `before` from main?

    `parents`: the new head's parents, in order. `second_on_main`: the second parent is
    on main. `merged_tree`: the tree of a clean automatic merge of the two parents, or None
    when they conflict or it could not be computed. `after_tree`: the new head's tree.
    """
    if len(parents) != 2:
        return False, "the new head is not a merge of main into the branch"
    if parents[0] != before:
        return False, "the new head does not sit on the commit that passed review"
    if not second_on_main:
        return False, "the commit merged in is not on main"
    if not merged_tree or merged_tree != after_tree:
        return False, "the merge carries changes of its own beyond bringing main in"
    return True, "a clean update of the reviewed branch from main"


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _commit_timestamp(sha):
    out = _git("show", "-s", "--format=%ct", sha)
    if out.returncode != 0:
        return None
    try:
        return int(out.stdout.strip())
    except ValueError:
        return None


def _fetch(after, retries=FETCH_RETRIES, sleep=time.sleep):
    """Fetch `after` and `main` from origin, retrying transient network failures and logging
    stderr on each failure (HIR-1205)."""
    for attempt in range(1, retries + 1):
        out = _git("fetch", "-q", "origin", after, "main")
        if out.returncode == 0:
            return True
        err = (out.stderr or "").strip()
        print(
            f"git fetch attempt {attempt}/{retries} failed (exit {out.returncode}): "
            f"{err or 'no stderr'}",
            file=sys.stderr,
        )
        if attempt < retries:
            sleep(FETCH_BACKOFF_S * attempt)
    return False


def classify(before, after, main="origin/main", sleep=time.sleep, reviewed_at=None):
    """(kept, why) for moving from `before` (the reviewed commit, or the previous push when
    no reviewed-commit comment is present) to `after`, read from the local clone (HIR-1017,
    HIR-1205). Walks the first-parent chain back to `before`; every step must be a
    two-parent merge of `main` into the branch, and every post-review merge (or `after`
    itself) must be a clean automatic merge (`git merge-tree --write-tree`). Pre-review
    two-parent merges of `main` (`commit_ts <= reviewed_at`, already present when
    `**Review: passed**` was posted) skip the `merge-tree` check so a pre-review
    conflict-resolved merge does not loop-strip `review-passed`. Any git command that fails
    counts against the push: in doubt, the PR is reviewed again."""
    if not _fetch(after, sleep=sleep):
        return False, "the pushed commit could not be read"
    resolved_after = _git("rev-parse", "--verify", f"{after}^{{commit}}")
    if resolved_after.returncode != 0:
        return False, "the pushed commit could not be read"
    cur = resolved_after.stdout.strip()
    target = before
    resolved_target = _git("rev-parse", "--verify", f"{before}^{{commit}}")
    if resolved_target.returncode == 0:
        target = resolved_target.stdout.strip()
    if _same_commit(cur, target):
        return True, "the head is already the reviewed commit"

    for step in range(MAX_MERGE_STEPS):
        out = _git("rev-list", "--parents", "-n", "1", cur)
        if out.returncode != 0:
            return False, "the pushed commit could not be read"
        parents = out.stdout.split()[1:]
        if len(parents) != 2:
            if step == 0:
                return update_from_main(parents, target, False, None, None)
            return False, "the new head does not sit on the commit that passed review"
        on_main = _git("merge-base", "--is-ancestor", parents[1], main).returncode == 0
        if not on_main:
            return False, "the commit merged in is not on main"
        pre_review_merge = (
            step > 0
            and reviewed_at is not None
            and (commit_ts := _commit_timestamp(cur)) is not None
            and commit_ts <= reviewed_at
        )
        if pre_review_merge:
            why = "a clean update of the reviewed branch from main"
        else:
            merged = _git("merge-tree", "--write-tree", parents[0], parents[1])
            merged_tree = (
                merged.stdout.split()[0] if merged.returncode == 0 and merged.stdout else None
            )
            tree = _git("rev-parse", f"{cur}^{{tree}}")
            cur_tree = tree.stdout.strip() if tree.returncode == 0 else None
            kept, why = update_from_main(parents, parents[0], on_main, merged_tree, cur_tree)
            if not kept:
                return False, why
        if _same_commit(parents[0], target):
            return True, why
        cur = parents[0]
    return False, "the new head does not sit on the commit that passed review"


def _gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def _pr_comments(repo, n):
    out = _gh(
        "api",
        f"repos/{repo}/issues/{n}/comments?per_page=100",
        "--paginate",
        "--jq",
        ".[] | {body, created_at} | tojson",
    )
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def run(repo, n, before, after, classify=classify):
    pr = json.loads(_gh("api", f"repos/{repo}/pulls/{n}"))
    labels = {lbl.get("name") for lbl in pr.get("labels", [])}
    if PASSED not in labels:
        print(f"PR #{n} carries no '{PASSED}': nothing to do.")
        return False
    reviewed, reviewed_at = reviewed_commit_from_comments(_pr_comments(repo, n))
    base = reviewed or before
    kept, why = (
        classify(base, after, reviewed_at=reviewed_at)
        if reviewed_at is not None
        else classify(base, after)
    )
    if kept:
        print(f"PR #{n} keeps '{PASSED}': {why}.")
        return False
    _gh("api", "-X", "DELETE", f"repos/{repo}/issues/{n}/labels/{PASSED}")
    body = (
        "**Review pass removed** (HIR-1017): a commit was pushed after this pull request "
        f"passed review ({after[:7]}), and {why}. It no longer merges on the old pass; it "
        "needs a fresh review. A plain update of the branch from main keeps the pass."
    )
    _gh("api", "-X", "POST", f"repos/{repo}/issues/{n}/comments", "-f", f"body={body}")
    print(f"PR #{n}: removed '{PASSED}': {why}.")
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    args = ap.parse_args(argv)
    try:
        run(args.repo, args.pr, args.before, args.after)
    except subprocess.CalledProcessError as e:
        print(f"GitHub call failed: {' '.join(e.cmd)}\n{e.stderr}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
