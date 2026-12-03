"""The merge log: a git tag per merge into main, and a line on the Linear ticket "Merge log".

AGENTS.md "Undoing a merge" (HIR-597). Run by .github/workflows/site-watch.yml once per
release, after the robot visitor's verdict, in deploy mode — whether the site stayed up or
was rolled back. Never by hand in normal use.

Does: walk main's first-parent history from the deployed commit back to the last merge
that already has a `merge/pr-N` tag, and for each merge commit on the way:

- read the eight facts: when it merged, what changed (the pull request's title), the ticket
  and the pull request, whether it touched the agents' rules, whether it touched the
  database layout (a migration), whether the site stayed up or was rolled back, the backup
  taken just before the deploy, and the exact command to undo it;
- create the annotated tag `merge/pr-N` on the merge commit with those facts as
  `key: value` lines, and push it — the tag is the source of truth;
- post the same facts as one comment on the open Linear ticket titled **Merge log**,
  creating that ticket once if it is missing (like the "Lead agent log").

A merge that already has its tag is skipped, so running twice changes nothing. A pull
request titled `Undo #N: ...` gets an extra `undoes: #N` line. Before the first tag exists,
only the newest merge is logged: the history before this script is not back-filled.

If the Linear write fails, the script raises after the tag is pushed, so the workflow goes
red and nothing is lost: the next run skips the tagged merge, and the tag has the facts.

Does NOT: merge, revert or deploy anything; call a model; touch stored data.

    python3 scripts/merge_log.py --repo OWNER/REPO --sha <deployed sha> --outcome up \\
        --backup gs://bucket/db/hiring-radar-2026-12-03T100000Z.db.gz --run-url https://...
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repair_report import Linear as _Linear  # noqa: E402
from rules_gate import matched_paths  # noqa: E402

TAG_PREFIX = "merge/pr-"
LOG_TITLE = "Merge log"
TEAM_ID = "536d7e60-8726-44aa-9e3a-b273910d72d5"  # Hiring-radar
PROJECT_ID = "8d3f9ae9-c441-43ef-9714-3fbc2bbbebcf"  # Roadmap: launch → Advisor
LOG_DESCRIPTION = ("One comment per merge into main, written by GitHub after each deploy (HIR-597). "
                   "The git tag `merge/pr-N` on each merge commit carries the same facts and is the "
                   "source of truth. To undo a merge: `gh workflow run undo-merge.yml -f pr=N`.")
# How far back one run looks when it finds no tagged merge: only the newest merge, so the
# first run after this lands does not tag months of history.
MERGE_SUBJECT = re.compile(r"^Merge pull request #(\d+) from (\S+)")
UNDO_TITLE = re.compile(r"^Undo #(\d+)\b")
TICKET_IN_BRANCH = re.compile(r"\bhir-(\d+)\b", re.IGNORECASE)
MIGRATION = re.compile(r"^app/migrations/[^/]+\.sql$")
# The eight facts, in the order they are written. `undoes` and `run` are extra lines.
FACT_KEYS = ("merged", "change", "ticket", "pr", "rules", "migration", "site", "backup", "undo")


def parse_merge_subject(subject):
    """(pr number, branch) from a merge commit's subject; None for anything else."""
    m = MERGE_SUBJECT.match(subject or "")
    return (int(m.group(1)), m.group(2)) if m else None


def ticket_from_branch(branch):
    """'HIR-597' from 'chandlershortlidge/hir-597-merge-log'; None when the branch names none."""
    m = TICKET_IN_BRANCH.search(branch or "")
    return f"HIR-{m.group(1)}" if m else None


def undo_command(pr):
    return f"gh workflow run undo-merge.yml -f pr={pr}"


def migration_files(files):
    return sorted({f.strip() for f in files if MIGRATION.match(f.strip())})


def facts(repo, pr, branch, title, merged_at, files, outcome, backup, run_url):
    """The eight facts for one merge, as an ordered dict of plain `key: value` strings."""
    rules = matched_paths(files)
    migrations = migration_files(files)
    out = {
        "merged": merged_at,
        "change": title,
        "ticket": ticket_from_branch(branch) or "none",
        "pr": f"#{pr} https://github.com/{repo}/pull/{pr}",
        "rules": f"yes ({', '.join(rules)})" if rules else "no",
        "migration": f"yes ({', '.join(migrations)})" if migrations else "no",
        "site": outcome,
        "backup": backup or "unknown",
        "undo": undo_command(pr),
    }
    undone = UNDO_TITLE.match(title or "")
    if undone:
        out["undoes"] = f"#{undone.group(1)}"
    out["run"] = run_url
    return out


def tag_message(f):
    return "\n".join(f"{k}: {v}" for k, v in f.items()) + "\n"


def comment_body(f):
    head = f"**{f['pr'].split()[0]} — {f['change']}**"
    if "undoes" in f:
        head += f" (undoes {f['undoes']})"
    rows = "\n".join(f"- {k}: {v}" for k, v in f.items() if k not in ("change", "run"))
    return f"{head}\n\n{rows}\n\n[Run]({f['run']})"


