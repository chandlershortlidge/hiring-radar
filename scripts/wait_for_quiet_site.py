"""Wait until no PR-screenshot run is loading the live site, then let the robot visitor go (HIR-524).

Called by .github/workflows/site-watch.yml just before each robot visitor run, never by hand.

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

Does NOT: fail. A GitHub API error is a warning in the log and the robot goes ahead, as it
did before this script existed. It does not cancel or delay the screenshot runs, and it does
not lengthen the robot's own time limits, which would hide a site that is really slow.

    GH_TOKEN=... python3 scripts/wait_for_quiet_site.py --repo owner/name

Standard library only: the robot's runner has no project environment at this point.
"""

import argparse
import json
import subprocess
import sys
import time

WORKFLOW = "pr-demo.yml"
POLL = 20  # seconds between checks
MAX_WAIT = 600  # a screenshot run takes about 8 minutes


def busy_runs(repo, run=subprocess.run):
    """The screenshot runs in progress right now, named by branch. Raises on an API error.
    (GitHub often leaves a run's pull_requests list empty, so the branch is what names it.)"""
    out = run(
        ["gh", "api", f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?status=in_progress&per_page=20"],
        capture_output=True, text=True, check=True,
    ).stdout
    runs = json.loads(out).get("workflow_runs", [])
    return [r.get("head_branch") or f"run {r.get('id')}" for r in runs]


def wait(list_busy, sleep=time.sleep, clock=time.monotonic, max_wait=MAX_WAIT, poll=POLL, log=print):
    """Wait while list_busy() returns anything. Returns 'quiet', 'gave-up' or 'error'."""
    start = clock()
    while True:
        try:
            busy = list_busy()
        except Exception as e:  # noqa: BLE001 - any failure here must not stop the robot
            log(f"::warning::could not ask GitHub for running screenshot jobs ({e}); the robot goes ahead")
            return "error"
        if not busy:
            waited = int(clock() - start)
            log("no screenshot job is loading the live site" + (f" (waited {waited}s)" if waited else ""))
            return "quiet"
        waited = clock() - start
        if waited >= max_wait:
            log(f"::warning::screenshot job still running after {int(waited)}s ({', '.join(busy)}); "
                "the robot goes ahead, and a slow site may fail it")
            return "gave-up"
        log(f"waiting: screenshot job loading the live site ({', '.join(busy)})")
        sleep(poll)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--max-wait", type=int, default=MAX_WAIT)
    a = ap.parse_args(argv)
    wait(lambda: busy_runs(a.repo), max_wait=a.max_wait)
    return 0


if __name__ == "__main__":
    sys.exit(main())
