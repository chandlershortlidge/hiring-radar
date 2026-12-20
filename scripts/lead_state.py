"""Deterministic Lead Agent control-plane state gatherer and fast-exit guard (HIR-1135, HIR-1137, HIR-1250).

Model-agnostic: any agent or scheduler (Claude, Gemini, Codex, cron, GitHub Actions) calls
this script before spending LLM tokens:

    python3 scripts/lead_state.py --pause-only
    python3 scripts/lead_state.py --can-start
    python3 scripts/lead_state.py --pr-state --repo chandlershortlidge/hiring-radar

Exit codes:
- 0: ready / succeeded
- 2: stopped cleanly (AGENTS PAUSED, quiet hours, or another lead-agent run is working)
- 1: configuration or API error

Pure logic (`check_can_start`, `extract_ticket_id`, `summarize_checks`, `classify_open_prs`,
`extract_open_pr_files`) is separated from thin Linear/GitHub I/O wrappers.
Does NOT: mutate Linear or GitHub, merge PRs, start subagents, or call any model.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_round import pace, start as round_start  # noqa: E402
from lead_wake import CONFIG, read_log  # noqa: E402
from merge_reviewed import PAUSE_TITLE, Linear, paused  # noqa: E402
from rules_gate import is_rule_path  # noqa: E402

_TICKET_RE = re.compile(r"\bHIR-\d+\b", re.IGNORECASE)
_FAIL_CONCLUSIONS = frozenset({"failure", "timed_out", "cancelled"})


def extract_ticket_id(branch: str | None, title: str | None = None) -> str | None:
    """Extract the uppercase HIR-N ticket identifier from a PR branch name or title."""
    for text in (branch or "", title or ""):
        m = _TICKET_RE.search(text)
        if m:
            return m.group(0).upper()
    return None


def check_can_start(
    *,
    pause_issues: list[dict],
    log_comments: list[dict],
    now: str,
    config: dict,
) -> dict:
    """Decide in pure Python whether a lead-agent run may start now.

    Checks, in order:
    1. AGENTS PAUSED open in Linear;
    2. Quiet hours from config/lead_agent.json (`lead_round.pace`);
    3. Another lead-agent run currently working (`lead_round.start`).
    """
    if paused(pause_issues):
        return {
            "go": False,
            "reason": "paused",
            "line": f"Agents are paused ({PAUSE_TITLE} is open); nothing started",
        }
    pacing = pace(now, config)
    if pacing["quiet"]:
        return {
            "go": False,
            "reason": "quiet_hours",
            "line": pacing["quiet"],
            "workers": pacing["workers"],
        }
    alive_minutes = config.get("run_alive_minutes", 90)
    gate = round_start(log_comments, now, alive_minutes)
    if not gate["go"]:
        return {
            "go": False,
            "reason": "already_working",
            "line": gate["line"],
            "workers": pacing["workers"],
        }
    return {
        "go": True,
        "reason": "ready",
        "line": "Ready to start.",
        "workers": pacing["workers"],
    }


def summarize_checks(check_runs: list[dict]) -> dict:
    """Summarize head-commit check runs, collapsing re-runs by check name (newest wins)."""
    latest: dict[str, dict] = {}
    for run in check_runs or []:
        name = run.get("name") or ""
        if not name:
            continue
        prev = latest.get(name)
        ts = run.get("completed_at") or run.get("started_at") or ""
        prev_ts = (prev.get("completed_at") or prev.get("started_at") or "") if prev else ""
        if prev is None or ts >= prev_ts:
            latest[name] = run
    failed = sorted(
        name for name, run in latest.items() if run.get("conclusion") in _FAIL_CONCLUSIONS
    )
    pending = sorted(name for name, run in latest.items() if run.get("status") != "completed")
    return {
        "total": len(latest),
        "failed": failed,
        "pending": pending,
        "all_green": bool(latest) and not failed and not pending,
    }


def extract_open_pr_files(prs: list[dict]) -> list[dict]:
    """Build the `open_pr_files` list accepted by `scripts/lead_pick.py`."""
    out: list[dict] = []
    for pr in prs:
        files = sorted({f for f in (pr.get("files") or []) if f})
        if not files:
            continue
        out.append(
            {
                "pr": pr["number"],
                "ticket": pr.get("ticket"),
                "files": files,
            }
        )
    return out


def classify_open_prs(prs: list[dict]) -> dict:
    """Classify enriched open PR dicts into `lead_pick.py`-ready buckets."""
    collided: list[dict] = []
    failing: list[dict] = []
    sent_back: list[dict] = []
    label_refused: list[dict] = []
    for pr in prs:
        pr_labels = list(pr.get("labels") or [])
        lower_labels = {lbl.lower() for lbl in pr_labels}
        files = list(pr.get("files") or [])
        rules = any(is_rule_path(path) for path in files)
        base = {
            "pr": pr["number"],
            "ticket": pr.get("ticket"),
            "pr_labels": pr_labels,
            "rules": rules,
            "live": bool(pr.get("live", False)),
        }
        if pr.get("mergeable_state") == "dirty":
            collided.append(dict(base))
        checks = pr.get("checks") or {}
        if checks.get("failed"):
            failing.append(
                {
                    **base,
                    "checks": checks["failed"],
                    "told": bool(pr.get("failed_check_told", False)),
                }
            )
        if "sent-back" in lower_labels and "review-passed" not in lower_labels:
            sent_back.append(
                {
                    **base,
                    "sent_back_at": pr.get("sent_back_at"),
                    "last_commit_at": pr.get("last_commit_at"),
                    "repair_at": pr.get("repair_at"),
                }
            )
        if pr.get("label_refusals", 0) > 0 and "review-passed" not in lower_labels:
            label_refused.append(
                {
                    **base,
                    "refusals": pr["label_refusals"],
                    "told": bool(pr.get("label_refused_told", False)),
                }
            )
    return {
        "open_pr_files": extract_open_pr_files(prs),
        "collided": collided,
        "failing": failing,
        "sent_back": sent_back,
        "label_refused": label_refused,
    }


def _gh_json(endpoint: str) -> object:
    proc = subprocess.run(
        ["gh", "api", endpoint],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh api {endpoint}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def fetch_open_prs(repo: str) -> list[dict]:
    """Gather all open PRs, their changed files, mergeable_state, and check runs via `gh api`."""
    raw_prs = _gh_json(f"repos/{repo}/pulls?state=open&per_page=100")
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    enriched: list[dict] = []
    for item in raw_prs:
        num = item["number"]
        detail = _gh_json(f"repos/{repo}/pulls/{num}")
        files_raw = _gh_json(f"repos/{repo}/pulls/{num}/files?per_page=100")
        head_sha = detail["head"]["sha"]
        checks_raw = _gh_json(f"repos/{repo}/commits/{head_sha}/check-runs?per_page=100")
        comments_raw = _gh_json(f"repos/{repo}/issues/{num}/comments?per_page=100")
        commit_raw = _gh_json(f"repos/{repo}/commits/{head_sha}")

        last_commit_at = (commit_raw.get("commit") or {}).get("committer", {}).get("date")
        live = False
        if last_commit_at:
            try:
                pushed = datetime.datetime.fromisoformat(last_commit_at.replace("Z", "+00:00"))
                live = (now_dt - pushed).total_seconds() < 3600
            except ValueError:
                live = False

        sent_back_at = None
        repair_at = None
        refusals = 0
        label_refused_told = False
        failed_check_told = False
        for c in comments_raw:
            body = (c.get("body") or "").lstrip()
            ts = c.get("created_at")
            if body.startswith("**Review: sent back**"):
                sent_back_at = (
                    max(sent_back_at, ts) if sent_back_at and ts else (ts or sent_back_at)
                )
            if body.startswith("**Repair:"):
                repair_at = max(repair_at, ts) if repair_at and ts else (ts or repair_at)
            if body.startswith("**Lead agent: label refused**"):
                refusals += 1
            if body.startswith("**Lead agent: told Chandler**"):
                label_refused_told = True
            if body.startswith("**Lead agent: failed check, told Chandler**"):
                failed_check_told = True

        enriched.append(
            {
                "number": num,
                "title": detail.get("title"),
                "head_ref": detail["head"]["ref"],
                "head_sha": head_sha,
                "ticket": extract_ticket_id(detail["head"]["ref"], detail.get("title")),
                "labels": [lbl["name"] for lbl in detail.get("labels") or []],
                "mergeable_state": detail.get("mergeable_state"),
                "files": [f["filename"] for f in files_raw],
                "checks": summarize_checks(checks_raw.get("check_runs") or []),
                "last_commit_at": last_commit_at,
                "live": live,
                "sent_back_at": sent_back_at,
                "repair_at": repair_at,
                "label_refusals": refusals,
                "label_refused_told": label_refused_told,
                "failed_check_told": failed_check_told,
            }
        )
    return enriched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--pause-only",
        action="store_true",
        help="Check Linear for AGENTS PAUSED (exit 2 if paused, 0 if active)",
    )
    mode.add_argument(
        "--can-start",
        action="store_true",
        help="Check AGENTS PAUSED, quiet hours, and active lead-agent lock (exit 2 if stopped)",
    )
    mode.add_argument(
        "--pr-state",
        action="store_true",
        help="Gather all open PRs, their actual changed files, and lead_pick buckets via gh api",
    )
    parser.add_argument(
        "--repo",
        default="chandlershortlidge/hiring-radar",
        help="GitHub repository in owner/repo format (for --pr-state)",
    )
    args = parser.parse_args(argv)

    if args.pause_only or args.can_start:
        key = os.environ.get("LINEAR_API_KEY")
        if not key:
            print(json.dumps({"error": "LINEAR_API_KEY is not set"}))
            return 1
        pause_issues = Linear(key).open_issues(PAUSE_TITLE)
        if args.pause_only:
            is_paused = paused(pause_issues)
            out = {
                "paused": is_paused,
                "line": (
                    f"Agents are paused ({PAUSE_TITLE} is open); nothing started"
                    if is_paused
                    else "Agents are active."
                ),
            }
            print(json.dumps(out, indent=2))
            return 2 if is_paused else 0
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        log_comments = read_log(key)
        verdict = check_can_start(
            pause_issues=pause_issues,
            log_comments=log_comments,
            now=now,
            config=cfg,
        )
        print(json.dumps(verdict, indent=2))
        return 0 if verdict["go"] else 2

    prs = fetch_open_prs(args.repo)
    classified = classify_open_prs(prs)
    print(json.dumps({"repo": args.repo, "open_prs": prs, **classified}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
