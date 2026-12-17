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

Why git first (HIR-1033): on 17 Dec every one of those tries was refused with "API rate
limit exceeded" — the hourly API allowance the workflows share was spent — so a release
the robot failed stayed live. Given `--git <checkout>`, the tag is read with
`git ls-remote`, which goes through git, not the API, and so is not held back by that
allowance. Only if git fails too is the API asked. `--why-out <file>` writes the reason
when there is no target, for the ticket to quote.

Does NOT: fail. A release goes ahead whatever this finds; the target only matters if
the release has to be undone.

    GH_TOKEN=... python3 scripts/rollback_target.py --repo owner/name --sha <commit being deployed> \
        [--git <a checkout of the repo>] [--why-out <file>]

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


def git_tagged_commit(git_dir, run=subprocess.run):
    """The commit `site-good` points at, read with `git ls-remote` (HIR-1033). NotFound when
    the remote has no such tag; LookupFailed when git itself fails."""
    p = run(
        ["git", "-C", git_dir, "ls-remote", "origin", f"refs/tags/{TAG}", f"refs/tags/{TAG}^{{}}"],
        capture_output=True,
        text=True,
    )
    if p.returncode != 0:
        raise LookupFailed(f"git ls-remote: {(p.stderr or '').strip() or f'exit {p.returncode}'}")
    refs = dict(
        (ref, sha) for sha, _, ref in (line.partition("\t") for line in p.stdout.splitlines())
    )
    # An annotated tag lists its own object and, with ^{}, the commit it points at.
    sha = refs.get(f"refs/tags/{TAG}^{{}}") or refs.get(f"refs/tags/{TAG}")
    if sha is None:
        raise NotFound(f"refs/tags/{TAG}")
    return sha.strip()


def tag_commit(repo, git_dir=None, run=subprocess.run, sleep=time.sleep, log=print):
    """The tagged commit: through git first when a checkout is given, then the API."""
    if git_dir:
        try:
            return with_retries(lambda: git_tagged_commit(git_dir, run), sleep, log)
        except LookupFailed as e:
            log(f"git could not read the {TAG} tag ({e}); asking the API", file=sys.stderr)
    return with_retries(lambda: tagged_commit(repo, run), sleep, log)


def parent_commit(repo, sha, run=subprocess.run):
    return gh(f"repos/{repo}/commits/{sha}", run)["parents"][0]["sha"]


def rollback_target(repo, sha, run=subprocess.run, sleep=time.sleep, log=print, git_dir=None):
    """(target, why). target is "" when it could not be read."""
    try:
        good = tag_commit(repo, git_dir, run, sleep, log)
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
    ap.add_argument("--git", help="a checkout of the repo: read the tag through git first")
    ap.add_argument("--why-out", help="file to write the reason to when there is no target")
    a = ap.parse_args(argv)
    good, why = rollback_target(a.repo, a.sha, git_dir=a.git)
    if good:
        print(f"rollback target: {good[:7]}, {why}", file=sys.stderr)
    else:
        print(
            f"::error::No rollback target: {why}. The release goes ahead; if it has to be "
            "undone, the rollback will not run and a ticket says so.",
            file=sys.stderr,
        )
        if a.why_out:
            with open(a.why_out, "w") as f:
                f.write(why)
    print(good)


if __name__ == "__main__":
    main()
