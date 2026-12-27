"""The rules gate: labels a PR that changes the agents' own rules; holds one that removes a test.

AGENTS.md "The rules gate". Two triggers, read from the PR's own file list and diff:

1. **A rule file changed** (the list below). Since HIR-610 that is no longer a stop: the PR
   merges after review like any other, the merge log flags it, and the same-day alert on
   "Risky merges" tells Chandler (HIR-597, HIR-608); the undo takes it back with one command.
   What this check does is add the label `rule-change` to the PR (the workflow does the
   labelling, from this script's output), so the PR list and the reviewer's comment can
   say so. It never fails for a rule file.
2. **A test was removed or switched off** (HIR-332): a test file deleted, a test function or
   `it(...)` / `test(...)` removed and not re-added anywhere in the PR (a move or rename is
   fine), or a skip / xfail marker added. Making a failing test pass by removing it is the
   failure this catches. Such a PR fails this check until its description carries the
   authorization block the reviewer writes (one plain-words bullet per removed test, naming
   the line of the ticket that removes its behaviour, under "Changes were made to
   .claude/agents/skills:", then "Did you authorize these?"; a line quoting the ticket's
   Authorized section may sit between them, HIR-656). Since HIR-630 that does not wait for
   Chandler: when the ticket explains every removed test the PR merges after review and he
   is told the same day; when it does not, the reviewer sends it back. It
   needs the diff, so it reads GitHub's file list with each file's patch (`--files-jsonl`);
   with `--paths-file` only the rule-file trigger runs.

Usage (from CI, see .github/workflows/rules-gate.yml):

    python3 scripts/rules_gate.py --files-jsonl files.jsonl --body-file body.md
    python3 scripts/rules_gate.py --paths-file changed.txt --body-file body.md   # paths only

CI runs the BASE branch's copy of this script (`pull_request_target`, HIR-332), so a PR
that rewrites this file or its workflow is judged by the version it is trying to change.

Exit 0: no test was removed, or the block is there. Exit 1: a test was removed and the block
is missing, with a message saying what is missing. When `GITHUB_OUTPUT` is set, the script
also writes `rule_change=true|false` to it, which is what the workflow labels from.

The watched paths (Chandler, 2026-11-04): anything under `.claude/`, `AGENTS.md`,
`.github/pull_request_template.md`, anything under `.github/workflows/` — the agents'
instructions, their skills, the PR form, and the automated checks themselves — the two
scripts that decide what merges (`scripts/rules_gate.py`, `scripts/merge_reviewed.py`), and
the two scripts behind the eval gate (`scripts/eval_gate.py`, `scripts/eval_table.py`).
`matched_paths` is also what `scripts/merge_log.py` reads for its `rules` fact.

Does NOT: write anywhere but `GITHUB_OUTPUT`, call a model, judge whether the change is a
good one, or decide who may merge (the two path stops that still wait for Chandler live in
`scripts/merge_reviewed.py`). Pure functions plus a thin file reader; `matched_paths`,
`removed_tests` and `block_problem` are the whole of it.
"""

import argparse
import json
import os
import re
import sys

# Prefix match for the watched directories, exact match for the watched files.
RULE_DIRS = (".claude/", ".github/workflows/", "process/")
# `scripts/rules_gate.py` is on the list too: it is this gate's own code (HIR-142 decision).
# `scripts/merge_reviewed.py` decides when GitHub merges a reviewed PR with no session
# involved (HIR-262), so loosening it is a change to who merges. Both are flagged, not
# stopped (HIR-610).
# `scripts/eval_gate.py` is the eval gate's own check, and `scripts/eval_table.py` holds its
# only exemption (`version_check`) and the two stop lines (`STOP_DROP`, `STOP_FLIPS`): the
# "Eval gate" job runs the PR's own copy of both, so an edit to either is flagged (HIR-283).
RULE_FILES = (
    "AGENTS.md",
    ".github/pull_request_template.md",
    "config/models.json",
    "scripts/rules_gate.py",
    "scripts/merge_reviewed.py",
    "scripts/eval_gate.py",
    "scripts/eval_table.py",
    "scripts/eval_budget.py",
    "scripts/guardrail_lint.py",
    "tests/test_guardrail_lint.py",
    "scripts/ci_scope.py",
    "tests/test_ci_scope.py",
)

