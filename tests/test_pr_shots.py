"""The local before/after screenshot script (HIR-711).

The "PR screenshots" workflow is switched off, so authors take their own with
scripts/pr_shots.sh. These checks keep the script runnable and the instructions pointing at it.
"""

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pr_shots.sh"
SPEC = ROOT / "web" / "e2e" / "before-after.spec.js"


def test_script_is_executable_bash_that_parses():
    assert os.access(SCRIPT, os.X_OK)
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_script_avoids_bash4_only_syntax():
    # Chandler's Mac runs bash 3.2: no ${var^}, ${var,,}, mapfile or associative arrays.
    text = SCRIPT.read_text()
    assert not re.search(r"\$\{\w+(\^|,,)", text)
    assert "mapfile" not in text and "declare -A" not in text


def test_post_mode_needs_a_pr_number():
    r = subprocess.run(["bash", str(SCRIPT), "--post"], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode != 0
    assert "--post needs a PR number" in r.stderr


def test_instructions_point_at_the_script():
    for doc in (ROOT / "AGENTS.md", ROOT / ".claude" / "skills" / "work-issue" / "SKILL.md"):
        assert "scripts/pr_shots.sh --post" in doc.read_text(), doc


def test_missing_filter_pills_skip_the_view_instead_of_stopping_the_run():
    body = SPEC.read_text().split("async function pickFilters", 1)[1].split("\n}\n", 1)[0]
    # The pills are waited for briefly, and the view is taken as it is when they are absent.
    assert "waitFor({ timeout: 5_000 })" in body
    assert body.index("return;") < body.index(".click(")
