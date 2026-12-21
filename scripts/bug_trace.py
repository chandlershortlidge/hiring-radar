"""Trace a fixed bug back to the change that introduced it and the reviews that passed it,
and draft its bug-memory case file (HIR-1039, ticket 3 of the bug-memory plan).

Run by .github/workflows/bug-trace.yml when a pull request merges into main: if the pull
request's ticket carries the Linear label `Bug`, this script traces it, writes a draft to
`bug-memory/drafts/` and the workflow opens a small pull request with it. A fix that is a
revert or only touches tests is not traced; its draft says why in one line. By hand:

    python3 scripts/bug_trace.py --ticket HIR-485 --fix-pr 303           # show, write nothing
    python3 scripts/bug_trace.py --fix-pr 303 --write                    # ticket from Linear

How the introducing change is found, with plain git only (no model is called):

1. The fix is the merge commit of the fix pull request on main. Its lines are the diff
   between the merge's first parent (main just before) and the merge.
2. Skipped, with one line saying why: a fix that is a revert (an `Undo #N` or `Revert`
   pull request), and a fix that only touches tests. Test files are left out of every
   other fix too.
3. The lines the fix removed or changed are blamed on main just before the fix. Each
   blamed commit is mapped to the pull request whose merge brought it into main (the
   `merge/pr-N` tags sit on those merge commits; the merge subject names the number).
   A squash merge ("Title (#N)" straight on main) counts as pull request N. Lines from
   commits with no pull request number are counted and said in the draft. Commits listed in
   `.git-blame-ignore-revs`, or whose subject says they only reformat, are looked past
   (`git blame --ignore-rev`, repeated until no blamed commit is one of them), so the line
   goes to the change before them and none of them is ever named. A renamed file is blamed
   on its changed lines only; a file the fix deleted whole is left out.
4. Every pull request found is a candidate. The main one is the one that wrote most of
   the blamed lines; a tie goes to the later merge (by the commit's timestamp).
5. A fix that only added lines, or only changed notes and instruction files, has nothing to
   blame: the draft says the introducing change was not found and why, rather than guessing.

The review runs come from the `review-runs` branch (HIR-1037): every recorded run on the
introducing pull request is listed, in one of three states. It "flagged it" when it did not
pass and one of its findings names a file the fix changed (in the finding's `file` field or
anywhere in its text). It "did not flag it" when it passed, or when its findings name files
and none is one the fix changed. A run that did not pass and whose findings name no file at
all is "cannot tell": it is listed, and left out of `missed_by_runs`. Records start on
17 Dec 2026; older changes have none, and the draft says so.

Does NOT: decide whether the bug should have been caught (the case file's signal is for the
curator or a person), call a model, or touch the site or its data.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DRAFTS = "bug-memory/drafts"
CASES = "bug-memory/cases"
RUNS_REF = "refs/remotes/origin/review-runs"
RECORDS_START = "17 Dec 2026"
TODO = "to complete"

MERGE_SUBJECT = re.compile(r"^Merge pull request #(\d+) from (\S+)")
# A squash merge sits straight on main's first-parent line as "Title (#N)".
SQUASH_SUBJECT = re.compile(r"^(.*\S)\s+\(#(\d+)\)$")


def pr_of_subject(subject):
    """The pull request a first-parent commit on main stands for: a merge commit or a squash."""
    m = MERGE_SUBJECT.match(subject or "")
    if m:
        return int(m.group(1))
    m = SQUASH_SUBJECT.match(subject or "")
    return int(m.group(2)) if m else None


TICKET = re.compile(r"\bhir-(\d+)\b", re.IGNORECASE)
# "Undo #N: ...", "Revert ...", "HIR-814: revert the background refill (#600) ..."
REVERT_TITLE = re.compile(r"^(HIR-\d+\W+)?(undo #\d+|revert(s|ed)?\b)", re.IGNORECASE)
# A commit that only reformats or refactors did not change behaviour: blame looks past it.
COSMETIC = re.compile(
    r"\b(ruff format|formatting only|format only|reformat(ted|s)?( only)?)\b", re.I
)
HUNK_COUNTS = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def is_test_file(path):
    p = path.lower()
    name = p.rsplit("/", 1)[-1]
    return (
        p.startswith(("tests/", "web/tests/", "evals/"))
        or "/__tests__/" in p
        or name.startswith("test_")
        or re.search(r"\.(test|spec)\.[jt]sx?$", name) is not None
    )


def is_paperwork(path):
    """Notes and lock files: changed alongside a fix, never where a bug lives."""
    return path.endswith((".md", ".lock", "package-lock.json")) or path.startswith("decisions/")


def skip_reason(title, files):
    """One line saying why this fix is not traced, or None to trace it."""
    if REVERT_TITLE.match(title or ""):
        return (
            "skipped: the fix is a revert, so it points at the reverted change rather than a line"
        )
    if files and all(is_test_file(f) for f in files):
        return "skipped: the fix only touches tests, so there is no product line to trace"
    if not files:
        return "skipped: the fix changes no files"
    return None


def removed_ranges(diff_text):
    """{file: [(start, count)]} of old-side lines the diff removed or changed, test files out.

    A renamed file is blamed under its old name, on the changed lines only. A file the fix
    deleted whole is left out: it would blame every line it ever had.
    """
    out, current, pending = {}, None, None
    old_left = new_left = 0  # lines of the current hunk's body still to come
    for line in diff_text.splitlines():
        # A hunk's body is read by its line counts, never by how a line starts: a removed SQL
        # comment "-- x" shows as "--- x", an added "++ x" as "+++ x", and neither is a header.
        if old_left and line.startswith("-"):
            old_left -= 1
            continue
        if new_left and line.startswith("+"):
            new_left -= 1
            continue
        if line.startswith("\\"):  # "\ No newline at end of file"
            continue
        old_left = new_left = 0
        if line.startswith("--- "):
            name = line[4:].strip()
            pending = None if name == "/dev/null" else name.removeprefix("a/")
            current = None
        elif line.startswith("+++ "):
            current = None if line[4:].strip() == "/dev/null" else pending
        elif line.startswith("diff --git "):
            current = pending = None
        else:
            m = HUNK_COUNTS.match(line)
            if not m:
                continue
            start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            old_left, new_left = count, int(m.group(3) if m.group(3) is not None else 1)
            if count and current and not is_test_file(current) and not is_paperwork(current):
                out.setdefault(current, []).append((start, count))
    return out


def parse_blame(porcelain):
    """Commit sha for each line of `git blame --line-porcelain` output."""
    return [
        line.split()[0]
        for line in porcelain.splitlines()
        if re.match(r"^[0-9a-f]{40} \d+ \d+", line)
    ]


# --- git -----------------------------------------------------------------------------------


class Git:
    """The git calls the trace needs; a test replaces it with a real throwaway repository."""

    def __init__(self, cwd=ROOT, main="origin/main"):
        self.cwd, self.main = str(cwd), main

    def run(self, *args, check=True):
        r = subprocess.run(["git", *args], cwd=self.cwd, text=True, capture_output=True)
        if check and r.returncode:
            raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
        return r.stdout

    def first_parent(self):
        """[(sha, subject, iso date)] of main's first-parent line, newest first."""
        out = self.run("log", "--first-parent", "--format=%H%x00%s%x00%cI", self.main)
        return [tuple(line.split("\0")) for line in out.splitlines() if line]

    def merge_of_pr(self, pr):
        """The commit on main that landed pull request `pr`: its merge commit or its squash."""
        for sha, subject, date in self.first_parent():
            if pr_of_subject(subject) == pr:
                return sha, subject, date
        return None

    def ignored_revs(self):
        """The hashes in .git-blame-ignore-revs: commits that only reformat code."""
        text = self.run("show", f"{self.main}:.git-blame-ignore-revs", check=False)
        listed = {w for line in text.splitlines() if (w := line.split("#")[0].strip())}
        # Only hashes this clone has: blame refuses the whole file for one it cannot find.
        return {
            full
            for w in listed
            if (
                full := self.run(
                    "rev-parse", "-q", "--verify", f"{w}^{{commit}}", check=False
                ).strip()
            )
        }

    def diff(self, merge):
        return self.run("diff", "-U0", f"{merge}^1", merge)

    def files(self, merge):
        return [f for f in self.run("diff", "--name-only", f"{merge}^1", merge).splitlines() if f]

    def blame(self, rev, path, start, count, ignore=()):
        skip = [x for sha in ignore for x in ("--ignore-rev", sha)]
        out = self.run(
            "blame",
            "--line-porcelain",
            *skip,
            "-L",
            f"{start},+{count}",
            rev,
            "--",
            path,
            check=False,
        )
        return parse_blame(out)

    def pr_title(self, merge):
        """GitHub writes the pull request's title as a merge commit's body, and as a squash's
        subject (before its "(#N)")."""
        subject = self.run("log", "-1", "--format=%s", merge).strip()
        m = SQUASH_SUBJECT.match(subject)
        if m and not MERGE_SUBJECT.match(subject):
            return m.group(1)
        body = self.run("log", "-1", "--format=%b", merge).strip()
        return body.splitlines()[0] if body else ""

    def subject(self, sha):
        return self.run("log", "-1", "--format=%s", sha).strip()

    def is_ancestor(self, a, b):
        return (
            subprocess.run(
                ["git", "merge-base", "--is-ancestor", a, b], cwd=self.cwd, capture_output=True
            ).returncode
            == 0
        )

    def bringing_merge(self, commit, upto):
        """The first commit on main's first-parent line, up to `upto`, that contains `commit`:
        the merge that brought it into main (or `commit` itself, made straight on main), as
        (sha, subject, iso date, timestamp).
        Containment only grows along that line, so a binary search finds it."""
        if not hasattr(self, "_line") or self._line[0] != upto:
            out = self.run(
                "log", "--first-parent", "--reverse", "--format=%H%x00%s%x00%cI%x00%ct", upto
            )
            self._line = (upto, [tuple(x.split("\0")) for x in out.splitlines() if x])
        line = self._line[1]
        lo, hi = 0, len(line)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.is_ancestor(commit, line[mid][0]):
                hi = mid
            else:
                lo = mid + 1
        return line[lo] if lo < len(line) else None

    def review_records(self, pr):
        """Recorded review runs of pull request `pr`, from the review-runs branch."""
        listing = self.run("ls-tree", "-r", "--name-only", RUNS_REF, "--", "runs", check=False)
        out = []
        for path in listing.splitlines():
            if re.search(rf"/pr{pr}-r\d+-", path):
                out.append(json.loads(self.run("show", f"{RUNS_REF}:{path}")))
        # One verdict can have two records; the reviewer's own wins (review_runs.prefer_reviewer, HIR-1044).
        key = lambda r: (r.get("round"), r.get("role"), r.get("verdict"))  # noqa: E731
        own = {key(r) for r in out if r.get("source") == "reviewer"}
        out = [r for r in out if r.get("source") == "reviewer" or key(r) not in own]
        return sorted(out, key=lambda r: r.get("ended_at") or "")


