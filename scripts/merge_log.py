"""The merge log: a git tag per merge into main, and a line on the Linear ticket "Merge log".

AGENTS.md "Undoing a merge" (HIR-597). Run by .github/workflows/site-watch.yml once per
release, after the robot visitor's verdict, in deploy mode — whether the site stayed up or
was rolled back. Never by hand in normal use.

Does: walk main's first-parent history from the deployed commit back to the last merge
that already has a `merge/pr-N` tag, and for each merge commit on the way:

- read the nine facts: when it merged, what changed (the pull request's title), the ticket
  and the pull request, whether it touched the agents' rules, whether it touched the
  database layout (a migration), whether the site stayed up, was rolled back, or the
  rollback failed too (HIR-970), the backup taken just before the deploy, the exact command
  to undo it, and whether it touched what
  the model is spent on (the extractor, the pipeline, the skill list, the feed list, a
  prompt or threshold under evals/);
- create the annotated tag `merge/pr-N` on the merge commit with those facts as
  `key: value` lines, and push it — the tag is the source of truth;
- post the same facts as one comment on the open Linear ticket titled **Merge log**,
  creating that ticket once if it is missing (like the "Lead agent log");
- read whether it removed or switched off a test (HIR-630): the `tests` line, from the
  pull request's patches, by the same reading the "Rules gate" check uses;
- when the merge touched the rules, a migration or spend (HIR-608), or removed a test
  (HIR-630): also post the facts,
  one plain sentence per flag and the undo command as a comment on the Linear ticket
  **Risky merges** — assigned to Chandler, urgent, created once if missing — so he hears
  about it the same day. A notice, not a stop: nothing waits for him.

A merge that already has its tag is skipped, so running twice changes nothing. A pull
request titled `Undo #N: ...` gets an extra `undoes: #N` line. Before the first tag exists,
only the newest merge is logged: the history before this script is not back-filled.

If a Linear write (the log or the alert) fails, the script raises after the tag is pushed,
so the workflow goes red and nothing is lost: the next run skips the tagged merge, and the
tag has the facts.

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
from rules_gate import matched_paths, removed_tests  # noqa: E402
from site_watch_ticket import CHANDLER_ID  # noqa: E402

TAG_PREFIX = "merge/pr-"
LOG_TITLE = "Merge log"
ALERT_TITLE = "Risky merges"
TEAM_ID = "536d7e60-8726-44aa-9e3a-b273910d72d5"  # Hiring-radar
PROJECT_ID = "8d3f9ae9-c441-43ef-9714-3fbc2bbbebcf"  # Roadmap: launch → Advisor
LOG_DESCRIPTION = (
    "One comment per merge into main, written by GitHub after each deploy (HIR-597). "
    "The git tag `merge/pr-N` on each merge commit carries the same facts and is the "
    "source of truth. To undo a merge: `gh workflow run undo-merge.yml -f pr=N`."
)
ALERT_DESCRIPTION = (
    "One comment per merge that touched the agents' own rules, the database layout "
    "(a migration) or what the model is spent on, or that removed or switched off a "
    "test, written by GitHub after each deploy (HIR-608, HIR-630). A notice, not a "
    "stop: the merge is live. Each comment ends with the one command that undoes it. "
    'Ordinary merges are only on the "Merge log" ticket.'
)
# What the model is spent on (HIR-608): the extractor and its prompt, the pipeline, the
# skill list, the feed list, and any prompt or threshold file under evals/.
SPEND_PATHS = ("app/extract.py", "app/pipeline.py", "taxonomy/skills.json", "config/feeds.json")
SPEND_EVALS = re.compile(r"^evals/.*(prompt|threshold)[^/]*$", re.IGNORECASE)
# One plain sentence per flag, for the alert.
RISK_SENTENCES = {
    "rules": "It changed the agents' own rules: what they may do without you has changed.",
    "migration": "It changed the database layout: reverting the code does not put the data back.",
    "spend": "It changed what the model is spent on: the next reads can cost more or read differently.",
    "tests": (
        "It removed or switched off tests: the reviewer found the ticket explains why, "
        "but nothing checks that behaviour any more."
    ),
}
# How far back one run looks when it finds no tagged merge: only the newest merge, so the
# first run after this lands does not tag months of history.
MERGE_SUBJECT = re.compile(r"^Merge pull request #(\d+) from (\S+)")
UNDO_TITLE = re.compile(r"^Undo #(\d+)\b")
TICKET_IN_BRANCH = re.compile(r"\bhir-(\d+)\b", re.IGNORECASE)
MIGRATION = re.compile(r"^app/migrations/[^/]+\.sql$")
# The nine facts, in the order they are written. `undoes` and `run` are extra lines.
# `spend` comes last, so the lines before it read as they did before HIR-608. `tests`
# (HIR-630) is written after them, always, like `run`: yes with the test names, or no.
FACT_KEYS = (
    "merged",
    "change",
    "ticket",
    "pr",
    "rules",
    "migration",
    "site",
    "backup",
    "undo",
    "spend",
)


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


def spend_files(files):
    """The files in a changed-file list that decide what the model is spent on."""
    return sorted(
        {f.strip() for f in files if f.strip() in SPEND_PATHS or SPEND_EVALS.match(f.strip())}
    )


def _name(f):
    return f if isinstance(f, str) else f.get("filename", "")


def tests_fact(files):
    """`yes (<what was removed>; ...)` when the merge removed or switched off a test, else
    `no`. `files` is GitHub's file list with patches; a bare file name carries neither patch
    nor status, so it never counts as a removal (HIR-630)."""
    dicts = [f if isinstance(f, dict) else {"filename": f, "patch": ""} for f in files]
    found = removed_tests(dicts)
    return f"yes ({'; '.join(found)})" if found else "no"


def facts(repo, pr, branch, title, merged_at, files, outcome, backup, run_url):
    """The facts for one merge, as an ordered dict of plain `key: value` strings. `files`
    is GitHub's file list: dicts with filename, status and patch, or bare file names."""
    tests = tests_fact(files)
    files = [_name(f) for f in files]
    rules = matched_paths(files)
    migrations = migration_files(files)
    spend = spend_files(files)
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
        "spend": f"yes ({', '.join(spend)})" if spend else "no",
        "tests": tests,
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


