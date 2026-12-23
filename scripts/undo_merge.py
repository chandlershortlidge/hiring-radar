"""Undo a merge: revert one merged pull request on a new branch and open the undo PR.

AGENTS.md "Undoing a merge" (HIR-597). Run by .github/workflows/undo-merge.yml
("Undo a merge", started by hand or by an agent with `gh workflow run undo-merge.yml
-f pr=N -f reason="..."`). Who may run it: Chandler, or an agent acting on a ticket that
names the pull request; the undo PR's body records who started it and why.

Does, for pull request N:

1. find its merge commit (the PR must be merged);
2. read the `merge/pr-N` tag the merge log wrote, if there is one, for the facts; without
   a tag, the migration flag comes from the PR's own file list;
3. **refuse when the PR added or changed a migration** (the database layout), unless
   started with `allow_migrations=true`: reverting code does not undo data. The refusal
   names the backup taken just before that deploy, which is what to restore first;
4. `git revert -m 1 --no-edit <merge sha>` on a new branch `undo/pr-N` from main. A
   conflict fails the job and names the files: the fix is a person's or a worker's, never
   a blind resolution here;
5. push the branch and open a PR titled `Undo #N: <original title>` with the label `undo`,
   both with Chandler's token (UNDO_PR_TOKEN), so the checks and the merger fire as for any
   PR. The merger (scripts/merge_reviewed.py) merges it with no reviewer once the tests are
   green, but only when the PR's tree is byte-for-byte what a clean revert produces;
6. wait for the checks and, when another merge landed on main meanwhile, redo the revert on
   the new main (up to three times).

Does NOT: merge anything, deploy, touch stored data, or restore a backup.

    python3 scripts/undo_merge.py --repo OWNER/REPO --pr N --actor chandler --reason "..."
                                 [--allow-migrations]
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from merge_log import TAG_PREFIX, migration_files, parse_tag_message

UNDO_LABEL = "undo"
BRANCH_PREFIX = "undo/pr-"
BOT_NAME = "github-actions[bot]"
# The bot's real noreply address. One digit wrong (the drill of 3 Dec 2026 had 41898283) and
# GitHub links the commit to no account, and the ruleset then wants an extra approval for an
# "unattributed" change: the undo PR sits blocked with every check green.
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def refusal(tag_facts, files, allow_migrations):
    """None when the undo may go ahead; otherwise the one-paragraph reason it may not.

    `tag_facts` is the parsed `merge/pr-N` tag ({} when there is none); `files` the PR's
    changed files, used when the tag is missing.
    """
    if allow_migrations:
        return None
    flag = tag_facts.get("migration")
    if flag is not None:
        touched = not flag.startswith("no")
        detail = flag
    else:
        found = migration_files(files)
        touched = bool(found)
        detail = f"yes ({', '.join(found)})" if found else "no"
    if not touched:
        return None
    backup = tag_facts.get("backup", "unknown")
    return (
        f"Refused: this pull request changed the database layout (migration: {detail}). "
        "Reverting the code does not undo what the migration did to the data. Restore the "
        f"backup taken just before it went live first — {backup} — then start this job "
        "again with allow_migrations=true if the revert is still wanted."
    )


def undo_title(pr, original_title):
    return f"Undo #{pr}: {original_title}"


def pr_body(pr, tag_facts, actor, reason, allow_migrations):
    """The undo PR's description: the tag's facts, who started the job and why."""
    lines = [
        f"Reverts the merge of #{pr} with a clean `git revert -m 1`; nothing else is changed.",
        "",
    ]
    if tag_facts:
        lines.append("Facts from the merge log tag:")
        lines += [f"- {k}: {v}" for k, v in tag_facts.items()]
    else:
        lines.append(
            f"No `{TAG_PREFIX}{pr}` tag was found for this merge (it predates the merge log)."
        )
    lines += ["", f"Started by: {actor}", f"Why: {reason or '(no reason given)'}"]
    if allow_migrations:
        lines += [
            "",
            (
                "Started with allow_migrations=true: the person who started it has read the "
                "refusal and restores the backup themselves if needed."
            ),
        ]
    lines += [
        "",
        f"Undoes: #{pr}",
        "",
        (
            "The merger merges this on its own, with no reviewer, once the tests are green and "
            "its tree is exactly what a clean revert produces. If it is not, it waits for a "
            "review like any other pull request."
        ),
    ]
    return "\n".join(lines) + "\n"


# --- the run (subprocess; nothing above this line touches git or GitHub) -------------------


REQUIRED_CHECKS = ("Python tests", "Frontend build", "Rules gate")
CHECKS_WAIT_S = 20 * 60
CHECKS_POLL_S = 30


def checks_finished(check_runs):
    """True once every required check has a completed run on the commit."""
    done = {c["name"] for c in check_runs.get("check_runs", []) if c.get("status") == "completed"}
    return all(name in done for name in REQUIRED_CHECKS)


def wait_for_checks(fetch, sleep=time.sleep, limit=CHECKS_WAIT_S, poll=CHECKS_POLL_S):
    """Poll `fetch()` (the commit's check-runs) until the required checks finished or
    `limit` seconds passed. Returns whether they finished."""
    waited = 0
    while True:
        if checks_finished(fetch()):
            return True
        if waited >= limit:
            return False
        sleep(poll)
        waited += poll


def _run(*cmd, check=True):
    return subprocess.run(cmd, check=check, capture_output=True, text=True)


def _gh(*args):
    return _run("gh", *args).stdout


def revert_onto_main(n, sha, branch):
    """One fresh revert commit of merge `sha` on top of origin/main, force-pushed to `branch`.
    False (with the conflict named) when the revert does not apply cleanly."""
    _run("git", "checkout", "-q", "-B", branch, "origin/main")
    rev = _run("git", "revert", "-m", "1", "--no-edit", sha, check=False)
    if rev.returncode != 0:
        conflicted = _run("git", "diff", "--name-only", "--diff-filter=U").stdout.split()
        _run("git", "revert", "--abort", check=False)
        print(
            f"::error::the revert of #{n} does not apply cleanly to main; files in conflict: "
            f"{', '.join(conflicted) or '(none listed)'}. A person or a worker resolves it on a branch "
            "of their own; this job changes nothing."
        )
        return False
    _run("git", "push", "-q", "-f", "origin", f"HEAD:refs/heads/{branch}")
    return True


ATTEMPTS = 3  # revert, check, merge: redone when main moved meanwhile
MERGE_WAIT_S = 5 * 60
MERGE_POLL_S = 20


COMPARE_MAX_FILES = 300


def needs_redo_on_main(pr_files, compare):
    """True when main moved past the undo PR's commit and changed a file the undo touches
    (or GitHub's compare file list may be cut short). With GitHub's up-to-date rule off,
    GitHub reports such an undo PR as 'clean' rather than 'behind', so the undo job checks
    file overlap itself and redoes the revert on the new main (HIR-1209)."""
    if not compare or compare.get("ahead_by", 0) <= 0:
        return False
    listed = compare.get("files")
    if listed is None or len(listed) >= COMPARE_MAX_FILES:
        return True
    main_files = set()
    for f in listed:
        main_files.add(f["filename"])
        if f.get("previous_filename"):
            main_files.add(f["previous_filename"])
    return bool(set(pr_files) & main_files)


def watch_pr(fetch, sleep=time.sleep, limit=MERGE_WAIT_S, poll=MERGE_POLL_S, needs_redo=None):
    """After the merger was started: 'merged', or the PR's mergeable_state once it settles
    ('behind' = main moved and this undo must be redone; 'blocked' = a check or rule says no),
    or 'unknown' at the limit.

    With GitHub's up-to-date rule off, GitHub reports a behind undo PR as 'clean' rather than
    'behind' (HIR-1209). When `needs_redo(pr)` returns True (main changed a file the undo
    touches), this returns 'behind' so the caller redoes the revert on the new main."""
    waited = 0
    while True:
        pr = fetch()
        if pr.get("merged"):
            return "merged"
        state = pr.get("mergeable_state")
        if state == "behind":
            return "behind"
        if needs_redo is not None and needs_redo(pr):
            return "behind"
        if waited >= limit:
            return state or "unknown"
        sleep(poll)
        waited += poll


def tag_facts_for(pr):
    out = _run("git", "tag", "-l", "--format=%(contents)", f"{TAG_PREFIX}{pr}").stdout
    return parse_tag_message(out) if out.strip() else {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--actor", required=True, help="who started the job (github.actor)")
    ap.add_argument("--reason", default="")
    ap.add_argument("--allow-migrations", action="store_true")
    args = ap.parse_args(argv)
    n = args.pr

    info = json.loads(_gh("api", f"repos/{args.repo}/pulls/{n}"))
    if not info.get("merged") or not info.get("merge_commit_sha"):
        print(f"::error::#{n} is not a merged pull request; nothing to undo")
        return 2
    sha = info["merge_commit_sha"]
    title = info.get("title", f"pull request {n}")

    _run("git", "fetch", "-q", "--tags", "--force", "origin", "main", sha)
    facts = tag_facts_for(n)
    files = _gh(
        "api", f"repos/{args.repo}/pulls/{n}/files", "--paginate", "--jq", ".[].filename"
    ).splitlines()
    why_not = refusal(facts, files, args.allow_migrations)
    if why_not:
        print(f"::error::{why_not}")
        return 3

    branch = f"{BRANCH_PREFIX}{n}"
    _run("git", "config", "user.name", BOT_NAME)
    _run("git", "config", "user.email", BOT_EMAIL)
    if not revert_onto_main(n, sha, branch):
        return 4

    body = pr_body(n, facts, args.actor, args.reason, args.allow_migrations)
    # The label is created once if the repository does not have it yet; a 422 means it exists.
    _run(
        "gh",
        "api",
        "-X",
        "POST",
        f"repos/{args.repo}/labels",
        "-f",
        f"name={UNDO_LABEL}",
        "-f",
        "color=d93f0b",
        "-f",
        "description=A revert opened by the Undo a merge job",
        check=False,
    )
    created = json.loads(
        _gh(
            "api",
            "-X",
            "POST",
            f"repos/{args.repo}/pulls",
            "-f",
            "base=main",
            "-f",
            f"head={branch}",
            "-f",
            f"title={undo_title(n, title)}",
            "-f",
            f"body={body}",
        )
    )
    num = created["number"]
    _gh(
        "api",
        "-X",
        "POST",
        f"repos/{args.repo}/issues/{num}/labels",
        "-f",
        f"labels[]={UNDO_LABEL}",
    )
    # The push and the PR were made with Chandler's token (undo-merge.yml), so GitHub treats
    # this as an ordinary PR: the tests and the rules gate start on their own and the merger
    # listens for them. (With the workflow's own token nothing fires and GitHub counts no
    # check on the PR, however green — the drill of 3 Dec 2026.) The job now only waits, and
    # starts the merger once more by hand as a belt and braces.
    print(f"opened #{num} ({undo_title(n, title)}) with label '{UNDO_LABEL}' on {branch}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"undo_pr={num}\n")
    by_hand = f"gh workflow run merge-reviewed.yml -f pr={num}"
    for attempt in range(1, ATTEMPTS + 1):
        checks_path = f"repos/{args.repo}/commits/{_run('git', 'rev-parse', 'HEAD').stdout.strip()}/check-runs"
        done = wait_for_checks(lambda p=checks_path: json.loads(_gh("api", p)))
        if not done:
            print(
                f"::warning::the required checks on {branch} did not all finish in {CHECKS_WAIT_S // 60} "
                f"minutes; start the merger by hand once they do: {by_hand}"
            )
            return 0
        _gh(
            "workflow",
            "run",
            "merge-reviewed.yml",
            "--repo",
            args.repo,
            "--ref",
            "main",
            "-f",
            f"pr={num}",
        )
        print(f"required checks finished; merger started for #{num} (attempt {attempt})")

        def _needs_redo(pr_data):
            head = (pr_data.get("head") or {}).get("sha")
            if not head:
                return False
            base = (pr_data.get("base") or {}).get("ref", "main")
            cmp_data = json.loads(_gh("api", f"repos/{args.repo}/compare/{head}...{base}"))
            return needs_redo_on_main(files, cmp_data)

        outcome = watch_pr(
            lambda: json.loads(_gh("api", f"repos/{args.repo}/pulls/{num}")),
            needs_redo=_needs_redo,
        )
        if outcome == "merged":
            print(f"#{num} merged: the undo of #{n} is on main and deploys now")
            return 0
        if outcome != "behind" or attempt == ATTEMPTS:
            print(
                f"::warning::#{num} is '{outcome}' and not merged; the merger's run says why. "
                f"Once it is fixed: {by_hand}"
            )
            return 0
        # Another merge landed on main while the checks ran, and main requires branches to be
        # up to date. Redo the revert on the new main (one fresh commit, so the merger's
        # clean-revert check still holds) and run the checks again.
        print(
            f"#{num} fell behind main; redoing the revert on the new main (attempt {attempt + 1})"
        )
        _run("git", "fetch", "-q", "origin", "main")
        if not revert_onto_main(n, sha, branch):
            return 4
        # The force-push with Chandler's token is a `synchronize` event: the checks rerun.
    return 0


if __name__ == "__main__":
    sys.exit(main())