# --- the trace -----------------------------------------------------------------------------


def introducing(git, fix_pr, title=None):
    """Trace pull request `fix_pr` to the pull requests that wrote the lines it fixed.

    Returns {fix_pr, fix_files, skip, candidates: [{pr, merged, lines, title}], main, note}.
    """
    found = git.merge_of_pr(fix_pr)
    out = {
        "fix_pr": fix_pr,
        "fix_files": [],
        "bug_files": [],
        "skip": None,
        "candidates": [],
        "main": None,
        "note": None,
        "unmapped": 0,
    }
    if not found:
        out["note"] = f"pull request #{fix_pr} was not found among the merges on main"
        return out
    merge, _, _ = found
    out["fix_files"] = git.files(merge)
    out["skip"] = skip_reason(title or git.pr_title(merge), out["fix_files"])
    if out["skip"]:
        return out
    before = f"{merge}^1"
    ranges_by_file = removed_ranges(git.diff(merge))
    out["bug_files"] = sorted(ranges_by_file)

    def blame_all(ignore=()):
        return [
            sha
            for path, ranges in ranges_by_file.items()
            for start, count in ranges
            for sha in git.blame(before, path, start, count, ignore)
        ]

    if not ranges_by_file:
        product = [f for f in out["fix_files"] if not is_test_file(f) and not is_paperwork(f)]
        out["note"] = (
            "not found: the fix only added lines (outside tests), so no earlier line can be "
            "blamed. Find the introducing change by hand."
            if product
            else "not found: the fix only changed notes or instruction files (outside tests), "
            "which are not traced. Find the introducing change by hand."
        )
        return out
    # A reformatting commit changed how the line looks, not what it does. Every commit in the
    # ignore list is looked past from the start, and the blame is repeated until no blamed
    # commit is a formatting one, so a line reformatted twice still goes to the change that
    # wrote it and a formatting commit is never named.
    look_past = set(git.ignored_revs())
    while True:
        shas = blame_all(sorted(look_past))
        more = {s for s in set(shas) - look_past if COSMETIC.search(git.subject(s))}
        if not more:
            break
        look_past |= more
    # A line a formatting commit itself added has no change before it: leave it out.
    shas = [sha for sha in shas if sha not in look_past]
    if not shas:
        out["note"] = (
            "not found: the lines the fix changed were written only by formatting commits. "
            "Find the introducing change by hand."
        )
        return out
    per_pr, info, when, unmapped = Counter(), {}, {}, 0
    for sha, n in Counter(shas).items():
        row = git.bringing_merge(sha, before)
        pr = pr_of_subject(row[1]) if row else None
        if pr is None:
            unmapped += n  # a commit made straight on main with no pull request number
            continue
        per_pr[pr] += n
        info[pr] = row[2]
        when[pr] = int(row[3])
    out["unmapped"] = unmapped
    if not per_pr:
        out["note"] = (
            f"not found: the {unmapped} line(s) the fix changed came from no pull request. "
            "Find the introducing change by hand."
        )
        return out
    # A tie goes to the later merge, by timestamp: the dates as text carry different offsets.
    ranked = sorted(per_pr, key=lambda pr: (per_pr[pr], when[pr]), reverse=True)
    out["candidates"] = [{"pr": pr, "merged": info[pr], "lines": per_pr[pr]} for pr in ranked]
    out["main"] = ranked[0]
    return out


