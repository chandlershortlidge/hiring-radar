"""Merge a PR the reviewer passed, when the reviewer's own session could not.

AGENTS.md "Who merges" (HIR-262). The reviewer agent merges a PR it passed with
`gh pr merge`. That command runs inside a Claude Code session, and the session's own
safety check has refused it before it ever reached GitHub — six reviewed, clean PRs in a
row went to Chandler only to press merge. So the reviewer also adds the label
`review-passed`, and this script, run by GitHub (.github/workflows/merge-reviewed.yml),
does the merge instead. No session setting can block it.

It merges only when all of these hold at the moment it looks:

- the PR is open and not a draft;
- it carries `review-passed` and does not carry `needs-chandler`;
- it is not one of the two path stops (HIR-610, `path_stops` below): a change that deletes
  stored jobs, or one that changes how the score is measured. Those are Chandler's merge
  whatever the review said, and the script labels them `needs-chandler` itself, with a
  comment naming the reason, so a reviewer that missed one is not the last line. A change
  to the agents' own rules is NOT a stop since HIR-610: it merges after review, the merge
  log flags it and the same-day alert tells him (AGENTS.md "The rules gate");
- **unless Chandler approved the ticket ahead of time** (HIR-656, `approval` below): a path
  stop whose ticket — the `hir-N` in the PR's branch name — carries the Linear label
  `approved` and an "Authorized" section in its description merges after review like any
  other PR. He approves on the ticket before work starts and never merges by hand. The
  approval is read from Linear only, never from the PR's own text; whether the PR stays
  inside what he approved is the reviewer's check, made before `review-passed`. Linear
  unreachable: no merge and no label, and the next event retries;
- while fixes-only mode is on (HIR-341, the Christmas break; one line in
  config/lead_agent.json, read through app/fixes_only.py), it carries the label `fix`,
  which the reviewer adds only to a pull request whose ticket is labelled Bug. A feature
  PR that was passed before the break began has no such label, so it stays open;
- GitHub reports it `clean`: every required check green and the branch up to date — or
  `unstable` with every *required* check green (HIR-624, 4 Dec 2026): a check that is not
  required, like the before/after screenshots, failing or cancelled does not hold a reviewed
  PR, exactly as GitHub itself would not. The required list is read from
  config/github-protections.json.

A reviewed PR that is only *behind* main (main requires an up-to-date branch) is brought up
to date here, with a person's token so its checks rerun, and merged on the next look
(HIR-624: on 4 Dec five reviewed PRs sat behind for hours). One at a time, in a line
(HIR-1032): every merge leaves every other reviewed PR behind, so bringing them all up to
date after each merge restarted every one's checks, and with twenty waiting the check
queue never drained (17 Dec: 35 passed in under two hours, 11 merged). So only one
reviewed PR is ever being brought up to date: when none is (its checks running on a
branch level with main), the oldest reviewed PR that is behind, and whose required checks
did not fail, is updated; the rest wait their turn. The line moves on each time this script
looks at a reviewed PR: after a merge, and when a PR it looked at does not merge (its
checks failed, or a branch update was refused), so one stuck PR never holds the rest.

Only a PR that shares a file with main is re-checked (HIR-1035). Once main no longer
requires an up-to-date branch (`strict_required_status_checks_policy` off, read live from
GitHub by `_strict_on`), GitHub reports a reviewed PR that is behind main but green as
`clean`. The script then compares the PR's files with every file main changed since the PR
branched off (`_moved_on_main`): none in common, it merges as it is — a re-check skipped;
one in common, or a list too long to read, it does not merge but joins the line above and
is brought up to date first. After each merge the script also merges, in the same job, the
reviewed PRs that are behind, green and share nothing with main (`_advance_line`'s
`nudge`), since no event of their own would start it. While main still requires an
up-to-date branch, or the setting cannot be read, nothing here changes: every behind PR is
brought up to date as before. Main's own checks and the robot visitor still run after every
merge. scripts/merge_pace.py counts the skipped re-checks from main's history.

"At the moment it looks" has one exception (HIR-275). A check that is not required — the
before/after screenshots on a frontend PR — finishes a couple of minutes after the tests,
and no event tells this script when it does. A PR that passes every other condition and is
held back only by checks still running reports `unstable`; the script then waits for them,
up to PENDING_MAX_WAIT_S, and looks again, rather than declining once and leaving a green,
reviewed PR open forever. It waits for nothing else: a failed check, a branch behind main
or a missing label is still an immediate no, and what may merge is unchanged — only
`clean` does.

And `clean` has one stand-in (HIR-293). When the label is what starts this script, its own
run is a check on the PR ("Merge if reviewed and green"), and it cannot finish while it
waits — so GitHub goes on saying `unstable` for as long as the script looks, however green
everything else is (PR #170, 13 Nov: it waited on itself for 15 minutes and gave up). So
the script leaves its own check out of what it waits for, and when that check is the only
thing on the commit that is not green — every other check finished and passed, no commit
status pending or failed — it reads `unstable` as the `clean` it would be without itself,
and merges. A failed check of any other name is still a no. Required checks need no
second look here: one that is running or failed makes GitHub say `blocked`, not `unstable`.

One PR merges with no `review-passed` at all (HIR-597): an undo. The "Undo a merge" job
(undo-merge.yml) opens a PR labelled `undo`, titled `Undo #N`, on the branch `undo/pr-N`,
that reverts one merge. It merges here without a reviewer only when it is one commit and
its tree is byte-for-byte the tree of a fresh `git revert -m 1` of the merge it names, made
on the same base — computed here, in this job, never trusted from the PR. A revert that
needed a hand edit waits for `review-passed` like any other PR. Who opened it is not
checked: the job opens it with Chandler's token, and a person may open the same PR by hand. Every
other stop above still applies: an undo whose revert is itself a path stop (it deletes
stored jobs, or changes how the score is measured) still waits for Chandler.

Removing `review-passed` or adding `needs-chandler` before then is how a person or an
agent stops it. And one switch stops every merge at once (HIR-608, AGENTS.md "Pausing the
agents"): an open Linear issue titled exactly `AGENTS PAUSED`. Before deciding anything,
this script asks Linear (`LINEAR_API_KEY` in the workflow's env) whether that issue is
open; open, it merges nothing. Linear unreachable, or no key: the same — it does not merge,
says why, and the next event retries. Chandler opens the issue to pause and closes it to
resume; no repository setting, no PR. It never arms GitHub's auto-merge and never updates the branch: a merge
or push made with the workflow's token starts no further workflows, so the checks on an
updated branch would never run and the deploy after an auto-merge would never fire. It
merges directly, then starts the CI workflow on main itself, which is what deploys.

Usage (from the workflow): python3 scripts/merge_reviewed.py --repo OWNER/REPO --pr N
                     or:   python3 scripts/merge_reviewed.py --repo OWNER/REPO --branch B

Exit 0 whether or not it merged (not merging is the normal answer to most events); exit 1
only when a GitHub call failed. Standard library only.
"""

import argparse
import ast
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import fixes_only as fixes

PASSED = "review-passed"
STOP = "needs-chandler"
SENT_BACK = "sent-back"
# Auto-generated draft bug-memory PRs (HIR-1278): opened by bug-trace.yml on
# `bug-memory/<ticket>` branches touching only `bug-memory/drafts/*.md` (never README.md).
BUG_MEMORY_BRANCH_PREFIX = "bug-memory/"
BUG_MEMORY_DRAFTS_PREFIX = "bug-memory/drafts/"
BUG_MEMORY_DRAFTS_README = "bug-memory/drafts/README.md"
# An undo PR (HIR-597): opened by the "Undo a merge" job, merges with no reviewer when it
# is a clean revert. Who opens it is part of the condition.
UNDO = "undo"
BOT = "github-actions[bot]"
UNDO_TITLE = re.compile(r"^Undo #(\d+)\b")
# Chandler's approval ahead of time (HIR-656): the Linear label on the ticket, plus the
# "Authorized" section that quotes his yes. Both, so neither a stray label nor a heading
# alone is read as a yes.
APPROVED = "approved"
AUTHORIZED = re.compile(r"^\s*#{1,6}\s*Authori[sz]ed\b", re.IGNORECASE | re.MULTILINE)
# Decider + Judge council gate (HIR-1322): clears only evals/LABELING.md, verified dev
# goldens, and strictly additive doc edits to AGENTS.md when ALL three hold:
# `council-approved` label + `**Judge: approved**` comment on exact head SHA + `decisions/*.md`.
COUNCIL_APPROVED = "council-approved"
JUDGE_APPROVED_PREFIX = "**Judge: approved**"
JUDGE_REJECTED_PREFIX = "**Judge: rejected**"
JUDGE_TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
COUNCIL_AGENTS_FORBIDDEN = (
    "f1_floor",
    "hard_stops",
    "needs-chandler",
    "governance_paths",
    "score_paths",
    "infra_billing_paths",
    "council-approved",
)
TICKET_IN_BRANCH = re.compile(r"(?:^|[/_-])hir-(\d+)(?:\b|[-_/])", re.IGNORECASE)
# The two path stops (HIR-610): what is Chandler's merge whatever the review said. The
# reviewer is what normally stops them (AGENTS.md "What Chandler is asked"); this is the
# backstop that does not depend on the reviewer having read its instructions.
#
# Stop 1, deleting stored jobs: a line added anywhere in the diff that deletes rows from,
# drops or empties one of the jobs tables (`job`, every `job_*` table, the postings and
# the skill mentions), or does so on a table named only at run time (which could be one of
# them). A script under scripts/ that the repair workflow would refuse is caught by the
# same reading: scripts/repair_guard.py refuses `DELETE FROM job`.
DESTRUCTIVE_SQL = re.compile(
    r"\b(?P<verb>DELETE\s+FROM|DROP\s+TABLE(?:\s+IF\s+EXISTS)?|TRUNCATE(?:\s+TABLE)?)\s+"
    r"(?P<table>[\"'`\[]?[A-Za-z_][A-Za-z0-9_]*[\"'`\]]?|\{[^}]*\}|%s|\?)",
    re.IGNORECASE,
)
_SQL_QUOTED_IDENT = r"""(?:"(?:[^"]|"")+"|`(?:[^`]|``)+`|\[[^\]]+\])"""
_SQL_BARE_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
_SQL_IDENT_PART = rf"(?:{_SQL_QUOTED_IDENT}|{_SQL_BARE_IDENT})"
_SQL_TABLE_REF = rf"(?:{_SQL_IDENT_PART}\s*\.\s*)?{_SQL_IDENT_PART}"
MIGRATION_DROP_COLUMN = re.compile(
    rf"(?:\bDROP\s+COLUMN(?:\s+IF\s+EXISTS)?(?:\s+|(?={_SQL_QUOTED_IDENT}))"
    rf"|\bALTER\s+TABLE(?:\s+|(?={_SQL_QUOTED_IDENT})){_SQL_TABLE_REF}"
    rf"(?:\s+|(?<=\")|(?<=`)|(?<=\]))DROP(?:\s+|(?={_SQL_QUOTED_IDENT}))"
    rf"(?!INDEX\b|TABLE\b|VIEW\b|TRIGGER\b))",
    re.IGNORECASE,
)
JOB_TABLES = ("job", "jobs", "job_*", "posting", "postings", "skill_mention", "skill_mentions")
# Hard-stop path groups (HIR-1289, Rule 5): ALWAYS require needs-chandler, NEVER bypassed
# by a blanket ticket `approved` label.
GOVERNANCE_PATHS = (
    "scripts/merge_reviewed.py",
    "scripts/rules_gate.py",
    "scripts/guardrail_lint.py",
    "scripts/auto_review_check.py",
    "tests/test_guardrail_lint.py",
    ".github/workflows/merge-reviewed.yml",
    ".github/workflows/rules-gate.yml",
    ".github/workflows/auto-review.yml",
    ".github/workflows/eval-run.yml",
    ".github/workflows/bug-curator.yml",
    "AGENTS.md",
    "process/roles/*",
    ".claude/*",
)
# Stop 2, how the score is measured: the labelling guide and the labeller's instructions,
# the eval's rules and stop lines, its Goldens (his hand labels), and eval gate/budget scripts.
# Results under evals/results/ are not on the list: every extractor PR adds one.
SCORE_PATHS = (
    "evals/LABELING.md",
    "evals/LABELER_PROMPT.md",
    "evals/goldens/*",
    "scripts/eval_table.py",
    "scripts/run_eval.py",
    "scripts/eval_gate.py",
    "scripts/eval_budget.py",
)
# Billing, spend-cap, protection, and deploy-workflow paths: always require needs-chandler.
# VM runtime configs under deploy/* moved to intake-gated DEPLOY_PATHS (HIR-1305).
INFRA_BILLING_PATHS = (
    "config/github-protections.json",
    "app/reread_cost.py",
    "app/run_cost.py",
    ".github/workflows/deploy.yml",
    ".github/workflows/resize-server.yml",
    ".github/workflows/batched-reread.yml",
    ".github/workflows/agent-factory.yml",
)
# Intake-gated deploy paths (HIR-1305): unapproved PRs pause with needs-chandler; tickets
# explicitly approved by Chandler at intake (`approved` label + `Authorized` section)
# auto-merge after CI + review-passed and rely on post-deploy health checks + rollback.
DEPLOY_PATHS = ("deploy/*",)
# Rule 2 (HIR-1289): files that trigger metric-gated auto-merge (require Eval gate green,
# and Dev eval green when present).
EVAL_GATED_FILES = ("app/extract.py", "app/taxonomy.py", "taxonomy/skills.json")
EVAL_GATE_CHECK = "Eval gate"
DEV_EVAL_CHECK = "Dev eval"
# Rule 4 (HIR-1289): anti-scope-creep tripwire thresholds.
SCOPE_MAX_SOURCE_FILES = 10
FEATURE_MAP_PATH = "process/FEATURE_MAP.md"
FEATURE_BEHAVIOR_PATHS = (
    "web/src/",
    "web/index.html",
    "web/public/",
    "app/api.py",
    "app/queries.py",
    "app/mcp_server.py",
)
EXTRACTOR = "app/extract.py"
# The extractor's instructions, by the names of its top-level definitions (AGENTS.md "What
# Chandler is asked", item 2: the PRINCIPLES text, the prompt, the tool schema, the model).
# A hunk that removes a line inside one of these, or inserts a line between two of its
# lines, is the stop; a change elsewhere in the file (the parsers, the client wrapper, a
# comment between definitions) is not. The enum tuples are in because the tool schema is
# built from them. The second question asked of a short job-board summary (HIR-920) is an
# instruction text too (HIR-995): its wording, the length and word lists that decide which
# postings are asked it, and the code that decides and asks. Tests keep this list naming
# everything the extractor's version stamp is built from, and everything the code that
# calls the model reaches, bar what is known never to be sent (HIR-1075).
GUARDED_EXTRACTOR = (
    "DEFAULT_MODEL",
    "INPUT_FORMAT",
    "PRINCIPLES",
    "TOOL",
    "SENIORITY_LEVELS",
    "REQUIREMENT_LEVELS",
    "DEGREE_LEVELS",
    "taxonomy_block",
    "system_prompt",
    "extraction_input",
    "build_request",
    "SUMMARY_RULE",
    "SUMMARY_MAX_CHARS",
    "_ASK_WORDS",
    "_ASK",
    "_NOT_AN_ASK",
    "_BULLET",
    "is_summary",
    "wants_summary_read",
    "build_summary_request",
)
# What the code that calls the model in app/extract.py may use without it being an
# instruction (HIR-1075, HIR-1210): reading and checking the answer, the error types, the
# result's shape, token caps and counts, and the version stamp itself. None of it is sent
# to the model. Kept here so both `guarded_ranges` (transitive walk from GUARDED_EXTRACTOR)
# and the completeness test share one list.
NOT_SENT_TO_THE_MODEL = (
    # the senders themselves: their calls to the model are checked by shape in tests
    "_first_reading",
    "finish_reading",
    # the answer: pulled out of the response, checked against the posting, kept
    "_tool_input",
    "_usage",
    "extraction_from_message",
    "parse_skills",
    "parse_summary_skills",
    "parse_seniority",
    "parse_german",
    "parse_degree",
    "parse_production",
    "_names",
    "_norm",
    "_quoted",
    "_settle_groups",
    "_stronger",
    "NEW_PREFIX",
    "UNNAMED_REASON",
    # the result's shape and its empty values
    "Extraction",
    "Mention",
    "Proposed",
    "Seniority",
    "German",
    "Degree",
    "Production",
    "NO_SENIORITY",
    "NO_GERMAN",
    "NO_DEGREE",
    "NO_PRODUCTION",
    # errors
    "ExtractionError",
    "EmptyExtractionError",
    "CutOffError",
    # how long the answer may be, and the stamp written on it
    "MAX_TOKENS",
    "LONG_MAX_TOKENS",
    "RULES_VERSION",
    "extractor_version",
)
# Where the daily batch builds and submits requests to the model (HIR-1210): changes to
# these functions can alter what reaches the model without touching app/extract.py.
PIPELINE = "app/pipeline.py"
GUARDED_PIPELINE = (
    "_extract_pending_batch",
    "default_batch_fn",
)
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# GitHub computes mergeability lazily; right after a check finishes it can say "unknown"
# for a few seconds. Ask again rather than read that as "no".
UNKNOWN_RETRIES = 6
UNKNOWN_WAIT_S = 10
# 'unstable' with checks still running: wait for them (HIR-275). The screenshots check runs
# about two minutes past the tests; 15 minutes covers a slow runner without holding a job
# open for a check that hangs.
PENDING_WAIT_S = 20
PENDING_MAX_WAIT_S = 15 * 60
# After the last check finishes GitHub can go on saying 'unstable' for a few seconds.
SETTLE_RETRIES = 3
# This script's own job, as it appears among a PR's checks when the label started it: the
# job name in .github/workflows/merge-reviewed.yml (a test keeps the two the same). By name
# rather than by this run's id, so a second merger run queued behind this one for the same
# PR is left out too. A PR could borrow the name for a check of its own (that takes a
# workflow file, which since HIR-610 merges after review like any other); all that would
# hide is a failing check that is not required, which GitHub would not count either, and
# the merge log flags the workflow change the same day.
OWN_CHECK = "Merge if reviewed and green"
# The stale-pass check (HIR-1017, HIR-1205): job name in .github/workflows/drop-stale-pass.yml
# (a test keeps the two the same). When it has run on a commit — i.e. a push arrived while
# `review-passed` was on — it must have finished with `success` before the PR may merge.
STALE_PASS_CHECK = "Drop review pass on new work"
# The pause switch (HIR-608): an open Linear issue with exactly this title, in this team.
PAUSE_TITLE = "AGENTS PAUSED"
TEAM_ID = "536d7e60-8726-44aa-9e3a-b273910d72d5"  # Hiring-radar
LINEAR_URL = "https://api.linear.app/graphql"
# How a finished check that is not in the way concludes.
GREEN = ("success", "neutral", "skipped")
# What _update_branch returns when GitHub refused the update because the PR's branch no
# longer ends at the commit the merger read (HIR-1100): someone else moved it meanwhile.
HEAD_MOVED = "head moved"
# The checks GitHub requires before a merge, from the one file that says what main's
# protections are (HIR-483). Only these decide (HIR-624): a check that is not required —
# the before/after screenshots — failing or cancelled leaves GitHub saying 'unstable', and
# GitHub itself would merge; so does this script now. Before 4 Dec it read 'unstable' as
# a no and every reviewed frontend PR stalled.
PROTECTIONS = Path(__file__).resolve().parents[1] / "config" / "github-protections.json"
# GitHub's compare API lists at most this many changed files; a list that long may be cut
# short, so it is read as sharing a file with every PR (HIR-1035).
COMPARE_MAX_FILES = 300