def parse_tag_message(text):
    """`key: value` lines back into a dict (the undo job reads a tag this way)."""
    out = {}
    for line in (text or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


# --- git and GitHub ------------------------------------------------------------------------


def _run(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


class Git:
    """The few git calls the log needs; a test replaces the whole class."""

    def merges_first_parent(self, sha, limit=200):
        """[(sha, subject, committer date ISO)] newest first, first-parent from `sha`."""
        out = _run("git", "log", "--first-parent", "--merges", f"-n{limit}",
                   "--format=%H%x00%s%x00%cI", sha)
        return [tuple(line.split("\0")) for line in out.splitlines() if line]

    def tags(self):
        return set(_run("git", "tag", "--list", f"{TAG_PREFIX}*").split())

    def tag_and_push(self, name, sha, message):
        _run("git", "tag", "-a", name, "-m", message, sha)
        _run("git", "push", "origin", f"refs/tags/{name}")


class GitHub:
    def __init__(self, repo):
        self.repo = repo

    def pull(self, n):
        return json.loads(_run("gh", "api", f"repos/{self.repo}/pulls/{n}"))

    def files(self, n):
        out = _run("gh", "api", f"repos/{self.repo}/pulls/{n}/files", "--paginate", "--jq", ".[].filename")
        return out.splitlines()


class Linear(_Linear):
    """repair_report's client plus: find or create the one open "Merge log" ticket."""

    def log_issue(self):
        d = self.q("""query($team: ID!, $title: String!) {
            issues(first: 1, filter: {team: {id: {eq: $team}}, title: {eq: $title},
                   state: {type: {nin: ["completed", "canceled"]}}}) { nodes { id identifier } } }""",
                   team=TEAM_ID, title=LOG_TITLE)
        nodes = d["issues"]["nodes"]
        if nodes:
            return nodes[0]["id"]
        fields = {"teamId": TEAM_ID, "projectId": PROJECT_ID, "title": LOG_TITLE, "description": LOG_DESCRIPTION}
        lbl = self.q("""query($name: String!) { issueLabels(first: 1, filter: {name: {eq: $name}}) { nodes { id } } }""",
                     name="attended")["issueLabels"]["nodes"]
        if lbl:
            fields["labelIds"] = [lbl[0]["id"]]
        d = self.q("""mutation($input: IssueCreateInput!) { issueCreate(input: $input) { issue { id identifier } } }""",
                   input=fields)
        return d["issueCreate"]["issue"]["id"]

    def log(self, body):
        issue = self.log_issue()
        self.q("mutation($issue: String!, $body: String!) { commentCreate(input: {issueId: $issue, body: $body}) { success } }",
               issue=issue, body=body)


# --- the run -------------------------------------------------------------------------------


def merges_to_log(merges, tagged):
    """The merges from `merges` (newest first) down to, not including, the first one that
    already has its tag. With no tag anywhere yet, only the newest merge."""
    out = []
    for sha, subject, date in merges:
        parsed = parse_merge_subject(subject)
        if parsed and f"{TAG_PREFIX}{parsed[0]}" in tagged:
            break
        out.append((sha, subject, date))
        if not tagged:
            break
    return out


def run(repo, sha, outcome, backup, run_url, git, github, linear, log=print):
    """Tag and log every untagged merge the release at `sha` covered. Returns the tag names."""
    tagged = git.tags()
    done = []
    # Oldest first, so the log reads in merge order and a failure leaves the older ones done.
    for msha, subject, date in reversed(merges_to_log(git.merges_first_parent(sha), tagged)):
        parsed = parse_merge_subject(subject)
        if not parsed:
            log(f"{msha[:7]}: not a pull-request merge ({subject}); not logged")
            continue
        pr, branch = parsed
        name = f"{TAG_PREFIX}{pr}"
        if name in tagged:
            log(f"{name} exists; skipped")
            continue
        info = github.pull(pr)
        f = facts(repo, pr, branch, info.get("title", subject), date, github.files(pr), outcome, backup, run_url)
        git.tag_and_push(name, msha, tag_message(f))
        log(f"tagged {name} on {msha[:7]}")
        done.append(name)
        # After the push: a Linear failure here raises and the workflow goes red, but the
        # tag is already the record.
        linear.log(comment_body(f))
        log(f"logged {name} on the '{LOG_TITLE}' ticket")
    if not done:
        log("no new merge to log")
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True, help="the commit the release deployed (or tried to)")
    ap.add_argument("--outcome", choices=["up", "rolled-back"], required=True)
    ap.add_argument("--backup", default="unknown")
    ap.add_argument("--run-url", required=True)
    args = ap.parse_args(argv)
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        print("LINEAR_API_KEY is not set: nothing tagged, nothing logged", file=sys.stderr)
        return 2
    run(args.repo, args.sha, args.outcome, args.backup, args.run_url, Git(), GitHub(args.repo), Linear(key))
    return 0


if __name__ == "__main__":
    sys.exit(main())
