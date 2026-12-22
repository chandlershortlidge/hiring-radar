#!/usr/bin/env python3
"""Deterministic 0-token dispatch & gatekeeper for the 24/7 Gemini Agent Factory (HIR-1267).

Reuses the existing Python control plane (`scripts/lead_state.py`, `scripts/lead_pick.py`,
`scripts/model_config.py`, `scripts/lead_wake.py`, `scripts/merge_reviewed.py`) so GitHub
Actions exits in <5 seconds for $0 whenever agents are paused, the daily spend cap is
reached, or no non-overlapping autopilot tickets are ready.

Usage:
    python3 scripts/factory_dispatch.py --provider gemini --github-output "$GITHUB_OUTPUT"
    python3 scripts/factory_dispatch.py --ticket-id HIR-1234 --provider gemini
    python3 scripts/factory_dispatch.py --state-json state.json --max-workers 3 --dry-run

Does NOT: call any LLM, mutate Linear or GitHub, merge PRs, or override `needs-chandler`.
Standard library only.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead_pick  # noqa: E402
import lead_state  # noqa: E402
import lead_wake  # noqa: E402
import model_config  # noqa: E402
from merge_reviewed import PAUSE_TITLE, Linear  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEAD_CONFIG = ROOT / "config" / "lead_agent.json"
DEFAULT_REPO = "chandlershortlidge/hiring-radar"
DEFAULT_MAX_WORKERS = 3
DEFAULT_PROVIDER = "gemini"

_TICKET_ID_RE = re.compile(r"^HIR-\d+$")
_REREAD_LABELS = frozenset({"reread", "rereads"})


def load_lead_config(path: Path | None = None) -> dict:
    """Load `config/lead_agent.json`."""
    return json.loads((path or DEFAULT_LEAD_CONFIG).read_text(encoding="utf-8"))


def resolve_factory_models(
    provider: str = DEFAULT_PROVIDER,
    models_config: dict | None = None,
    tier_override: str | None = None,
) -> dict[str, str]:
    """Resolve worker, bug-hunter, and reviewer model IDs via `scripts/model_config.py`."""
    cfg = models_config if models_config is not None else model_config.load_config()
    tier = (tier_override or "").strip() or None
    if tier is not None:
        prov = provider or cfg.get("default_provider")
        providers = cfg.get("providers") or {}
        if prov not in providers:
            raise ValueError(
                f"unknown provider {prov!r}; known providers: {', '.join(sorted(providers))}"
            )
        ladder = providers[prov].get(tier) or []
        if not ladder:
            raise ValueError(f"provider {prov!r} defines no models for tier {tier!r}")
        reserved = {m.lower() for m in cfg.get("reserved_for_human") or []}
        for entry in ladder:
            if entry["model"].lower() in reserved:
                raise ValueError(f"model {entry['model']!r} is reserved for human use only")
        model_id = ladder[0]["model"]
        return {
            "provider": prov,
            "worker_model": model_id,
            "hunter_model": model_id,
            "reviewer_model": model_id,
        }
    worker = model_config.resolve_role("worker", provider=provider, config=cfg)
    hunter = model_config.resolve_role("bug-hunter", provider=provider, config=cfg)
    reviewer = model_config.resolve_role("reviewer", provider=provider, config=cfg)
    return {
        "provider": worker["provider"],
        "worker_model": worker["primary"]["model"],
        "hunter_model": hunter["primary"]["model"],
        "reviewer_model": reviewer["primary"]["model"],
    }


def _merge_open_pr_files(state: dict) -> tuple[list[dict], set[str]]:
    """Combine `state['open_pr_files']` and `lead_state.extract_open_pr_files(open_prs)`."""
    merged: list[dict] = []
    seen_prs: set[int] = set()
    open_pr_tickets: set[str] = set()

    for entry in state.get("open_pr_files") or []:
        if not isinstance(entry, dict):
            continue
        merged.append(entry)
        if entry.get("pr") is not None:
            seen_prs.add(int(entry["pr"]))
        if entry.get("ticket"):
            open_pr_tickets.add(str(entry["ticket"]).upper())

    open_prs = state.get("open_prs") or []
    for pr in open_prs:
        if isinstance(pr, dict) and pr.get("ticket"):
            open_pr_tickets.add(str(pr["ticket"]).upper())

    for entry in lead_state.extract_open_pr_files(open_prs):
        pr_num = entry.get("pr")
        if pr_num is not None and int(pr_num) in seen_prs:
            continue
        merged.append(entry)
        if pr_num is not None:
            seen_prs.add(int(pr_num))
        if entry.get("ticket"):
            open_pr_tickets.add(str(entry["ticket"]).upper())

    return merged, open_pr_tickets


def _matrix_entry(
    ticket: dict,
    *,
    why: str,
    est_eur: float,
    models: dict[str, str],
) -> dict:
    """Build one GitHub Actions matrix entry for a dispatched ticket."""
    return {
        "id": str(ticket["id"]).upper(),
        "title": str(ticket.get("title") or ""),
        "why": why,
        "est_eur": round(float(est_eur), 2),
        "provider": models["provider"],
        "worker_model": models["worker_model"],
        "hunter_model": models["hunter_model"],
        "reviewer_model": models["reviewer_model"],
    }


def _dispatch_single_ticket(
    tid: str,
    *,
    tickets: list[dict],
    tickets_by_id: dict[str, dict],
    log: list[dict],
    today: str,
    cap_eur: float,
    open_pr_files: list[dict],
    open_pr_tickets: set[str],
    models: dict[str, str],
    dry_run: bool,
) -> dict:
    """Validate and dispatch a single explicitly targeted `--ticket-id`."""
    base = {
        "dry_run": dry_run,
        "provider": models["provider"],
        "models": models,
        "cap_eur": cap_eur,
    }
    if not _TICKET_ID_RE.match(tid):
        return {**base, "run": False, "reason": f"invalid_ticket_id: {tid}", "tickets": []}

    spent = lead_pick.spent_on(log, today)
    base["spent_eur"] = spent
    if cap_eur <= 0:
        return {**base, "run": False, "reason": "daily_cap_zero", "tickets": []}
    if spent >= cap_eur:
        return {**base, "run": False, "reason": "daily_cap_reached", "tickets": []}

    ticket = tickets_by_id.get(tid)
    if ticket is None:
        return {**base, "run": False, "reason": f"ticket_not_found: {tid}", "tickets": []}

    state_name = str(ticket.get("state") or "")
    if state_name in lead_pick.CLOSED:
        return {**base, "run": False, "reason": f"ticket_closed: {state_name}", "tickets": []}

    labels = {str(lbl).lower() for lbl in ticket.get("labels") or []}
    barred = [name for name in (*lead_pick.NEVER_LABELS, "not-ready") if name in labels]
    if barred:
        return {**base, "run": False, "reason": f"ticket_barred: {barred[0]}", "tickets": []}
    if "autopilot" not in labels:
        return {**base, "run": False, "reason": "ticket_not_autopilot", "tickets": []}
    if ticket.get("blocked"):
        return {**base, "run": False, "reason": "ticket_blocked", "tickets": []}
    if tid in open_pr_tickets:
        return {**base, "run": False, "reason": "open_pr_exists", "tickets": []}

    # Check open-PR and under-way file collisions using lead_pick.likely_files.
    claimed: dict[str, str] = {}
    for other in tickets:
        other_id = str(other.get("id") or "").upper()
        if other_id == tid:
            continue
        if other.get("state") in lead_pick.UNDER_WAY and lead_pick.being_worked(other) is not False:
            for path in lead_pick.likely_files(other):
                claimed.setdefault(path, other_id)
    for pr_entry in open_pr_files:
        pr_num = pr_entry.get("pr")
        pr_ticket = pr_entry.get("ticket")
        holder = (
            f"PR #{pr_num} ({pr_ticket})"
            if pr_num and pr_ticket
            else (f"PR #{pr_num}" if pr_num else (pr_ticket or "an open PR"))
        )
        for path in lead_pick.likely_files({"files": pr_entry.get("files") or []}):
            claimed.setdefault(path, holder)

    shared = [path for path in lead_pick.likely_files(ticket) if path in claimed]
    if shared:
        holder = claimed[shared[0]]
        return {
            **base,
            "run": False,
            "reason": f"collides_with_open_pr: {holder} ({shared[0]})",
            "tickets": [],
        }

    # Check locked area collisions with under-way tickets.
    area = ticket.get("area")
    if area in lead_pick.LOCKED_AREAS:
        for other in tickets:
            other_id = str(other.get("id") or "").upper()
            if other_id != tid and other.get("area") == area and lead_pick.holds_area(other):
                return {
                    **base,
                    "run": False,
                    "reason": f"locked_area_busy: {area} ({other_id})",
                    "tickets": [],
                }

    est = ticket.get("est_eur", 0.0)
    if est is None:
        return {**base, "run": False, "reason": "spend_unknown", "tickets": []}
    if float(est) > (cap_eur - spent) + 1e-9:
        return {**base, "run": False, "reason": "exceeds_daily_cap", "tickets": []}

    entry = _matrix_entry(
        ticket,
        why="explicit --ticket-id dispatch",
        est_eur=float(est),
        models=models,
    )
    return {
        **base,
        "run": True,
        "reason": "ready",
        "tickets": [entry],
    }


def dispatch(
    state: dict,
    *,
    config: dict,
    models_config: dict | None = None,
    ticket_id: str | None = None,
    max_workers: int = DEFAULT_MAX_WORKERS,
    provider: str = DEFAULT_PROVIDER,
    tier_override: str | None = None,
    dry_run: bool = False,
) -> dict:
    """Pure deterministic dispatch decision: 0 LLM tokens, 0 I/O."""
    models = resolve_factory_models(
        provider=provider,
        models_config=models_config,
        tier_override=tier_override,
    )

    # 1. Pause switch (`AGENTS PAUSED` in Linear or explicit `paused: true` in state).
    if state.get("paused") is True or lead_state.paused(state.get("pause_issues") or []):
        return {
            "run": False,
            "reason": "paused",
            "tickets": [],
            "dry_run": dry_run,
            "provider": models["provider"],
            "models": models,
        }

    # 2. Concurrency cap: never exceed config["workers"] or requested max_workers.
    config_workers = int(config.get("workers", DEFAULT_MAX_WORKERS))
    effective_workers = min(max(0, int(max_workers)), max(0, config_workers))
    if effective_workers <= 0:
        return {
            "run": False,
            "reason": "max_workers_zero",
            "tickets": [],
            "dry_run": dry_run,
            "provider": models["provider"],
            "models": models,
        }

    now = state.get("now") or datetime.datetime.now(datetime.timezone.utc).isoformat()
    today = state.get("today") or str(now)[:10]
    cap_eur = float(config.get("daily_cap_eur", 0.0))
    log = list(state.get("log") or [])
    tickets = list(state.get("tickets") or [])
    tickets_by_id = {str(t["id"]).upper(): t for t in tickets if t.get("id")}
    open_pr_files, open_pr_tickets = _merge_open_pr_files(state)

    # 3a. Explicit single-ticket dispatch (`workflow_dispatch` / `repository_dispatch`).
    if ticket_id:
        return _dispatch_single_ticket(
            ticket_id.strip().upper(),
            tickets=tickets,
            tickets_by_id=tickets_by_id,
            log=log,
            today=today,
            cap_eur=cap_eur,
            open_pr_files=open_pr_files,
            open_pr_tickets=open_pr_tickets,
            models=models,
            dry_run=dry_run,
        )

    # 3b. Queue dispatch via `scripts/lead_pick.py`.
    # Keep under-way tickets so `lead_pick.pick` tracks locked areas and claimed files,
    # while restricting Todo candidates to `autopilot` tickets without an open PR.
    eligible_tickets: list[dict] = []
    pre_skipped: list[dict] = []
    for ticket in tickets:
        tid = str(ticket.get("id") or "").upper()
        if ticket.get("state") != "Todo":
            eligible_tickets.append(ticket)
            continue
        labels = {str(lbl).lower() for lbl in ticket.get("labels") or []}
        if "not-ready" in labels:
            pre_skipped.append({"id": tid, "why": "labelled not-ready"})
            continue
        if tid in open_pr_tickets:
            pre_skipped.append({"id": tid, "why": "already has an open PR"})
            continue
        if "autopilot" not in labels and not (labels & set(lead_pick.NEVER_LABELS)):
            pre_skipped.append({"id": tid, "why": "missing 'autopilot' label"})
            continue
        eligible_tickets.append(ticket)

    pick_result = lead_pick.pick(
        eligible_tickets,
        log,
        today,
        cap_eur,
        decisions_waiting=int(state.get("decisions_waiting", 0)),
        red=state.get("red") or (),
        max_decisions=int(config.get("max_decisions_waiting", 10)),
        queue_min=int(config.get("queue_min", 5)),
        fixes_only=config.get("fixes_only"),
        now=now,
        reread_cost=state.get("reread_cost"),
        run_started=state.get("run_started"),
        open_pr_files=open_pr_files,
    )

    picked = pick_result.get("picked") or []
    selected = picked[:effective_workers]
    matrix = [
        _matrix_entry(
            tickets_by_id.get(str(item["id"]).upper(), {"id": item["id"]}),
            why=item["why"],
            est_eur=item.get("est_eur", 0.0),
            models=models,
        )
        for item in selected
    ]

    if not matrix:
        stop = pick_result.get("stop")
        reason = "daily_cap_reached" if stop else "no_ready_tickets"
        return {
            "run": False,
            "reason": reason,
            "stop": stop,
            "tickets": [],
            "skipped": pre_skipped + list(pick_result.get("skipped") or []),
            "spent_eur": pick_result.get("spent_eur", 0.0),
            "cap_eur": cap_eur,
            "dry_run": dry_run,
            "provider": models["provider"],
            "models": models,
        }

    return {
        "run": True,
        "reason": "ready",
        "tickets": matrix,
        "skipped": pre_skipped + list(pick_result.get("skipped") or []),
        "spent_eur": pick_result.get("spent_eur", 0.0),
        "cap_eur": cap_eur,
        "max_workers": effective_workers,
        "dry_run": dry_run,
        "provider": models["provider"],
        "models": models,
    }


def write_github_output(output_path: Path, payload: dict) -> None:
    """Write `run`, `reason`, `count`, and `tickets` outputs to `$GITHUB_OUTPUT`."""
    run_val = "true" if payload.get("run") else "false"
    reason_val = " ".join(str(payload.get("reason") or "").splitlines()).strip()
    tickets_json = json.dumps(payload.get("tickets") or [], separators=(",", ":"))
    count_val = str(len(payload.get("tickets") or []))
    with output_path.open("a", encoding="utf-8") as fh:
        fh.write(f"run={run_val}\n")
        fh.write(f"reason={reason_val}\n")
        fh.write(f"count={count_val}\n")
        fh.write(f"tickets={tickets_json}\n")


# --- Live Linear & GitHub I/O wrappers (bypassed when `--state-json` is used) ---------------

_ACTIVE_ISSUES_QUERY = (
    "query($team: ID!, $after: String) { issues(first: 100, after: $after, filter: {"
    ' team: {id: {eq: $team}}, state: {type: {in: ["unstarted", "started"]}}}) {'
    " pageInfo { hasNextPage endCursor }"
    " nodes { identifier title priority createdAt"
    " state { name type }"
    " labels { nodes { name } }"
    " inverseRelations { nodes { type issue { state { type } } } }"
    " } } }"
)

_SINGLE_ISSUE_QUERY = (
    "query($id: String!) { issue(id: $id) {"
    " identifier title priority createdAt"
    " state { name type }"
    " labels { nodes { name } }"
    " inverseRelations { nodes { type issue { state { type } } } }"
    " } }"
)


def _node_to_ticket(node: dict, open_pr_tickets: set[str]) -> dict:
    """Convert a Linear GraphQL issue node into a `lead_pick.py` ticket dict."""
    tid = str(node["identifier"]).upper()
    labels = [lbl["name"] for lbl in ((node.get("labels") or {}).get("nodes") or [])]
    lower_labels = {lbl.lower() for lbl in labels}
    state_name = (node.get("state") or {}).get("name") or ""

    blocked = False
    for rel in (node.get("inverseRelations") or {}).get("nodes") or []:
        if (rel.get("type") or "").lower() == "blocks":
            blocker_type = ((rel.get("issue") or {}).get("state") or {}).get("type") or ""
            if blocker_type not in ("completed", "canceled"):
                blocked = True
                break

    rereads = bool(lower_labels & _REREAD_LABELS)
    return {
        "id": tid,
        "title": node.get("title") or "",
        "state": state_name,
        "labels": labels,
        "blocked": blocked,
        "milestone_rank": 0 if lead_pick.LAUNCH_BLOCKER in lower_labels else 1,
        "visitor_bug": "bug" in lower_labels,
        "priority": node.get("priority") or 0,
        "created": (node.get("createdAt") or "")[:10],
        "est_eur": None if rereads else 0.0,
        "rereads": rereads,
        "may_add_decision": "autopilot" not in lower_labels,
        "open_pr": tid in open_pr_tickets,
        "worker": False,
    }


def _fetch_linear_tickets(
    key: str, *, ticket_id: str | None, open_pr_tickets: set[str]
) -> list[dict]:
    """Fetch active Todo/started issues (and explicitly targeted issue if needed) from Linear."""
    tickets: list[dict] = []
    seen: set[str] = set()
    after = None
    while True:
        data = lead_wake._linear(key, _ACTIVE_ISSUES_QUERY, team=lead_wake.TEAM_ID, after=after)[
            "issues"
        ]
        for node in data["nodes"]:
            t = _node_to_ticket(node, open_pr_tickets)
            tickets.append(t)
            seen.add(t["id"])
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]

    if ticket_id:
        tid = ticket_id.strip().upper()
        if _TICKET_ID_RE.match(tid) and tid not in seen:
            try:
                data = lead_wake._linear(key, _SINGLE_ISSUE_QUERY, id=tid)
                node = data.get("issue")
            except RuntimeError as exc:
                if "entity not found" in str(exc).lower():
                    node = None
                else:
                    raise
            if node:
                tickets.append(_node_to_ticket(node, open_pr_tickets))
    return tickets


def gather_live_state(*, repo: str, ticket_id: str | None = None) -> dict:
    """Gather live pause status, log comments, open PRs, and Linear tickets."""
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        raise RuntimeError("LINEAR_API_KEY is not set")

    # Fast-path pause check: 1 GraphQL call, 0 GitHub calls when paused.
    pause_issues = Linear(key).open_issues(PAUSE_TITLE)
    if lead_state.paused(pause_issues):
        return {"pause_issues": pause_issues}

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    raw_log = lead_wake.read_log(key)
    log = [
        {
            "date": (entry.get("updatedAt") or entry.get("createdAt") or "")[:10],
            "body": entry.get("body") or "",
            "updatedAt": entry.get("updatedAt"),
            "createdAt": entry.get("createdAt"),
        }
        for entry in raw_log
    ]
    open_prs = lead_state.fetch_open_prs(repo)
    open_pr_tickets = {str(pr["ticket"]).upper() for pr in open_prs if pr.get("ticket")}
    tickets = _fetch_linear_tickets(key, ticket_id=ticket_id, open_pr_tickets=open_pr_tickets)
    return {
        "now": now,
        "today": now[:10],
        "pause_issues": pause_issues,
        "log": log,
        "open_prs": open_prs,
        "tickets": tickets,
        "decisions_waiting": 0,
        "red": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--ticket-id",
        default=None,
        help="Optional explicit Linear ticket ID (e.g. HIR-1234) for targeted dispatch",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=DEFAULT_MAX_WORKERS,
        help=f"Maximum parallel workers for this run (capped by config/lead_agent.json; default {DEFAULT_MAX_WORKERS})",
    )
    parser.add_argument(
        "--provider",
        default=DEFAULT_PROVIDER,
        help=f"Model provider key from config/models.json (default {DEFAULT_PROVIDER})",
    )
    parser.add_argument(
        "--tier-override",
        default=None,
        help="Optional tier override from config/models.json (e.g. fast) applied to worker, bug-hunter, and reviewer",
    )
    parser.add_argument(
        "--state-json",
        type=Path,
        default=None,
        help="Read state from a JSON file instead of querying Linear and GitHub",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to lead_agent.json (default: config/lead_agent.json)",
    )
    parser.add_argument(
        "--models-config",
        type=Path,
        default=None,
        help="Path to models.json (default: config/models.json)",
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help=f"GitHub repository in owner/repo format (default {DEFAULT_REPO})",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Optional path to $GITHUB_OUTPUT file for writing step outputs",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan dispatch and emit JSON without triggering worker execution",
    )
    args = parser.parse_args(argv)

    try:
        config = load_lead_config(args.config)
        models_cfg = model_config.load_config(args.models_config)
        if args.state_json is not None:
            state = json.loads(args.state_json.read_text(encoding="utf-8"))
        else:
            state = gather_live_state(repo=args.repo, ticket_id=args.ticket_id)
        payload = dispatch(
            state,
            config=config,
            models_config=models_cfg,
            ticket_id=args.ticket_id,
            max_workers=args.max_workers,
            provider=args.provider,
            tier_override=args.tier_override,
            dry_run=args.dry_run,
        )
    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"run": False, "error": str(exc), "tickets": []}, indent=2))
        return 1

    if args.github_output is not None:
        write_github_output(args.github_output, payload)

    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
