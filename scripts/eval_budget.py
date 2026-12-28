"""Daily budget cap and queue drainer for unattended dev evals (HIR-1289, Rule 1).

Enforces a daily cap of €25.00 or 40 dev eval runs per UTC day (temporarily raised from
€5.00 / 10 runs for the 2026-12-28 promotional-credit wave) so PRs touching
`app/extract.py` or `taxonomy/skills.json` can run unattended without runaway spend.

Subcommands:
    python3 scripts/eval_budget.py check --repo OWNER/REPO [--today YYYY-MM-DD] [--output PATH]
    python3 scripts/eval_budget.py drain --repo OWNER/REPO [--today YYYY-MM-DD] [--dry-run]

Uses `gh api` (never `gh pr ...`). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

DAILY_CAP_EUR = 25.0
DAILY_MAX_RUNS = 40
ESTIMATED_RUN_EUR = 0.50
CONFIRM_RESERVE_RUNS = 2
RESERVE_PER_RUN_EUR = CONFIRM_RESERVE_RUNS * ESTIMATED_RUN_EUR
QUEUED_LABEL = "eval-queued"
_IN_FLIGHT_STATUSES = frozenset({"queued", "in_progress", "waiting", "pending", "requested"})

EVAL_WORKFLOW = "eval-run.yml"
RUN_STEP_NAME = "Run the dev eval"
CONFIRM_STEP_NAME = "Run the dev eval a second time to confirm the stop"
EVAL_COMMENT_MARK = "<!-- eval-run -->"
QUEUED_COMMENT_MARK = "<!-- eval-queued -->"

_COST_RE = re.compile(r"cost\s*€(\d+(?:\.\d+)?)", re.IGNORECASE)
_PR_IN_TITLE_RE = re.compile(r"#(\d+)\b")
_EPS = 1e-9


def check_budget(
    runs_today: int,
    spend_today_eur: float,
    cap_eur: float = DAILY_CAP_EUR,
    max_runs: int = DAILY_MAX_RUNS,
    estimated_eur: float = ESTIMATED_RUN_EUR,
    min_runs: int = 1,
) -> dict:
    """Pure daily budget check returning allowed status, usage, remaining headroom, and reason."""
    runs_today = max(0, int(runs_today))
    spend_today_eur = round(max(0.0, float(spend_today_eur)), 4)
    remaining_runs = max(0, max_runs - runs_today)
    remaining_eur = round(max(0.0, cap_eur - spend_today_eur), 4)

    if runs_today >= max_runs:
        allowed = False
        reason = (
            f"Daily eval run cap reached ({runs_today}/{max_runs} runs today, "
            f"€{spend_today_eur:.2f}/€{cap_eur:.2f})."
        )
    elif remaining_runs < min_runs:
        allowed = False
        reason = (
            f"Remaining daily eval runs ({remaining_runs}) is below required reserve "
            f"({min_runs}; {runs_today}/{max_runs} runs used today)."
        )
    elif spend_today_eur + _EPS >= cap_eur:
        allowed = False
        reason = (
            f"Daily eval spend cap reached (€{spend_today_eur:.2f}/€{cap_eur:.2f} today, "
            f"{runs_today}/{max_runs} runs)."
        )
    elif remaining_eur + _EPS < estimated_eur:
        allowed = False
        reason = (
            f"Remaining daily eval budget (€{remaining_eur:.2f}) is below estimated run cost "
            f"(€{estimated_eur:.2f}; €{spend_today_eur:.2f}/€{cap_eur:.2f} used today)."
        )
    else:
        allowed = True
        reason = (
            f"Within daily eval budget ({runs_today}/{max_runs} runs, "
            f"€{spend_today_eur:.2f}/€{cap_eur:.2f}; "
            f"{remaining_runs} runs and €{remaining_eur:.2f} remaining)."
        )

    return {
        "allowed": allowed,
        "runs_today": runs_today,
        "spend_today_eur": spend_today_eur,
        "remaining_runs": remaining_runs,
        "remaining_eur": remaining_eur,
        "reason": reason,
    }


def _step_executed(step: dict) -> bool:
    """True when a workflow step ran (or is currently running), not skipped or missing."""
    conclusion = (step.get("conclusion") or "").lower()
    status = (step.get("status") or "").lower()
    if conclusion in ("success", "failure", "timed_out", "cancelled"):
        return True
    if status == "in_progress":
        return True
    return False


def count_run_units(jobs: list[dict]) -> int:
    """Count eval runs executed inside a workflow run's jobs (0, 1, or 2 with confirmation)."""
    ran_first = False
    ran_confirm = False
    for job in jobs or ():
        for step in job.get("steps") or ():
            name = step.get("name") or ""
            if not _step_executed(step):
                continue
            if name == RUN_STEP_NAME:
                ran_first = True
            elif name == CONFIRM_STEP_NAME:
                ran_confirm = True
    if not ran_first:
        return 0
    return 2 if ran_confirm else 1


