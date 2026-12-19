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

The chain holds by induction: the label is checked at every push, so when it is still on,
the head before this push was either the reviewed one or a branch update on top of it.

Usage (from the workflow):
    python3 scripts/drop_stale_pass.py --repo OWNER/REPO --pr N --before SHA --after SHA

Exit 0 whether or not it removed the label; exit 1 only when a GitHub call failed.
Standard library only.
"""

import argparse
import json
import subprocess
import sys

PASSED = "review-passed"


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


def classify(before, after, main="origin/main"):
    """(kept, why) for the push from `before` to `after`, read from the local clone. Any
    git command that fails counts against the push: in doubt, the PR is reviewed again."""
    if _git("fetch", "-q", "origin", after, "main").returncode != 0:
        return False, "the pushed commit could not be read"
    out = _git("rev-list", "--parents", "-n", "1", after)
    if out.returncode != 0:
        return False, "the pushed commit could not be read"
    parents = out.stdout.split()[1:]
    if len(parents) != 2:
        return update_from_main(parents, before, False, None, None)
    on_main = _git("merge-base", "--is-ancestor", parents[1], main).returncode == 0
    merged = _git("merge-tree", "--write-tree", parents[0], parents[1])
    merged_tree = merged.stdout.split()[0] if merged.returncode == 0 and merged.stdout else None
    tree = _git("rev-parse", f"{after}^{{tree}}")
    after_tree = tree.stdout.strip() if tree.returncode == 0 else None
    return update_from_main(parents, before, on_main, merged_tree, after_tree)


def _gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def run(repo, n, before, after, classify=classify):
    pr = json.loads(_gh("api", f"repos/{repo}/pulls/{n}"))
    labels = {lbl.get("name") for lbl in pr.get("labels", [])}
    if PASSED not in labels:
        print(f"PR #{n} carries no '{PASSED}': nothing to do.")
        return False
    kept, why = classify(before, after)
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