def risk_flags(f):
    """The flags that make a merge risky (HIR-608, HIR-630), in RISK_SENTENCES order: those
    of `rules`, `migration`, `spend` and `tests` whose fact starts with "yes"."""
    return [k for k in RISK_SENTENCES if str(f.get(k, "no")).startswith("yes")]


def alert_body(f):
    """The comment for the "Risky merges" ticket: the facts, one plain sentence per flag,
    and the undo command. Empty string when the merge is not risky."""
    flags = risk_flags(f)
    if not flags:
        return ""
    why = "\n".join(f"- {RISK_SENTENCES[k]}" for k in flags)
    return f"{comment_body(f)}\n\n**Why this is on your desk**\n{why}\n\nTo undo it: `{f['undo']}`"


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
        out = _run(
            "git",
            "log",
            "--first-parent",
            "--merges",
            f"-n{limit}",
            "--format=%H%x00%s%x00%cI",
            sha,
        )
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
        """GitHub's file list with patches (filename, status, patch, previous_filename), so
        the `tests` fact can see a removed test as the "Rules gate" check does."""
        out = _run(
            "gh",
            "api",
            f"repos/{self.repo}/pulls/{n}/files",
            "--paginate",
            "--jq",
            ".[] | {filename, status, previous_filename, patch} | tojson",
        )
        return [json.loads(line) for line in out.splitlines() if line.strip()]


class Linear(_Linear):
    """repair_report's client plus: find or create the one open "Merge log" ticket, and the
    one open "Risky merges" ticket (HIR-608), and comment on them."""

    def issue_for(self, title, description, assignee=None, priority=None):
        """The id of the open issue with this exact title, created once if missing (the
        `file()` pattern of site_watch_ticket.py, always commenting again)."""
        d = self.q(
            """query($team: ID!, $title: String!) {
            issues(first: 1, filter: {team: {id: {eq: $team}}, title: {eq: $title},
                   state: {type: {nin: ["completed", "canceled"]}}}) { nodes { id identifier } } }""",
            team=TEAM_ID,
            title=title,
        )
        nodes = d["issues"]["nodes"]
        if nodes:
            return nodes[0]["id"]
        fields = {
            "teamId": TEAM_ID,
            "projectId": PROJECT_ID,
            "title": title,
            "description": description,
        }
        if assignee:
            fields["assigneeId"] = assignee
        if priority is not None:
            fields["priority"] = priority
        lbl = self.q(
            """query($name: String!) { issueLabels(first: 1, filter: {name: {eq: $name}}) { nodes { id } } }""",
            name="attended",
        )["issueLabels"]["nodes"]
        if lbl:
            fields["labelIds"] = [lbl[0]["id"]]
        d = self.q(
            """mutation($input: IssueCreateInput!) { issueCreate(input: $input) { issue { id identifier } } }""",
            input=fields,
        )
        return d["issueCreate"]["issue"]["id"]

    def log_issue(self):
        return self.issue_for(LOG_TITLE, LOG_DESCRIPTION)

    def alert_issue(self):
        return self.issue_for(ALERT_TITLE, ALERT_DESCRIPTION, assignee=CHANDLER_ID, priority=1)

    def _comment(self, issue, body):
        self.q(
            "mutation($issue: String!, $body: String!) { commentCreate(input: {issueId: $issue, body: $body}) { success } }",
            issue=issue,
            body=body,
        )

    def log(self, body):
        self._comment(self.log_issue(), body)

    def alert(self, body):
        self._comment(self.alert_issue(), body)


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
        f = facts(
            repo,
            pr,
            branch,
            info.get("title", subject),
            date,
            github.files(pr),
            outcome,
            backup,
            run_url,
        )
        git.tag_and_push(name, msha, tag_message(f))
        log(f"tagged {name} on {msha[:7]}")
        done.append(name)
        # After the push: a Linear failure here raises and the workflow goes red, but the
        # tag is already the record.
        linear.log(comment_body(f))
        log(f"logged {name} on the '{LOG_TITLE}' ticket")
        alert = alert_body(f)
        if alert:
            # Same rule: a failure here is loud (the run goes red), and the tag already
            # holds the facts.
            linear.alert(alert)
            log(f"alerted {name} on the '{ALERT_TITLE}' ticket ({', '.join(risk_flags(f))})")
    if not done:
        log("no new merge to log")
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True, help="the commit the release deployed (or tried to)")
    # rollback-failed: the release failed and the rollback did not complete (HIR-970).
    ap.add_argument("--outcome", choices=["up", "rolled-back", "rollback-failed"], required=True)
    ap.add_argument("--backup", default="unknown")
    ap.add_argument("--run-url", required=True)
    args = ap.parse_args(argv)
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        print("LINEAR_API_KEY is not set: nothing tagged, nothing logged", file=sys.stderr)
        return 2
    run(
        args.repo,
        args.sha,
        args.outcome,
        args.backup,
        args.run_url,
        Git(),
        GitHub(args.repo),
        Linear(key),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
