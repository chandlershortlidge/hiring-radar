"""The paperwork check: what a reviewer used to send back by hand, checked by a script (HIR-1036).

On 17 Dec, live reviews of 14 changes that later shipped bugs spent their send-backs on
paperwork (a missing `Agent:` line, a follow-up with no ticket id) and passed every bug.
So the paperwork moved here, where a script names the fix and the worker makes it before
any review starts, and the reviewer and the bug hunter spend their attention on the code.

It fails, with one plain line per problem and the fix, when:

- the description lacks a section of the pull request template (Decisions taken, Decided
  for you, Needs Chandler, Escalations, Follow-ups, Testing, Risk, How to revert);
- a follow-up names no ticket (`HIR-n`) and does not say "no ticket" and why;
- a commit says `Agent: unnamed-claude-session`: an agent that did not say who it was;
- the ticket (the `hir-n` in the branch name) carries neither `autopilot` nor `attended`;
- the change is one of the two path stops (deleting stored jobs, changing how the score is
  measured; `path_stops` in scripts/merge_reviewed.py, the merger's own reading) and the
  ticket is not approved ahead (the `approved` label and an Authorized section);
- GitHub says the branch collides with main.

It only notes, and does not fail on: a branch merely behind main (the reviewer brings it up
to date; workers do not merge main in), a ticket labelled `attended` (it waits for
Chandler, which is not a fault), a branch with no ticket id (not an agent's pull request),
an undo branch, and a ticket it could not read (no `LINEAR_API_KEY`, or Linear down: the
two ticket checks are skipped and the merger still reads the approval before it merges).

What it leaves to the other checks, on purpose: a removed test's block ("Rules gate"), the
eval table ("Eval gate"), and everything that needs judgement — whether the change does what
the ticket asks, Chandler's list — which stays with the reviewer.

Run by `.github/workflows/rules-gate.yml` from main's copy, never the pull request's
(`pull_request_target`, like the rules gate): a pull request cannot loosen the check that
judges it. A worker runs the same command before asking for review:

    python3 scripts/paperwork_check.py --repo chandlershortlidge/hiring-radar --pr 812

Does NOT: write to GitHub or Linear, label, comment, or decide anything about merging.
`problems` is pure; `main` only gathers its inputs.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SECTIONS = (
    "Decisions taken",
    "Decided for you",
    "Needs Chandler",
    "Escalations",
    "Follow-ups",
    "Testing",
    "Risk",
    "How to revert",
)
UNNAMED = "unnamed-claude-session"
UNNAMED_MARKERS = frozenset({UNNAMED, "unnamed-agent-session"})
AGENT_LINE = re.compile(r"^Agent:\s*(.+?)\s*$", re.MULTILINE)
TICKET_ID = re.compile(r"\bHIR-\d+\b", re.IGNORECASE)
NO_TICKET = re.compile(r"\bno ticket\b", re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HEADING = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
# "**Internal** — text", "**Changes what you'd see:** text", "**Internal**: text"
LABELLED = re.compile(r"^\s*\*\*(.+?)\*\*\s*[:—–-]?\s*(.*)$")
# An item that only says there is nothing to do: "None.", "*None*", "Nothing", "n/a", "No
# follow-ups — all filed", or the word scoped by what follows it: "none beyond this PR",
# "nothing on the dashboard", "None filed", "None while accounts are off". Not "None of the
# tests cover the phone layout" nor "Nothing reads the old column; drop it later": there
# the word is the subject of a sentence that is itself a follow-up (HIR-1201). So the word
# counts as "none" when punctuation, formatting or the end follows it, or a word from
# SCOPING; any other next word ("of", a verb) makes the item a follow-up.
SCOPING = (
    "beyond|from|filed|in|on|for|yet|while|here|known|needed|left|outstanding|to|else|so|"
    "this|at|until|pending|new|now|besides|except|found|remaining|further|more|tracked|open|"
    "that|other|apart|as|planned|required|raised|identified|noted|spotted|after|since|by"
)
NONE_ITEM = re.compile(
    r"^\W*(?:none|nothing|n/a|no follow[- ]?ups?)"
    rf"(?:\W*$|\s*[.!;:,(—–\-*_`]|\s+(?:{SCOPING})\b)",
    re.IGNORECASE,
)


def _load(name: str):
    """A sibling script as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT))
    spec.loader.exec_module(mod)
    return mod