# A path in running text: at least one folder and an extension ("scripts/bug_trace.py").
PATH_IN_TEXT = re.compile(r"(?<![\w./-])[\w.-]+(?:/[\w.-]+)+\.\w+")


def names_path(text, path):
    """Does `text` name the file `path` (and not a longer path that merely ends with it)?"""
    return re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", text or "") is not None


def flagged(run, files):
    """Did this review run raise something on one of the files the fix changed?

    True: it did not pass and a finding names one of those files, in its `file` field or
    anywhere in its text (the recorder leaves `file` empty for most findings).
    False: it passed, or its findings name files and none is one the fix changed.
    None: it did not pass and no finding names any file, so nobody can tell from the record.
    """
    if run.get("verdict") == "pass":
        return False
    names_some_file = False
    for f in run.get("findings") or []:
        claim = f.get("claim") or ""
        if f.get("file") in files or any(names_path(claim, p) for p in files):
            return True
        if f.get("file") or PATH_IN_TEXT.search(claim):
            names_some_file = True
    return False if names_some_file else None


FLAG_WORDS = {
    True: "flagged it",
    False: "did not flag it",
    None: "cannot tell whether it flagged it (its record names no file)",
}


def review_runs(git, pr, fix_files):
    """[(run id, verdict, flagged)] for every recorded run of pull request `pr`; `flagged`
    is True, False or None (cannot tell), as `flagged()` says."""
    return [(r["id"], r["verdict"], flagged(r, fix_files)) for r in git.review_records(pr)]


