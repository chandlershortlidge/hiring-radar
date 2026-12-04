"""Post the result of a repair run on its Linear ticket (HIR-574).

Called by .github/workflows/repair.yml after the run, whatever happened, never by hand in
normal use.

Does: read the run's output, turn its exit code into one plain sentence (what happened to
the live site), and post that sentence, the link to the run and the output (dry-run list,
job counts) as one comment on the ticket.

Does NOT: change the ticket's state, labels or description. Without LINEAR_API_KEY it
prints the comment and exits 2, so the workflow goes red and the text is in its log.

    python3 scripts/repair_report.py --ticket HIR-568 --script untag_non_eu_remote.py \
        --mode dry --rc 0 --output repair-out.txt --run-url https://github.com/.../runs/1
"""

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

LINEAR_URL = "https://api.linear.app/graphql"
MAX_LINES = 400

# Exit codes of deploy/repair-on-vm.sh (and the refusals before it), in plain words.
OUTCOMES = {
    2: "Refused before anything ran: the request was not valid (see the reason below).",
    3: "Stopped: last night's backup is missing or old, so nothing ran on the live site.",
    4: "Refused: tried on a copy of the database, this script removed jobs. Deleting jobs "
    "is Chandler's call. Nothing on the live site changed.",
    5: "Stopped: the server does not have main's version of this script yet. Start the "
    "repair again once the deploy has finished. Nothing on the live site changed.",
    6: "PROBLEM: the live run removed jobs although the trial on a copy did not. Restore "
    "from the backup this run took (its time is in the output).",
    75: "Stopped: the server refused the login three times. Nothing ran on the server.",
}


# The workflow's code for a server step that was stopped before the script ended (timed
# out or cancelled), so it recorded no exit code of its own (HIR-619).
UNFINISHED = "unfinished"


def unfinished(minutes: int | None) -> str:
    after = f" after {minutes} minute{'' if minutes == 1 else 's'}" if minutes is not None else ""
    return (
        f"Did not finish: the run was stopped{after} before the script ended. In a dry run "
        "nothing on the site changed. In an apply run the live database may be partly "
        "changed: check the job counts, or restore from the backup this run took (its time "
        "is in the output)."
    )


def outcome(mode: str, rc, minutes: int | None = None) -> str:
    if rc == UNFINISHED:
        return unfinished(minutes)
    rc = int(rc)
    if rc == 0:
        if mode == "apply":
            return "Applied to the live site, after a fresh backup. Job counts before and after are below."
        return (
            "Dry run: tried on a copy of the live database, nothing on the site changed. "
            "The list below is what applying it would change."
        )
    if rc in OUTCOMES:
        return OUTCOMES[rc]
    return (
        f"Failed with code {rc}. Nothing on the live site changed unless the output below "
        "shows the apply step started; see the run log."
    )


def rc_arg(value: str):
    if value == UNFINISHED:
        return value
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an exit code or '{UNFINISHED}': {value!r}")


def comment(
    script: str, mode: str, rc, output: str, run_url: str, minutes: int | None = None
) -> str:
    lines = output.rstrip("\n").splitlines()
    if len(lines) > MAX_LINES:
        lines = [
            f"... ({len(lines) - MAX_LINES} earlier lines cut; the run log has them all)"
        ] + lines[-MAX_LINES:]
    title = "dry run" if mode == "dry" else "apply"
    return (
        f"**Repair run ({title}): `scripts/{script}`**\n\n"
        f"{outcome(mode, rc, minutes)}\n\n[Run log]({run_url})\n\n"
        "+++ Output\n\n```\n" + "\n".join(lines) + "\n```\n\n+++"
    )


class Linear:
    def __init__(self, key: str, post=None):
        self.key = key
        self.post = post or self._post

    def _post(self, payload: dict) -> dict:
        req = urllib.request.Request(
            LINEAR_URL,
            data=json.dumps(payload).encode(),
            headers={"content-type": "application/json", "authorization": self.key},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def q(self, query: str, **variables) -> dict:
        out = self.post({"query": query, "variables": variables})
        if out.get("errors"):
            raise RuntimeError(f"Linear: {out['errors']}")
        return out["data"]

    def comment(self, ticket: str, body: str) -> None:
        issue = self.q("query($id: String!) { issue(id: $id) { id } }", id=ticket)["issue"]["id"]
        self.q(
            "mutation($issue: String!, $body: String!) { commentCreate(input: {issueId: $issue, body: $body}) { success } }",
            issue=issue,
            body=body,
        )


def main(argv=None, linear=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--mode", choices=["dry", "apply"], required=True)
    ap.add_argument(
        "--rc",
        type=rc_arg,
        required=True,
        help=f"the exit code, or '{UNFINISHED}' when the server step was stopped",
    )
    ap.add_argument("--minutes", default="", help="how long the server step ran (may be empty)")
    ap.add_argument("--output", required=True, help="file holding the run's output")
    ap.add_argument("--run-url", required=True)
    args = ap.parse_args(argv)
    minutes = int(args.minutes) if args.minutes.strip().isdigit() else None
    out = Path(args.output)
    text = out.read_text(encoding="utf-8", errors="replace") if out.is_file() else "(no output)"
    body = comment(args.script, args.mode, args.rc, text, args.run_url, minutes)
    if linear is None:
        key = os.environ.get("LINEAR_API_KEY")
        if not key:
            print(body)
            print("LINEAR_API_KEY is not set; the comment above was not posted", file=sys.stderr)
            return 2
        linear = Linear(key)
    linear.comment(args.ticket, body)
    print(f"posted on {args.ticket}: {outcome(args.mode, args.rc, minutes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