def sections(body: str) -> dict[str, str]:
    """The description's sections by heading (lower case), comments removed. A section runs
    to the next heading of its own level or higher, so its sub-headings and their text are
    part of it ("### Internal" under "## Follow-ups"; HIR-1201). The sub-heading lines are
    kept in the parent's text; each sub-heading is also a section of its own."""
    out: dict[str, str] = {}
    open_: list[tuple[int, str]] = []
    for line in COMMENT.sub("", body or "").splitlines():
        m = HEADING.match(line)
        if m:
            level = len(m.group(1))
            while open_ and open_[-1][0] >= level:
                open_.pop()
            for name in {n for _, n in open_}:
                out[name] += line + "\n"
            current = m.group(2).strip().lower()
            out.setdefault(current, "")
            open_.append((level, current))
            continue
        for name in {n for _, n in open_}:
            out[name] += line + "\n"
    return out


def missing_sections(body: str) -> list[str]:
    have = sections(body)
    return [s for s in SECTIONS if s.lower() not in have]


def _items(text: str) -> list[tuple[str, str]]:
    """(item, item with the text of the bullets it sits under) for each item of `text`.

    An item is a bullet, or the text after a bold label ("**Internal** — ..."). A line
    right after an item that starts neither a bullet nor a label is that item wrapped onto
    the next line, and belongs to it. A bullet indented under another is its child: a
    ticket named by the parent covers it. Free paragraphs, blank-line separated, are not
    items, and a heading ends every list above it.
    """
    found: list[list] = []  # [indent, text, parent index or None]
    stack: list[int] = []  # open bullets, outermost first
    current: int | None = None  # the item a wrapped line belongs to
    for line in text.splitlines():
        if not line.strip():
            current = None
            continue
        if HEADING.match(line):
            stack, current = [], None
            continue
        indent = len(line) - len(line.lstrip())
        m = BULLET.match(line)
        if m:
            while stack and found[stack[-1]][0] >= indent:
                stack.pop()
            found.append([indent, m.group(1).strip(), stack[-1] if stack else None])
            stack.append(len(found) - 1)
            current = len(found) - 1
            continue
        if current is not None and indent > 0:
            found[current][1] += " " + line.strip()
            continue
        m = LABELLED.match(line)
        if m:
            stack = []
            found.append([indent, m.group(2).strip(), None])
            current = len(found) - 1
            continue
        if current is not None:
            found[current][1] += " " + line.strip()
            continue
        stack = []  # a free paragraph ends the list

    has_children = {p for _, _, p in found if p is not None}
    out = []
    for i, (_, item, parent) in enumerate(found):
        label = LABELLED.match(item)
        said = label.group(2).strip() if label else item  # "**Internal** — None." says None
        if label and not said and i not in has_children:
            # A bold bullet with nothing after it and nothing under it is not a label
            # ("- **Internal**" over child bullets): it is the follow-up itself.
            said = label.group(1).strip()
        if not said or NONE_ITEM.match(said):
            continue
        context = [item]
        while parent is not None:
            context.append(found[parent][1])
            parent = found[parent][2]
        out.append((item, " ".join(context)))
    return out


def follow_up_items(text: str) -> list[str]:
    """The items of a Follow-ups section that say something is left to do (see `_items`);
    an item saying only "None" or "Nothing" is not one."""
    return [item for item, _ in _items(text)]


def untracked_follow_ups(body: str) -> list[str]:
    text = sections(body).get("follow-ups", "")
    return [
        item
        for item, context in _items(text)
        if not TICKET_ID.search(context) and not NO_TICKET.search(context)
    ]


def unnamed_commits(commits: list[dict]) -> list[str]:
    """Short shas of commits whose `Agent:` line says the agent did not name itself."""
    bad = []
    for c in commits:
        msg = (c.get("commit") or {}).get("message") or c.get("message") or ""
        if any(a in UNNAMED_MARKERS for a in AGENT_LINE.findall(msg)):
            bad.append((c.get("sha") or "")[:7])
    return bad