def required_checks():
    data = json.loads(PROTECTIONS.read_text())
    return tuple(data["ruleset"]["rules"]["required_status_checks"]["contexts"])


def strict_from_rules(rules):
    """Does main require an up-to-date branch? `rules` as GitHub's "rules for a branch"
    endpoint returns them. True when any required-checks rule asks for it (HIR-1035)."""
    return any(
        (r.get("parameters") or {}).get("strict_required_status_checks_policy")
        for r in rules or ()
        if r.get("type") == "required_status_checks"
    )


def shares_a_file(pr_files, main_files):
    """Does the PR change a file main changed since it branched off (HIR-1035)?
    `main_files` None means the list could not be read in full: then it does, in doubt."""
    return main_files is None or bool(set(pr_files) & set(main_files))


def _is_job_table(name):
    n = name.strip("\"'`[]").lower()
    return any(fnmatch.fnmatchcase(n, pat) for pat in JOB_TABLES)


_TEST_FILE = re.compile(r"(^|/)tests/.*|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[jt]sx?$")
_PY_DEF_CLASS_RE = re.compile(r"^(?:async\s+)?(?:def|class)\b")
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _scan_py_line(raw: str, state: dict) -> str:
    """Return executable code portions of a Python line, masking valid standalone docstrings
    and `#` comments.

    - Never treats `f`/`F`-prefixed triple-quoted strings as docstrings (they execute code).
    - Only treats a triple-quoted literal as a docstring when it immediately follows a
      module start (line 1) or a `def`/`async def`/`class` header ending with `:`.
    - Handles same-line backslash escapes when scanning for closing triple quotes without
      carrying line-continuation backslashes across EOL (in Python a trailing `\\` escapes
      the newline, never the opening quote of a closing delimiter on the next line).
    """
    out = []
    i = 0
    n = len(raw)
    triple = state["triple"]
    is_docstring = state["is_docstring"]
    code_seen_before = False
    while i < n:
        if triple is not None:
            ch = raw[i]
            if ch == "\\":
                if not is_docstring:
                    out.append(raw[i : i + 2])
                i += 2
                continue
            if raw[i : i + 3] == triple:
                if not is_docstring:
                    out.append(raw[i : i + 3])
                i += 3
                triple = None
                is_docstring = False
                continue
            if not is_docstring:
                out.append(ch)
            i += 1
            continue
        ch = raw[i]
        if ch == "#":
            break
        if ch in (" ", "\t"):
            out.append(ch)
            i += 1
            continue
        prefix_len = 0
        while i + prefix_len < n and raw[i + prefix_len] in "rRuUbBfF" and prefix_len < 2:
            prefix_len += 1
        prefix = raw[i : i + prefix_len]
        if i + prefix_len + 3 <= n and raw[i + prefix_len : i + prefix_len + 3] in ('"""', "'''"):
            q = raw[i + prefix_len : i + prefix_len + 3]
            is_fstring = "f" in prefix.lower()
            is_doc = not code_seen_before and not is_fstring and state["expect_docstring"]
            if not code_seen_before:
                state["expect_docstring"] = False
            if not is_doc:
                out.append(raw[i : i + prefix_len + 3])
            i += prefix_len + 3
            triple = q
            is_docstring = is_doc
            code_seen_before = True
            continue
        if ch in ('"', "'"):
            j = i + 1
            while j < n:
                if raw[j] == "\\":
                    j += 2
                    continue
                if raw[j] == ch:
                    j += 1
                    break
                j += 1
            out.append(raw[i:j])
            i = j
            code_seen_before = True
            continue
        out.append(ch)
        code_seen_before = True
        i += 1

    state["triple"] = triple
    state["is_docstring"] = is_docstring

    # Update expect_docstring only when we are outside a triple-quoted string.
    if triple is None:
        stripped = "".join(out).strip()
        if stripped:
            if _PY_DEF_CLASS_RE.match(stripped):
                if stripped.endswith(":"):
                    state["in_header"] = False
                    state["expect_docstring"] = True
                else:
                    state["in_header"] = True
                    state["expect_docstring"] = False
            elif state["in_header"]:
                if stripped.endswith(":"):
                    state["in_header"] = False
                    state["expect_docstring"] = True
            elif not code_seen_before:
                pass
            elif raw.lstrip().startswith(('"""', "'''")) and not stripped:
                # Just closed a standalone docstring; expect_docstring already cleared.
                state["expect_docstring"] = False
            else:
                state["expect_docstring"] = False
    return "".join(out)


def _strip_block_comments(raw: str, state: dict) -> str:
    """Strip inline and multiline `/* ... */` comments while respecting `--` line comments,
    single-quoted SQL literals (`'...'` with `''` escapes), and SQLite quoted identifiers
    (`"..."` with `""` escapes, `[...]`, and `` `...` `` with doubled backtick escapes)."""
    out = []
    i = 0
    n = len(raw)
    in_block = state["block"]
    in_quote = state.get("in_quote")
    while i < n:
        if in_block:
            end = raw.find("*/", i)
            if end == -1:
                state["block"] = True
                state["in_quote"] = None
                return "".join(out)
            out.append(" ")
            i = end + 2
            in_block = False
            continue
        if in_quote is not None:
            ch = raw[i]
            out.append(ch)
            if ch == in_quote:
                if in_quote != "]" and i + 1 < n and raw[i + 1] == in_quote:
                    out.append(in_quote)
                    i += 2
                    continue
                in_quote = None
            i += 1
            continue
        if raw[i : i + 2] == "--":
            out.append(raw[i:])
            break
        ch = raw[i]
        if ch in ("'", '"', "`"):
            out.append(ch)
            in_quote = ch
            i += 1
            continue
        if ch == "[":
            out.append(ch)
            in_quote = "]"
            i += 1
            continue
        if raw[i : i + 2] == "/*":
            i += 2
            in_block = True
            continue
        out.append(ch)
        i += 1
    state["block"] = in_block
    state["in_quote"] = in_quote
    return "".join(out)


_SQL_ANY_DESTRUCTIVE = re.compile(
    r"\b(?:DROP\s+TABLE|DELETE\s+FROM|TRUNCATE)\b",
    re.IGNORECASE,
)
_SQL_ADD_COL_RE = re.compile(
    rf"^ALTER\s+TABLE\s+(?P<table>{_SQL_IDENT_PART})\s+"
    rf"ADD\s+COLUMN\s+(?P<col>{_SQL_IDENT_PART})\s+(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_SQL_COPY_UPDATE_RE = re.compile(
    rf"^UPDATE\s+(?P<table>{_SQL_IDENT_PART})\s+"
    rf"SET\s+(?P<dst>{_SQL_IDENT_PART})\s*=\s*(?P<src>{_SQL_IDENT_PART})$",
    re.IGNORECASE,
)
_SQL_DROP_COL_RE = re.compile(
    rf"^ALTER\s+TABLE\s+(?P<table>{_SQL_IDENT_PART})\s+"
    rf"DROP\s+COLUMN(?:\s+IF\s+EXISTS)?\s+(?P<col>{_SQL_IDENT_PART})$",
    re.IGNORECASE,
)
_SQL_RENAME_COL_RE = re.compile(
    rf"^ALTER\s+TABLE\s+(?P<table>{_SQL_IDENT_PART})\s+"
    rf"RENAME\s+COLUMN\s+(?P<src>{_SQL_IDENT_PART})\s+TO\s+(?P<dst>{_SQL_IDENT_PART})$",
    re.IGNORECASE,
)
_SQL_DROP_INDEX_RE = re.compile(
    rf"^DROP\s+INDEX(?:\s+IF\s+EXISTS)?\s+{_SQL_IDENT_PART}$",
    re.IGNORECASE,
)
_SQL_CREATE_INDEX_RE = re.compile(
    rf"^CREATE(?:\s+UNIQUE)?\s+INDEX(?:\s+IF\s+NOT\s+EXISTS)?\s+"
    rf"{_SQL_IDENT_PART}\s+ON\s+{_SQL_IDENT_PART}\s*\(.+\)"
    rf"(?:\s+WHERE\s+.+)?$",
    re.IGNORECASE | re.DOTALL,
)
_SQL_CHECK_RE = re.compile(r"\bCHECK\s*\(", re.IGNORECASE)
_SQL_IDENT_FIND_RE = re.compile(_SQL_IDENT_PART)


def _norm_sql_ident(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1].replace('""', '"').lower()
    if len(s) >= 2 and s[0] == "`" and s[-1] == "`":
        return s[1:-1].replace("``", "`").lower()
    if len(s) >= 2 and s[0] == "[" and s[-1] == "]":
        return s[1:-1].lower()
    return s.lower()