# The block's fixed wording (kept from when rule files needed it too, so the reviewer's
# habit and the old PRs still match). The reviewer writes it; this script only looks for
# it, so the words have to be fixed or there would be nothing to look for.
HEADLINE = "Changes were made to .claude/agents/skills:"
QUESTION = "Did you authorize these?"

BLOCK_SHAPE = f"""{HEADLINE}

* <one plain-words line per change>
* <another>

{QUESTION}"""


def is_rule_path(path):
    """Is this one of the agents' own rule files?"""
    # Not lstrip("./"): that would eat the leading dot of `.claude/`.
    p = path.strip()
    if p.startswith("./"):
        p = p[2:]
    if not p:
        return False
    return p in RULE_FILES or p.startswith(RULE_DIRS)


# Test files: Python tests under tests/, web unit tests, and the Playwright specs.
_TEST_PATH = re.compile(
    r"(^|/)tests/.*\.py$|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[jt]sx?$"
)
_PY_TEST = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(")
_JS_TEST = re.compile(r"""^\s*(?:it|test)(?:\.only)?\s*\(\s*(['"`])(.+?)\1""")
_SKIP = re.compile(
    r"pytest\.mark\.(?:skip|skipif|xfail)\b|pytest\.(?:skip|xfail)\s*\("
    r"|unittest\.skip|\b(?:it|test|describe)\.(?:skip|todo)\s*\(|\bx(?:it|describe|test)\s*\("
)


def is_test_path(path):
    """Is this file a test (Python or web)?"""
    return bool(_TEST_PATH.search((path or "").strip()))


def _test_names(line):
    m = _PY_TEST.match(line) or _JS_TEST.match(line)
    if not m:
        return None
    return m.group(1) if m.re is _PY_TEST else m.group(2)


def removed_tests(files):
    """Plain-words findings for tests removed or switched off in a PR; [] when none.

    `files` is GitHub's PR file list (dicts with filename, status, patch, and for renames
    previous_filename). A test name removed in one place and added in another (a move or a
    rename of its file) is not a removal. A test file whose patch GitHub did not send (too
    large) cannot be checked, so it is reported for a person to look at.
    """
    findings = []
    removed, added = {}, set()
    for f in files:
        name = f.get("filename", "")
        if not is_test_path(name) and not is_test_path(f.get("previous_filename", "")):
            continue
        if f.get("status") == "removed":
            findings.append(f"test file deleted: {name}")
            continue
        patch = f.get("patch")
        if patch is None:
            if f.get("status") != "renamed":
                findings.append(
                    f"changes to {name} are too large to read here; check its tests by hand"
                )
            continue
        for line in patch.splitlines():
            if line.startswith(("+++", "---")):
                continue
            if line.startswith("-"):
                t = _test_names(line[1:])
                if t:
                    removed.setdefault(t, name)
            elif line.startswith("+"):
                t = _test_names(line[1:])
                if t:
                    added.add(t)
                if _SKIP.search(line[1:]):
                    findings.append(
                        f"a test is switched off (skip/xfail) in {name}: {line[1:].strip()[:100]}"
                    )
    for t, where in sorted(removed.items()):
        if t not in added:
            findings.append(f"test removed: {t} ({where})")
    return findings


def matched_paths(paths):
    """The rule files in a changed-file list, sorted, duplicates dropped."""
    return sorted({p.strip() for p in paths if is_rule_path(p)})


def _lines(body):
    """Body lines, stripped of blockquote markers and surrounding space.

    The block reads as a quote on the Linear ticket and authors paste it either way, so
    `> Did you authorize these?` counts exactly as the bare line does.
    """
    out = []
    for raw in (body or "").splitlines():
        line = raw.strip()
        while line.startswith(">"):
            line = line[1:].strip()
        out.append(line)
    return out


def _is_bullet(line):
    return any(line.startswith(m) for m in ("* ", "- ", "+ ")) and len(line) > 2


def block_problem(body):
    """None when the body carries the block; otherwise what is missing, in plain words.

    Order matters: the headline, then at least one bullet after it, then the question after
    the bullets. A heading with no bullets is not a list of changes, and the question on its
    own is not an answerable one.
    """
    lines = _lines(body)
    lowered = [line.lower() for line in lines]
    try:
        start = lowered.index(HEADLINE.lower())
    except ValueError:
        return f'the line "{HEADLINE}" is not in the PR description'

    bullets = [i for i, line in enumerate(lines[start + 1 :], start + 1) if _is_bullet(line)]
    if not bullets:
        return "no bullet list of the changes follows that line"

    after_last_bullet = lowered[bullets[-1] + 1 :]
    if QUESTION.lower() not in after_last_bullet:
        return f'the line "{QUESTION}" does not follow the bullets'
    return None


RULE_LABEL = "rule-change"


def report(paths, body, files=None):
    """(ok, message) for a changed-file list, a PR description, and optionally the diff.

    `files` is GitHub's file list with patches; when given, removed or switched-off tests
    trigger the gate. A rule file never makes `ok` false (HIR-610): it is reported, and the
    workflow labels the PR from `matched_paths`.
    """
    matched = matched_paths(paths)
    tests = removed_tests(files) if files is not None else []
    rules_note = ""
    if matched:
        rules_note = (
            "This PR changes the agents' own rules, so it gets the label "
            f"'{RULE_LABEL}'; it merges after review, and Chandler is told the same day "
            '(AGENTS.md "The rules gate"):\n' + "\n".join(f"  {p}" for p in matched)
        )
    if not tests:
        if not matched:
            return (
                True,
                "No file in this PR changes the agents' own rules or removes a test. Nothing to ask.",
            )
        return True, rules_note

    listed = "\n".join(f"  {t}" for t in tests)
    ok = block_problem(body)
    if ok is None:
        message = (
            "This PR removes or switches off tests, and asks whether that was "
            f"authorized:\n{listed}"
        )
        return True, (rules_note + "\n\n" + message) if rules_note else message

    message = (
        "This PR removes or switches off a test, so this check stays red until the "
        "reviewer explains each one.\n\n"
        f"What triggers the gate:\n{listed}\n\n"
        f"What is missing: {ok}.\n\n"
        "The reviewer agent adds this block to the PR description (AGENTS.md "
        '"The rules gate") — the agent that made the change does not write it:\n\n'
        f"{BLOCK_SHAPE}\n\n"
        "One bullet per removed test, in plain words: what it checked and the line of the "
        "ticket that removes the behaviour it guarded. When the ticket carries Chandler's "
        "approval, the reviewer may quote its Authorized line under the bullets (HIR-656). "
        "If the ticket explains every removed test, the PR merges after review and Chandler "
        "is told the same day; if not, the reviewer sends it back to its author."
    )
    return False, (rules_note + "\n\n" + message) if rules_note else message


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument(
        "--paths-file", help="file holding one changed path per line (rule files only)"
    )
    src.add_argument(
        "--files-jsonl", help="GitHub's PR file list, one JSON object per line, with patches"
    )
    ap.add_argument("--body-file", required=True, help="file holding the PR description")
    args = ap.parse_args(argv)

    files = None
    if args.files_jsonl:
        with open(args.files_jsonl, encoding="utf-8") as fh:
            files = [json.loads(line) for line in fh if line.strip()]
        paths = [f.get("filename", "") for f in files]
    else:
        with open(args.paths_file, encoding="utf-8") as fh:
            paths = fh.read().splitlines()
    with open(args.body_file, encoding="utf-8") as fh:
        body = fh.read()

    ok, message = report(paths, body, files)
    print(message)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"rule_change={'true' if matched_paths(paths) else 'false'}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
