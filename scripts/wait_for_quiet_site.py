"""Keep the robot visitor and the PR-screenshot job off the live site at the same time (HIR-524, HIR-550).

Called by .github/workflows/site-watch.yml just before each robot visitor run, and, with
`--for robot`, by .github/workflows/pr-demo.yml just before it takes its screenshots. Never
by hand, except through scripts/pr_shots.sh, which runs it with `--for robot` against the live
site (HIR-1104).

Why: the PR-screenshot job (.github/workflows/pr-demo.yml) opens the LIVE site's data for
every pull request that changes the dashboard, for about eight minutes per run. When it ran
at the same time as the robot visitor, the site answered 3 to 10 times slower and the robot
timed out on paths that were not broken. All three rollbacks between 27 Nov and 1 Dec
happened while a screenshot run was in progress; of 26 robot runs that passed, 2 overlapped
one. On 1 Dec the release that put the city's name above the chart was rolled back that
way; the next two releases, which contained the same change, passed every path.

Does: ask GitHub every POLL seconds whether a run of pr-demo.yml is in progress, and return
once none is, or once MAX_WAIT seconds have passed (it then says so in the log and the robot
runs anyway: a screenshot run that never ends must not stop the site from being watched).

The other way round (HIR-550): waiting on the robot's side only left a gap. On 1 Dec the
robot found no screenshot run and started; two screenshot runs began one and four minutes
later, the site slowed, the robot failed a path that was not broken, and a good release was
rolled back. With `--for robot` the screenshot job waits while a robot visitor is on the
live site (its own wait step done, its checks running), or while a rollback is being
deployed between two robot runs. A robot still in its wait step does not count, so the two
sides never wait for each other.

The pull-request robot (HIR-754): every pull request that changes the site runs the robot
visitor on its own build, with the live site's data behind it, so it loads the live server
like a robot run does. It waits here with `--for robot` (job "Robot visitor (this build)",
in ci.yml), so it never runs beside a release's robot or a rollback. And a release's robot,
waiting here for screenshot jobs, also waits while a pull-request robot is on the site.

Does NOT: fail. A GitHub API error is a warning in the log and the waiting side goes ahead,
as it did before this script existed. It does not cancel or delay the other side's runs, and
it does not lengthen the robot's own time limits, which would hide a site that is really slow.

    GH_TOKEN=... python3 scripts/wait_for_quiet_site.py --repo owner/name
    GH_TOKEN=... python3 scripts/wait_for_quiet_site.py --repo owner/name --for robot

Standard library only: the robot's runner has no project environment at this point.
"""

import argparse
import json
import subprocess
import sys
import time

WORKFLOW = "pr-demo.yml"
POLL = 20  # seconds between checks
MAX_WAIT = 600  # a screenshot run takes about 8 minutes; a robot run 4 to 6

# The robot visitor runs inside these workflows: ci.yml's release, and site-watch.yml's
# morning and by-hand runs. Job names as GitHub lists them, e.g. "Deploy and watch / Robot
# visitor", "Robot visitor on the rolled-back site", "Roll back to the last good version /
# Deploy to VM".
ROBOT_WORKFLOWS = ("ci.yml", "site-watch.yml")
ROBOT_JOB = "Robot visitor"
ROLLBACK_JOB = "Roll back"
ROBOT_WAIT_STEP = "Wait for the screenshot jobs to leave the live site"
# The pull-request robot's own wait step (HIR-754): while it is in it, it is not on the site.
PR_ROBOT_JOB = "Robot visitor (this build)"
PR_ROBOT_WAIT_STEP = "Wait for the release robot to leave the live site"
WAIT_STEPS = (ROBOT_WAIT_STEP, PR_ROBOT_WAIT_STEP)

# For each side: what it waits for, and what goes ahead when it stops waiting.
WAITS = {
    "screenshots": ("screenshot job", "the robot goes ahead", "a slow site may fail it"),
    "robot": ("robot visitor", "the screenshots go ahead", "they may slow the robot down"),
}