def parse_cost_from_comment(body: str) -> float | None:
    """Extract actual EUR cost from an `<!-- eval-run -->` PR comment, or None if unavailable."""
    if not body or EVAL_COMMENT_MARK not in body:
        return None
    m = _COST_RE.search(body)
    if not m:
        return None
    return float(m.group(1))


def extract_pr_number(run: dict) -> int | None:
    """Extract the PR number associated with a workflow run, if present."""
    prs = run.get("pull_requests") or []
    for pr in prs:
        num = pr.get("number")
        if isinstance(num, int):
            return num
    for field in ("display_title", "name"):
        text = run.get(field) or ""
        m = _PR_IN_TITLE_RE.search(text)
        if m:
            return int(m.group(1))
    return None


def _comment_matches_day(body: str, today: str) -> bool:
    """Check whether an eval-run comment refers to a run stamped on `today` (YYYY-MM-DD)."""
    compact = today.replace("-", "")
    return f"`{compact}T" in (body or "")


def usage_for_runs(
    runs: list[dict],
    today: str,
    fetch_jobs,
    fetch_pr_comments,
    estimated_eur: float = ESTIMATED_RUN_EUR,
    exclude_run_id: int | None = None,
) -> tuple[int, float]:
    """Compute `(runs_today, spend_today_eur)` for workflow runs created on `today` UTC.

    Counts runs that executed `Run the dev eval`, counting confirmation 2nd runs as 2 runs / 2x
    estimated cost, and prefers actual EUR cost parsed from `<!-- eval-run -->` PR comments
    matching `today` when available (avoiding double-counting one comment across runs).
    In-flight (`queued`/`in_progress`) runs other than `exclude_run_id` conservatively reserve
    `CONFIRM_RESERVE_RUNS` (2 runs / 2x `estimated_eur`) to prevent concurrent burst overspend.
    """
    runs_today = 0
    spend_eur = 0.0
    used_comment_ids: set[int] = set()
    comments_cache: dict[int, list[dict]] = {}

    for run in runs or ():
        created = str(run.get("created_at") or "")
        if not created.startswith(today):
            continue
        run_id = run.get("id")
        if run_id is None:
            continue
        if exclude_run_id is not None and run_id == exclude_run_id:
            continue
        if str(run.get("event") or "").lower() == "schedule":
            continue
        run_status = str(run.get("status") or "").lower()
        if run_status in _IN_FLIGHT_STATUSES:
            runs_today += CONFIRM_RESERVE_RUNS
            spend_eur += CONFIRM_RESERVE_RUNS * estimated_eur
            continue
        units = count_run_units(fetch_jobs(run_id))
        if units == 0:
            continue
        runs_today += units

        actual_cost: float | None = None
        pr_num = extract_pr_number(run)
        if pr_num is not None:
            if pr_num not in comments_cache:
                try:
                    comments_cache[pr_num] = fetch_pr_comments(pr_num) or []
                except Exception:  # noqa: BLE001 — fall back to estimate if comment lookup fails
                    comments_cache[pr_num] = []
            for comment in comments_cache[pr_num]:
                cid = comment.get("id")
                body = comment.get("body") or ""
                if cid in used_comment_ids:
                    continue
                if not _comment_matches_day(body, today):
                    continue
                parsed = parse_cost_from_comment(body)
                if parsed is not None:
                    actual_cost = parsed
                    if cid is not None:
                        used_comment_ids.add(cid)
                    break

        if actual_cost is not None:
            spend_eur += actual_cost
        else:
            spend_eur += units * estimated_eur

    return runs_today, round(spend_eur, 4)


