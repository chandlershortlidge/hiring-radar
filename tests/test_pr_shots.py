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
    text = POST.read_text()
    stop = text.index('if [ "$pushed" != yes ]; then')
    assert "exit 1" in text[stop : text.index("fi", stop)]
    assert stop < text.index("gh api -X POST")


def test_the_script_posts_through_the_posting_script():
    text = SCRIPT.read_text()
    assert '"$ROOT/scripts/pr_shots_post.sh" "$OUT" "$PR"' in text
    assert "gh api -X POST" not in text  # the only comment is the posting script's


# --- Posting, run for real against a local branch (HIR-1211) ------------------------------

POST = ROOT / "scripts" / "pr_shots_post.sh"
GIT_ID = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}
# The posting script's GitHub calls: the repo's name, and a comment, which is recorded.
FAKE_GH = """#!/usr/bin/env bash
if [ "$1 $2" = "api repos/:owner/:repo" ]; then echo o/r; exit 0; fi
for a in "$@"; do case "$a" in body=@*) cat "${a#body=@}" >> "$GH_LOG"; echo "@@END@@" >> "$GH_LOG";; esac; done
echo https://github.com/o/r/pull/7#comment
"""


def _git(*args, cwd=None, env=None):
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _setup(tmp_path):
    env = {**os.environ, **GIT_ID}
    store = tmp_path / "store.git"
    _git("init", "-q", "--bare", "-b", "main", str(store), env=env)
    seed = tmp_path / "seed"
    _git("init", "-q", "-b", "pr-evidence", str(seed), env=env)
    (seed / "README").write_text("pictures\n")
    _git("add", "README", cwd=seed, env=env)
    _git("-c", "commit.gpgsign=false", "commit", "-qm", "seed", cwd=seed, env=env)
    _git("push", "-q", str(store), "pr-evidence", cwd=seed, env=env)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "gh").chmod(0o755)
    out = tmp_path / "out"
    _width(tmp_path, "desktop", ["home"])
    (out / "desktop" / "home-before.png").write_bytes(b"before")
    (out / "desktop" / "home-after.png").write_bytes(b"after")
    _width(tmp_path, "phone")
    env.update(
        PATH=f"{bin_dir}:{env['PATH']}",
        GH_LOG=str(tmp_path / "comments.md"),
        PR_SHOTS_STORE_URL=str(store),
        DATA="made-up demo jobs",
        CODE="0",
        ROOT=str(seed),  # any repo: only its commit names the folder
        GIT_CONFIG_GLOBAL="/dev/null",
    )
    return env, store, out


def _post(env, out):
    return subprocess.run(
        ["bash", str(POST), str(out), "7"], env=env, capture_output=True, text=True
    )


def _on_branch(store):
    r = subprocess.run(
        ["git", "--git-dir", str(store), "ls-tree", "-r", "--name-only", "pr-evidence"],
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout.split()


def test_a_failed_save_posts_no_comment_and_fails(tmp_path):
    env, store, out = _setup(tmp_path)
    # A commit that cannot be signed fails, as a broken signer or identity does.
    env.update(
        GIT_CONFIG_COUNT="2",
        GIT_CONFIG_KEY_0="commit.gpgsign",
        GIT_CONFIG_VALUE_0="true",
        GIT_CONFIG_KEY_1="gpg.program",
        GIT_CONFIG_VALUE_1="false",
    )
    r = _post(env, out)
    assert r.returncode != 0
    assert "no comment posted" in r.stderr
    assert not (tmp_path / "comments.md").exists()
    assert _on_branch(store) == ["README"]


def test_a_posted_comment_links_only_pictures_on_the_branch(tmp_path):
    env, store, out = _setup(tmp_path)
    r = _post(env, out)
    assert r.returncode == 0, r.stderr
    body = (tmp_path / "comments.md").read_text()
    links = re.findall(r"/pr-evidence/(pr-7/[^\"]+\.png)", body)
    assert links and set(links) <= set(_on_branch(store))


def test_a_second_post_at_the_same_commit_keeps_the_first_ones_pictures(tmp_path):
    env, store, out = _setup(tmp_path)
    assert _post(env, out).returncode == 0
    # The second run found a different change: only the city view differs now.
    for f in (out / "desktop").glob("home-*.png"):
        f.unlink()
    (out / "desktop" / "changed.json").write_text(json.dumps(["city"]))
    (out / "desktop" / "city-before.png").write_bytes(b"b2")
    (out / "desktop" / "city-after.png").write_bytes(b"a2")
    assert _post(env, out).returncode == 0
    first, second = (tmp_path / "comments.md").read_text().split("@@END@@")[:2]
    files = set(_on_branch(store))
    first_links = re.findall(r"/pr-evidence/(pr-7/[^\"]+\.png)", first)
    second_links = re.findall(r"/pr-evidence/(pr-7/[^\"]+\.png)", second)
    assert first_links and second_links
    assert set(first_links) <= files and set(second_links) <= files
    assert not set(first_links) & set(second_links)


def test_live_data_waits_for_the_robot_visitor_first():
    text = SCRIPT.read_text()
    live = text[text.index('DATA="live data"') : text.index("else", text.index('DATA="live data"'))]
    assert "wait_for_quiet_site.py" in live and "--for robot" in live


def test_each_attempt_is_kept_before_the_retake():
    # A run that stops during a view's second attempt keeps what the first one found.
    src = SPEC.read_text()
    loop = src[src.index("for (let attempt = 0; attempt < 2; attempt++)") :]
    assert loop.index("keep(name, button, problem, png);") < loop.index("break;")


def test_the_archived_view_s_jobs_reach_the_screenshots():
    # The Saved and Archived views load their jobs with a read sent as a POST; the spec
    # refused every POST, so the Archived view was photographed empty (HIR-1211). Its list
    # of such reads is the app's own.
    src = SPEC.read_text()
    listed = re.search(r"const READ_POSTS = (\[[^\]]*\]);", src).group(1)
    api = (ROOT / "web" / "src" / "api.js").read_text()
    assert json.loads(listed) == json.loads(
        re.search(r"const POST_READS = (\[[^\]]*\]);", api).group(1)
    )
    assert '"/api/jobs/by-ids"' in listed
    serve = src[
        src.index("async function serve") : src.index("\n}\n", src.index("async function serve"))
    ]
    assert "if (!isRead(req.method(), url.pathname)) return route.abort();" in serve
    assert "postData: req.postData()" in serve