def busy_runs(repo, run=subprocess.run):
    """The screenshot runs in progress right now, named by branch. Raises on an API error.
    (GitHub often leaves a run's pull_requests list empty, so the branch is what names it.)"""
    out = run(
        [
            "gh",
            "api",
            f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?status=in_progress&per_page=20",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    runs = json.loads(out).get("workflow_runs", [])
    return [r.get("head_branch") or f"run {r.get('id')}" for r in runs]


def on_site(job):
    """True for a running robot job past its wait step, or a running rollback deploy."""
    if job.get("status") != "in_progress":
        return False
    name = job.get("name") or ""
    if ROLLBACK_JOB in name:
        return True
    if ROBOT_JOB not in name:
        return False
    for step in job.get("steps") or []:
        if step.get("name") in WAIT_STEPS:
            return step.get("status") == "completed"
    return True  # a version of the robot without the wait step is on the site from the start


def busy_robots(repo, run=subprocess.run):
    """The robot visitor and rollback jobs on the live site right now, by name. Raises on an API error."""

    def api(path):
        return json.loads(
            run(["gh", "api", path], capture_output=True, text=True, check=True).stdout
        )

    busy = []
    for wf in ROBOT_WORKFLOWS:
        for r in api(
            f"repos/{repo}/actions/workflows/{wf}/runs?status=in_progress&per_page=20"
        ).get("workflow_runs", []):
            jobs = api(f"repos/{repo}/actions/runs/{r['id']}/jobs?filter=latest&per_page=100").get(
                "jobs", []
            )
            busy += [j["name"] for j in jobs if on_site(j)]
    return busy


def busy_pr_robots(repo, run=subprocess.run):
    """Pull-request robots (HIR-754) on the live site right now, by branch. Raises on an API error."""

    def api(path):
        return json.loads(
            run(["gh", "api", path], capture_output=True, text=True, check=True).stdout
        )

    busy = []
    for r in api(
        f"repos/{repo}/actions/workflows/ci.yml/runs?status=in_progress&event=pull_request&per_page=20"
    ).get("workflow_runs", []):
        jobs = api(f"repos/{repo}/actions/runs/{r['id']}/jobs?filter=latest&per_page=100").get(
            "jobs", []
        )
        if any(j.get("name") == PR_ROBOT_JOB and on_site(j) for j in jobs):
            busy.append(f"{PR_ROBOT_JOB}: {r.get('head_branch') or 'run ' + str(r.get('id'))}")
    return busy


def wait(
    list_busy,
    sleep=time.sleep,
    clock=time.monotonic,
    max_wait=MAX_WAIT,
    poll=POLL,
    log=print,
    kind="screenshots",
):
    """Wait while list_busy() returns anything. Returns 'quiet', 'gave-up' or 'error'."""
    what, ahead, risk = WAITS[kind]
    start = clock()
    while True:
        try:
            busy = list_busy()
        except Exception as e:  # noqa: BLE001 - any failure here must not stop the waiting side
            log(f"::warning::could not ask GitHub for running {what} jobs ({e}); {ahead}")
            return "error"
        if not busy:
            waited = int(clock() - start)
            log(f"no {what} is loading the live site" + (f" (waited {waited}s)" if waited else ""))
            return "quiet"
        waited = clock() - start
        if waited >= max_wait:
            log(
                f"::warning::{what} still running after {int(waited)}s ({', '.join(busy)}); {ahead}, and {risk}"
            )
            return "gave-up"
        log(f"waiting: {what} loading the live site ({', '.join(busy)})")
        sleep(poll)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--max-wait", type=int, default=MAX_WAIT)
    ap.add_argument(
        "--for",
        dest="kind",
        choices=sorted(WAITS),
        default="screenshots",
        help="screenshots: the robot waits for screenshot jobs; robot: a screenshot job waits for the robot",
    )
    a = ap.parse_args(argv)
    if a.kind == "robot":
        lister = busy_robots
    else:  # a release's robot: screenshot jobs and pull-request robots (HIR-754)
        lister = lambda repo: busy_runs(repo) + busy_pr_robots(repo)  # noqa: E731
    wait(lambda: lister(a.repo), max_wait=a.max_wait, kind=a.kind)
    return 0


if __name__ == "__main__":
    sys.exit(main())
