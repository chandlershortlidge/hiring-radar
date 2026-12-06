#!/usr/bin/env python3
"""Daily check that the GitHub protections on main still match config/github-protections.json
(HIR-483).

Every agent session on this repository acts with Chandler's own GitHub identity and his
admin rights (the cloud session proxy signs every request as him, whatever token is set),
so nothing stops an agent from loosening the ruleset that keeps main safe. This script is
the alarm: it reads the live ruleset and repository flags with `gh api`, compares them
with the committed expectation, and on any difference exits non-zero and alerts on Linear
the same day — a comment on the open ticket "GitHub protections drifted" if there is one,
else a new ticket with that title, @mentioning nobody (it reaches Chandler through the
ticket itself and the Monday summary).

Does NOT: change anything on GitHub. Fixing the drift is Chandler's call, by hand.

Usage:
    python3 scripts/protections_check.py                 # live, alerts on drift
    python3 scripts/protections_check.py --no-linear     # live, prints only
    python3 scripts/protections_check.py --ruleset r.json --repo repo.json   # offline
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from site_watch_ticket import (
    CHANDLER_ID,
    Linear,
)

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PATH = ROOT / "config" / "github-protections.json"
TITLE = "GitHub protections drifted"


def gh(path: str) -> dict | list:
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def live_ruleset(name: str) -> dict | None:
    """The ruleset with this name, with its rules, or None if there is none."""
    for r in gh("repos/:owner/:repo/rulesets"):
        if r.get("name") == name:
            return gh(f"repos/:owner/:repo/rulesets/{r['id']}")
    return None


def live_repo() -> dict:
    return gh("repos/:owner/:repo")


def drift(expected: dict, ruleset: dict | None, repo: dict) -> list[str]:
    """Plain-words differences between what is expected and what is live. Empty = fine."""
    out: list[str] = []
    exp_repo = expected["repository"]
    for key, want in exp_repo.items():
        got = repo.get(key)
        if got is None:
            # GitHub leaves a flag out of the answer when the token may not see it. Not
            # drift: say so in the log and let the next field speak.
            print(
                f"note: repository setting {key} is not visible to this token; not checked",
                file=sys.stderr,
            )
            continue
        if got != want:
            out.append(f"repository setting {key}: expected {want!r}, found {got!r}")

    exp = expected["ruleset"]
    if ruleset is None:
        out.append(f'the ruleset "{exp["name"]}" is missing: main is no longer protected')
        return out
    for key in ("target", "enforcement"):
        if ruleset.get(key) != exp[key]:
            out.append(f"ruleset {key}: expected {exp[key]!r}, found {ruleset.get(key)!r}")
    actors = ruleset.get("bypass_actors") or []
    if len(actors) != len(exp["bypass_actors"]):
        who = (
            ", ".join(
                f"{a.get('actor_type')} {a.get('actor_id')} ({a.get('bypass_mode')})"
                for a in actors
            )
            or "none"
        )
        out.append(f"bypass actors: expected none, found {who}")
    includes = ((ruleset.get("conditions") or {}).get("ref_name") or {}).get("include") or []
    if exp.get("include_default_branch") and "~DEFAULT_BRANCH" not in includes:
        out.append(
            f"the ruleset no longer applies to the default branch (applies to {includes or 'nothing'})"
        )

    rules = {r["type"]: r.get("parameters") or {} for r in ruleset.get("rules") or []}
    want = exp["rules"]
    for flag in ("deletion", "non_fast_forward"):
        if want.get(flag) and flag not in rules:
            out.append(f"rule missing: {flag.replace('_', ' ')} protection")
    if "pull_request" in want:
        if "pull_request" not in rules:
            out.append("rule missing: changes must come through a pull request")
        else:
            for k, v in want["pull_request"].items():
                if rules["pull_request"].get(k) != v:
                    out.append(
                        f"pull request rule {k}: expected {v!r}, found {rules['pull_request'].get(k)!r}"
                    )
    if "required_status_checks" in want:
        w = want["required_status_checks"]
        if "required_status_checks" not in rules:
            out.append("rule missing: required checks before merge")
        else:
            got = rules["required_status_checks"]
            if got.get("strict_required_status_checks_policy") != w.get(
                "strict_required_status_checks_policy"
            ):
                out.append("required checks: the 'branch must be up to date' policy changed")
            contexts = sorted(c.get("context") for c in got.get("required_status_checks") or [])
            if contexts != sorted(w["contexts"]):
                out.append(f"required checks: expected {sorted(w['contexts'])}, found {contexts}")
    return out


def ticket_body(diffs: list[str], run_url: str | None) -> str:
    lines = [
        (
            "The protections on `main` no longer match what the repository expects "
            "(`config/github-protections.json`). Found by the daily check; nothing was changed."
        ),
        "",
        "What differs:",
        "",
    ]
    lines += [f"- {d}" for d in diffs]
    lines += [
        "",
        (
            "What to do: open the repository's Rules settings on GitHub and put it back, "
            "or change the expected file in a PR if the change was meant."
        ),
        "The check runs again tomorrow and comments here until they match.",
    ]
    if run_url:
        lines += ["", f"Run: {run_url}"]
    return "\n".join(lines)


def alert(linear: Linear, diffs: list[str], run_url: str | None) -> str:
    return linear.file(
        {
            "title": TITLE,
            "body": ticket_body(diffs, run_url),
            "priority": 1,
            "autopilot": False,
            "label": "attended",
            "assignee": CHANDLER_ID,
            "comment_again": True,
        }
    )


def _load(path: str | None):
    if not path:
        return None
    return json.loads(Path(path).read_text())


def main(argv=None, linear: Linear | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--expected", default=str(EXPECTED_PATH))
    ap.add_argument("--ruleset", help="offline: a saved ruleset JSON (empty file = missing)")
    ap.add_argument("--repo", help="offline: a saved repository JSON")
    ap.add_argument("--no-linear", action="store_true", help="print only; never alert")
    ap.add_argument("--run-url", default=os.environ.get("RUN_URL"))
    args = ap.parse_args(argv)

    expected = json.loads(Path(args.expected).read_text())
    if args.ruleset or args.repo:
        text = Path(args.ruleset).read_text().strip() if args.ruleset else ""
        ruleset = json.loads(text) if text else None
        repo = _load(args.repo) or {}
    else:
        ruleset = live_ruleset(expected["ruleset"]["name"])
        repo = live_repo()

    diffs = drift(expected, ruleset, repo)
    if not diffs:
        print("GitHub protections match the expected file.")
        return 0
    print("GitHub protections drifted:", file=sys.stderr)
    for d in diffs:
        print(f"- {d}", file=sys.stderr)
    if args.no_linear:
        return 1
    key = os.environ.get("LINEAR_API_KEY")
    if linear is None and not key:
        print("LINEAR_API_KEY is not set: no ticket filed.", file=sys.stderr)
        return 1
    print(alert(linear or Linear(key), diffs, args.run_url), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
