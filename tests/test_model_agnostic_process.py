"""Tests for the model-agnostic agent process, decision index, and unified control plane (HIR-1250)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "scripts"))
    spec.loader.exec_module(mod)
    return mod


model_config = _load("model_config")
decision_index = _load("decision_index")
lead_state = _load("lead_state")
lead_pick = _load("lead_pick")
rules_gate = _load("rules_gate")
paperwork_check = _load("paperwork_check")


# --- config/models.json & scripts/model_config.py -----------------------------------------


def test_default_provider_is_gemini():
    cfg = model_config.load_config()
    assert cfg["default_provider"] == "gemini"
    res = model_config.resolve_role("worker", config=cfg)
    assert res["provider"] == "gemini"


@pytest.mark.parametrize("provider", ["claude", "gemini", "openai"])
def test_every_role_resolves_for_each_provider(provider):
    cfg = model_config.load_config()
    for role in cfg["roles"]:
        res = model_config.resolve_role(role, provider=provider, config=cfg)
        assert res["role"] == role
        assert res["provider"] == provider
        assert res["primary"]["model"]
        assert len(res["ladder"]) >= 1


def test_reserved_human_model_is_rejected():
    cfg = {
        "default_provider": "claude",
        "reserved_for_human": ["fable"],
        "roles": {"reviewer": "strong"},
        "providers": {"claude": {"strong": [{"model": "Fable", "effort": "xhigh"}]}},
    }
    with pytest.raises(ValueError, match="reserved"):
        model_config.resolve_role("reviewer", config=cfg)


def test_unknown_role_or_provider_raises():
    cfg = model_config.load_config()
    with pytest.raises(ValueError, match="unknown role"):
        model_config.resolve_role("nonexistent", config=cfg)
    with pytest.raises(ValueError, match="unknown provider"):
        model_config.resolve_role("worker", provider="nonexistent", config=cfg)


# --- scripts/decision_index.py ------------------------------------------------------------


def test_decision_index_loads_folder_and_legacy_log():
    entries = decision_index.load_entries()
    sources = {e["source"] for e in entries}
    assert "DECISIONS.md" in sources
    assert any(s.startswith("decisions/") for s in sources)


def test_decision_index_search_ranks_ticket_and_heading_matches(tmp_path):
    ddir = tmp_path / "decisions"
    ddir.mkdir()
    (ddir / "2026-12-14-hir-498-germany-only-remote.md").write_text(
        "## 2026-12-14 — Germany-only remote jobs go under German cities (HIR-498)\n\n"
        "A remote job restricted to Germany is not Remote (EU).\n",
        encoding="utf-8",
    )
    (ddir / "2026-12-01-hir-100-other.md").write_text(
        "## 2026-12-01 — Unrelated topic (HIR-100)\n\nMentions remote once in passing.\n",
        encoding="utf-8",
    )
    entries = decision_index.load_entries(decisions_dir=ddir, legacy_log=tmp_path / "missing.md")
    hits = decision_index.search_entries(entries, "HIR-498 germany remote", limit=5)
    assert hits[0]["source"] == "decisions/2026-12-14-hir-498-germany-only-remote.md"
    assert hits[0]["score"] > hits[1]["score"]


def test_decision_index_empty_query_returns_empty():
    entries = decision_index.load_entries()
    assert decision_index.search_entries(entries, "the and of") == []


# --- scripts/lead_state.py ----------------------------------------------------------------


def test_check_can_start_stops_when_paused():
    cfg = json.loads((ROOT / "config" / "lead_agent.json").read_text())
    verdict = lead_state.check_can_start(
        pause_issues=[{"title": "AGENTS PAUSED", "state": {"type": "unstarted"}}],
        log_comments=[],
        now="2026-12-19T12:00:00Z",
        config=cfg,
    )
    assert verdict["go"] is False
    assert verdict["reason"] == "paused"


def test_check_can_start_stops_when_another_run_is_working():
    cfg = json.loads((ROOT / "config" / "lead_agent.json").read_text())
    verdict = lead_state.check_can_start(
        pause_issues=[],
        log_comments=[
            {
                "updatedAt": "2026-12-19T11:45:00Z",
                "body": "**Lead agent log, Saturday 2026-12-19, 12:45 run**\n\nStatus: working\n",
            }
        ],
        now="2026-12-19T12:00:00Z",
        config=cfg,
    )
    assert verdict["go"] is False
    assert verdict["reason"] == "already_working"


def test_check_can_start_ready_when_clear():
    cfg = json.loads((ROOT / "config" / "lead_agent.json").read_text())
    verdict = lead_state.check_can_start(
        pause_issues=[],
        log_comments=[
            {
                "updatedAt": "2026-12-19T10:00:00Z",
                "body": "**Lead agent log, Saturday 2026-12-19, 11:00 run**\n\nStatus: finished\n",
            }
        ],
        now="2026-12-19T12:00:00Z",
        config=cfg,
    )
    assert verdict["go"] is True
    assert verdict["reason"] == "ready"
    assert verdict["workers"] >= 1


def test_classify_open_prs_builds_open_pr_files_and_buckets():
    prs = [
        {
            "number": 945,
            "ticket": "HIR-1232",
            "labels": ["sent-back"],
            "mergeable_state": "dirty",
            "files": ["app/geo.py", "process/README.md"],
            "checks": {"failed": ["Python tests"], "pending": [], "total": 2, "all_green": False},
            "live": False,
            "sent_back_at": "2026-12-19T10:00:00Z",
            "last_commit_at": "2026-12-19T11:00:00Z",
            "repair_at": None,
            "label_refusals": 1,
            "label_refused_told": False,
            "failed_check_told": False,
        }
    ]
    out = lead_state.classify_open_prs(prs)
    assert out["open_pr_files"] == [
        {"pr": 945, "ticket": "HIR-1232", "files": ["app/geo.py", "process/README.md"]}
    ]
    assert len(out["collided"]) == 1 and out["collided"][0]["rules"] is True
    assert len(out["failing"]) == 1 and out["failing"][0]["checks"] == ["Python tests"]
    assert len(out["sent_back"]) == 1
    assert len(out["label_refused"]) == 1 and out["label_refused"][0]["refusals"] == 1


# --- scripts/lead_pick.py open_pr_files collision check -----------------------------------


def test_lead_pick_skips_ticket_overlapping_open_pr_files():
    state = {
        "today": "2026-12-19",
        "decisions_waiting": 0,
        "red": [],
        "log": [],
        "open_pr_files": [
            {"pr": 945, "ticket": "HIR-999", "files": ["app/geo.py", "tests/test_geo.py"]}
        ],
        "tickets": [
            {
                "id": "HIR-1201",
                "state": "Todo",
                "labels": ["autopilot", "feeds"],
                "blocked": False,
                "milestone_rank": 1,
                "visitor_bug": False,
                "priority": 2,
                "created": "2026-12-18",
                "area": "feeds",
                "est_eur": 0,
                "may_add_decision": False,
                "rereads": False,
                "repair": False,
                "files": ["app/geo.py"],
            },
            {
                "id": "HIR-1202",
                "state": "Todo",
                "labels": ["autopilot", "feeds"],
                "blocked": False,
                "milestone_rank": 1,
                "visitor_bug": False,
                "priority": 2,
                "created": "2026-12-18",
                "area": "feeds",
                "est_eur": 0,
                "may_add_decision": False,
                "rereads": False,
                "repair": False,
                "files": ["app/sources/lever.py"],
            },
        ],
    }
    res = lead_pick.pick(
        state["tickets"],
        state["log"],
        state["today"],
        10.0,
        decisions_waiting=0,
        red=[],
        open_pr_files=state["open_pr_files"],
    )
    assert [p["id"] for p in res["picked"]] == ["HIR-1202"]
    skipped = {s["id"]: s["why"] for s in res["skipped"]}
    assert "PR #945 (HIR-999)" in skipped["HIR-1201"]
    assert "app/geo.py" in skipped["HIR-1201"]


# --- rules_gate & paperwork_check & commit-msg hook ---------------------------------------


def test_rules_gate_watches_process_dir_and_models_config():
    assert rules_gate.is_rule_path("process/README.md") is True
    assert rules_gate.is_rule_path("process/scheduled/inbox-scan.md") is True
    assert rules_gate.is_rule_path("config/models.json") is True


def test_paperwork_check_catches_unnamed_agent_session():
    bad = paperwork_check.unnamed_commits(
        [
            {
                "sha": "abcdef1234567",
                "message": "HIR-1250 step 1\n\nAgent: unnamed-agent-session\n",
            },
            {
                "sha": "1234567890abc",
                "message": "HIR-1250 step 2\n\nAgent: unnamed-claude-session\n",
            },
            {"sha": "fedcba9876543", "message": "HIR-1250 step 3\n\nAgent: worker/HIR-1250\n"},
        ]
    )
    assert bad == ["abcdef1", "1234567"]


def test_commit_msg_hook_supports_generic_agent_session(tmp_path):
    def git(*args, env=None):
        full_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("CLAUDE", "CCR_", "HR_AGENT", "AGENT_SESSION"))
        }
        if env:
            full_env.update(env)
        return subprocess.run(
            ["git", *args], cwd=tmp_path, env=full_env, capture_output=True, text=True, check=True
        )

    git("init", "-q", "-b", "chandlershortlidge/hir-1250-test")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    git("config", "commit.gpgsign", "false")
    git("config", "core.hooksPath", str(ROOT / ".githooks"))
    (tmp_path / "TICKET").write_text("HIR-1250\n")
    (tmp_path / "AGENT").write_text("worker/HIR-1250\n")
    (tmp_path / "a.txt").write_text("hi\n")
    git("add", "a.txt")
    git("commit", "-m", "HIR-1250: named generic agent", env={"AGENT_SESSION": "1"})
    msg = git("log", "-1", "--pretty=%B").stdout
    assert "Agent: worker/HIR-1250" in msg


# --- process/scheduled pause switch & resolved contradictions -----------------------------


def test_every_scheduled_job_checks_agents_paused():
    jobs = sorted((ROOT / "process" / "scheduled").glob("*.md"))
    job_files = [p for p in jobs if p.name != "README.md"]
    assert len(job_files) >= 6
    for path in job_files:
        text = path.read_text(encoding="utf-8")
        assert "lead_state.py --pause-only" in text, path.name
        assert "AGENTS PAUSED" in text, path.name


def test_resolved_contradictions_stay_resolved():
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "## How the loop works (1-page overview)" in agents
    assert "One ticket per area still holds, so a batch is at most 13." not in agents

    work_issue = (ROOT / ".claude" / "skills" / "work-issue" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert (
        "First bring the branch up to date: `git fetch origin main && git merge origin/main`"
        not in work_issue
    )

    orchestrator = (ROOT / ".claude" / "skills" / "work-issue-orchestrator" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert 'A flagged metric (down more than 0.02) goes under "Needs you"' not in orchestrator