def _short(text: str, n: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


PLAYBOOK_PREFIX = "bug-memory/playbook/"
CURATOR_BRANCH_PREFIX = "bug-memory/curate-"
CURATOR_AGENT = re.compile(r"^curator/\S+$", re.IGNORECASE)
CURATOR_FOOTER = "Written by scripts/bug_curator.py curate from "
CURATOR_FOOTER_LINE = re.compile(
    r"^Written by scripts/bug_curator\.py curate from \S+.*$", re.MULTILINE
)
UNDO_BRANCH = re.compile(r"^undo/pr-(\d+)$")


def _is_verified_undo(pr: dict, branch: str, commits: list[dict]) -> bool:
    """True only for bot-made revert PRs: `undo/pr-N`, title `Undo #N`, single `Revert \"...\"` commit."""
    m = UNDO_BRANCH.fullmatch(branch)
    if not m or len(commits) != 1:
        return False
    if not re.match(rf"^Undo #{m.group(1)}\b", pr.get("title") or ""):
        return False
    labels = {lb.get("name") or "" for lb in (pr.get("labels") or ()) if isinstance(lb, dict)}
    if labels and "undo" not in labels:
        return False
    msg = (commits[0].get("commit") or {}).get("message") or commits[0].get("message") or ""
    first_line = msg.splitlines()[0] if msg else ""
    return first_line.startswith('Revert "')


def _is_main_merge_commit(commit: dict, branch: str) -> bool:
    """True only for GitHub's verified `update-branch` merge of `main` into `branch`."""
    parents = commit.get("parents") or ()
    committer = (commit.get("committer") or {}).get("login")
    verified = ((commit.get("commit") or {}).get("verification") or {}).get("verified") is True
    msg = (commit.get("commit") or {}).get("message") or commit.get("message") or ""
    first_line = msg.splitlines()[0] if msg else ""
    return (
        len(parents) == 2
        and committer == "web-flow"
        and verified
        and first_line == f"Merge branch 'main' into {branch}"
    )


def _is_curator_commit(commit: dict) -> bool:
    msg = (commit.get("commit") or {}).get("message") or commit.get("message") or ""
    agents = AGENT_LINE.findall(msg)
    if agents:
        return all(CURATOR_AGENT.match(a) for a in agents)
    body = "\n".join(msg.splitlines()[1:])
    return bool(CURATOR_FOOTER_LINE.search(body))


def playbook_problems(branch: str, commits: list[dict], files: list[dict]) -> list[str]:
    """Fail if any changed/renamed file touches `bug-memory/playbook/` outside a curator PR (HIR-1219)."""
    touched: list[str] = []
    for f in files:
        for key in ("filename", "previous_filename"):
            name = f.get(key) or ""
            if name.startswith(PLAYBOOK_PREFIX) and name not in touched:
                touched.append(name)
    if not touched:
        return []
    who = (
        "Only the bug-memory curator (`scripts/bug_curator.py` on a "
        f"`{CURATOR_BRANCH_PREFIX}<name>` branch, with commits carrying an `Agent: curator/...` line "
        f"or `{CURATOR_FOOTER}...`) may change `{PLAYBOOK_PREFIX}`"
    )
    if not branch.startswith(CURATOR_BRANCH_PREFIX) or len(branch) <= len(CURATOR_BRANCH_PREFIX):
        return [
            f"{who}. This pull request edits {', '.join(touched)} from branch '{branch}'. "
            "Fix: drop the edits under `bug-memory/playbook/` from this branch."
        ]
    non_merge = [c for c in commits if not _is_main_merge_commit(c, branch)]
    bad: list[str] = []
    if not non_merge:
        bad.append("(no curator commits)")
    for c in non_merge:
        if not _is_curator_commit(c):
            bad.append((c.get("sha") or "")[:7] or "(unknown)")
    if bad:
        return [
            f"{who}. This pull request edits {', '.join(touched)}, but commit(s) "
            f"{', '.join(bad)} are not marked as written by the curator. "
            "Fix: commit playbook edits via `scripts/bug_curator.py` (with `Agent: curator/...` "
            f"or the `{CURATOR_FOOTER}...` line)."
        ]
    return []


def problems(
    pr: dict,
    commits: list[dict],
    files: list[dict],
    ticket: dict | None,
    *,
    ticket_error: str | None = None,
    extract_source: str | None = None,
    pipeline_source: str | None = None,
) -> tuple[list[str], list[str]]:
    """(problems, notes) for one pull request. A problem fails the check and says the fix;
    a note is printed only.

    `pr` is GitHub's pull request (`head.ref`, `body`, `mergeable`, `mergeable_state`);
    `commits` GitHub's commit list; `files` its file list with patches; `ticket` the Linear
    issue (`labels.nodes[].name`, `description`) or None when it could not be read, with
    `ticket_error` saying why; `extract_source` and `pipeline_source` the merge base's
    copies of app/extract.py and app/pipeline.py (the copies GitHub's per-file diffs count
    their line numbers from), needed only when the change touches them. None then stops,
    as unreadable (HIR-1201, HIR-1210).
    """
    merger = _load("merge_reviewed")
    out: list[str] = []
    notes: list[str] = []
    branch = (pr.get("head") or {}).get("ref") or ""

    if branch.startswith("undo/"):
        if _is_verified_undo(pr, branch, commits):
            return [], ["an undo branch: the merger checks it against a fresh revert; nothing here"]
        out.extend(playbook_problems(branch, commits, files))
        if out:
            return out, []
        return [], ["an undo branch: the merger checks it against a fresh revert; nothing here"]
    out.extend(playbook_problems(branch, commits, files))
    ticket_id = merger.ticket_of(pr)
    if not ticket_id:
        return out, [
            f"the branch '{branch}' names no ticket, so this is not an agent's pull request"
        ]

    body = pr.get("body") or ""
    gone = missing_sections(body)
    if gone:
        out.append(
            "The description lacks the section(s) "
            + ", ".join(f"'{s}'" for s in gone)
            + ". Fix: add each as a '## ' heading from the pull request template; write 'None' "
            "where there is nothing to say."
        )
    for item in untracked_follow_ups(body):
        out.append(
            f'The follow-up "{_short(item)}" names no ticket. Fix: file it as a ticket and put '
            "its HIR id in the line, or write 'no ticket' in the line and say why it needs none."
        )
    bad = unnamed_commits(commits)
    if bad:
        out.append(
            f"Commit(s) {', '.join(bad)} were made by an agent that did not say who it was "
            f"(their 'Agent:' line reads '{UNNAMED}'). Fix: write your name into the AGENT "
            f"file at the worktree root (for a worker, `echo worker/{ticket_id} > AGENT`), "
            "then run `scripts/name_unnamed_commits.sh`: it renames only this branch's "
            "unnamed commits and leaves main's alone. Then force-push. (For the newest commit "
            f"alone, `HR_AGENT=worker/{ticket_id} git commit --amend --no-edit` does the same.)"
        )

    if ticket is None:
        notes.append(
            f"the ticket {ticket_id} could not be read ({ticket_error or 'no reason given'}), so "
            "its labels and approval were not checked here; the merger still reads the approval"
        )
    else:
        labels = {
            (n.get("name") or "").lower() for n in ((ticket.get("labels") or {}).get("nodes") or ())
        }
        if "manual" in labels:
            notes.append(
                f"{ticket_id} is labelled manual: human-only task; agents do not auto-merge it"
            )
        names = [f.get("filename", "") for f in files]
        patches = {f.get("filename", ""): f.get("patch") for f in files}
        stops = merger.path_stops(names, patches, extract_source, pipeline_source)
        if stops and not merger.approval(ticket):
            out.append(
                "This change needs Chandler's yes on the ticket before it can merge: "
                + "; ".join(stops)
                + f". Fix: ask on {ticket_id} with the three lines of a recommendation to approve "
                "(Recommend / What it is / Why), and wait for the 'approved' label and an "
                "Authorized section; or take that part out of this change."
            )

    if pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty":
        out.append(
            "The branch collides with main. Fix: merge main into the branch and settle each "
            "collided file by the rules for repairing a collided pull request (keep both sides "
            "only where both just added to a log or a list; anything else goes to the senior agent)."
        )
    elif pr.get("mergeable_state") == "behind":
        notes.append(
            "the branch is behind main: the reviewer brings it up to date; do not merge main in"
        )
    elif pr.get("mergeable") is None:
        notes.append("GitHub had not yet worked out whether the branch collides with main")
    return out, notes


def report(found: list[str], notes: list[str]) -> str:
    lines = [
        "Paperwork check: "
        + ("passed." if not found else f"{len(found)} thing(s) to fix before review.")
    ]
    lines += [f"- {p}" for p in found]
    if notes:
        lines.append("Notes (no fix needed):")
        lines += [f"- {n}" for n in notes]
    return "\n".join(lines)


# --- gathering the inputs (not tested: thin wrappers over gh and Linear) -----------------


def _gh_json(path: str, paginate: bool = False):
    args = ["gh", "api", path] + (["--paginate", "--slurp"] if paginate else [])
    data = json.loads(subprocess.run(args, capture_output=True, text=True, check=True).stdout)
    if paginate:  # --slurp wraps each page in a list
        return [x for page in data for x in page]
    return data


def _pr(repo: str, n: int) -> dict:
    """The pull request, waiting briefly for GitHub to compute `mergeable`."""
    pr = _gh_json(f"repos/{repo}/pulls/{n}")
    for _ in range(3):
        if pr.get("mergeable") is not None:
            break
        time.sleep(5)
        pr = _gh_json(f"repos/{repo}/pulls/{n}")
    return pr


def _gh_raw(path: str) -> str:
    """A file's contents through the contents API, as text."""
    args = ["gh", "api", "-H", "Accept: application/vnd.github.raw", path]
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def _base_source(repo: str, pr: dict, path: str) -> str | None:
    """`path` as it was where the pull request started: at the merge base of its head and
    its base branch, the copy GitHub's per-file diffs count their line numbers from. Not
    the checkout this script runs in: that is main's tip, and once main has moved the
    extractor's guarded lines, a diff read against it misses edits (HIR-1201). Asked of
    GitHub because the workflow's checkout has no history. None when it cannot be read."""
    base = (pr.get("base") or {}).get("sha")
    head = (pr.get("head") or {}).get("sha")
    if not base or not head:
        return None
    try:
        sha = _gh_json(f"repos/{repo}/compare/{base}...{head}")["merge_base_commit"]["sha"]
        return _gh_raw(f"repos/{repo}/contents/{path}?ref={sha}")
    except (subprocess.CalledProcessError, KeyError, TypeError, ValueError):
        return None


def _ticket(ticket_id: str | None) -> tuple[dict | None, str | None]:
    if not ticket_id:
        return None, None
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        return None, "LINEAR_API_KEY is not set"
    merger = _load("merge_reviewed")
    try:
        issue = merger.Linear(key).issue(ticket_id)
    except Exception as e:  # noqa: BLE001 - an unreadable ticket is a note, not a failure
        return None, f"Linear could not be asked: {e}"
    if issue is None:
        return None, "Linear has no such issue"
    return issue, None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--pr", required=True, type=int)
    a = ap.parse_args(argv)

    pr = _pr(a.repo, a.pr)
    commits = _gh_json(f"repos/{a.repo}/pulls/{a.pr}/commits?per_page=100", paginate=True)
    files = _gh_json(f"repos/{a.repo}/pulls/{a.pr}/files?per_page=100", paginate=True)
    merger = _load("merge_reviewed")
    ticket, why = _ticket(merger.ticket_of(pr))
    names = {f.get("filename") for f in files}
    source = _base_source(a.repo, pr, merger.EXTRACTOR) if merger.EXTRACTOR in names else None
    pipeline_source = (
        _base_source(a.repo, pr, merger.PIPELINE) if merger.PIPELINE in names else None
    )

    found, notes = problems(
        pr,
        commits,
        files,
        ticket,
        ticket_error=why,
        extract_source=source,
        pipeline_source=pipeline_source,
    )
    text = report(found, notes)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    for p in found:
        print(f"::error::{p}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