# --- the ticket ----------------------------------------------------------------------------

FOUND_BY = (
    ("sentry", re.compile(r"\bsentry\b", re.I)),
    ("robot visitor", re.compile(r"robot visitor|site[- ]watch|synthetic panel", re.I)),
    # The audit found it only when the text says so (HIR-1199): "Not in scope: the weekly
    # audit." names the audit without crediting it. A label with "audit" in it also counts.
    (
        "audit",
        re.compile(
            # "Found by the 17 December audit": up to three words before "audit" (HIR-1199),
            # none of them another finder or a time/conjunction word ("Found by Chandler before
            # the audit ran" credits Chandler, not the audit).
            r"\b(found|caught|spotted|flagged|seen) (in|by|during) (the |a )?"
            r"((?!(?:before|after|until|than|not|and|or|chandler|review)\b)[\w-]+ ){0,3}audit\b"
            # "The audit of 18 Dec found", "The audit of 2026-12-05 (HIR-646) found": a date of
            # up to three words, then the audit's ticket in brackets, both optional (HIR-1199).
            r"|\baudit\b( (of|on) [\w-]+( [\w-]+){0,2})?( \([^)]{1,20}\))?,? "
            r"(found|caught|spotted|flagged)\b",
            re.I,
        ),
    ),
    (
        "later review",
        re.compile(r"\b(found|caught|spotted) (in|by|during) (a |the )?(later )?review\b", re.I),
    ),
    # The two origins HIR-1039's plan named that had no match (HIR-1199): Chandler himself,
    # and a bug found while fixing another one.
    (
        "Chandler",
        re.compile(
            r"\bchandler (saw|spotted|noticed|found|reported|hit|ran into|flagged|caught)\b"
            r"|\b(reported|found|spotted|seen|noticed) by chandler\b",
            re.I,
        ),
    ),
    ("another fix", re.compile(r"\bfound (while|when) (fixing|working on)\b", re.I)),
)


