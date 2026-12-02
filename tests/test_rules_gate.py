"""rules_gate: which files trip the gate, and whether the PR carries the block.

Pure functions, so none of this needs git, a network or a model. The end-to-end cases drive
`main` through two temporary files, which is exactly how CI calls it.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("rules_gate", ROOT / "scripts" / "rules_gate.py")
rg = importlib.util.module_from_spec(spec)
sys.modules["rules_gate"] = rg
spec.loader.exec_module(rg)


BLOCK = """## Rule changes

Changes were made to .claude/agents/skills:

* The reviewer now stops any PR that edits the agents' own instructions.
* A new automatic check fails such a PR when this list is missing.

Did you authorize these?
"""


# --- which paths trip the gate -------------------------------------------------------

@pytest.mark.parametrize(
    "path",
    [
        ".claude/agents/reviewer.md",
        ".claude/settings.json",
        ".github/workflows/rules-gate.yml",
        ".github/workflows/merge-reviewed.yml",
        "scripts/rules_gate.py",
        "scripts/merge_reviewed.py",
    ],
)
def test_the_watched_paths_trip_the_gate(path):
    assert rg.is_rule_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "app/extract.py",
        "DECISIONS.md",
        "tests/test_rules_gate.py",
        "web/src/format.js",
        ".github/dependabot.yml",
        # Narrowed 2026-12-02: these no longer ask Chandler on their own.
        "AGENTS.md",
        ".claude/skills/work-issue/SKILL.md",
        ".claude/agents/decider.md",
        ".github/pull_request_template.md",
        ".github/workflows/ci.yml",
        ".github/workflows/repair.yml",
        "AGENTS.md.bak",
        "docs/.claude/notes.md",
        "",
    ],
)
def test_ordinary_paths_do_not(path):
    assert not rg.is_rule_path(path)


def test_matched_paths_sorts_and_dedupes():
    paths = ["app/geo.py", "scripts/rules_gate.py", ".claude/agents/reviewer.md", "scripts/rules_gate.py", ""]
    assert rg.matched_paths(paths) == [".claude/agents/reviewer.md", "scripts/rules_gate.py"]


# --- is the block there --------------------------------------------------------------

def test_the_block_is_recognized():
    assert rg.block_problem(BLOCK) is None


def test_a_quoted_block_is_recognized_too():
    quoted = "\n".join("> " + line for line in BLOCK.splitlines())
    assert rg.block_problem(quoted) is None


def test_a_missing_headline_is_named():
    problem = rg.block_problem("## Testing\n\n695 tests pass.\n")
    assert "Changes were made to" in problem


def test_a_headline_with_no_bullets_fails():
    body = "Changes were made to .claude/agents/skills:\n\nDid you authorize these?\n"
    assert "no bullet list" in rg.block_problem(body)


def test_the_question_must_follow_the_bullets():
    body = (
        "Did you authorize these?\n\n"
        "Changes were made to .claude/agents/skills:\n\n"
        "* the reviewer's instructions\n"
    )
    assert "does not follow the bullets" in rg.block_problem(body)


def test_an_empty_body_is_a_missing_block():
    assert rg.block_problem("") is not None
    assert rg.block_problem(None) is not None


# --- the gate's verdict --------------------------------------------------------------

def test_a_pr_that_touches_no_rule_file_passes_without_a_block():
    ok, message = rg.report(["app/extract.py", "tests/test_extract.py"], "")
    assert ok
    assert "Nothing to ask" in message


def test_a_rules_pr_without_the_block_is_stopped():
    ok, message = rg.report([".claude/agents/reviewer.md", "app/geo.py"], "## Testing\n\nfine\n")
    assert not ok
    assert ".claude/agents/reviewer.md" in message
    assert "app/geo.py" not in message
    assert "Did you authorize these?" in message


def test_a_rules_pr_with_the_block_passes():
    ok, message = rg.report(["scripts/merge_reviewed.py"], BLOCK)
    assert ok
    assert "scripts/merge_reviewed.py" in message


def test_the_gate_stops_a_pr_that_edits_the_gate_itself():
    """The backstop's point: switching the reviewer off does not switch the gate off."""
    ok, _ = rg.report([".claude/agents/reviewer.md", ".github/workflows/rules-gate.yml"], "")
    assert not ok


# --- the CLI, as CI calls it ---------------------------------------------------------

def _run(tmp_path, paths, body):
    paths_file = tmp_path / "changed.txt"
    body_file = tmp_path / "body.md"
    paths_file.write_text("\n".join(paths), encoding="utf-8")
    body_file.write_text(body, encoding="utf-8")
    return rg.main(["--paths-file", str(paths_file), "--body-file", str(body_file)])


def test_cli_exits_zero_on_an_ordinary_pr(tmp_path, capsys):
    assert _run(tmp_path, ["app/geo.py"], "") == 0
    assert "Nothing to ask" in capsys.readouterr().out


