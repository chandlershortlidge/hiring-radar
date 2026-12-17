"""Print the commit a release rolls back to if it has to (HIR-760, HIR-969).

Called by the "What this run is" job of .github/workflows/site-watch.yml before every
deploy, so that a deploy that fails can be rolled back too. Never by hand.

The target is the last commit the robot visitor passed after a deploy: the `site-good`
tag. Only when that tag does not exist yet (GitHub answers 404 for it) is the commit
before the one being deployed used instead.

Why only then (HIR-969): until this script, any error reading the tag — a GitHub 502 for
a second — fell back to the previous commit silently, and that commit may be a version
that was itself just rolled back. Now any other error is tried again (TRIES times, WAIT
seconds apart, doubling), and if it still fails the script prints nothing and says why
as an error in the run's log. An empty target makes a needed rollback fail loudly and
file the "rollback did not run" ticket, rather than put back a version nobody checked.

Does NOT: fail. A release goes ahead whatever this finds; the target only matters if
the release has to be undone.

    GH_TOKEN=... python3 scripts/rollback_target.py --repo owner/name --sha <commit being deployed>

Standard library only: the job's runner has no project environment.
"""

import argparse
import json
import re
import subprocess
import sys
import time

TAG = "site-good"
TRIES = 4
WAIT = 5  # seconds before the second try; doubles after each failed try
SHA = re.compile(r"^[0-9a-f]{40}$")


class NotFound(Exception):
    pass


class LookupFailed(Exception):
    pass


def gh(path, run=subprocess.run):
    """GET one GitHub API path. NotFound on a 404; LookupFailed on anything else that fails."""
    p = run(["gh", "api", path], capture_output=True, text=True)
    if p.returncode == 0:
        try:
            return json.loads(p.stdout)
        except ValueError:
            raise LookupFailed(f"{path}: not JSON")
    err = (p.stderr or "").strip()
    if "(HTTP 404)" in err:
        raise NotFound(path)
    raise LookupFailed(f"{path}: {err or f'exit {p.returncode}'}")


def with_retries(fn, sleep=time.sleep, log=print):
    """fn(), tried again on LookupFailed; a NotFound is an answer and is not retried."""
    wait = WAIT
    for attempt in range(1, TRIES + 1):
        try:
            return fn()
        except LookupFailed as e:
            if attempt == TRIES:
                raise
            log(f"try {attempt} of {TRIES} failed ({e}); again in {wait}s", file=sys.stderr)
            sleep(wait)
            wait *= 2


def tagged_commit(repo, run=subprocess.run):
    """The commit `site-good` points at. NotFound when the tag does not exist."""
    obj = gh(f"repos/{repo}/git/ref/tags/{TAG}", run)["object"]
    if obj.get("type") == "tag":  # an annotated tag: one more step to its commit
        obj = gh(f"repos/{repo}/git/tags/{obj['sha']}", run)["object"]
    return obj["sha"]


def parent_commit(repo, sha, run=subprocess.run):
    return gh(f"repos/{repo}/commits/{sha}", run)["parents"][0]["sha"]


def rollback_target(repo, sha, run=subprocess.run, sleep=time.sleep, log=print):
    """(target, why). target is "" when it could not be read."""
    try:
        good = with_retries(lambda: tagged_commit(repo, run), sleep, log)
        why = f"the last version the robot passed ({TAG})"
    except NotFound:
        try:
            good = with_retries(lambda: parent_commit(repo, sha, run), sleep, log)
            why = f"no version is marked {TAG} yet, so the commit before this one"
        except (LookupFailed, NotFound, KeyError, IndexError) as e:
            return "", f"no {TAG} tag yet, and the commit before this one could not be read: {e}"
    except (LookupFailed, KeyError, IndexError) as e:
        return "", f"the {TAG} tag could not be read after {TRIES} tries: {e}"
    if not SHA.match(good or ""):
        return "", f"GitHub gave {good!r}, not a commit"
    return good, why


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True)
    a = ap.parse_args(argv)
    good, why = rollback_target(a.repo, a.sha)
    if good:
        print(f"rollback target: {good[:7]}, {why}", file=sys.stderr)
    else:
        print(
            f"::error::No rollback target: {why}. The release goes ahead; if it has to be "
            "undone, the rollback will not run and a ticket says so.",
            file=sys.stderr,
        )
    print(good)


if __name__ == "__main__":
    main()
