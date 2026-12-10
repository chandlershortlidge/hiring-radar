"""Tests for scripts/wait_for_quiet_site.py (HIR-524). GitHub is never called: a fake stands in
for `gh api`, and a fake clock for the waiting."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "wait_for_quiet_site", ROOT / "scripts" / "wait_for_quiet_site.py"
)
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
    payload = {
        "workflow_runs": [
            {"id": 7, "head_branch": "past-bug-tests", "pull_requests": []},
            {"id": 8},
        ]
    }
    assert wq.busy_runs("o/r", run=fake_gh(payload, seen)) == ["past-bug-tests", "run 8"]
    assert seen == [
        ["gh", "api", "repos/o/r/actions/workflows/pr-demo.yml/runs?status=in_progress&per_page=20"]
    ]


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
    release = ci[ci.index("  release:") :]
    assert "actions: read" in release.split("uses:")[0]


# --- The screenshot job's side (HIR-550) ------------------------------------------------


def job(name, status="in_progress", wait_step=None):
    steps = [] if wait_step is None else [{"name": wq.ROBOT_WAIT_STEP, "status": wait_step}]
    return {"name": name, "status": status, "steps": steps}


def test_a_robot_past_its_wait_step_is_on_the_site():
    assert wq.on_site(job("Deploy and watch / Robot visitor", wait_step="completed"))
    assert wq.on_site(job("Robot visitor on the rolled-back site", wait_step="completed"))


# The two sides must never wait for each other: a robot still waiting for screenshots
# is not yet on the site.
def test_a_robot_still_waiting_for_screenshots_is_not_on_the_site():
    assert not wq.on_site(job("Deploy and watch / Robot visitor", wait_step="in_progress"))


def test_a_rollback_between_two_robot_runs_counts_as_on_the_site():
    assert wq.on_site(job("Deploy and watch / Roll back to the last good version / Deploy to VM"))


def test_finished_or_unrelated_jobs_are_not_on_the_site():
    assert not wq.on_site(
        job("Deploy and watch / Robot visitor", status="completed", wait_step="completed")
    )
    assert not wq.on_site(job("Python tests"))
    assert not wq.on_site(job("Deploy and watch / Deploy / Deploy to VM"))


def test_an_older_robot_without_the_wait_step_is_on_the_site():
    assert wq.on_site(job("Robot visitor"))


RUNS = "repos/o/r/actions/workflows/{}/runs?status=in_progress&per_page=20"


def fake_gh_paths(by_path, seen):
    def run(cmd, **kw):
        seen.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(by_path[cmd[-1]]))

    return run


# The 1 Dec failure: a release's robot was mid-run when two screenshot runs started.
def test_busy_robots_finds_the_robot_inside_a_release_run():
    jobs = "repos/o/r/actions/runs/5/jobs?filter=latest&per_page=100"
    by_path = {
        RUNS.format("ci.yml"): {"workflow_runs": [{"id": 5}]},
        RUNS.format("site-watch.yml"): {"workflow_runs": []},
        jobs: {
            "jobs": [
                job("Python tests", status="completed"),
                job("Deploy and watch / Robot visitor", wait_step="completed"),
            ]
        },
    }
    seen = []
    assert wq.busy_robots("o/r", run=fake_gh_paths(by_path, seen)) == [
        "Deploy and watch / Robot visitor"
    ]
    assert seen == [RUNS.format("ci.yml"), jobs, RUNS.format("site-watch.yml")]


def test_busy_robots_with_no_run_in_progress():
    by_path = {RUNS.format(w): {"workflow_runs": []} for w in wq.ROBOT_WORKFLOWS}
    assert wq.busy_robots("o/r", run=fake_gh_paths(by_path, [])) == []


def test_screenshots_wait_for_the_robot_then_go():
    out, waited, lines = run_wait(answers(["Robot visitor"], []), poll=20, kind="robot")
    assert (out, waited) == ("quiet", 20)
    assert lines[0] == "waiting: robot visitor loading the live site (Robot visitor)"
    assert lines[-1] == "no robot visitor is loading the live site (waited 20s)"


def test_screenshots_go_ahead_after_the_limit_or_an_error():
    out, _, lines = run_wait(lambda: ["Robot visitor"], poll=20, max_wait=40, kind="robot")
    assert out == "gave-up" and "the screenshots go ahead" in lines[-1]
    out, _, lines = run_wait(answers(RuntimeError("HTTP 403")), kind="robot")
    assert (
        out == "error"
        and lines[-1].startswith("::warning::")
        and "the screenshots go ahead" in lines[-1]
    )


# The step and job names the script looks for are the ones site-watch.yml uses, and the
# screenshot job calls the script before its screenshots, with the permission to ask.
def test_pr_demo_waits_for_the_robot_before_its_screenshots():
    sw = (ROOT / ".github" / "workflows" / "site-watch.yml").read_text()
    assert sw.count(f"- name: {wq.ROBOT_WAIT_STEP}") == 2
    assert "name: Robot visitor\n" in sw and "name: Robot visitor on the rolled-back site" in sw
    assert "name: Roll back to the last good version" in sw
    demo = (ROOT / ".github" / "workflows" / "pr-demo.yml").read_text()
    call = demo.index("python3 head/scripts/wait_for_quiet_site.py")
    assert "--for robot" in demo[call:].splitlines()[0]
    assert call < demo.index("- name: Take the screenshots")
    assert "actions: read" in demo


# HIR-754: the pull-request robot runs the robot visitor on a PR's own build with the live
# site's data behind it, so it loads the live server like a robot run.
def pr_robot(wait_step, status="in_progress"):
    return {
        "name": wq.PR_ROBOT_JOB,
        "status": status,
        "steps": [{"name": wq.PR_ROBOT_WAIT_STEP, "status": wait_step}],
    }


def test_a_pr_robot_in_its_wait_step_is_not_on_the_site():
    assert not wq.on_site(pr_robot("in_progress"))
    assert wq.on_site(pr_robot("completed"))
    assert not wq.on_site(pr_robot("completed", status="completed"))


def test_busy_pr_robots_names_the_branch_of_a_pr_robot_on_the_site():
    seen = []
    runs = (
        "repos/o/r/actions/workflows/ci.yml/runs?status=in_progress&event=pull_request&per_page=20"
    )
    by_path = {
        runs: {
            "workflow_runs": [
                {"id": 1, "head_branch": "hir-1-on-site"},
                {"id": 2, "head_branch": "hir-2-waiting"},
                {"id": 3, "head_branch": "hir-3-no-robot"},
            ]
        },
        "repos/o/r/actions/runs/1/jobs?filter=latest&per_page=100": {
            "jobs": [{"name": "Python tests", "status": "in_progress"}, pr_robot("completed")]
        },
        "repos/o/r/actions/runs/2/jobs?filter=latest&per_page=100": {
            "jobs": [pr_robot("in_progress")]
        },
        "repos/o/r/actions/runs/3/jobs?filter=latest&per_page=100": {
            "jobs": [{"name": "Frontend build", "status": "in_progress"}]
        },
    }
    assert wq.busy_pr_robots("o/r", run=fake_gh_paths(by_path, seen)) == [
        f"{wq.PR_ROBOT_JOB}: hir-1-on-site"
    ]
    assert seen[0] == runs


def test_a_release_robot_also_waits_for_pr_robots(monkeypatch):
    calls = []
    monkeypatch.setattr(wq, "busy_runs", lambda repo: calls.append("shots") or [])
    monkeypatch.setattr(wq, "busy_pr_robots", lambda repo: calls.append("pr") or ["PR robot"])
    monkeypatch.setattr(wq, "wait", lambda lister, **kw: calls.append(lister()))
    wq.main(["--repo", "o/r"])
    assert calls == ["shots", "pr", ["PR robot"]]


def test_the_pr_robot_waits_for_release_robots_before_it_runs():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert f"name: {wq.PR_ROBOT_JOB}" in ci
    assert f"- name: {wq.PR_ROBOT_WAIT_STEP}" in ci
    assert "--for robot" in ci