def _clean_output_value(val: object) -> str:
    return str(val).replace("\r", " ").replace("\n", " ").strip()


def format_outputs(status: dict) -> str:
    """Format `check_budget` result as single-line `key=value` entries for GITHUB_OUTPUT."""
    return "\n".join(
        [
            f"allowed={'true' if status['allowed'] else 'false'}",
            f"runs_today={_clean_output_value(status['runs_today'])}",
            f"spend_today_eur={status['spend_today_eur']:.2f}",
            f"remaining_runs={_clean_output_value(status['remaining_runs'])}",
            f"remaining_eur={status['remaining_eur']:.2f}",
            f"reason={_clean_output_value(status['reason'])}",
        ]
    )


def format_queued_comment(status: dict) -> str:
    """Idempotent PR comment explaining the daily eval budget cap queued this PR."""
    return (
        f"{QUEUED_COMMENT_MARK}\n"
        f"**Dev eval queued for tomorrow (`00:05 UTC`).** "
        f"The daily budget cap (€{DAILY_CAP_EUR:.2f}/day or {DAILY_MAX_RUNS} runs/day) has been reached "
        f"({status['runs_today']}/{DAILY_MAX_RUNS} runs, €{status['spend_today_eur']:.2f}/€{DAILY_CAP_EUR:.2f} today). "
        f"This PR carries `{QUEUED_LABEL}` and will run automatically when the daily queue drains at `00:05 UTC` "
        "(no action needed, not a failure)."
    )


# ---------------------------------------------------------------- gh api helpers


def _gh_api_json(endpoint: str, *, paginate: bool = False):
    cmd = ["gh", "api", endpoint]
    if paginate:
        cmd.append("--paginate")
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    return json.loads(out) if not paginate else _parse_paginated_json(out)