def found_by(ticket):
    """Who or what found the bug, from the ticket's labels and text; `not recorded` when unclear."""
    labels = [label.lower() for label in ticket.get("labels") or []]
    if any("audit" in label for label in labels):
        return "audit"
    text = " ".join([ticket.get("title") or "", ticket.get("description") or "", " ".join(labels)])
    for name, pattern in FOUND_BY:
        if pattern.search(text):
            return name
    return "not recorded"


def slug(title, words=6):
    w = re.findall(r"[a-z0-9]+", (title or "bug").lower())
    return "-".join(w[:words]) or "bug"


def draft(ticket, result, runs):
    """The draft case file: what the trace knows filled in, the rest marked `to complete`."""
    tid = ticket["id"]
    main = result.get("main")
    intro = f'"#{main}"' if main else TODO
    missed = [rid for rid, _, flag in runs if flag is False]
    files = result.get("bug_files") or [
        f for f in result.get("fix_files", []) if not is_test_file(f) and not is_paperwork(f)
    ]
    if main:
        others = [f"#{c['pr']} ({c['lines']} lines)" for c in result["candidates"][1:]]
        traced = (
            f"Introduced in #{main}: it wrote {result['candidates'][0]['lines']} of the lines the fix "
            f"(#{result['fix_pr']}) changed."
            + (
                f" Also wrote some of them: {', '.join(others)}. The cause is named by most lines;"
                " check the others before completing this note."
                if others
                else ""
            )
            + (
                f" {result['unmapped']} more line(s) came from commits with no pull request"
                " number; they are not counted."
                if result.get("unmapped")
                else ""
            )
        )
    else:
        traced = result.get("skip") or result.get("note") or "not found."
    if runs:
        run_lines = "\n".join(
            f"- {rid}: {verdict}, {FLAG_WORDS[flag]}" for rid, verdict, flag in runs
        )
    elif main:
        run_lines = f"No recorded review run of #{main} (records start {RECORDS_START})."
    else:
        run_lines = "No introducing change, so no review runs to list."
    title = ticket.get("title") or TODO
    return f"""---
id: {tid}
introduced_in: {intro}
found_in: {tid}
found_by: {found_by(ticket)}
missed_by_runs: [{", ".join(missed)}]
area: {TODO}
category: {TODO}
severity: {TODO}
files: [{", ".join(files)}]
detectable_from_diff: {TODO}
---
# {tid}: {title}

Draft written by `scripts/bug_trace.py` from fix #{result["fix_pr"]}. Complete the sections
marked "{TODO}", drop the Trace and Review runs sections, then move it to
`{CASES}/` and add its line to `INDEX.md`.

## Trace
{traced}

## Review runs
{run_lines}

## What happened
{TODO}

## Root cause
{TODO}

## Signal
{TODO}

## Minimal diff
{TODO}

## Generalizes to
{TODO}

## Does not apply to
{TODO}

## How it was found
{TODO}
"""


def draft_name(ticket, result, date_of):
    """<merge date of the introducing change>-<bug id>-<slug>.md; the fix's date when none."""
    day = date_of[:10] if date_of else datetime.now().strftime("%Y-%m-%d")
    return f"{day}-{ticket['id'].lower()}-{slug(ticket.get('title'))}.md"


def already_drafted(root, tid):
    """A case or draft for this bug exists already (a second run changes nothing)."""
    pattern = re.compile(rf"^id: {re.escape(tid)}$", re.M)
    for folder in (CASES, DRAFTS):
        for p in (Path(root) / folder).glob("*.md"):
            if pattern.search(p.read_text()):
                return p
    return None