def test_cli_exits_one_on_a_rules_pr_with_no_block(tmp_path, capsys):
    assert _run(tmp_path, [".claude/settings.json"], "## Testing\n\nfine\n") == 1
    assert "cannot merge on its own" in capsys.readouterr().out


def test_cli_exits_zero_once_the_block_is_there(tmp_path, capsys):
    assert _run(tmp_path, [".claude/agents/reviewer.md", ".claude/skills/work-issue/SKILL.md"], BLOCK) == 0
    assert "asks whether that was authorized" in capsys.readouterr().out


# --- AGENTS.md: only the two watched sections (2026-12-02) -----------------------------

BASE = """# Agents

## Working

Some rule.
Another rule.

### What Chandler is asked

1. Roadmap.
2. Deleting stored jobs is big.

### Small print

Text.

### The rules gate

Gate text.

## Pitfalls

Last.
"""
# Line numbers in BASE: 3 "## Working", 6 "Another rule.", 8 "### What Chandler is asked",
# 10 "1. Roadmap.", 13 "### Small print", 17 "### The rules gate", 19 "Gate text.", 21 "## Pitfalls".


def agents(patch, status="modified"):
    return [{"filename": "AGENTS.md", "status": status, "patch": patch}]


def test_sections_run_to_the_next_heading_of_their_level():
    assert rg.section_ranges(BASE) == {"What Chandler is asked": (8, 12), "The rules gate": (17, 20)}


def test_an_edit_outside_the_watched_sections_passes_without_a_block():
    patch = "@@ -5,2 +5,2 @@\n Some rule.\n-Another rule.\n+Another, clearer rule."
    ok, message = rg.report(["AGENTS.md"], "", agents(patch), BASE)
    assert ok and "Nothing to ask" in message


def test_an_edit_inside_chandlers_list_needs_the_block():
    patch = "@@ -10,2 +10,2 @@\n 1. Roadmap.\n-2. Deleting stored jobs is big.\n+2. Deleting stored jobs is small."
    ok, message = rg.report(["AGENTS.md"], "", agents(patch), BASE)
    assert not ok and 'section "What Chandler is asked"' in message
    assert rg.report(["AGENTS.md"], BLOCK, agents(patch), BASE)[0]


def test_a_line_added_at_the_end_of_a_watched_section_counts():
    patch = "@@ -11,3 +11,4 @@\n 2. Deleting stored jobs is big.\n \n+3. New item.\n ### Small print"
    hits = rg.agents_md_sections(agents(patch), BASE)
    assert hits == ['AGENTS.md, section "What Chandler is asked"']


def test_an_edit_to_the_gate_section_counts():
    patch = "@@ -19,1 +19,1 @@\n-Gate text.\n+Gate off."
    assert rg.agents_md_sections(agents(patch), BASE) == ['AGENTS.md, section "The rules gate"']


def test_an_unreadable_agents_md_change_counts():
    no_diff = [{"filename": "AGENTS.md", "status": "modified"}]
    assert rg.agents_md_sections(no_diff, BASE)
    assert rg.agents_md_sections(agents("@@ -1 +1 @@\n-x\n+y"), None)
    assert not rg.report(["AGENTS.md"], "")[0]       # paths only: no diff, so it counts


def test_a_removed_test_no_longer_trips_the_gate():
    files = [{"filename": "tests/test_dedup.py", "status": "modified", "patch": "-def test_gone():\n-    pass"}]
    assert rg.report(["tests/test_dedup.py"], "", files, BASE)[0]


def test_cli_reads_the_jsonl_file_list_and_the_base_agents_md(tmp_path, capsys):
    jl = tmp_path / "files.jsonl"
    patch = "@@ -19,1 +19,1 @@\n-Gate text.\n+Gate off."
    jl.write_text(json.dumps(agents(patch)[0]) + "\n")
    base = tmp_path / "AGENTS.md"
    base.write_text(BASE)
    body = tmp_path / "body.md"
    body.write_text("")
    assert rg.main(["--files-jsonl", str(jl), "--body-file", str(body), "--base-agents-md", str(base)]) == 1
    assert "The rules gate" in capsys.readouterr().out


def test_the_real_agents_md_has_both_watched_sections():
    text = (ROOT / "AGENTS.md").read_text()
    ranges = rg.section_ranges(text)
    assert set(ranges) == set(rg.WATCHED_SECTIONS)
    lines = text.splitlines()
    lo, hi = ranges["What Chandler is asked"]
    watched = "\n".join(lines[lo - 1:hi])
    assert "4. **Things that cannot be undone**" in watched and "Big calls come in two kinds" in watched
    assert lines[hi].startswith(rg.SECTION_ENDS["What Chandler is asked"])   # stops at the marker


def test_a_section_end_marker_cuts_the_watched_part_short():
    text = "### What Chandler is asked\n\nlist\n\n**Stops that are not questions for Chandler** x\n\nmore\n"
    assert rg.section_ranges(text) == {"What Chandler is asked": (1, 4)}