def _sql_masked_statements(sql: str) -> list[str] | None:
    """Split SQL into statements with `--` and `/* ... */` comments stripped and
    single-quoted string literals masked to `''`. Returns None if any comment or quoted
    token is unclosed."""
    stmts = []
    buf = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if sql[i : i + 2] == "--":
            nl = sql.find("\n", i + 2)
            buf.append(" ")
            if nl == -1:
                break
            i = nl + 1
            continue
        if sql[i : i + 2] == "/*":
            end = sql.find("*/", i + 2)
            if end == -1:
                return None
            buf.append(" ")
            i = end + 2
            continue
        if ch == "'":
            i += 1
            closed = False
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    closed = True
                    i += 1
                    break
                i += 1
            if not closed:
                return None
            buf.append("''")
            continue
        if ch in ('"', "`"):
            quote = ch
            start = i
            i += 1
            closed = False
            while i < n:
                if sql[i] == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                        continue
                    closed = True
                    i += 1
                    break
                i += 1
            if not closed:
                return None
            buf.append(sql[start:i])
            continue
        if ch == "[":
            end = sql.find("]", i + 1)
            if end == -1:
                return None
            buf.append(sql[i : end + 1])
            i = end + 1
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def _mask_sql_quoted_idents(sql: str) -> str:
    """Replace `"..."`, `` `...` ``, and `[...]` quoted identifiers with equal-length
    spaces so keyword regexes (like `CHECK (`) and paren depth scans cannot be spoofed by
    identifier names while preserving exact character offsets into `sql`."""
    out = list(sql)
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ('"', "`"):
            start = i
            i += 1
            while i < n:
                if sql[i] == ch:
                    if i + 1 < n and sql[i + 1] == ch:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out[start:i] = [" "] * (i - start)
            continue
        if ch == "[":
            end = sql.find("]", i + 1)
            stop = n if end == -1 else end + 1
            out[i:stop] = [" "] * (stop - i)
            i = stop
            continue
        i += 1
    return "".join(out)


def _has_valid_check_constraint(masked_rest: str, tmp_col_norm: str) -> bool:
    """True when `masked_rest` (comment-stripped and string-masked) contains a balanced
    `CHECK (...)` constraint outside quoted identifiers referencing `tmp_col_norm`."""
    search_rest = _mask_sql_quoted_idents(masked_rest)
    n = len(search_rest)
    for m in _SQL_CHECK_RE.finditer(search_rest):
        depth = 1
        pos = m.end()
        while pos < n and depth > 0:
            c = search_rest[pos]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            pos += 1
        if depth != 0:
            continue
        inner = masked_rest[m.end() : pos - 1].strip()
        if not inner:
            continue
        if any(
            _norm_sql_ident(tok.group(0)) == tmp_col_norm
            for tok in _SQL_IDENT_FIND_RE.finditer(inner)
        ):
            return True
    return False


def _is_additive_check_widening_migration(sql: str) -> bool:
    """True only when `sql` is a safe SQLite additive CHECK-widening column-copy migration
    (HIR-1343) under a strict statement allowlist:
    1. Contains NO `DROP TABLE`, `DELETE FROM`, or `TRUNCATE` (on any table).
    2. EVERY non-empty statement in the migration is one of ONLY:
       - `ALTER TABLE <table> ADD COLUMN <tmp_col> ... CHECK (...)` referencing `<tmp_col>`,
       - an unconditional `UPDATE <table> SET <tmp_col> = <col>`,
       - `ALTER TABLE <table> DROP COLUMN [IF EXISTS] <col>`,
       - `ALTER TABLE <table> RENAME COLUMN <tmp_col> TO <col>`,
       - `DROP INDEX [IF EXISTS] <idx>`, or
       - `CREATE [UNIQUE] INDEX [IF NOT EXISTS] <idx> ON <table> (...) [WHERE ...]`.
       Any other statement fails closed and returns False.
    3. Contains at least one `DROP COLUMN`, and ALL `ADD COLUMN`, `UPDATE`, `DROP COLUMN`,
       and `RENAME COLUMN` statements pair 1-to-1 with zero leftovers in strict causal order
       (`ADD < COPY < DROP < RENAME`) on the same `(table, tmp_col, col)` (`tmp_col != col`)."""
    stmts = _sql_masked_statements(sql)
    if not stmts:
        return False
    if any(_SQL_ANY_DESTRUCTIVE.search(s) for s in stmts):
        return False

    adds = []  # (idx, table, tmp_col)
    copies = []  # (idx, table, tmp_col, col)
    drops = []  # (idx, table, col)
    renames = []  # (idx, table, tmp_col, col)

    for idx, stmt in enumerate(stmts):
        m_drop = _SQL_DROP_COL_RE.match(stmt)
        if m_drop:
            drops.append(
                (idx, _norm_sql_ident(m_drop.group("table")), _norm_sql_ident(m_drop.group("col")))
            )
            continue
        if MIGRATION_DROP_COLUMN.search(stmt):
            return False
        m_add = _SQL_ADD_COL_RE.match(stmt)
        if m_add:
            table = _norm_sql_ident(m_add.group("table"))
            tmp_col = _norm_sql_ident(m_add.group("col"))
            if not _has_valid_check_constraint(m_add.group("rest"), tmp_col):
                return False
            adds.append((idx, table, tmp_col))
            continue
        m_upd = _SQL_COPY_UPDATE_RE.match(stmt)
        if m_upd:
            copies.append(
                (
                    idx,
                    _norm_sql_ident(m_upd.group("table")),
                    _norm_sql_ident(m_upd.group("dst")),
                    _norm_sql_ident(m_upd.group("src")),
                )
            )
            continue
        m_ren = _SQL_RENAME_COL_RE.match(stmt)
        if m_ren:
            renames.append(
                (
                    idx,
                    _norm_sql_ident(m_ren.group("table")),
                    _norm_sql_ident(m_ren.group("src")),
                    _norm_sql_ident(m_ren.group("dst")),
                )
            )
            continue
        if _SQL_DROP_INDEX_RE.match(stmt) or _SQL_CREATE_INDEX_RE.match(stmt):
            continue
        return False

    if not drops or not (len(adds) == len(copies) == len(drops) == len(renames)):
        return False

    used_adds = set()
    used_copies = set()
    used_renames = set()
    for drop_idx, table, col in drops:
        matched = None
        for add_i, (add_idx, a_tbl, tmp_col) in enumerate(adds):
            if add_i in used_adds or a_tbl != table or tmp_col == col or add_idx >= drop_idx:
                continue
            copy_i = next(
                (
                    ci
                    for ci, (c_idx, c_tbl, c_dst, c_src) in enumerate(copies)
                    if ci not in used_copies
                    and c_tbl == table
                    and c_dst == tmp_col
                    and c_src == col
                    and add_idx < c_idx < drop_idx
                ),
                None,
            )
            if copy_i is None:
                continue
            ren_i = next(
                (
                    ri
                    for ri, (r_idx, r_tbl, r_src, r_dst) in enumerate(renames)
                    if ri not in used_renames
                    and r_tbl == table
                    and r_src == tmp_col
                    and r_dst == col
                    and drop_idx < r_idx
                ),
                None,
            )
            if ren_i is None:
                continue
            matched = (add_i, copy_i, ren_i)
            break
        if matched is None:
            return False
        used_adds.add(matched[0])
        used_copies.add(matched[1])
        used_renames.add(matched[2])

    return True


def destructive_sql(path, patch):
    """Plain-words findings for lines added in `patch` that delete, drop or empty a jobs
    table; [] when none. A table named only at run time (`{table}`, `%s`, `?`) counts: it
    could be one of them, and the merger cannot tell.

    Rule 5 (HIR-1289): ignores test files, pure comment lines, and valid standalone Python
    docstring prose so tests and docs never false-trip, while strictly catching real
    executable SQL (including inside call parens, f-strings, escaped triple quotes, after
    single-line docstrings, and after SQL `-- /*`, `'/*'`, `"/*"`, `[/*]`, or `` `/*` ``)
    and `DROP COLUMN` in `app/migrations/*` — except CI-verified additive SQLite
    CHECK-widening column-copy migrations (`_is_additive_check_widening_migration`,
    HIR-1343)."""
    norm_path = (path or "").strip()
    if norm_path.startswith("./"):
        norm_path = norm_path[2:]
    if _TEST_FILE.search(norm_path):
        return []
    is_py = norm_path.endswith(".py")
    is_migration = norm_path.startswith("app/migrations/")
    is_sql_migration = is_migration and norm_path.endswith(".sql")

    findings = []
    drop_col_findings = []
    migration_added_lines = []
    hunk_count = 0
    has_non_added = False
    py_state = {
        "triple": None,
        "is_docstring": False,
        "expect_docstring": False,
        "in_header": False,
    }
    block_state = {"block": False, "in_quote": None}
    for line in (patch or "").splitlines():
        if line.startswith("@@ "):
            hunk_count += 1
            hm = _HUNK_HEADER_RE.match(line)
            new_start = int(hm.group(3)) if hm else 0
            py_state = {
                "triple": None,
                "is_docstring": False,
                "expect_docstring": new_start in (0, 1),
                "in_header": False,
            }
            block_state = {"block": False, "in_quote": None}
            continue
        if line.startswith(("+++", "---", "\\")):
            continue
        if line.startswith("-"):
            has_non_added = True
            continue
        is_added = line.startswith("+")
        if not is_added:
            has_non_added = True
        raw = line[1:] if is_added or line.startswith(" ") else line

        if is_py:
            scan_text = _scan_py_line(raw, py_state)
        else:
            scan_text = _strip_block_comments(raw, block_state)

        if not is_added:
            continue
        if is_sql_migration:
            migration_added_lines.append(scan_text)
        stripped = scan_text.strip()
        if not stripped or stripped.startswith(("#", "--", "//")):
            continue
        if not is_py and stripped.startswith("*"):
            continue
        for m in DESTRUCTIVE_SQL.finditer(scan_text):
            table = m.group("table")
            if table[0] in "{%?":
                findings.append(
                    f"{path} runs '{m.group('verb').upper()}' on a table named only when it runs, "
                    "which could be a jobs table"
                )
            elif _is_job_table(table):
                findings.append(f"{path} runs '{m.group(0)}' on a jobs table")
        if is_migration and MIGRATION_DROP_COLUMN.search(scan_text):
            drop_col_findings.append(f"{path} runs 'DROP COLUMN' in a migration")

    if is_sql_migration:
        added_sql = "\n".join(migration_added_lines)
        stmts = _sql_masked_statements(added_sql)
        if stmts is None:
            has_multiline_drop = bool(MIGRATION_DROP_COLUMN.search(added_sql))
        else:
            has_multiline_drop = any(MIGRATION_DROP_COLUMN.search(s) for s in stmts)
        if drop_col_findings or has_multiline_drop:
            safe_additive = (
                stmts is not None
                and not has_non_added
                and hunk_count <= 1
                and not block_state["block"]
                and block_state["in_quote"] is None
                and _is_additive_check_widening_migration(added_sql)
            )
            if not safe_additive:
                findings.extend(drop_col_findings or [f"{path} runs 'DROP COLUMN' in a migration"])
    elif drop_col_findings:
        findings.extend(drop_col_findings)
    return findings


def _assigned_names(target):
    """Plain variable names bound directly by an assignment target (including unpacking)."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out = []
        for elt in target.elts:
            out.extend(_assigned_names(elt))
        return out
    return []


def _node_start_line(node):
    """First line of a top-level statement, including any decorators."""
    decorators = getattr(node, "decorator_list", ())
    return min([node.lineno, *(d.lineno for d in decorators)])


def _import_time_exprs(node):
    """AST nodes inside top-level `node` that execute at module import time (HIR-1210).

    For functions, excludes the body (which only runs when called) and bare-Name defaults
    or annotations like `model: str = DEFAULT_MODEL`, while keeping decorators and non-Name
    defaults or parameter/return annotations such as `x: TOOL.__setitem__(...)`. For
    classes, returns `[node]` so any class whose body, methods, bases, or decorators
    reference a guarded name is covered."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return []
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        defaults = [
            *node.args.defaults,
            *(d for d in node.args.kw_defaults if d is not None),
        ]
        all_args = [
            *node.args.posonlyargs,
            *node.args.args,
            *node.args.kwonlyargs,
            *(a for a in (node.args.vararg, node.args.kwarg) if a is not None),
        ]
        annotations = [
            *(a.annotation for a in all_args if a.annotation is not None),
            *([] if node.returns is None else [node.returns]),
        ]
        return [
            *node.decorator_list,
            *(e for e in (*defaults, *annotations) if not isinstance(e, ast.Name)),
        ]
    return [node]