def _parse_paginated_json(raw: str):
    """Parse `gh api --paginate` output (concatenated JSON objects or arrays)."""
    decoder = json.JSONDecoder()
    idx = 0
    length = len(raw)
    items = []
    while idx < length:
        while idx < length and raw[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, idx = decoder.raw_decode(raw, idx)
        items.append(obj)
    return items


def _fetch_today_runs(repo: str, today: str) -> list[dict]:
    pages = _gh_api_json(
        f"repos/{repo}/actions/workflows/{EVAL_WORKFLOW}/runs?created={today}&per_page=100",
        paginate=True,
    )
    runs: list[dict] = []
    for page in pages:
        runs.extend(page.get("workflow_runs") or [])
    return runs


def _fetch_run_jobs(repo: str, run_id: int) -> list[dict]:
    pages = _gh_api_json(
        f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100",
        paginate=True,
    )
    jobs: list[dict] = []
    for page in pages:
        jobs.extend(page.get("jobs") or [])
    return jobs


def _fetch_pr_comments(repo: str, pr_num: int) -> list[dict]:
    pages = _gh_api_json(
        f"repos/{repo}/issues/{pr_num}/comments?per_page=100",
        paginate=True,
    )
    comments: list[dict] = []
    for page in pages:
        if isinstance(page, list):
            comments.extend(page)
    return comments


def _list_queued_prs(repo: str) -> list[dict]:
    """Return open PRs carrying `QUEUED_LABEL`, oldest first."""
    pages = _gh_api_json(
        f"repos/{repo}/pulls?state=open&sort=created&direction=asc&per_page=100",
        paginate=True,
    )
    queued: list[dict] = []
    for page in pages:
        if not isinstance(page, list):
            continue
        for pr in page:
            labels = {lbl.get("name") for lbl in pr.get("labels") or () if isinstance(lbl, dict)}
            if QUEUED_LABEL in labels:
                queued.append(pr)
    queued.sort(key=lambda p: (p.get("created_at") or "", p.get("number") or 0))
    return queued


def _remove_queued_label(repo: str, pr_num: int) -> None:
    subprocess.run(
        ["gh", "api", "-X", "DELETE", f"repos/{repo}/issues/{pr_num}/labels/{QUEUED_LABEL}"],
        check=False,
        capture_output=True,
        text=True,
    )


def _dispatch_eval(repo: str, pr_num: int) -> None:
    subprocess.run(
        [
            "gh",
            "api",
            "-X",
            "POST",
            f"repos/{repo}/actions/workflows/{EVAL_WORKFLOW}/dispatches",
            "-f",
            "ref=main",
            "-f",
            f"inputs[pr]={pr_num}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def cmd_check(args: argparse.Namespace) -> int:
    today = args.today or _today_utc()
    exclude_run_id = getattr(args, "exclude_run_id", None)
    if exclude_run_id is None:
        raw_rid = os.environ.get("GITHUB_RUN_ID", "").strip()
        if raw_rid.isdigit():
            exclude_run_id = int(raw_rid)
    runs = _fetch_today_runs(args.repo, today)
    runs_today, spend_eur = usage_for_runs(
        runs,
        today,
        lambda rid: _fetch_run_jobs(args.repo, rid),
        lambda pr_num: _fetch_pr_comments(args.repo, pr_num),
        exclude_run_id=exclude_run_id,
    )
    status = check_budget(
        runs_today,
        spend_eur,
        estimated_eur=RESERVE_PER_RUN_EUR,
        min_runs=CONFIRM_RESERVE_RUNS,
    )
    text = format_outputs(status)
    print(text)

    out_path = args.output or os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with Path(out_path).open("a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0


def cmd_drain(args: argparse.Namespace) -> int:
    today = args.today or _today_utc()
    queued = _list_queued_prs(args.repo)
    if not queued:
        print(f"No open PRs carrying '{QUEUED_LABEL}'.")
        return 0

    raw_rid = os.environ.get("GITHUB_RUN_ID", "").strip()
    exclude_run_id = int(raw_rid) if raw_rid.isdigit() else None
    runs = _fetch_today_runs(args.repo, today)
    runs_today, spend_eur = usage_for_runs(
        runs,
        today,
        lambda rid: _fetch_run_jobs(args.repo, rid),
        lambda pr_num: _fetch_pr_comments(args.repo, pr_num),
        exclude_run_id=exclude_run_id,
    )

    # Conservatively reserve CONFIRM_RESERVE_RUNS (2 runs) + RESERVE_PER_RUN_EUR (€1.00)
    # per dispatched PR so even if every PR triggers a 2-run confirmation, total daily
    # spend and run count stay strictly inside the €5/10-run caps.
    dispatched = 0
    for pr in queued:
        status = check_budget(
            runs_today,
            spend_eur,
            estimated_eur=RESERVE_PER_RUN_EUR,
            min_runs=CONFIRM_RESERVE_RUNS,
        )
        if not status["allowed"]:
            print(
                f"Stopping drain: insufficient worst-case budget for 2-run eval "
                f"({status['remaining_runs']} runs and €{status['remaining_eur']:.2f} remaining)."
            )
            break
        pr_num = pr["number"]
        if args.dry_run:
            print(f"[dry-run] Would dispatch eval and remove '{QUEUED_LABEL}' for PR #{pr_num}.")
        else:
            try:
                _dispatch_eval(args.repo, pr_num)
            except Exception as exc:  # noqa: BLE001 — keep eval-queued label so PR is never dropped
                print(
                    f"Failed to dispatch eval for PR #{pr_num}; keeping '{QUEUED_LABEL}': {exc}",
                    file=sys.stderr,
                )
                break
            _remove_queued_label(args.repo, pr_num)
            print(f"Dispatched eval and removed '{QUEUED_LABEL}' for PR #{pr_num}.")
        runs_today += CONFIRM_RESERVE_RUNS
        spend_eur = round(spend_eur + RESERVE_PER_RUN_EUR, 4)
        dispatched += 1

    print(f"Drained {dispatched}/{len(queued)} queued PR(s).")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="Check whether today's eval budget allows another run")
    c.add_argument("--repo", required=True, help="OWNER/REPO")
    c.add_argument("--today", default=None, help="UTC date YYYY-MM-DD (default: today)")
    c.add_argument("--output", default=None, help="Optional file to append key=value outputs to")
    c.set_defaults(fn=cmd_check)

    d = sub.add_parser("drain", help="Dispatch evals for open PRs carrying eval-queued")
    d.add_argument("--repo", required=True, help="OWNER/REPO")
    d.add_argument("--today", default=None, help="UTC date YYYY-MM-DD (default: today)")
    d.add_argument("--dry-run", action="store_true", help="Print actions without mutating GitHub")
    d.set_defaults(fn=cmd_drain)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
