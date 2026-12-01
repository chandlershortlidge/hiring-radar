"""Tests for scripts/wait_for_quiet_site.py (HIR-524). GitHub is never called: a fake stands in
for `gh api`, and a fake clock for the waiting."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("wait_for_quiet_site", ROOT / "scripts" / "wait_for_quiet_site.py")
wq = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wq)


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def answers(*seq):
    """list_busy that returns each item of seq in turn (an Exception is raised)."""
    it = iter(seq)

    def list_busy():
        x = next(it)
        if isinstance(x, Exception):
            raise x
        return x
    return list_busy


def run_wait(list_busy, **kw):
    c, lines = Clock(), []
    out = wq.wait(list_busy, sleep=c.sleep, clock=c.now, log=lines.append, **kw)
    return out, c.t, lines


def test_no_screenshot_job_means_no_wait():
    out, waited, lines = run_wait(answers([]))
    assert (out, waited) == ("quiet", 0)
    assert lines == ["no screenshot job is loading the live site"]


# The 1 Dec rollback: a screenshot run for another PR was on the live site when the robot
# started. The robot now starts only once it has finished.
def test_waits_while_a_screenshot_job_runs_then_goes():
    out, waited, lines = run_wait(answers(["PR #321"], ["PR #321"], []), poll=20)
    assert (out, waited) == ("quiet", 40)
    assert lines[0] == "waiting: screenshot job loading the live site (PR #321)"
    assert lines[-1] == "no screenshot job is loading the live site (waited 40s)"


def test_gives_up_after_the_limit_and_the_robot_runs_anyway():
    out, waited, lines = run_wait(lambda: ["PR #1", "PR #2"], poll=20, max_wait=60)
    assert (out, waited) == ("gave-up", 60)
    assert lines[-1].startswith("::warning::screenshot job still running after 60s (PR #1, PR #2)")


def test_an_api_error_never_stops_the_robot():
    out, waited, lines = run_wait(answers(["PR #1"], RuntimeError("HTTP 403")))
    assert out == "error"
    assert "HTTP 403" in lines[-1] and lines[-1].startswith("::warning::")


def fake_gh(payload, seen):
    def run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload))
    return run


def test_busy_runs_asks_only_for_screenshot_runs_in_progress():
    seen = []
    payload = {"workflow_runs": [{"id": 7, "head_branch": "past-bug-tests", "pull_requests": []}, {"id": 8}]}
    assert wq.busy_runs("o/r", run=fake_gh(payload, seen)) == ["past-bug-tests", "run 8"]
    assert seen == [["gh", "api", "repos/o/r/actions/workflows/pr-demo.yml/runs?status=in_progress&per_page=20"]]


def test_busy_runs_with_nothing_running():
    assert wq.busy_runs("o/r", run=fake_gh({"total_count": 0, "workflow_runs": []}, [])) == []


def test_busy_runs_raises_on_gh_failure_so_wait_can_report_it():
    def run(cmd, **kw):
        raise subprocess.CalledProcessError(1, cmd)
    with pytest.raises(subprocess.CalledProcessError):
        wq.busy_runs("o/r", run=run)


# The script is run from a sparse checkout of the workflow's own commit, before the
# version under test is checked out, so a rolled-back version without it is still covered.
def test_site_watch_waits_before_both_robot_runs():
    wf = (ROOT / ".github" / "workflows" / "site-watch.yml").read_text()
    assert wf.count("python3 .quiet/scripts/wait_for_quiet_site.py") == 2
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    release = ci[ci.index("  release:"):]
    assert "actions: read" in release.split("uses:")[0]
