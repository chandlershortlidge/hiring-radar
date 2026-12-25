#!/usr/bin/env python3
"""Deterministic 0-token gatekeeper for `.github/workflows/auto-review.yml` (HIR-1305).

Decides whether an open PR is ready for automatic fresh-context `bug-hunter` + `reviewer`
passes without spending any LLM tokens. Runs from `main` so a PR cannot loosen its own
review gate.

Usage:
    python3 scripts/auto_review_check.py --repo owner/repo --pr 123 --github-output "$GITHUB_OUTPUT"
    python3 scripts/auto_review_check.py --repo owner/repo --branch my-branch

Does NOT: call any LLM, mutate GitHub or Linear, or merge PRs. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_dispatch  # noqa: E402
import merge_reviewed as mr  # noqa: E402

PAPERWORK_CHECK = "Paperwork"
RULES_GATE_CHECK = "Rules gate"
REVIEW_MARKER_TEMPLATE = "<!-- auto-review-sha: {sha} -->"


def review_marker(sha: str) -> str:
    return REVIEW_MARKER_TEMPLATE.format(sha=sha)


def already_reviewed_sha(comments: list[dict] | None, sha: str) -> bool:
    """True when an auto-review verdict comment for this exact commit SHA already exists."""
    if not sha:
        return False
    marker = review_marker(sha)
    return any(marker in (c.get("body") or "") for c in (comments or ()))


def _latest_checks(checks: list[tuple[str, str, str]]) -> dict[str, tuple[str, str]]:
    latest: dict[str, tuple[str, str]] = {}
    for name, status, conclusion in checks or ():
        latest.setdefault(name, (status, conclusion))
    return latest


def eligible(
    pr: dict,
    files: list[str],
    checks: list[tuple[str, str, str]],
    comments: list[dict] | None = None,
    *,
    paused: bool = False,
    pause_reason: str | None = None,
    repo_full_name: str | None = None,
    required: set[str] | frozenset[str] | None = None,
) -> tuple[bool, str]:
    """Pure decision: `(should_review, reason)` for one PR."""
    if paused:
        return False, pause_reason or f"agents are paused ({mr.PAUSE_TITLE} is open)"
    if pr.get("state") != "open":
        return False, f"PR is {pr.get('state')!r}, not open"
    if pr.get("draft"):
        return False, "PR is a draft"

    head = pr.get("head") or {}
    head_repo = (head.get("repo") or {}).get("full_name")
    if repo_full_name and head_repo and head_repo != repo_full_name:
        return False, f"PR head comes from fork {head_repo!r}; skipping automated review"
    if repo_full_name and not head_repo:
        return False, "PR head repository is unknown; skipping automated review"

    labels = {lbl["name"] for lbl in pr.get("labels", []) if isinstance(lbl, dict)}
    if mr.PASSED in labels:
        return False, f"already labelled '{mr.PASSED}'"
    if mr.STOP in labels:
        return False, f"labelled '{mr.STOP}'; waits for Chandler"
    if mr.SENT_BACK in labels:
        return False, f"labelled '{mr.SENT_BACK}'; waits for worker fix"
    if mr.UNDO in labels:
        return False, f"labelled '{mr.UNDO}'; handled by undo merger"
    if mr.is_bug_memory_draft_pr(pr, files):
        return False, "auto-generated bug-memory draft PR; skips reviewer"

    sha = head.get("sha") or ""
    if not sha:
        return False, "PR has no head commit SHA"
    if already_reviewed_sha(comments, sha):
        return False, f"commit {sha[:7]} already has an auto-review verdict"

    if not mr.required_green(checks, required=required):
        return False, "required checks are not all completed and green yet"

    latest = _latest_checks(checks)
    for gate_name in (PAPERWORK_CHECK, RULES_GATE_CHECK):
        state = latest.get(gate_name)
        if state is None or state[0] != "completed" or state[1] not in mr.GREEN:
            return False, f"'{gate_name}' is not completed and green yet"

    eval_ok, eval_reason = mr.eval_gate_ok(files, checks)
    if not eval_ok:
        return False, eval_reason or f"'{mr.EVAL_GATE_CHECK}' has not passed on {sha[:7]}"

    return True, f"CI, Paperwork, and Rules gate green on {sha[:7]} and missing '{mr.PASSED}'"


def _comments(repo: str, n: int) -> list[dict]:
    out = mr._gh("api", f"repos/{repo}/issues/{n}/comments", "--paginate", "--jq", ".[] | tojson")
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def _write_github_output(path: Path, payload: dict[str, str]) -> None:
    with path.open("a", encoding="utf-8") as fh:
        for key, value in payload.items():
            fh.write(f"{key}={value}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--pr", type=int)
    group.add_argument("--branch")
    ap.add_argument("--provider", default=factory_dispatch.DEFAULT_PROVIDER)
    ap.add_argument("--tier-override", default="")
    ap.add_argument("--github-output", type=Path, default=None)
    args = ap.parse_args(argv)

    def emit(result: dict[str, str]) -> int:
        if args.github_output is not None:
            _write_github_output(args.github_output, result)
        print(json.dumps(result, indent=2))
        return 0

    is_paused, pause_why = mr._pause_state()
    if is_paused:
        return emit({"run": "false", "reason": pause_why or "paused", "pr": ""})

    pr_num = args.pr if args.pr is not None else mr._pr_for_branch(args.repo, args.branch)
    if pr_num is None:
        return emit({"run": "false", "reason": f"no open PR for branch {args.branch!r}", "pr": ""})

    pr = mr._api(f"repos/{args.repo}/pulls/{pr_num}")
    files, _patches = mr._files(args.repo, pr_num)
    head = pr.get("head") or {}
    sha = head.get("sha") or ""
    checks = mr._checks(args.repo, sha) if sha else []
    comments = _comments(args.repo, pr_num)

    ok, reason = eligible(
        pr,
        files,
        checks,
        comments,
        paused=False,
        repo_full_name=args.repo,
    )
    if not ok:
        return emit({"run": "false", "reason": reason, "pr": str(pr_num)})

    models = factory_dispatch.resolve_factory_models(
        provider=args.provider,
        tier_override=(args.tier_override or "").strip() or None,
    )
    return emit(
        {
            "run": "true",
            "reason": reason,
            "pr": str(pr_num),
            "head_sha": sha,
            "head_ref": head.get("ref") or "",
            "ticket": mr.ticket_of(pr) or "",
            "hunter_model": models["hunter_model"],
            "reviewer_model": models["reviewer_model"],
        }
    )


if __name__ == "__main__":
    raise SystemExit(main())
