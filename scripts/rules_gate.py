"""The rules gate: a PR that changes who merges, or what needs Chandler, asks him first.

AGENTS.md "The rules gate". Since HIR-136 a reviewed PR merges itself, which would include
a PR that rewrites how review and merging work, so an agent could change its own rules and
the change would land unseen. This script is the backstop that does not live in the
reviewer: it runs in CI, reads the PR's own file list, and fails when the authorization
block is missing.

Narrowed on 2026-12-02 (Chandler: "way less, it's only a hindrance at this point"). It used
to fire on every agent instruction, every workflow, the PR form and any removed test, which
put most process PRs in front of him. Now it watches only what decides whether a PR can
reach main without him:

- the gate itself: this script and its workflow;
- the merger: `scripts/merge_reviewed.py` and its workflow;
- the reviewer's instructions (`.claude/agents/reviewer.md`) and the session settings
  (`.claude/settings.json`: permissions and safety hooks);
- two parts of AGENTS.md, and only when a changed line falls inside them: the list of what
  needs him ("What Chandler is asked", up to its "Stops that are not questions" paragraph)
  and "The rules gate" (this rule).

Every other edit to AGENTS.md, the skills, the other agents, the PR form, the other
workflows, and removed tests is the reviewer's to judge, like any code.

Usage (from CI, see .github/workflows/rules-gate.yml, which checks out the BASE branch):

    python3 scripts/rules_gate.py --files-jsonl files.jsonl --body-file body.md
    python3 scripts/rules_gate.py --paths-file changed.txt --body-file body.md   # paths only

The section check needs the diff (`--files-jsonl`) and the base copy of AGENTS.md (read
from the working directory, which in CI is the base branch). With `--paths-file`, or when
GitHub sends no diff for AGENTS.md, any AGENTS.md change counts: when the gate cannot read
it, it asks.

CI runs the BASE branch's copy of this script (`pull_request_target`, HIR-332), so a PR
that rewrites this file or its workflow is judged by the version it is trying to change.

Exit 0: the PR touches nothing watched, or it carries the block. Exit 1: it touches
something watched and does not, with a message saying what.

Does NOT: write anywhere, call a model, or judge whether the change is a good one.
"""

import argparse
import json
import re
import sys
from pathlib import Path

# The files that decide whether a PR can reach main without Chandler. Exact paths.
RULE_FILES = (
    "scripts/rules_gate.py",
    ".github/workflows/rules-gate.yml",
    "scripts/merge_reviewed.py",
    ".github/workflows/merge-reviewed.yml",
    ".claude/agents/reviewer.md",
    ".claude/settings.json",
)
# AGENTS.md trips the gate only when a changed line sits in one of these sections.
AGENTS_MD = "AGENTS.md"
WATCHED_SECTIONS = ("What Chandler is asked", "The rules gate")
# Where a watched section stops being watched, when it runs on past the rule itself: the
# list, its small calls and the two kinds of big call end here; what follows (escalation,
# who merges, Monday) is carried out by the watched files above.
SECTION_ENDS = {"What Chandler is asked": "**Stops that are not questions for Chandler**"}

# The block's fixed wording. The reviewer writes it; this script only looks for it, so the
# words have to be fixed or there would be nothing to look for.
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
    return p in RULE_FILES


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
_HEADING = re.compile(r"^(#+)\s+(.*)$")


def section_ranges(text, names=WATCHED_SECTIONS):
    """{name: (first line, last line)}, 1-based and inclusive, for each heading in `text`
    that starts with one of `names`; a section runs to the next heading of its level or
    higher."""
    lines = text.splitlines()
    heads = [(i + 1, len(m.group(1)), m.group(2)) for i, l in enumerate(lines) if (m := _HEADING.match(l))]
    out = {}
    for k, (line, level, title) in enumerate(heads):
        name = next((n for n in names if title.startswith(n)), None)
        if name is None:
            continue
        end = next((h[0] - 1 for h in heads[k + 1:] if h[1] <= level), len(lines))
        if marker := SECTION_ENDS.get(name):
            end = next((i for i in range(line, end) if lines[i].startswith(marker)), end)
        out[name] = (line, end)
    return out


def touched_base_lines(patch):
    """The base-file line numbers a unified diff changes. A removed line counts as itself;
    an added line counts as the base line it follows (and the one after, so an addition at
    a section's edge counts for both sides)."""
    out = set()
    n = 0
    for line in patch.splitlines():
        if m := _HUNK.match(line):
            n = int(m.group(1))
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("-"):
            out.add(n)
            n += 1
        elif line.startswith("+"):
            out.update({max(n - 1, 1), n})
        else:
            n += 1
    return out


def agents_md_sections(files, base_text):
    """Plain-words findings for AGENTS.md changes inside a watched section; [] when none.
    When the change cannot be placed (no diff from GitHub, no base copy, or the whole file
    added or removed), it counts, with a line saying why."""
    for f in files or []:
        if f.get("filename") != AGENTS_MD and f.get("previous_filename") != AGENTS_MD:
            continue
        patch = f.get("patch")
        if f.get("status") in ("added", "removed", "renamed") or patch is None or base_text is None:
            return [f"{AGENTS_MD} changed in a way this check cannot place in a section; counted as a rule change"]
        hit = []
        touched = touched_base_lines(patch)
        for name, (lo, hi) in section_ranges(base_text).items():
            if any(lo <= n <= hi for n in touched):
                hit.append(f'{AGENTS_MD}, section "{name}"')
        return hit
    return []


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


def report(paths, body, files=None, base_agents_md=None):
    """(ok, message) for a changed-file list, a PR description, and optionally the diff
    with the base branch's AGENTS.md. Without the diff, any AGENTS.md change counts."""
    matched = matched_paths(paths)
    if files is not None:
        matched += agents_md_sections(files, base_agents_md)
    elif any(p.strip() == AGENTS_MD for p in paths):
        matched.append(f"{AGENTS_MD} (no diff given, so it counts)")
    if not matched:
        return True, "This PR changes nothing that decides who merges or what needs Chandler. Nothing to ask."

    listed = "\n".join(f"  {p}" for p in matched)
    ok = block_problem(body)
    if ok is None:
        return True, f"This PR changes the merge rules, and asks whether that was authorized:\n{listed}"

    return False, (
        "This PR changes who can merge or what needs Chandler, so it cannot merge on its own.\n\n"
        f"What triggers the gate:\n{listed}\n\n"
        f"What is missing: {ok}.\n\n"
        "The reviewer agent adds this block to the PR description (AGENTS.md "
        '"The rules gate") — the agent that made the change does not write it:\n\n'
        f"{BLOCK_SHAPE}\n\n"
        "One bullet per change, in plain words. Chandler answers by merging, or by "
        "sending it back."
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--paths-file", help="file holding one changed path per line")
    src.add_argument("--files-jsonl", help="GitHub's PR file list, one JSON object per line, with patches")
    ap.add_argument("--body-file", required=True, help="file holding the PR description")
    ap.add_argument("--base-agents-md", default=AGENTS_MD,
                    help="the base branch's AGENTS.md (default: the one in the working directory)")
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

    base = Path(args.base_agents_md)
    base_text = base.read_text(encoding="utf-8") if base.is_file() else None
    ok, message = report(paths, body, files, base_text)
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
