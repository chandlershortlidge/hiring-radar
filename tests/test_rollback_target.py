"""Tests for scripts/rollback_target.py (HIR-969): the previous commit is the rollback
target only when no version has been marked good yet; any other GitHub error is tried
again, then reported, never read as "no tag". GitHub is never called: a fake stands in
for `gh api`."""

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "rollback_target", ROOT / "scripts" / "rollback_target.py"
)
rt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rt)

REPO = "o/r"
DEPLOYING = "d" * 40
TAGGED = "a" * 40
PARENT = "b" * 40


def ok(obj):
    return subprocess.CompletedProcess([], 0, json.dumps(obj), "")


def http(code, msg="boom"):
    return subprocess.CompletedProcess([], 1, "", f"gh: {msg} (HTTP {code})")


TAG_OK = ok({"object": {"type": "commit", "sha": TAGGED}})
PARENT_OK = ok({"parents": [{"sha": PARENT}]})


class FakeGh:
    """Answers each path from its own queue, in order; records every call."""

    def __init__(self, tag=(), commit=(), annotated=()):
        self.q = {"ref": list(tag), "commit": list(commit), "tagobj": list(annotated)}
        self.calls = []

    def __call__(self, argv, **kw):
        path = argv[2]
        self.calls.append(path)
        key = "ref" if "/git/ref/" in path else "tagobj" if "/git/tags/" in path else "commit"
        return self.q[key].pop(0)


def target(fake):
    sleeps = []
    good, why = rt.rollback_target(
        REPO, DEPLOYING, run=fake, sleep=sleeps.append, log=lambda *a, **k: None
    )
    return good, why, sleeps


def test_the_tagged_commit_is_the_target():
    fake = FakeGh(tag=[TAG_OK])
    good, _, sleeps = target(fake)
    assert good == TAGGED
    assert fake.calls == [f"repos/{REPO}/git/ref/tags/site-good"]
    assert sleeps == []


def test_no_tag_yet_falls_back_to_the_previous_commit():
    fake = FakeGh(tag=[http(404, "Not Found")], commit=[PARENT_OK])
    good, why, sleeps = target(fake)
    assert good == PARENT
    assert "no version is marked" in why
    assert fake.calls[-1] == f"repos/{REPO}/commits/{DEPLOYING}"
    assert sleeps == []


def test_a_brief_502_is_tried_again_and_the_tag_still_wins():
    fake = FakeGh(tag=[http(502), http(502), TAG_OK])
    good, _, sleeps = target(fake)
    assert good == TAGGED
    assert sleeps == [5, 10]
    assert not any("/commits/" in c for c in fake.calls), "never looked at the previous commit"


def test_an_error_that_lasts_gives_no_target_not_the_previous_commit():
    fake = FakeGh(tag=[http(502)] * rt.TRIES, commit=[PARENT_OK])
    good, why, sleeps = target(fake)
    assert good == ""
    assert "could not be read" in why and "502" in why
    assert len(sleeps) == rt.TRIES - 1
    assert not any("/commits/" in c for c in fake.calls)


def test_a_network_failure_without_an_http_status_is_not_read_as_no_tag():
    down = subprocess.CompletedProcess([], 1, "", "error connecting to api.github.com")
    fake = FakeGh(tag=[down] * rt.TRIES, commit=[PARENT_OK])
    good, _, _ = target(fake)
    assert good == ""


def test_a_422_is_an_error_not_a_missing_tag():
    # The commits endpoint answers 422 for a name it does not know; the tag lookup must not
    # treat anything but a 404 as "no tag yet".
    fake = FakeGh(tag=[http(422, "No commit found")] * rt.TRIES, commit=[PARENT_OK])
    good, _, _ = target(fake)
    assert good == ""


def test_an_annotated_tag_is_followed_to_its_commit():
    tagobj = "c" * 40
    fake = FakeGh(
        tag=[ok({"object": {"type": "tag", "sha": tagobj}})],
        annotated=[ok({"object": {"type": "commit", "sha": TAGGED}})],
    )
    good, _, _ = target(fake)
    assert good == TAGGED


def test_the_previous_commit_lookup_is_retried_too():
    fake = FakeGh(tag=[http(404, "Not Found")], commit=[http(503), PARENT_OK])
    good, _, sleeps = target(fake)
    assert good == PARENT
    assert sleeps == [5]


def test_main_prints_only_the_commit_on_stdout(tmp_path):
    # The workflow reads stdout as the target, so the explanation must go to stderr.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'case "$2" in\n'
        '  */git/ref/*) echo "gh: Not Found (HTTP 404)" >&2; exit 1;;\n'
        f'  */commits/*) echo \'{{"parents": [{{"sha": "{PARENT}"}}]}}\';;\n'
        "esac\n"
    )
    fake.chmod(0o755)
    import os
    import sys

    p = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "rollback_target.py"),
            "--repo",
            REPO,
            "--sha",
            DEPLOYING,
        ],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert p.returncode == 0
    assert p.stdout == PARENT + "\n"
    assert "commit before this one" in p.stderr


def test_the_workflow_uses_the_script_and_no_longer_falls_back_on_any_error():
    wf = (ROOT / ".github" / "workflows" / "site-watch.yml").read_text()
    assert "scripts/rollback_target.py --repo" in wf
    assert "sparse-checkout: scripts/rollback_target.py" in wf
    assert ".parents[0].sha" not in wf
