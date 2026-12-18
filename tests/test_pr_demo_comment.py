"""The PR screenshot comment, written by the workflow's own step (HIR-979).

Runs the "Write or update the PR comment" step of .github/workflows/pr-demo.yml with a
stand-in `gh` and a made-up `out/` folder, and reads the comment it would post.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "pr-demo.yml"
SPEC = ROOT / "web" / "e2e" / "before-after.spec.js"

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")


def _steps() -> dict:
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["shots"]
    return {s.get("name"): s for s in job["steps"]}


def _width(tmp_path, name, changed=(), broken=(), finished=True):
    d = tmp_path / "out" / name
    d.mkdir(parents=True)
    (d / "changed.json").write_text(json.dumps(list(changed)))
    (d / "broken.json").write_text(json.dumps(list(broken)))
    if finished:
        (d / "finished").write_text("")


def _comment(tmp_path, shots="success", store="success") -> str:
    step = _steps()["Write or update the PR comment"]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text("#!/bin/sh\nexit 0\n")  # no earlier comment; posting does nothing
    gh.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "REPO": "o/r",
        "PR": "7",
        "SHA": "abcdef1234",
        "SHOTS": shots,
        "STORE": store,
    }
    subprocess.run(["bash", "-e", "-c", step["run"]], env=env, cwd=tmp_path, check=True)
    return (tmp_path / "body.md").read_text()


PROFILE_BROKEN = {"view": "profile", "panel": "Your profile", "problem": "the drawer did not open"}


def test_a_broken_panel_from_a_run_that_stopped_later_is_named_and_shown(tmp_path):
    # Desktop found the broken drawer, then stopped on a later view: no `finished` file.
    _width(tmp_path, "desktop", ["profile"], [PROFILE_BROKEN], finished=False)
    _width(tmp_path, "phone")
    body = _comment(tmp_path, shots="failure")
    assert '**Did not open on Desktop:** the "Your profile" panel (view `profile`)' in body
    assert "**The desktop run stopped before it finished.**" in body
    assert "phone run stopped" not in body
    assert "pr-7/abcdef1/desktop/profile-after.png" in body


def test_a_dead_phone_run_is_named_next_to_a_desktop_broken_panel(tmp_path):
    _width(tmp_path, "desktop", ["profile"], [PROFILE_BROKEN])
    # The phone run never got as far as its folder.
    body = _comment(tmp_path, shots="failure")
    assert "**Did not open on Desktop:**" in body
    assert "**The phone run stopped before it finished.**" in body
    assert "desktop run stopped" not in body


def test_both_widths_finished_says_nothing_about_stopping(tmp_path):
    _width(tmp_path, "desktop", ["profile"], [PROFILE_BROKEN])
    _width(tmp_path, "phone", ["profile"], [PROFILE_BROKEN])
    body = _comment(tmp_path, shots="failure")
    assert "stopped before it finished" not in body
    assert "failed before it finished" not in body
    assert "**Did not open on Phone:**" in body


def test_a_run_that_left_nothing_still_says_it_failed(tmp_path):
    body = _comment(tmp_path, shots="failure")
    assert "**The desktop run stopped before it finished.**" in body
    assert "**The phone run stopped before it finished.**" in body
    assert "<img" not in body


def test_a_failed_upload_is_said_and_links_no_picture(tmp_path):
    _width(tmp_path, "desktop", ["profile", "home"], [PROFILE_BROKEN])
    _width(tmp_path, "phone", ["city"])
    body = _comment(tmp_path, shots="failure", store="failure")
    assert "**The pictures could not be uploaded**" in body
    assert "Its pictures could not be uploaded." in body
    assert "Its pictures are below." not in body
    assert "<img" not in body and "raw.githubusercontent.com" not in body
    # The views that changed are still named.
    assert "**Desktop**, changed: profile, home" in body
    assert "**Phone**, changed: city" in body


def test_a_green_run_with_changes_shows_the_table(tmp_path):
    _width(tmp_path, "desktop", ["home"])
    _width(tmp_path, "phone")
    body = _comment(tmp_path)
    assert body.startswith("<!-- pr-demo -->\n### Before / after\nLive data.")
    assert "pr-7/abcdef1/desktop/home-before.png" in body
    assert "could not be uploaded" not in body and "finished" not in body


def test_a_green_run_with_no_change_says_so(tmp_path):
    _width(tmp_path, "desktop")
    _width(tmp_path, "phone")
    assert "No visible change" in _comment(tmp_path)


def test_the_comment_reads_the_copy_steps_outcome():
    steps = _steps()
    assert steps["Copy to the pr-evidence branch"]["id"] == "store"
    assert steps["Write or update the PR comment"]["env"]["STORE"] == "${{ steps.store.outcome }}"


def test_the_spec_writes_its_lists_however_the_run_ends():
    # The lists are written in a `finally`, and `finished` only after the last view.
    src = SPEC.read_text()
    tail = src[src.index("  try {\n    for (const [name") :]
    assert tail.index("writeFileSync(`${dir}/finished`") < tail.index("} finally {\n    record();")


def test_the_comment_step_runs_on_bash_3():
    # Chandler's Mac runs bash 3.2, which cannot capitalise a variable (HIR-1104).
    import re

    run = _steps()["Write or update the PR comment"]["run"]
    assert not re.search(r"\$\{\w+(\^|,,)", run)