def pr_body(tid, fix_pr):
    """The description of the draft's pull request, with every section the paperwork check
    asks of a pull request whose branch names a ticket."""
    return f"""Draft bug-memory note for {tid}, written by the "Bug trace" workflow from fix #{fix_pr} (HIR-1039).

The change that introduced the bug and the review runs that passed it are filled in; the rest says "{TODO}". Complete it, move it to `{CASES}/` and add its line to `bug-memory/INDEX.md`.

No model was called. Deciding whether the bug should have been caught is the curator's or a person's call, not this draft's.

## Testing
None: one new note under `{DRAFTS}/`, no code. The checks on this pull request read it.

## Risk
None for the site or its data: nothing reads a draft until it is completed and moved.

## How to revert
Close this pull request. Once merged, delete the one file it added.

## Decisions taken
None.

## Decided for you
None.

## Needs Chandler
None.

## Escalations
None.

## Follow-ups
None.
"""


# --- Linear --------------------------------------------------------------------------------


def linear_ticket(key, tid, post=None):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from repair_report import Linear

    d = Linear(key, post=post).q(
        """query($id: String!) { issue(id: $id) { identifier title description
            labels { nodes { name } } attachments { nodes { url } } } }""",
        id=tid,
    )["issue"]
    return {
        "id": d["identifier"],
        "title": d["title"],
        "description": d.get("description") or "",
        "labels": [n["name"] for n in d["labels"]["nodes"]],
        "prs": [
            int(m.group(1))
            for n in d["attachments"]["nodes"]
            if (m := re.search(r"/pull/(\d+)", n.get("url") or ""))
        ],
    }


# --- the run -------------------------------------------------------------------------------


def run(git, ticket, fix_pr, root=ROOT, write=False, log=print, title=None):
    """Trace one bug and draft its case file. Returns the draft path (written or not), or None."""
    if "Bug" not in (ticket.get("labels") or []):
        log(f"{ticket['id']} is not labelled Bug: nothing to trace")
        return None
    existing = already_drafted(root, ticket["id"]) if write else None
    if existing:
        log(f"{ticket['id']} already has {existing.relative_to(root)}: nothing to do")
        return None
    found = git.merge_of_pr(fix_pr)
    result = introducing(git, fix_pr, title)
    runs = review_runs(git, result["main"], result["fix_files"]) if result["main"] else []
    date = result["candidates"][0]["merged"] if result["main"] else (found[2] if found else None)
    text = draft(ticket, result, runs)
    path = Path(root) / DRAFTS / draft_name(ticket, result, date)
    summary = (
        f"{ticket['id']} fix #{fix_pr}: "
        + (
            f"introduced in #{result['main']}"
            if result["main"]
            else (result["skip"] or result["note"]).rstrip(".")
        )
        + f"; {len(runs)} recorded review run(s), {sum(1 for r in runs if r[2] is False)} did not flag it"
    )
    log(summary)
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        log(f"wrote {path.relative_to(root)}")
    else:
        log(text)
    return path


def ticket_from_pr(title, branch):
    for text in (branch or "", title or ""):
        m = TICKET.search(text)
        if m:
            return f"HIR-{m.group(1)}"
    return None


def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fix-pr", type=int, help="the merged pull request that fixed the bug")
    ap.add_argument(
        "--ticket", help="the bug's ticket, HIR-n (default: from the fix's branch or title)"
    )
    ap.add_argument("--title", default="", help="the fix pull request's title (to find the ticket)")
    ap.add_argument(
        "--branch", default="", help="the fix pull request's branch (to find the ticket)"
    )
    ap.add_argument("--write", action="store_true", help="write the draft under bug-memory/drafts/")
    ap.add_argument("--github-output", help="file to append `draft=<path>` and `ticket=` to")
    ap.add_argument("--body-out", help="file to write the draft pull request's description to")
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    tid = a.ticket or ticket_from_pr(a.title, a.branch)
    if not tid:
        print("no ticket named in the pull request's branch or title: nothing to trace")
        return 0
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        print("LINEAR_API_KEY is not set: cannot read the ticket", file=sys.stderr)
        return 2
    ticket = linear_ticket(key, tid)
    fix_pr = a.fix_pr or (max(ticket["prs"]) if ticket["prs"] else None)
    if not fix_pr:
        print(f"{tid} has no linked pull request: nothing to trace")
        return 0
    path = run(Git(), ticket, fix_pr, root=ROOT, write=a.write, title=a.title or None)
    if path and a.write and a.github_output:
        with open(a.github_output, "a") as fh:
            fh.write(f"draft={path.relative_to(ROOT)}\nticket={tid}\nfix_pr={fix_pr}\n")
    if path and a.write and a.body_out:
        Path(a.body_out).write_text(pr_body(tid, fix_pr))
    return 0


if __name__ == "__main__":
    sys.exit(main())