def _import_time_mutating_funcs(body, defs, guarded):
    """Top-level functions reachable at import time that reference (directly or
    transitively) any name in `guarded` (HIR-1210)."""
    funcs = {
        name: [n for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for name, nodes in defs.items()
    }
    funcs = {k: v for k, v in funcs.items() if v}
    if not funcs:
        return set()
    reachable = set()
    todo = []
    for node in body:
        for expr in _import_time_exprs(node):
            for sub in ast.walk(expr):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    if sub.id in funcs and sub.id not in reachable:
                        reachable.add(sub.id)
                        todo.append(sub.id)
    while todo:
        cur = todo.pop()
        for fn in funcs[cur]:
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    if sub.id in funcs and sub.id not in reachable:
                        reachable.add(sub.id)
                        todo.append(sub.id)
    touching = {
        name
        for name in reachable
        if any(
            isinstance(sub, ast.Name) and sub.id in guarded
            for fn in funcs[name]
            for sub in ast.walk(fn)
        )
    }
    changed = True
    while changed:
        changed = False
        for name in reachable - touching:
            if any(
                isinstance(sub, ast.Name) and sub.id in touching
                for fn in funcs[name]
                for sub in ast.walk(fn)
            ):
                touching.add(name)
                changed = True
    return touching


def _top_level_defs(body):
    defs = {}
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs.setdefault(node.name, []).append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for n in _assigned_names(t):
                    defs.setdefault(n, []).append(node)
    return defs


def guarded_ranges(source, names=GUARDED_EXTRACTOR, follow_except=NOT_SENT_TO_THE_MODEL):
    """(start, end) line ranges, 1-based inclusive, of guarded top-level statements in
    `source` (HIR-610, HIR-1210).

    Includes:
    - every top-level definition (`def`, `class`, plain assignment) named in `names`;
    - when `follow_except` is not None, any other top-level definition transitively
      referenced by a guarded definition (or by an import-time statement touching one)
      unless named in `follow_except` — so a helper constant added to `extraction_input`
      is guarded on subsequent edits too;
    - every top-level import that binds a guarded name;
    - every import-time statement or expression — top-level statements (`AugAssign`,
      subscript/attribute assignment, method calls, `Delete`, control flow), `class`
      bodies, function decorators / non-Name default arguments, and top-level helper
      functions called at import time — that references a guarded name.
    """
    body = ast.parse(source).body
    defs = _top_level_defs(body)
    guarded = set(names)
    if follow_except is not None:
        excepted = set(follow_except)
        changed = True
        while changed:
            changed = False
            for g in list(guarded):
                for node in defs.get(g, ()):
                    for sub in ast.walk(node):
                        if (
                            isinstance(sub, ast.Name)
                            and sub.id in defs
                            and sub.id not in guarded
                            and sub.id not in excepted
                        ):
                            guarded.add(sub.id)
                            changed = True
            active = guarded | _import_time_mutating_funcs(body, defs, guarded)
            for node in body:
                exprs = _import_time_exprs(node)
                referenced = {
                    sub.id for expr in exprs for sub in ast.walk(expr) if isinstance(sub, ast.Name)
                }
                if referenced & active:
                    for name in referenced:
                        if name in defs and name not in guarded and name not in excepted:
                            guarded.add(name)
                            changed = True

    active = guarded | _import_time_mutating_funcs(body, defs, guarded)
    ranges = []
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in active or any(
                isinstance(sub, ast.Name) and sub.id in active
                for expr in _import_time_exprs(node)
                for sub in ast.walk(expr)
            ):
                ranges.append((_node_start_line(node), node.end_lineno))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bound = {(a.asname or a.name).split(".")[0] for a in node.names}
            if bound & guarded:
                ranges.append((node.lineno, node.end_lineno))
        else:
            if any(isinstance(sub, ast.Name) and sub.id in active for sub in ast.walk(node)):
                ranges.append((node.lineno, node.end_lineno))
    return ranges


def apply_patch(source, patch):
    """Apply unified diff `patch` to `source`. Returns `(new_source, added_linenos)` where
    `added_linenos` is the set of 1-based line numbers in `new_source` added by `+` lines,
    or `None` when the patch cannot be applied cleanly."""
    if patch is None or source is None:
        return None
    trailing = "\n" if source.endswith("\n") else ""
    old_lines = source[:-1].split("\n") if trailing else (source.split("\n") if source else [])
    patch_lines = (
        patch[:-1].split("\n") if patch.endswith("\n") else (patch.split("\n") if patch else [])
    )
    out = []
    added = set()
    old_idx = 0
    saw_hunk = False
    for line in patch_lines:
        m = HUNK.match(line)
        if m:
            saw_hunk = True
            old_start = int(m.group(1))
            old_count = 1 if m.group(2) is None else int(m.group(2))
            # Zero-context pure insertion `@@ -k,0 +... @@` inserts AFTER 1-based line k
            # (0-based index k; index 0 when k == 0).
            target = old_start if old_count == 0 else (old_start - 1 if old_start > 0 else 0)
            if target < old_idx or target > len(old_lines):
                return None
            out.extend(old_lines[old_idx:target])
            old_idx = target
            continue
        if not saw_hunk or line.startswith("\\"):
            continue
        if line.startswith("-"):
            if old_idx >= len(old_lines):
                return None
            old_idx += 1
        elif line.startswith("+"):
            out.append(line[1:])
            added.add(len(out))
        elif line.startswith(" ") or line == "":
            if old_idx >= len(old_lines):
                return None
            out.append(old_lines[old_idx])
            old_idx += 1
        else:
            return None
    if not saw_hunk:
        return (source, set()) if not patch.strip() else None
    out.extend(old_lines[old_idx:])
    return "\n".join(out) + trailing, added


def touches_guarded(patch, ranges):
    """Does any hunk of `patch` (old-side line numbers against the source the ranges came
    from) remove a line inside a guarded range, or insert one between two of its lines?"""
    old = None
    for line in (patch or "").splitlines():
        m = HUNK.match(line)
        if m:
            old_start = int(m.group(1))
            old_count = 1 if m.group(2) is None else int(m.group(2))
            old = old_start + 1 if old_count == 0 else old_start
            continue
        if old is None:
            continue
        if line.startswith("-"):
            if any(s <= old <= e for s, e in ranges):
                return True
            old += 1
        elif line.startswith("+"):
            # Inserted before old line `old`: inside only when strictly between the ends.
            if any(s < old <= e for s, e in ranges):
                return True
        elif line.startswith("\\"):
            continue  # "\ No newline at end of file"
        else:
            old += 1
    return False


def _guarded_file_status(patch, base_source, names, follow_except):
    """Return 'touched', 'unreadable', or None for a guarded Python file's diff.

    Checks both the merge base's guarded ranges (deletions and mid-range insertions) and
    the patched file's guarded ranges (new top-level statements that mutate, shadow, or
    redefine a guarded name, HIR-1210). Fails closed ('unreadable') when the patch or
    source is missing, cannot be applied, or does not parse as Python.
    """
    if patch is None or base_source is None:
        return "unreadable"
    try:
        old_ranges = guarded_ranges(base_source, names=names, follow_except=follow_except)
    except SyntaxError:
        return "unreadable"
    if touches_guarded(patch, old_ranges):
        return "touched"
    applied = apply_patch(base_source, patch)
    if applied is None:
        return "unreadable"
    new_source, added_linenos = applied
    try:
        new_ranges = guarded_ranges(new_source, names=names, follow_except=follow_except)
    except SyntaxError:
        return "unreadable"
    if any(s <= n <= e for n in added_linenos for s, e in new_ranges):
        return "touched"
    return None


def _match_patterns(names, patterns):
    matched = []
    for n in names:
        norm = n[2:] if n.startswith("./") else n
        if any(fnmatch.fnmatchcase(norm, pat) for pat in patterns):
            matched.append(n)
    return matched


def _strict_json_loads(raw):
    """Parse JSON while rejecting duplicate object keys (prevents split smuggling)."""

    def _no_dups(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"duplicate JSON key: {k!r}")
            out[k] = v
        return out

    return json.loads(raw, object_pairs_hook=_no_dups)


def has_decision_record(files, read_head_file=None):
    """True when the PR includes at least one top-level, still-present `decisions/*.md`."""
    dest_files = getattr(files, "dest", files)
    for f in dest_files or ():
        if not f or not f.strip():
            continue
        norm = f.strip().removeprefix("./")
        if re.fullmatch(r"decisions/[^/]+\.md", norm):
            if read_head_file is None or bool(read_head_file(norm)):
                return True
    return False


_BASE_MISSING = object()
_ANY_HEX40 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{40}(?![0-9a-fA-F])")


def has_judge_approval(comments, head_sha):
    """True when the latest trusted comment judging full 40-hex `head_sha` starts with
    `**Judge: approved**`. A trusted `**Judge: rejected**` mentioning `head_sha` OR
    omitting any 40-hex SHA revokes approval (untrusted commenters fail closed)."""
    if not head_sha or not re.fullmatch(r"[0-9a-fA-F]{40}", head_sha):
        return False
    sha_pat = re.compile(rf"(?<![0-9a-fA-F]){re.escape(head_sha)}(?![0-9a-fA-F])", re.IGNORECASE)
    verdict = False
    for c in comments or ():
        if not isinstance(c, dict):
            continue
        assoc = (c.get("author_association") or "").upper()
        if assoc not in JUDGE_TRUSTED_ASSOCIATIONS:
            continue
        body = (c.get("body") or "").lstrip()
        if body.startswith(JUDGE_APPROVED_PREFIX) and sha_pat.search(body):
            verdict = True
        elif body.startswith(JUDGE_REJECTED_PREFIX) and (
            sha_pat.search(body) or not _ANY_HEX40.search(body)
        ):
            verdict = False
    return verdict


def _is_additive_agents_md(patch):
    """True only for non-empty additive-only AGENTS.md doc edits with no removed non-blank
    lines and no added lines referencing protected rule/floor identifiers (case-insensitive).
    Splits only on `\\n` and only ignores `--- `/`+++ ` headers before the first hunk."""
    if not patch:
        return False
    saw_add = False
    in_hunk = False
    for line in patch.split("\n"):
        if line.startswith("@@ "):
            in_hunk = True
            continue
        if not in_hunk and line.startswith(("+++ ", "--- ")):
            continue
        if not in_hunk:
            continue
        if line.startswith("-"):
            if line[1:].strip():
                return False
        elif line.startswith("+"):
            text = line[1:]
            if text.strip():
                saw_add = True
            low = text.lower()
            if any(tok in low for tok in COUNCIL_AGENTS_FORBIDDEN):
                return False
    return saw_add


def _is_dev_golden(path, read_file=None, read_base_file=None):
    """Fail-closed: True only when `path` is a top-level `evals/goldens/golden_*.json`
    whose JSON (strict, no duplicate keys) declares `"split": "dev"` at HEAD — AND also
    declared `"split": "dev"` at the merge base (or `read_base_file` returned `_BASE_MISSING`,
    proving it is new). A `None` base read means a read/git error and fails closed."""
    norm = path.strip().removeprefix("./")
    if not re.fullmatch(r"evals/goldens/golden_[^/]+\.json", norm):
        return False
    raw_head = read_file(norm) if read_file is not None else None
    if not raw_head:
        return False
    try:
        head_data = _strict_json_loads(raw_head)
    except (ValueError, TypeError):
        return False
    if not (isinstance(head_data, dict) and head_data.get("split") == "dev"):
        return False
    if read_base_file is not None:
        raw_base = read_base_file(norm)
        if raw_base is None:
            return False
        if raw_base is not _BASE_MISSING:
            try:
                base_data = _strict_json_loads(raw_base)
            except (ValueError, TypeError):
                return False
            if not (isinstance(base_data, dict) and base_data.get("split") == "dev"):
                return False
    return True


def partition_hard_stops(files, patches=None, read_file=None, read_base_file=None):
    """Split `hard_stops` into `(always_hard, council_eligible)` (HIR-1322).

    `council_eligible` may only contain: non-deleted `evals/LABELING.md`, verified
    `"split": "dev"` goldens under `evals/goldens/golden_*.json` (never flipped from
    `heldout`), and additive-only `AGENTS.md` doc updates. Everything else stays in
    `always_hard` regardless of `council-approved`."""
    patches = patches or {}
    names = sorted({f.strip() for f in files if f and f.strip()})
    always_hard = []
    eligible = []
    gov = _match_patterns(names, GOVERNANCE_PATHS)
    if gov:
        gov_hard = []
        for g in gov:
            norm = g.removeprefix("./")
            if norm == "AGENTS.md" and _is_additive_agents_md(patches.get(g)):
                eligible.append(g)
            else:
                gov_hard.append(g)
        if gov_hard:
            always_hard.append(
                "it changes governance or agent-rule enforcement paths: " + ", ".join(gov_hard)
            )
    score = _match_patterns(names, SCORE_PATHS)
    if score:
        score_hard = []
        for s in score:
            norm = s.removeprefix("./")
            if norm == "evals/LABELING.md" and (read_file is None or bool(read_file(norm))):
                eligible.append(s)
            elif _is_dev_golden(norm, read_file=read_file, read_base_file=read_base_file):
                eligible.append(s)
            else:
                score_hard.append(s)
        if score_hard:
            always_hard.append(
                "it changes how the score is measured (the labelling guide, the eval's rules or "
                "stop lines, or the Goldens): " + ", ".join(score_hard)
            )
    infra = _match_patterns(names, INFRA_BILLING_PATHS)
    if infra:
        always_hard.append(
            "it changes deploy, protection, or billing/cost-control paths: " + ", ".join(infra)
        )
    return always_hard, eligible


def council_cleared(pr, files, patches, comments, read_file=None, read_base_file=None):
    """Evaluate the Decider + Judge council gate (HIR-1322).

    Returns `(hard_remaining, cleared_files)`:
    - When `council-approved` label + trusted latest `**Judge: approved**` comment on
      exact 40-hex head SHA + live top-level `decisions/*.md` all hold, `council_eligible`
      files are cleared.
    - Otherwise, falls back to the full `hard_stops(files)` list and clears nothing."""
    labels = {lbl["name"] for lbl in pr.get("labels", [])}
    head_sha = (pr.get("head") or {}).get("sha") or ""
    always_hard, eligible = partition_hard_stops(
        files, patches=patches, read_file=read_file, read_base_file=read_base_file
    )
    if (
        eligible
        and COUNCIL_APPROVED in labels
        and has_decision_record(files, read_head_file=read_file)
        and has_judge_approval(comments, head_sha)
    ):
        return always_hard, eligible
    return hard_stops(files), []


def hard_stops(files):
    """Hard-stop path groups (HIR-1289, Rule 5): ALWAYS require needs-chandler, NEVER
    bypassed by a blanket ticket `approved` label."""
    names = sorted({f.strip() for f in files if f and f.strip()})
    stops = []
    gov = _match_patterns(names, GOVERNANCE_PATHS)
    if gov:
        stops.append("it changes governance or agent-rule enforcement paths: " + ", ".join(gov))
    score = _match_patterns(names, SCORE_PATHS)
    if score:
        stops.append(
            "it changes how the score is measured (the labelling guide, the eval's rules or "
            "stop lines, or the Goldens): " + ", ".join(score)
        )
    infra = _match_patterns(names, INFRA_BILLING_PATHS)
    if infra:
        stops.append(
            "it changes deploy, protection, or billing/cost-control paths: " + ", ".join(infra)
        )
    return stops


def path_stops(files, patches=None, extract_source=None, pipeline_source=None, skip_score_files=()):
    """The plain-words reasons this PR is Chandler's merge, whatever its labels; [] when
    it is not (HIR-610, HIR-1289). `files` is the changed-file list; `patches` maps a file
    to its diff as GitHub sends it (None for a file too large to send).

    Stop 1 reads every non-test file's added executable lines for destructive SQL on a jobs
    table (and `DROP COLUMN` in `app/migrations/*`, except CI-verified additive SQLite
    CHECK-widening column-copy migrations per HIR-1343). Stop 2 checks `SCORE_PATHS`. The manual
    1-click pause on `GUARDED_EXTRACTOR` and `GUARDED_PIPELINE` is removed in favor of
    metric-gated auto-merge (Rule 2, HIR-1289): PRs touching `app/extract.py` or
    `taxonomy/skills.json` require `Eval gate` (and `Dev eval` when present) to succeed.
    """
    patches = patches or {}
    skip = {s.strip() for s in (skip_score_files or ()) if s and s.strip()}
    names = sorted({f.strip() for f in files if f.strip()})
    stops = []
    for name in names:
        patch = patches.get(name)
        if patch is None and name in patches and name.endswith((".py", ".sql", ".sh")):
            stops.append(
                f"it changes {name}, which is too large to read here for a delete on the jobs tables"
            )
            continue
        stops.extend(destructive_sql(name, patch))
    score = [s for s in _match_patterns(names, SCORE_PATHS) if s not in skip]
    if score:
        stops.append(
            "it changes how the score is measured (the labelling guide, the eval's rules or "
            "stop lines, or the Goldens): " + ", ".join(score)
        )
    deploy = _match_patterns(names, DEPLOY_PATHS)
    if deploy:
        stops.append(
            "it changes VM deploy config paths without intake approval: " + ", ".join(deploy)
        )
    return stops


def eval_gate_ok(files, checks):
    """Rule 2 (HIR-1289): if a PR touches `app/extract.py` or `taxonomy/skills.json`, require
    `Eval gate` completed/success AND if `Dev eval` exists on the commit require it
    completed/success. Returns `(ok, reason_or_none)`."""
    if not any(
        ((f or "").strip()[2:] if (f or "").strip().startswith("./") else (f or "").strip())
        in EVAL_GATED_FILES
        for f in files or ()
    ):
        return True, None
    latest = {}
    for entry in checks or ():
        name, status, conclusion = entry[0], entry[1], entry[2]
        if name == DEV_EVAL_CHECK and (status, conclusion) == ("completed", "skipped"):
            continue
        latest[name] = (status, conclusion)
    gate = latest.get(EVAL_GATE_CHECK)
    if gate is None or gate != ("completed", "success"):
        state = "missing" if gate is None else f"{gate[0]}/{gate[1]}"
        return False, f"'{EVAL_GATE_CHECK}' has not passed on the newest commit ({state})"
    dev_eval = latest.get(DEV_EVAL_CHECK)
    if dev_eval is not None and dev_eval != ("completed", "success"):
        return (
            False,
            f"'{DEV_EVAL_CHECK}' has not passed on the newest commit ({dev_eval[0]}/{dev_eval[1]})",
        )
    return True, None


_SCOPE_EXCLUDED_PREFIXES = (
    "tests/",
    "evals/results/",
    "evals/redteam/results/",
    "bug-memory/drafts/",
)
_SCOPE_EXCLUDED_FILE_RE = re.compile(r"\.(test|spec)\.[A-Za-z0-9]+$")
_TOML_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_TOML_DEP_NAME_RE = re.compile(r"""['"]([A-Za-z0-9_.\-]+)""")
_JSON_DEP_KEY_RE = re.compile(r"""^\s*"(dependencies|devDependencies)"\s*:\s*\{""")
_JSON_PKG_LINE_RE = re.compile(r"""^\s*"((?:@[^"/]+/)?[^"]+)"\s*:\s*"[^"]+"\s*,?\s*$""")
_LOCK_NAME_RE = re.compile(r"""^\s*name\s*=\s*"([^"]+)"\s*$""")
_LOCK_NODE_MOD_RE = re.compile(r"""^\s*"(node_modules/[^"]+)"\s*:\s*\{""")


def _norm_py_pkg(name):
    return re.sub(r"[-_.]+", "-", (name or "").strip()).lower()


def _is_non_test_source_file(path):
    norm = (path or "").strip()
    if norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return False
    if norm == "tests/fixtures/migration_sha256.json":
        return False
    if any(norm.startswith(p) for p in _SCOPE_EXCLUDED_PREFIXES):
        return False
    if _SCOPE_EXCLUDED_FILE_RE.search(norm):
        return False
    return True


def _added_dep_in_pyproject(patch):
    """True only when a new dependency package name is added (ignores version bumps & comments)."""
    if not patch:
        return False
    section = ""
    in_dep_array = False
    added_pkgs = set()
    removed_pkgs = set()
    for line in patch.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("@@ "):
            section = ""
            in_dep_array = False
            continue
        is_added = line.startswith("+")
        is_removed = line.startswith("-")
        raw = line[1:] if is_added or is_removed or line.startswith(" ") else line
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m_sec = _TOML_SECTION_RE.match(raw)
        if m_sec:
            if not is_removed:
                section = m_sec.group(1).strip().lower()
                in_dep_array = False
            continue
        target_set = added_pkgs if is_added else (removed_pkgs if is_removed else None)
        if section in ("project.optional-dependencies", "dependency-groups"):
            if "=" in stripped and "[" in stripped:
                rhs = stripped.split("[", 1)[1]
                if not is_removed:
                    in_dep_array = "]" not in rhs
                if target_set is not None:
                    for m in _TOML_DEP_NAME_RE.finditer(rhs.split("#", 1)[0]):
                        target_set.add(_norm_py_pkg(m.group(1)))
                continue
            if in_dep_array:
                if target_set is not None:
                    m = _TOML_DEP_NAME_RE.match(stripped.split("#", 1)[0])
                    if m:
                        target_set.add(_norm_py_pkg(m.group(1)))
                if not is_removed and "]" in stripped:
                    in_dep_array = False
                continue
        elif section == "project":
            if re.match(r"^dependencies\s*=\s*\[", stripped):
                rhs = stripped.split("[", 1)[1]
                if target_set is not None:
                    for m in _TOML_DEP_NAME_RE.finditer(rhs.split("#", 1)[0]):
                        target_set.add(_norm_py_pkg(m.group(1)))
                if not is_removed:
                    in_dep_array = "]" not in rhs
                continue
            if in_dep_array:
                if target_set is not None:
                    m = _TOML_DEP_NAME_RE.match(stripped.split("#", 1)[0])
                    if m:
                        target_set.add(_norm_py_pkg(m.group(1)))
                if not is_removed and "]" in stripped:
                    in_dep_array = False
                continue
        elif section == "project.dependencies":
            if target_set is not None:
                m = _TOML_DEP_NAME_RE.match(stripped.split("#", 1)[0])
                if m:
                    target_set.add(_norm_py_pkg(m.group(1)))
        elif not section and re.match(r"^dependencies\s*=\s*\[", stripped):
            rhs = stripped.split("[", 1)[1]
            if target_set is not None:
                for m in _TOML_DEP_NAME_RE.finditer(rhs.split("#", 1)[0]):
                    target_set.add(_norm_py_pkg(m.group(1)))
    return bool(added_pkgs - removed_pkgs)


def _added_dep_in_package_json(patch):
    """True only when a new package key is added (ignores version bumps)."""
    if not patch:
        return False
    in_deps = False
    added_pkgs = set()
    removed_pkgs = set()
    for line in patch.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("@@ "):
            in_deps = False
            continue
        is_added = line.startswith("+")
        is_removed = line.startswith("-")
        raw = line[1:] if is_added or is_removed or line.startswith(" ") else line
        if _JSON_DEP_KEY_RE.match(raw):
            in_deps = True
            continue
        if in_deps:
            if not is_removed and "}" in raw:
                in_deps = False
                continue
            m = _JSON_PKG_LINE_RE.match(raw)
            if m:
                if is_added:
                    added_pkgs.add(m.group(1))
                elif is_removed:
                    removed_pkgs.add(m.group(1))
    return bool(added_pkgs - removed_pkgs)


def _added_dep_in_uv_lock(patch):
    added_names = set()
    removed_names = set()
    added_bare_pkg = 0
    removed_bare_pkg = 0
    for line in patch.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            body = line[1:]
            if body.strip() == "[[package]]":
                added_bare_pkg += 1
            elif m := _LOCK_NAME_RE.match(body):
                added_names.add(_norm_py_pkg(m.group(1)))
        elif line.startswith("-"):
            body = line[1:]
            if body.strip() == "[[package]]":
                removed_bare_pkg += 1
            elif m := _LOCK_NAME_RE.match(body):
                removed_names.add(_norm_py_pkg(m.group(1)))
    if added_names or removed_names:
        return bool(added_names - removed_names)
    return added_bare_pkg > removed_bare_pkg


def _added_dep_in_package_lock(patch):
    added = set()
    removed = set()
    for line in patch.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            m = _LOCK_NODE_MOD_RE.match(line[1:])
            if m:
                added.add(m.group(1))
        elif line.startswith("-"):
            m = _LOCK_NODE_MOD_RE.match(line[1:])
            if m:
                removed.add(m.group(1))
    return bool(added - removed)


def _added_dependencies(files, patches):
    """Return list of manifest/lock files where a new dependency entry was added."""
    hits = []
    for path in sorted({f.strip() for f in files if f and f.strip()}):
        norm = path[2:] if path.startswith("./") else path
        patch = (patches or {}).get(path)
        if not patch:
            continue
        if norm == "pyproject.toml" and _added_dep_in_pyproject(patch):
            hits.append(norm)
        elif norm == "web/package.json" and _added_dep_in_package_json(patch):
            hits.append(norm)
        elif norm == "uv.lock" and _added_dep_in_uv_lock(patch):
            hits.append(norm)
        elif norm == "web/package-lock.json" and _added_dep_in_package_lock(patch):
            hits.append(norm)
    return hits


def scope_creep_stops(pr, files, patches=None, ticket_labels=(), clean_undo=False):
    """Rule 4 (HIR-1289): anti-scope-creep tripwires.

    Skipped for verified clean undo PRs (`clean_undo=True`, computed via `is_clean_undo`)
    and `bug-memory/` draft PRs. Checks:
    1. New dependency added in pyproject.toml, web/package.json, uv.lock, or web/package-lock.json.
    2. More than 10 non-test source files changed.
    3. `process/FEATURE_MAP.md` touched without UI/behavior source files and without `Feature`/`UI` ticket label.
    """
    pr = pr or {}
    if clean_undo or is_bug_memory_draft_pr(pr, files):
        return []

    stops = []
    dep_hits = _added_dependencies(files, patches or {})
    if dep_hits:
        stops.append("new dependency added in " + ", ".join(dep_hits))

    source_files = sorted({f for f in files if _is_non_test_source_file(f)})
    if len(source_files) > SCOPE_MAX_SOURCE_FILES:
        stops.append(
            f"touches {len(source_files)} non-test source files (limit is {SCOPE_MAX_SOURCE_FILES})"
        )

    norm_files = {f[2:] if f.startswith("./") else f for f in files}
    if FEATURE_MAP_PATH in norm_files:
        touches_behavior = any(
            f == p or (p.endswith("/") and f.startswith(p))
            for f in norm_files
            for p in FEATURE_BEHAVIOR_PATHS
        )
        tlabels = {(lbl or "").strip().lower() for lbl in ticket_labels or ()}
        has_feature_label = bool(tlabels & {"feature", "ui"})
        if not touches_behavior and not has_feature_label:
            stops.append(
                f"{FEATURE_MAP_PATH} changed without a UI/behavior file or Feature/UI ticket label"
            )
    return stops


def is_clean_undo(pr, clean_revert):
    """Does this PR skip the reviewer as an undo (HIR-597)? Labelled `undo`, titled
    `Undo #N`, on the branch `undo/pr-N`, one commit, and `clean_revert` (its tree equals a
    fresh revert's; computed by the job, see `_clean_revert`). Who opened it is not a
    condition: the "Undo a merge" job opens it with Chandler's token (a PR the workflow
    token opens gets no checks GitHub will count — drill of 3 Dec 2026), and a person
    could open the same PR by hand; the proof is the tree, which no one can fake."""
    labels = {lbl["name"] for lbl in pr.get("labels", [])}
    m = UNDO_TITLE.match(pr.get("title") or "")
    return (
        UNDO in labels
        and m is not None
        and (pr.get("head") or {}).get("ref") == f"undo/pr-{m.group(1)}"
        and pr.get("commits", 1) == 1
        and bool(clean_revert)
    )


def is_bug_memory_draft_pr(pr, files):
    """Does this PR skip the reviewer as an auto-generated bug-memory draft (HIR-1278)?

    True ONLY when ALL of:
    - `pr["head"]["ref"]` starts with `"bug-memory/"`;
    - the PR carries neither `needs-chandler` nor `sent-back`;
    - `files` is non-empty and every file starts with `"bug-memory/drafts/"`, ends with
      `".md"`, contains no `".."` traversal (or backslash), and is not
      `"bug-memory/drafts/README.md"`.
    """
    head_ref = (pr.get("head") or {}).get("ref") or ""
    if not head_ref.startswith(BUG_MEMORY_BRANCH_PREFIX):
        return False
    labels = {lbl.get("name") for lbl in pr.get("labels", []) if isinstance(lbl, dict)}
    if STOP in labels or SENT_BACK in labels:
        return False
    if not files:
        return False
    for f in files:
        if not isinstance(f, str):
            return False
        if (
            not f.startswith(BUG_MEMORY_DRAFTS_PREFIX)
            or not f.endswith(".md")
            or "/" in f[len(BUG_MEMORY_DRAFTS_PREFIX) :]
            or ".." in f
            or "\\" in f
            or f.lower() == BUG_MEMORY_DRAFTS_README.lower()
            or len(f) <= len(BUG_MEMORY_DRAFTS_PREFIX) + len(".md")
        ):
            return False
    return True


def decide(
    pr,
    files,
    own_check_only=False,
    fixes_only=False,
    clean_revert=False,
    stops=(),
    approved_by=None,
    shares_with_main=False,
    stale_pass_ok=True,
    hard_stop_reasons=(),
    eval_ok=True,
    eval_reason=None,
):
    """(merge, reason) for a PR as the REST API returns it and its changed-file list.

    `hard_stop_reasons`: what `hard_stops` found (HIR-1289, Rule 5); ALWAYS Chandler's
    merge and NEVER bypassed by `approved_by`.
    `eval_ok`/`eval_reason`: result of `eval_gate_ok` (HIR-1289, Rule 2).
    """
    labels = {lbl["name"] for lbl in pr.get("labels", [])}
    if pr.get("state") != "open":
        return False, "the PR is not open"
    if pr.get("draft"):
        return False, "the PR is a draft"
    undo = is_clean_undo(pr, clean_revert)
    bug_memory_draft = is_bug_memory_draft_pr(pr, files)
    if PASSED not in labels and not undo and not bug_memory_draft:
        if UNDO in labels:
            return False, (
                f"labelled '{UNDO}' but not a clean revert opened by the bot (a hand edit, a "
                f"second commit, or a person's PR): it waits for '{PASSED}' like any other PR"
            )
        return False, f"no '{PASSED}' label: the reviewer has not passed it"
    if STOP in labels:
        return False, f"labelled '{STOP}': it waits for Chandler"
    if hard_stop_reasons:
        return False, "it is a hard stop (always Chandler's merge): " + "; ".join(hard_stop_reasons)
    if stops and not approved_by:
        return False, "it is Chandler's merge: " + "; ".join(stops)
    if not eval_ok:
        return False, eval_reason or f"'{EVAL_GATE_CHECK}' has not passed on the newest commit"
    if fixes_only and fixes.PR_LABEL not in labels:
        return False, (
            f"fixes-only mode is on and it has no '{fixes.PR_LABEL}' label: only repairs "
            "merge until Chandler turns the mode off"
        )
    state = pr.get("mergeable_state")
    if undo:
        how = "a clean undo (bot-opened, byte-identical revert)"
    elif PASSED in labels:
        how = "reviewed"
    else:
        how = "an auto-generated bug-memory draft"
    if stops:
        how += f", approved ahead by Chandler on {approved_by}"
    if state == "unstable" and own_check_only:
        ok = f"{how}, every check but the merger's own green"
    elif state != "clean":
        return (
            False,
            f"GitHub says '{state}', not 'clean' (checks still running or failed, or the branch is behind)",
        )
    else:
        ok = f"{how}, checks green"
    if not undo and not stale_pass_ok:
        return False, (
            f"'{STALE_PASS_CHECK}' has not finished with success on the newest commit "
            "(HIR-1205): a stale review pass may still be on the PR"
        )
    if shares_with_main:
        return False, (
            "it changes a file main changed since it branched off, so it is brought up to "
            "date and re-checked first"
        )
    return True, ok


def paused(issues):
    """Is the pause switch on? True when any issue in `issues` (as Linear returns them:
    `title` and `state.type`) is titled exactly PAUSE_TITLE and is not completed or
    cancelled. A different title, or a closed issue of that title, does not pause."""
    for issue in issues or ():
        state = ((issue.get("state") or {}).get("type") or "").lower()
        if issue.get("title") == PAUSE_TITLE and state not in ("completed", "canceled"):
            return True
    return False


class Linear:
    """The one Linear call the merger makes: the open issues with the pause title (the
    `open_issue(title)` pattern of scripts/site_watch_ticket.py, standard library only)."""

    def __init__(self, key, post=None):
        self.key = key
        self.post = post or self._post

    def _post(self, payload):
        req = urllib.request.Request(
            LINEAR_URL,
            data=json.dumps(payload).encode(),
            headers={"content-type": "application/json", "authorization": self.key},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def q(self, query, **variables):
        out = self.post({"query": query, "variables": variables})
        if out.get("errors"):
            raise RuntimeError(f"Linear: {out['errors']}")
        return out["data"]

    def open_issues(self, title):
        d = self.q(
            """query($team: ID!, $title: String!) {
            issues(first: 5, filter: {team: {id: {eq: $team}}, title: {eq: $title},
                   state: {type: {nin: ["completed", "canceled"]}}}) { nodes { id identifier title state { type } } } }""",
            team=TEAM_ID,
            title=title,
        )
        return d["issues"]["nodes"]

    def issue(self, identifier):
        """The ticket's labels and description (HIR-656), or None when there is none."""
        d = self.q(
            """query($id: String!) {
            issue(id: $id) { identifier description labels { nodes { name } } } }""",
            id=identifier,
        )
        return d.get("issue")


def _pause_state():
    """(paused, why): whether the merger may decide anything at all (HIR-608). Paused when
    the `AGENTS PAUSED` issue is open; also paused, with the reason, when Linear cannot be
    asked — no key, or the call failed — so the next event retries rather than merging
    blind."""
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        return True, "LINEAR_API_KEY is not set, so the pause switch cannot be read"
    try:
        issues = Linear(key).open_issues(PAUSE_TITLE)
    except Exception as e:  # noqa: BLE001 - any failure to read the switch means "do not merge"
        return True, f"Linear could not be asked whether agents are paused ({e})"
    if paused(issues):
        return True, f"agents are paused ({PAUSE_TITLE} is open)"
    return False, None


def ticket_of(pr):
    """The ticket id (`HIR-n`) in the PR's branch name, or None. The branch, not the title
    or the body: those are the PR's own text, which never carries an approval (HIR-656)."""
    m = TICKET_IN_BRANCH.search((pr.get("head") or {}).get("ref") or "")
    return f"HIR-{m.group(1)}" if m else None


def approval(issue):
    """Did Chandler approve this ticket ahead of time (HIR-656)? `issue` as Linear returns
    it: `labels.nodes[].name` and `description`. True only with both the `approved` label
    and an "Authorized" heading in the description."""
    if not issue:
        return False
    names = {
        (n.get("name") or "").lower() for n in ((issue.get("labels") or {}).get("nodes") or ())
    }
    return APPROVED in names and bool(AUTHORIZED.search(issue.get("description") or ""))


def _approval_state(pr):
    """(ticket, approved, why_unknown) for this PR. `approved` is None when Linear could not
    be asked: then nothing is merged or labelled, and the next event retries."""
    ticket = ticket_of(pr)
    if not ticket:
        return None, False, None
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        return ticket, None, "LINEAR_API_KEY is not set, so the ticket's approval cannot be read"
    try:
        issue = Linear(key).issue(ticket)
    except Exception as e:  # noqa: BLE001 - unreadable approval means "not now", not "no"
        return ticket, None, f"Linear could not be asked whether {ticket} is approved ({e})"
    return ticket, approval(issue), None


def _gh(*args):
    out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True)
    return out.stdout


def _api(path):
    return json.loads(_gh("api", path))


class _FileList(list):
    """List of changed paths (including `previous_filename` for renames) plus `.dest`
    holding only destination `filename` values so `scope_creep_stops` never double-counts."""

    def __init__(self, names, dest):
        super().__init__(names)
        self.dest = list(dest)


def _files(repo, n):
    """(names, patches) for the PR: GitHub's file list, with each file's diff. Includes
    `previous_filename` for renames so renaming out of a protected path cannot bypass
    `hard_stops` or `eval_gate_ok` (HIR-1289). `names.dest` holds only destination
    `filename` values so `scope_creep_stops` does not double-count renames. A file whose
    diff GitHub did not send (too large, or binary) maps to None."""
    out = _gh(
        "api",
        f"repos/{repo}/pulls/{n}/files",
        "--paginate",
        "--jq",
        ".[] | {filename, previous_filename, patch} | tojson",
    )
    names, dest, patches = [], [], {}
    seen, seen_dest = set(), set()
    for line in out.splitlines():
        if not line.strip():
            continue
        f = json.loads(line)
        fname = f["filename"]
        if fname not in seen_dest:
            dest.append(fname)
            seen_dest.add(fname)
        if fname not in seen:
            names.append(fname)
            seen.add(fname)
        prev = f.get("previous_filename")
        if prev and prev not in seen:
            names.append(prev)
            seen.add(prev)
        patches[fname] = f.get("patch")
    return _FileList(names, dest), patches


def _base_source(pr, path):
    """The merge base's copy of `path` — what the PR's diffs are against — `_BASE_MISSING`
    when `merge-base` succeeded and `ls-tree` confirms the file did not exist at base, or
    `None` when git could not read it (callers checking splits fail closed on `None`)."""
    head = (pr.get("head") or {}).get("sha")
    if not head:
        return None
    try:
        _git("fetch", "-q", "origin", head)
        base = _git("merge-base", "origin/main", head).stdout.strip()
        if not base:
            return None
        tree = _git("ls-tree", "--name-only", base, "--", path).stdout.strip()
        if not tree:
            return _BASE_MISSING
        return _git("show", f"{base}:{path}").stdout
    except subprocess.CalledProcessError:
        return None


def _issue_comments(repo, n):
    out = _gh("api", f"repos/{repo}/issues/{n}/comments?per_page=100", "--paginate", "--slurp")
    try:
        pages = json.loads(out)
    except (ValueError, TypeError):
        return []
    if not isinstance(pages, list):
        return []
    comments = []
    for page in pages:
        if isinstance(page, list):
            comments.extend(page)
        elif isinstance(page, dict):
            comments.append(page)
    return comments


def _read_head_file(repo, pr, path):
    head = (pr.get("head") or {}).get("sha")
    if not head:
        return None
    try:
        _git("fetch", "-q", "origin", head)
        return _git("show", f"{head}:{path}").stdout
    except subprocess.CalledProcessError:
        return None


def _effective_stops(repo, pr, files, patches):
    """Compute `(hstops, stops)` applying the Decider + Judge council gate when present."""
    labels = {lbl["name"] for lbl in pr.get("labels", [])}
    if COUNCIL_APPROVED not in labels:
        return hard_stops(files), _stops(repo, pr, files, patches)
    reader = lambda p: _read_head_file(repo, pr, p)  # noqa: E731
    base_reader = lambda p: _base_source(pr, p)  # noqa: E731
    comments = _issue_comments(repo, pr["number"])
    hstops, cleared = council_cleared(
        pr, files, patches, comments, read_file=reader, read_base_file=base_reader
    )
    return hstops, path_stops(files, patches, skip_score_files=cleared)


def _stops(repo, pr, names, patches):
    """`path_stops` for this PR (extractor/pipeline are metric-gated since HIR-1289)."""
    return path_stops(names, patches)


def _ticket_labels(pr):
    """Best-effort fetch of Linear ticket labels for FEATURE_MAP scope-creep check."""
    ticket = ticket_of(pr)
    key = os.environ.get("LINEAR_API_KEY")
    if not ticket or not key:
        return ()
    try:
        issue = Linear(key).issue(ticket)
    except Exception:  # noqa: BLE001 — fall back to empty labels if Linear is unreachable
        return ()
    if not issue:
        return ()
    return tuple(
        (n.get("name") or "")
        for n in ((issue.get("labels") or {}).get("nodes") or ())
        if isinstance(n, dict)
    )


def _mark_stopped(repo, n, labels, stops):
    """Label a stopped PR `needs-chandler` and say why, once: a PR that already carries the
    label is not commented on again at every event."""
    if STOP in labels:
        return
    body = (
        "**Waits for Chandler** (the merger, HIR-610): this pull request is his merge, whatever "
        "the review said, because " + "; ".join(stops) + ". It keeps the `needs-chandler` label "
        "until he merges it or removes the label."
    )
    _gh("api", "-X", "POST", f"repos/{repo}/issues/{n}/labels", "-f", f"labels[]={STOP}")
    _gh("api", "-X", "POST", f"repos/{repo}/issues/{n}/comments", "-f", f"body={body}")


def _mark_scope_creep(repo, n, labels, scope_stops):
    """Remove `review-passed` if present, apply `needs-chandler`, and post tripwire comment."""
    if PASSED in labels:
        subprocess.run(
            ["gh", "api", "-X", "DELETE", f"repos/{repo}/issues/{n}/labels/{PASSED}"],
            check=False,
            capture_output=True,
            text=True,
        )
    if STOP in labels:
        return
    body = (
        "**Scope-creep tripwire triggered** (the merger, HIR-1289 Rule 4): "
        + "; ".join(scope_stops)
        + ". Removed `review-passed` (if present) and added `needs-chandler` "
        "until Chandler approves or the PR is split."
    )
    _gh("api", "-X", "POST", f"repos/{repo}/issues/{n}/labels", "-f", f"labels[]={STOP}")
    _gh("api", "-X", "POST", f"repos/{repo}/issues/{n}/comments", "-f", f"body={body}")


def _pr_for_branch(repo, branch):
    out = _gh(
        "pr",
        "list",
        "--repo",
        repo,
        "--head",
        branch,
        "--state",
        "open",
        "--json",
        "number",
        "--jq",
        ".[].number",
    )
    nums = out.split()
    return int(nums[0]) if nums else None


def _checks(repo, sha):
    """(name, status, conclusion) for every check on a commit, sorted newest-first when
    timestamps/ids are present (compatible with `required_green` and `FakeGh`)."""
    out = _gh(
        "api",
        f"repos/{repo}/commits/{sha}/check-runs?per_page=100",
        "--paginate",
        "--jq",
        '.check_runs[] | [.name, .status, .conclusion // "", .started_at // "", (.id // 0 | tostring)] | @tsv',
    )
    rows = []
    has_ids = False
    has_meta = False
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        padded = (parts + ["", "", "", ""])[:5]
        started_at, rid = padded[3], int(padded[4]) if padded[4].isdigit() else 0
        if rid:
            has_ids = True
        if started_at or rid:
            has_meta = True
        rows.append((padded[0], padded[1], padded[2], started_at, rid))
    if has_meta:
        rows.sort(key=lambda r: (r[4], r[3]) if has_ids else (r[3], r[4]), reverse=True)
    return [(r[0], r[1], r[2]) for r in rows]


def _statuses_green(repo, sha):
    """No commit status (the older kind of check, which check-runs does not list) is
    pending or failed. A commit with none at all reports 'pending' with a count of 0."""
    status = _api(f"repos/{repo}/commits/{sha}/status")
    return status.get("total_count", 0) == 0 or status.get("state") == "success"


def stale_pass_check_ok(checks):
    """Did the stale-pass check on this commit either not need to run (absent, or `skipped`
    because the commit was pushed before `review-passed` was added) or finish with
    `conclusion == "success"`? (HIR-1205.)

    Any other state (`queued`, `in_progress`, `failure`, `cancelled`, `timed_out`, etc.)
    means the check may have failed to remove a stale `review-passed` label, so the PR
    must not merge."""
    for name, status, conclusion in checks:
        if name == STALE_PASS_CHECK:
            return status == "completed" and conclusion in ("success", "skipped")
    return True


def _held_only_by_own_check(repo, sha, checks):
    """True when this script's own check is the one thing on the commit that is not green.

    It has to be there and not green: otherwise something else is keeping the PR
    'unstable' — GitHub not caught up yet, or a thing this script cannot see — and the
    answer stays with GitHub.
    """
    return required_green(checks) and stale_pass_check_ok(checks) and _statuses_green(repo, sha)


def required_green(checks, required=None):
    """Every required check has a finished run on the commit and it passed. Checks that are
    not required (and this script's own) are left out: GitHub does not count them either
    (HIR-624)."""
    required = required_checks() if required is None else required
    latest = {}
    for name, status, conclusion in checks:
        latest.setdefault(name, (status, conclusion))
    return all(
        name in latest and latest[name][0] == "completed" and latest[name][1] in GREEN
        for name in required
    )


def _pr(repo, n, sleep):
    pr = _api(f"repos/{repo}/pulls/{n}")
    for _ in range(UNKNOWN_RETRIES):
        if pr.get("mergeable_state") not in (None, "unknown"):
            break
        sleep(UNKNOWN_WAIT_S)
        pr = _api(f"repos/{repo}/pulls/{n}")
    return pr


def _only_waiting_on_checks(
    pr,
    files,
    fixes_only=False,
    clean_revert=False,
    stops=(),
    approved_by=None,
    hard_stop_reasons=(),
):
    """True when the PR is 'unstable' and would merge if GitHub said 'clean' instead."""
    return (
        pr.get("mergeable_state") == "unstable"
        and decide(
            {**pr, "mergeable_state": "clean"},
            files,
            fixes_only=fixes_only,
            clean_revert=clean_revert,
            stops=stops,
            approved_by=approved_by,
            hard_stop_reasons=hard_stop_reasons,
        )[0]
    )


def _git(*args, check=True):
    return subprocess.run(["git", *args], check=check, capture_output=True, text=True)


def _clean_revert(repo, pr):
    """Is this undo PR's tree exactly the tree of a fresh `git revert -m 1` of the merge it
    names, made on the PR's own parent? (HIR-597.) Computed here, in the merger's job, so
    the PR cannot vouch for itself. False when the PR names no merge, the revert conflicts,
    or the trees differ. Needs a full clone (the workflow checks out with fetch-depth 0).
    """
    m = UNDO_TITLE.match(pr.get("title") or "")
    if not m:
        return False
    undone = _api(f"repos/{repo}/pulls/{m.group(1)}")
    merge_sha = undone.get("merge_commit_sha")
    head = pr["head"]["sha"]
    if not merge_sha or not undone.get("merged"):
        return False
    _git("fetch", "-q", "origin", head, merge_sha)
    base = _git("rev-parse", f"{head}^").stdout.strip()
    work = Path(".undo-check")
    shutil.rmtree(work, ignore_errors=True)
    try:
        _git("worktree", "add", "-q", "--detach", str(work), base)
        _git("-C", str(work), "config", "user.name", BOT)
        _git("-C", str(work), "config", "user.email", "undo-check@localhost")
        rev = _git("-C", str(work), "revert", "-m", "1", "--no-edit", merge_sha, check=False)
        if rev.returncode != 0:
            return False
        fresh = _git("-C", str(work), "rev-parse", "HEAD^{tree}").stdout.strip()
        theirs = _git("rev-parse", f"{head}^{{tree}}").stdout.strip()
        return bool(fresh) and fresh == theirs
    finally:
        _git("worktree", "remove", "--force", str(work), check=False)
        shutil.rmtree(work, ignore_errors=True)


def _undo_candidate(pr):
    """Worth computing the revert for: labelled `undo`, titled `Undo #N`, not already passed."""
    labels = {lbl["name"] for lbl in pr.get("labels", [])}
    return (
        UNDO in labels
        and PASSED not in labels
        and UNDO_TITLE.match(pr.get("title") or "") is not None
    )


def _fixes_only_now():
    """Is fixes-only mode on today? Read from main's checkout, which is what the workflow
    runs, so a PR cannot switch the mode off for its own merge."""
    return fixes.is_on(fixes.load(), fixes.today_berlin())


def _combine_reasons(*groups):
    seen = set()
    out = []
    for group in groups:
        for item in group:
            if item not in seen:
                seen.add(item)
                out.append(item)
    return out


def run(repo, n, sleep=time.sleep, nested=False, joins=None):
    """Look at PR #n once and merge it if every condition holds. `nested`: started by
    `_advance_line` right after another merge (HIR-1035), so it neither waits for running
    checks nor moves the line itself; the run that started it does that. A nested look that
    finds PR #n must join the line (it now shares a file with main, or is behind while
    main requires an up-to-date branch) appends n to `joins`, so that run updates it."""
    is_paused, why = _pause_state()
    if is_paused:
        print(f"{why}; not merging PR #{n}.")
        return False
    frozen = _fixes_only_now()
    pr = _pr(repo, n, sleep)
    files, patches = _files(repo, n)
    # An undo PR's proof is the revert computed here, for the head this look saw (HIR-597).
    clean = _clean_revert(repo, pr) if _undo_candidate(pr) else False
    hstops, stops = _effective_stops(repo, pr, files, patches)
    scope_files = getattr(files, "dest", files)
    tlabels = _ticket_labels(pr) if FEATURE_MAP_PATH in scope_files else ()
    clean_undo = is_clean_undo(pr, clean)
    scope_stops = scope_creep_stops(pr, scope_files, patches, tlabels, clean_undo=clean_undo)
    seen_head = pr["head"]["sha"]
    seen_council = COUNCIL_APPROVED in {lbl["name"] for lbl in pr.get("labels", [])}
    # Chandler's approval ahead of time (HIR-656): asked when there is a non-hard stop or
    # scope-creep tripwire. Hard stops are NEVER bypassed by approval (HIR-1289, Rule 5).
    need_approval = bool(stops or scope_stops)
    ticket, ok, unknown = _approval_state(pr) if need_approval else (None, False, None)
    if need_approval and ok is None and not hstops:
        print(f"{unknown}; not merging PR #{n}, and not labelling it.")
        return False
    approved_by = ticket if ok else None

    waited = quiet = 0
    own_check_only = False
    checks_sha, checks = None, None
    while (
        not nested
        and not scope_stops
        and _only_waiting_on_checks(pr, files, frozen, clean, stops, approved_by, hstops)
        and waited < PENDING_MAX_WAIT_S
    ):
        sha = pr["head"]["sha"]
        checks_sha, checks = sha, _checks(repo, sha)
        # Only the required checks (and the stale-pass check, HIR-1205) are waited for
        # (HIR-624): the screenshots can run on, fail or be cancelled without holding a
        # reviewed PR.
        if _held_only_by_own_check(repo, sha, checks):
            own_check_only = True
            break
        req = required_checks()
        running = [
            c[0]
            for c in checks
            if c[1] != "completed" and (c[0] in req or c[0] == STALE_PASS_CHECK)
        ]
        if running:
            quiet = 0
            wait = PENDING_WAIT_S
            print(f"PR #{n} waits on checks still running: {', '.join(running)}.")
        else:
            # Nothing running: either a check failed (it stays 'unstable', and that is a
            # no), or GitHub has not caught up yet. A few short looks tell them apart.
            quiet += 1
            if quiet > SETTLE_RETRIES:
                break
            wait = UNKNOWN_WAIT_S
        sleep(wait)
        waited += wait
        checks_sha, checks = None, None
        pr = _pr(repo, n, sleep)
        files, patches = _files(repo, n)  # a push while we waited changes what the PR touches
        if pr["head"]["sha"] != seen_head:
            # A push while we waited: the revert proof and the stops were for the old head.
            clean = _clean_revert(repo, pr) if _undo_candidate(pr) else False
            hstops, stops = _effective_stops(repo, pr, files, patches)
            scope_files = getattr(files, "dest", files)
            tlabels = _ticket_labels(pr) if FEATURE_MAP_PATH in scope_files else ()
            clean_undo = is_clean_undo(pr, clean)
            scope_stops = scope_creep_stops(
                pr, scope_files, patches, tlabels, clean_undo=clean_undo
            )
            seen_head = pr["head"]["sha"]
            seen_council = COUNCIL_APPROVED in {lbl["name"] for lbl in pr.get("labels", [])}
            need_approval = bool(stops or scope_stops)
            ticket, ok, unknown = _approval_state(pr) if need_approval else (None, False, None)
            if need_approval and ok is None and not hstops:
                print(f"{unknown}; not merging PR #{n}, and not labelling it.")
                return False
            approved_by = ticket if ok else None
        elif COUNCIL_APPROVED in {lbl["name"] for lbl in pr.get("labels", [])} or seen_council:
            # Re-check council label/Judge verdict during wait so a later rejection blocks merge.
            seen_council = COUNCIL_APPROVED in {lbl["name"] for lbl in pr.get("labels", [])}
            hstops, stops = _effective_stops(repo, pr, files, patches)
            need_approval = bool(stops or scope_stops)
            ticket, ok, unknown = _approval_state(pr) if need_approval else (None, False, None)
            if need_approval and ok is None and not hstops:
                print(f"{unknown}; not merging PR #{n}, and not labelling it.")
                return False
            approved_by = ticket if ok else None

    # A nested look does not wait, but it reads 'unstable' exactly as a top-level look
    # would (HIR-1035, review of #898): every required check green and nothing else failing
    # but checks that are not required, or the merger's own, stands for 'clean' (HIR-624).
    if nested and _only_waiting_on_checks(pr, files, frozen, clean, stops, approved_by, hstops):
        sha = pr["head"]["sha"]
        checks_sha, checks = sha, _checks(repo, sha)
        own_check_only = _held_only_by_own_check(repo, sha, checks)

    labels = {lbl["name"] for lbl in pr.get("labels", [])}
    # A hard stop or non-approved path stop is labelled and explained whatever else holds.
    blocking_stops = _combine_reasons(hstops, () if approved_by else stops)
    if blocking_stops and pr.get("state") == "open" and not pr.get("draft"):
        _mark_stopped(repo, n, labels, blocking_stops)

    # Rule 4 (HIR-1289): anti-scope-creep tripwire.
    if scope_stops and not approved_by and pr.get("state") == "open" and not pr.get("draft"):
        _mark_scope_creep(repo, n, labels, scope_stops)
        print(f"PR #{n} not merged: scope-creep tripwire ({'; '.join(scope_stops)}).")
        return False

    # HIR-1205 & HIR-1289 Rule 2: check `Drop review pass on new work` and `Eval gate` /
    # `Dev eval` (when touching app/extract.py or taxonomy/skills.json) on this commit.
    stale_pass_ok = True
    eval_ok, eval_reason = True, None
    touches_eval = any(
        ((f or "").strip()[2:] if (f or "").strip().startswith("./") else (f or "").strip())
        in EVAL_GATED_FILES
        for f in files
    )
    if (
        not is_clean_undo(pr, clean)
        and decide(
            pr, files, own_check_only, frozen, clean, stops, approved_by, hard_stop_reasons=hstops
        )[0]
    ):
        sha = pr["head"]["sha"]
        if checks_sha != sha:
            checks_sha, checks = sha, _checks(repo, sha)
        stale_pass_ok = stale_pass_check_ok(checks)
        if touches_eval:
            eval_ok, eval_reason = eval_gate_ok(files, list(reversed(checks)))

    # A PR behind main merges as it is only when it shares no file with what main changed
    # since it branched off, and only once main no longer requires an up-to-date branch
    # (HIR-1035). Asked only of a PR that would merge otherwise, to keep the calls down.
    strict = _strict_on(repo)
    shares, skipped = False, 0
    if (
        not strict
        and decide(
            pr,
            files,
            own_check_only,
            frozen,
            clean,
            stops,
            approved_by,
            stale_pass_ok=stale_pass_ok,
            hard_stop_reasons=hstops,
            eval_ok=eval_ok,
            eval_reason=eval_reason,
        )[0]
    ):
        moved, main_files = _moved_on_main(repo, pr)
        shares = moved > 0 and shares_a_file(files, main_files)
        skipped = 0 if shares else moved

    # `pr` here is the same look the checks were read for; --match-head-commit below
    # refuses the merge if the head has moved since.
    merge, reason = decide(
        pr,
        files,
        own_check_only,
        frozen,
        clean,
        stops,
        approved_by,
        shares,
        stale_pass_ok,
        hard_stop_reasons=hstops,
        eval_ok=eval_ok,
        eval_reason=eval_reason,
    )
    if not merge:
        would_merge = decide(
            {**pr, "mergeable_state": "clean"},
            files,
            fixes_only=frozen,
            clean_revert=clean,
            stops=stops,
            approved_by=approved_by,
            stale_pass_ok=stale_pass_ok,
            hard_stop_reasons=hstops,
            eval_ok=eval_ok,
            eval_reason=eval_reason,
        )[0]
        labels = {lbl["name"] for lbl in pr.get("labels", [])}
        clean_undo_only = is_clean_undo(pr, clean) and PASSED not in labels
        if (pr.get("mergeable_state") == "behind" or shares) and would_merge:
            why = "shares a file with main" if shares else "is behind main"
            if clean_undo_only:
                print(
                    f"PR #{n} is a clean undo that {why}; not updating its branch "
                    "(merging main into it would add a second commit; undo_merge.py redoes "
                    "the revert on main, HIR-1209)."
                )
            else:
                print(f"PR #{n} {why}; it joins the line of reviewed PRs (HIR-1032).")
                if nested and joins is not None:
                    joins.append(n)
        else:
            print(f"PR #{n} not merged: {reason}.")
        if nested:
            return False
        # A reviewed PR that did not merge may move the line: it may be the one that was in
        # flight and has now failed, or a behind PR that can go next (HIR-1032). It is in
        # the line itself only when nothing but being behind keeps it from merging — except
        # an unreviewed clean undo PR, which must never have main merged into it (that adds
        # a second commit so `is_clean_undo` returns False and it stalls until reviewed;
        # undo_merge.py redoes the revert cleanly on main instead, HIR-1209). A PR nobody
        # reviewed moves nothing, which keeps the API calls to the PRs that matter.
        if (would_merge and not clean_undo_only) or PASSED in labels:
            _advance_line(
                repo,
                frozen,
                extra=n if (would_merge and not clean_undo_only) else None,
                strict=strict,
            )
        return False

    sha = pr["head"]["sha"]
    # --match-head-commit: if someone pushed after we looked, GitHub refuses rather than
    # merging a commit the reviewer never saw.
    _gh("pr", "merge", str(n), "--repo", repo, "--merge", "--match-head-commit", sha)
    print(f"PR #{n} merged: {reason}.")
    if skipped:
        print(
            f"PR #{n} merged as it is, {skipped} commit(s) behind main: none of them changed "
            "a file it changes, so its checks were not run again (HIR-1035)."
        )
    if stops:
        # The record, on the PR, of what his approval let through (HIR-656).
        _gh(
            "api",
            "-X",
            "POST",
            f"repos/{repo}/issues/{n}/comments",
            "-f",
            f"body=**Merged on Chandler's approval** (the merger, HIR-656): this pull request "
            f"would have waited for him because {'; '.join(stops)}. He approved {approved_by} "
            "ahead of time (the ticket carries the `approved` label and an Authorized section).",
        )
    # A merge made with the workflow's token does not fire `push`, so the deploy would not
    # run. Starting the CI workflow on main by hand is the one event that token may cause.
    _gh("workflow", "run", "ci.yml", "--repo", repo, "--ref", "main")
    print("Started CI on main, which deploys.")
    # For the same reason, the merge does not fire `pull_request_target: closed`, so
    # live-step-owed.yml would not run on automatic merges (HIR-1093). Pass the PR's
    # number, title and branch so the comment names the PR and undo/bug-memory skips apply.
    _gh(
        "workflow",
        "run",
        "live-step-owed.yml",
        "--repo",
        repo,
        "--ref",
        "main",
        "-f",
        f"pr={n}",
        "-f",
        f"title={pr.get('title') or ''}",
        "-f",
        f"branch={(pr.get('head') or {}).get('ref') or ''}",
    )
    print(f"Started live-step-owed check for PR #{n}.")
    _start_bug_trace(repo, pr, n)
    if nested:
        return True
    # Main has moved, so every other reviewed PR is now behind it. Those that share no file
    # with main merge now, as they are, once main no longer requires an up-to-date branch
    # (HIR-1035). Of the rest, bring the next one in line up to date, only that one
    # (HIR-1032): its finished checks start this script again for it, and its merge moves
    # the line on.
    _advance_line(repo, frozen, exclude=n, strict=strict, nudge=True, sleep=sleep)
    return True


def _start_bug_trace(repo, pr, n):
    """Start the "Bug trace" workflow for the PR just merged (HIR-1199). That workflow listens
    for a merged PR, but a merge made with the workflow's token fires no event, and this
    script makes nearly every merge. Started for every PR with a ticket in its branch, except
    `bug-memory/` branches (HIR-1278): the trace itself ends in seconds unless the ticket is
    labelled `Bug`. A refusal here is printed and never undoes or fails the merge; the trace
    can be started by hand."""
    head_ref = (pr.get("head") or {}).get("ref") or ""
    if head_ref.startswith(BUG_MEMORY_BRANCH_PREFIX):
        return
    ticket = ticket_of(pr)
    if not ticket:
        return
    try:
        _gh(
            "workflow", "run", "bug-trace.yml", "--repo", repo, "--ref", "main",
            "-f", f"ticket={ticket}", "-f", f"pr={n}",
        )  # fmt: skip
    except subprocess.CalledProcessError as e:
        print(f"::warning::could not start the bug trace for {ticket} (#{n}): {e.stderr or e}")
        return
    print(f"Started the bug trace for {ticket} (#{n}); it stops at once unless {ticket} is a Bug.")


def _reviewed_open_prs(repo, full=False):
    """Open PRs the reviewer passed and nobody stopped (plus auto-generated bug-memory draft
    candidates, HIR-1278): the ones a moved main leaves behind. Their numbers, or with `full`
    the PRs as the list API returns them."""
    prs = _api(f"repos/{repo}/pulls?state=open&per_page=100")
    if not isinstance(prs, list):
        return []
    out = []
    for p in prs:
        if not isinstance(p.get("number"), int) or p.get("draft"):
            continue
        names = {lbl.get("name") for lbl in p.get("labels", [])}
        if STOP in names:
            continue
        head_ref = (p.get("head") or {}).get("ref") or ""
        is_bug_draft_branch = (
            head_ref.startswith(BUG_MEMORY_BRANCH_PREFIX) and SENT_BACK not in names
        )
        if PASSED in names or is_bug_draft_branch:
            out.append(p if full else p["number"])
    return out


def _behind_by(repo, pr):
    """Commits PR `pr` (as the REST API returns it) lacks from its base branch. Read from
    the compare API rather than `mergeable_state`, which GitHub leaves 'unknown' for a
    while after main moves, exactly when the line is being moved on."""
    base = pr.get("base", {}).get("ref", "main")
    return _api(f"repos/{repo}/compare/{base}...{pr['head']['sha']}").get("behind_by", 0)


def _strict_on(repo):
    """Does main still require an up-to-date branch? Read live from GitHub's rules for main
    (HIR-1035): the file config/github-protections.json says what it should be, not what
    it is, and only the live setting decides whether GitHub would merge a PR that is
    behind. Not readable: True, so the merger keeps its older, slower way."""
    try:
        rules = _api(f"repos/{repo}/rules/branches/main")
    except (subprocess.CalledProcessError, ValueError) as e:
        print(f"Could not read main's rules ({str(e)[:120]}); every PR behind main is re-checked.")
        return True
    return strict_from_rules(rules) if isinstance(rules, list) else True


def _moved_on_main(repo, pr):
    """(behind, files): how many commits PR `pr` lacks from its base branch, and every file
    those commits changed since the PR branched off, old names of renamed files included
    (HIR-1035). `files` is None when GitHub's list may be cut short."""
    base = pr.get("base", {}).get("ref", "main")
    cmp = _api(f"repos/{repo}/compare/{pr['head']['sha']}...{base}")
    behind = cmp.get("ahead_by", 0)
    listed = cmp.get("files")
    if listed is None or len(listed) >= COMPARE_MAX_FILES:
        return behind, None
    names = set()
    for f in listed:
        names.add(f["filename"])
        if f.get("previous_filename"):
            names.add(f["previous_filename"])
    return behind, names


def _required_latest(repo, sha, req):
    """{required check name: (status, conclusion)} of its latest run on the commit."""
    latest = {}
    for name, status, conclusion in _checks(repo, sha):
        latest.setdefault(name, (status, conclusion))
    return {name: latest[name] for name in req if name in latest}


def _advance_line(
    repo, frozen=False, exclude=None, extra=None, strict=True, nudge=False, sleep=time.sleep
):
    """Bring the next reviewed PR in line up to date, unless one already is (HIR-1032).

    The line is the open reviewed PRs, oldest first, plus `extra` (a PR this run found
    would merge but for being behind). A PR is *in flight* when its branch is level with
    main and a required check on it is still running: then nothing is updated, because
    the merge it is waiting for would leave anything updated now behind again. Otherwise
    the oldest PR that is behind is updated; one whose required checks failed is skipped
    (re-running them cannot help: its worker fixes it), as is one fixes-only mode would
    not merge anyway (HIR-341); a check that was cancelled is not a failure. If GitHub
    refuses an update because of a conflict, the next is tried; if it refuses because the
    PR moved since it was read (another merger run got there first, HIR-1100), the line
    waits for that PR and nothing else is updated. Returns the number updated, or None.

    With `strict` off (main no longer requires an up-to-date branch, HIR-1035) a PR behind
    main is in the line only when it shares a file with what main changed since it
    branched off; the others need no re-check. With `nudge` (right after a merge) those
    others are looked at once each, oldest first, and merged if every condition holds.

    A handful of API calls per waiting PR, and only when a reviewed PR was looked at."""
    prs = {p["number"]: p for p in _reviewed_open_prs(repo, full=True)}
    if extra is not None and extra not in prs:
        prs[extra] = _api(f"repos/{repo}/pulls/{extra}")
    prs.pop(exclude, None)
    req = required_checks()
    behind, ready, in_flight = [], [], None
    for m in sorted(prs):
        pr = prs[m]
        labels = {lbl.get("name") for lbl in pr.get("labels", [])}
        if frozen and fixes.PR_LABEL not in labels:
            continue
        head_ref = (pr.get("head") or {}).get("ref") or ""
        pr_files = None
        if PASSED not in labels and m != extra and head_ref.startswith(BUG_MEMORY_BRANCH_PREFIX):
            pr_files = _files(repo, m)[0]
            if not is_bug_memory_draft_pr(pr, pr_files):
                continue
        if strict:
            moved, shares = _behind_by(repo, pr), True
        else:
            moved, main_files = _moved_on_main(repo, pr)
            if moved > 0:
                if pr_files is None:
                    pr_files = _files(repo, m)[0]
                shares = shares_a_file(pr_files, main_files)
            else:
                shares = False
        if moved > 0 and shares:
            behind.append(pr)
            continue
        latest = _required_latest(repo, pr["head"]["sha"], req)
        if any(status != "completed" for status, _ in latest.values()):
            if in_flight is None:
                in_flight = m
            continue
        if moved > 0:
            ready.append(m)
    if nudge:
        joins = []
        for m in ready:
            print(f"PR #{m} is behind main but shares no file with it: looked at now, no re-check.")
            try:
                run(repo, m, sleep=sleep, nested=True, joins=joins)
            except subprocess.CalledProcessError as e:
                print(
                    f"PR #{m}: GitHub call failed ({' '.join(e.cmd)[:120]}); its next event retries."
                )
        # A PR sorted as ready before a second-look merge may share a file with main once
        # that merge lands (review of #898): its own look said it joins the line, so it
        # does, in order, here. Nothing else would update it: its checks have finished.
        if joins:
            behind = sorted(behind + [prs[m] for m in joins], key=lambda p: p["number"])
    if in_flight is not None:
        print(f"PR #{in_flight} is in flight (checks running); the line waits for it.")
        return None
    for i, pr in enumerate(behind):
        m, head = pr["number"], pr["head"]["sha"]
        latest = _required_latest(repo, head, req)
        # `cancelled` is not a failure (HIR-1100): a newer push on the same PR cancels the
        # runs it supersedes, so it usually means someone just moved this PR. The update
        # below, tied to the head read here, finds that out.
        if any(st == "completed" and c not in GREEN + ("cancelled",) for st, c in latest.values()):
            print(f"PR #{m} is behind but a required check failed on it; it leaves the line.")
            continue
        result = _update_branch(repo, m, head)
        if result == HEAD_MOVED:
            # Another merger run (or a push) moved this PR after we listed it (HIR-1100): it
            # is most likely being brought up to date right now, so it is in flight and the
            # line waits for it. Updating the next PR as well would restart two PRs' checks.
            print(f"PR #{m} changed while the line looked at it; the line waits for it.")
            return None
        if result:
            print(f"PR #{m} is next in line; {len(behind) - 1 - i} more behind it.")
            return m
    return None


def _update_branch(repo, n, head):
    """Merge main into PR #n's branch, with UPDATE_TOKEN (a person's token) when it is set:
    a commit pushed with the workflow's own token starts no checks, so the PR would sit
    behind with nothing running (the lesson of the undo drill, HIR-597). True when GitHub
    accepted the update; HEAD_MOVED when it refused because the branch no longer ends at
    `head` (someone moved it since it was read, HIR-1100); False for any other refusal,
    a conflict with main among them."""
    args = ["api", "-X", "PUT", f"repos/{repo}/pulls/{n}/update-branch"]
    if head:
        args += ["-f", f"expected_head_sha={head}"]
    env = dict(os.environ)
    if os.environ.get("UPDATE_TOKEN"):
        env["GH_TOKEN"] = os.environ["UPDATE_TOKEN"]
    out = subprocess.run(["gh", *args], capture_output=True, text=True, env=env, check=False)
    if out.returncode == 0:
        print(
            f"PR #{n} was behind main: branch brought up to date; its checks rerun and the merger "
            "looks again when they finish."
        )
        return True
    err = out.stderr.strip()
    if head and "expected head sha" in err.lower():
        print(f"PR #{n} moved since the merger read it; branch not updated: {err[:200]}")
        return HEAD_MOVED
    print(f"PR #{n} is behind main and the branch update failed: {err[:200]}")
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", type=int)
    ap.add_argument("--branch", help="head branch, when the event carries no PR number")
    args = ap.parse_args(argv)

    n = args.pr
    if n is None and args.branch and args.branch != "main":
        n = _pr_for_branch(args.repo, args.branch)
    if n is None and args.branch == "main":
        try:
            checked = 0
            for pr_num in _reviewed_open_prs(args.repo):
                pr_files = _files(args.repo, pr_num)[0]
                if any(
                    (
                        (f or "").strip()[2:]
                        if (f or "").strip().startswith("./")
                        else (f or "").strip()
                    )
                    in EVAL_GATED_FILES
                    for f in pr_files
                ):
                    checked += 1
                    run(args.repo, pr_num)
            if checked == 0:
                print("No open reviewed eval-gated PR for this main workflow_run. Nothing to do.")
        except subprocess.CalledProcessError as e:
            print(f"GitHub call failed: {' '.join(e.cmd)}\n{e.stderr}", file=sys.stderr)
            return 1
        return 0
    if n is None:
        print("No open PR for this event. Nothing to do.")
        return 0
    try:
        run(args.repo, n)
    except subprocess.CalledProcessError as e:
        print(f"GitHub call failed: {' '.join(e.cmd)}\n{e.stderr}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
