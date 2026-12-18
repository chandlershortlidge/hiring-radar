"""The local before/after screenshot script (HIR-711).

The "PR screenshots" workflow is switched off, so authors take their own with
scripts/pr_shots.sh. These checks keep the script runnable and the instructions pointing at it.
"""

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pr_shots.sh"
SPEC = ROOT / "web" / "e2e" / "before-after.spec.js"
COMMENT = ROOT / "scripts" / "pr_shots_comment.sh"


def test_script_is_executable_bash_that_parses():
    assert os.access(SCRIPT, os.X_OK)
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_script_avoids_bash4_only_syntax():
    # Chandler's Mac runs bash 3.2: no ${var^}, ${var,,}, mapfile or associative arrays.
    for script in (SCRIPT, COMMENT):
        text = script.read_text()
        assert not re.search(r"\$\{\w+(\^|,,)", text), script
        assert "mapfile" not in text and "declare -A" not in text, script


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


# --- The comment (HIR-1104) -------------------------------------------------------------

PROFILE_BROKEN = {"view": "profile", "panel": "Your profile", "problem": "the drawer did not open"}
BASE = "https://raw.githubusercontent.com/o/r/pr-evidence/pr-7/abcdef1-local"


def _width(tmp_path, name, changed=(), broken=(), finished=True):
    d = tmp_path / "out" / name
    d.mkdir(parents=True)
    (d / "changed.json").write_text(json.dumps(list(changed)))
    (d / "broken.json").write_text(json.dumps(list(broken)))
    if finished:
        (d / "finished").write_text("")


def _comment(tmp_path, code=0) -> str:
    (tmp_path / "out").mkdir(exist_ok=True)
    env = {
        **os.environ,
        "CODE": str(code),
        "DATA": "made-up demo jobs",
        "SHA": "abcdef1",
        "BASE": BASE,
    }
    r = subprocess.run(
        ["bash", str(COMMENT), str(tmp_path / "out")],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout


def test_comment_script_is_executable():
    assert os.access(COMMENT, os.X_OK)


def test_a_failed_run_with_no_change_never_says_no_visible_change(tmp_path):
    body = _comment(tmp_path, code=1)
    assert "No visible change" not in body
    assert "**The desktop run stopped before it finished.**" in body
    assert "**The phone run stopped before it finished.**" in body
    assert "<img" not in body


def test_a_failed_run_whose_widths_both_finished_still_says_it_failed(tmp_path):
    _width(tmp_path, "desktop")
    _width(tmp_path, "phone")
    body = _comment(tmp_path, code=1)
    assert "**The screenshot run failed before it finished.**" in body
    assert "No visible change" not in body


def test_a_broken_drawer_is_named_and_shown(tmp_path):
    _width(tmp_path, "desktop", ["profile"], [PROFILE_BROKEN])
    _width(tmp_path, "phone")
    body = _comment(tmp_path, code=1)
    assert (
        '**Did not open on Desktop:** the "Your profile" panel (view `profile`): the drawer did not open.'
        in body
    )
    assert "stopped before it finished" not in body
    assert f"{BASE}/desktop/profile-after.png" in body


def test_a_broken_drawer_from_a_run_that_stopped_later_names_both(tmp_path):
    _width(tmp_path, "desktop", ["profile"], [PROFILE_BROKEN], finished=False)
    _width(tmp_path, "phone")
    body = _comment(tmp_path, code=1)
    assert "**Did not open on Desktop:**" in body
    assert "**The desktop run stopped before it finished.**" in body
    assert "phone run stopped" not in body


def test_a_green_run_with_changes_shows_the_table_and_no_failure(tmp_path):
    _width(tmp_path, "desktop", ["home"])
    _width(tmp_path, "phone", ["city"])
    body = _comment(tmp_path)
    assert body.startswith("### Before / after\n")
    assert "**Desktop**" in body and "**Phone**" in body
    assert f"{BASE}/phone/city-before.png" in body
    assert "finished" not in body and "Did not open" not in body


def test_a_green_run_with_no_change_says_so(tmp_path):
    _width(tmp_path, "desktop")
    _width(tmp_path, "phone")
    assert "No visible change" in _comment(tmp_path)


def test_a_refused_push_posts_no_comment_and_fails():
    text = SCRIPT.read_text()
    stop = text.index('if [ "$pushed" != yes ]; then')
    assert "exit 1" in text[stop : text.index("fi", stop)]
    assert stop < text.index("gh api -X POST")


def test_a_second_post_keeps_the_earlier_commits_pictures():
    text = SCRIPT.read_text()
    assert 'rm -rf "$STORE/pr-$PR"' not in text
    assert 'rm -rf "$STORE/$DIR"' in text


def test_live_data_waits_for_the_robot_visitor_first():
    text = SCRIPT.read_text()
    live = text[text.index('DATA="live data"') : text.index("else", text.index('DATA="live data"'))]
    assert "wait_for_quiet_site.py" in live and "--for robot" in live


def test_each_attempt_is_kept_before_the_retake():
    # A run that stops during a view's second attempt keeps what the first one found.
    src = SPEC.read_text()
    loop = src[src.index("for (let attempt = 0; attempt < 2; attempt++)") :]
    assert loop.index("keep(name, button, problem, png);") < loop.index("break;")
