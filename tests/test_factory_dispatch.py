"""Unit tests for scripts/factory_dispatch.py and .github/workflows/agent-factory.yml (HIR-1267)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "scripts"))
    spec.loader.exec_module(mod)
    return mod


factory_dispatch = _load("factory_dispatch")
model_config = _load("model_config")


def _base_config(**overrides) -> dict:
    cfg = {
        "daily_cap_eur": 10.0,
        "max_decisions_waiting": 10,
        "queue_min": 5,
        "workers": 6,
        "fixes_only": None,
    }
    cfg.update(overrides)
    return cfg


def _ticket(
    tid: str,
    *,
    state: str = "Todo",
    labels: list[str] | None = None,
    files: list[str] | None = None,
    area: str = "general",
    est_eur: float = 0.0,
    priority: int = 2,
    created: str = "2026-12-20",
    blocked: bool = False,
    title: str = "Sample ticket",
    worker: bool | None = False,
    open_pr: bool | None = False,
) -> dict:
    return {
        "id": tid,
        "title": title,
        "state": state,
        "labels": ["autopilot"] if labels is None else labels,
        "blocked": blocked,
        "milestone_rank": 1,
        "visitor_bug": False,
        "priority": priority,
        "created": created,
        "area": area,
        "est_eur": est_eur,
        "may_add_decision": False,
        "rereads": False,
        "repair": False,
        "files": files or [],
        "worker": worker,
        "open_pr": open_pr,
    }


def _base_state(**overrides) -> dict:
    state = {
        "today": "2026-12-21",
        "now": "2026-12-21T12:00:00Z",
        "pause_issues": [],
        "log": [],
        "open_prs": [],
        "open_pr_files": [],
        "tickets": [],
        "decisions_waiting": 0,
        "red": [],
    }
    state.update(overrides)
    return state


# --- Pause gate -----------------------------------------------------------------------------


def test_dispatch_stops_immediately_when_agents_paused_issue_open():
    state = _base_state(
        pause_issues=[{"title": "AGENTS PAUSED", "state": {"type": "unstarted"}}],
        tickets=[_ticket("HIR-2001")],
    )
    out = factory_dispatch.dispatch(state, config=_base_config(), provider="gemini")
    assert out["run"] is False
    assert out["reason"] == "paused"
    assert out["tickets"] == []


def test_dispatch_stops_when_paused_flag_set_even_with_explicit_ticket_id():
    state = _base_state(paused=True, tickets=[_ticket("HIR-2001")])
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        ticket_id="HIR-2001",
        provider="gemini",
    )
    assert out["run"] is False
    assert out["reason"] == "paused"
    assert out["tickets"] == []


# --- Empty queue & daily cap ----------------------------------------------------------------


def test_dispatch_empty_queue_returns_run_false():
    out = factory_dispatch.dispatch(_base_state(), config=_base_config(), provider="gemini")
    assert out["run"] is False
    assert out["reason"] == "no_ready_tickets"
    assert out["tickets"] == []


def test_dispatch_skips_non_autopilot_and_attended_tickets():
    # HIR-1309: unlabeled Todo runs hands-off; `manual` and `not-ready` are skipped.
    state = _base_state(
        tickets=[
            _ticket("HIR-2001", labels=["Bug"]),
            _ticket("HIR-2002", labels=["manual"]),
            _ticket("HIR-2003", labels=["not-ready"]),
        ]
    )
    out = factory_dispatch.dispatch(state, config=_base_config(), provider="gemini")
    assert out["run"] is True
    assert out["reason"] == "ready"
    assert [t["id"] for t in out["tickets"]] == ["HIR-2001"]


def test_dispatch_respects_daily_cap_eur():
    state = _base_state(
        tickets=[_ticket("HIR-2001", est_eur=0.0)],
        log=[
            {
                "date": "2026-12-21",
                "updatedAt": "2026-12-21T10:00:00Z",
                "body": "- HIR-1999 | picked: ready | result: merged | spend: €10.00",
            }
        ],
    )
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(daily_cap_eur=10.0),
        provider="gemini",
    )
    assert out["run"] is False
    assert out["reason"] == "daily_cap_reached"
    assert out["tickets"] == []


# --- Non-overlapping selection & max_workers cap --------------------------------------------


def test_dispatch_selects_non_overlapping_tickets_up_to_max_workers():
    state = _base_state(
        open_prs=[
            {
                "number": 900,
                "ticket": "HIR-1900",
                "files": ["app/blocked_by_pr.py"],
            }
        ],
        tickets=[
            _ticket("HIR-2001", files=["app/a.py"], priority=1),
            # Collides with HIR-2001 on app/a.py -> must be skipped
            _ticket("HIR-2002", files=["app/a.py", "app/b.py"], priority=1),
            # Collides with open PR #900 -> must be skipped
            _ticket("HIR-2003", files=["app/blocked_by_pr.py"], priority=1),
            _ticket("HIR-2004", files=["app/c.py"], priority=2),
            _ticket("HIR-2005", files=["app/d.py"], priority=2),
            _ticket("HIR-2006", files=["app/e.py"], priority=3),
        ],
    )
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(workers=6),
        max_workers=3,
        provider="gemini",
    )
    assert out["run"] is True
    assert out["reason"] == "ready"
    ids = [t["id"] for t in out["tickets"]]
    assert ids == ["HIR-2001", "HIR-2004", "HIR-2005"]
    assert len(ids) == 3


def test_dispatch_caps_max_workers_by_config_workers():
    state = _base_state(
        tickets=[
            _ticket("HIR-2001", files=["app/a.py"]),
            _ticket("HIR-2002", files=["app/b.py"]),
            _ticket("HIR-2003", files=["app/c.py"]),
        ]
    )
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(workers=2),
        max_workers=5,
        provider="gemini",
    )
    assert out["run"] is True
    assert [t["id"] for t in out["tickets"]] == ["HIR-2001", "HIR-2002"]


def test_dispatch_skips_todo_ticket_that_already_has_open_pr():
    state = _base_state(
        open_prs=[{"number": 901, "ticket": "HIR-2001", "files": ["app/x.py"]}],
        tickets=[
            _ticket("HIR-2001", files=["app/x.py"]),
            _ticket("HIR-2002", files=["app/y.py"]),
        ],
    )
    out = factory_dispatch.dispatch(state, config=_base_config(), provider="gemini")
    assert out["run"] is True
    assert [t["id"] for t in out["tickets"]] == ["HIR-2002"]


# --- Explicit --ticket-id targeting ---------------------------------------------------------


def test_dispatch_explicit_ticket_id_succeeds_for_clean_autopilot_ticket():
    state = _base_state(
        tickets=[
            _ticket("HIR-2010", title="Fix sidebar layout", files=["web/src/Sidebar.jsx"]),
            _ticket("HIR-2011", title="Other ticket", files=["app/other.py"]),
        ]
    )
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        ticket_id="hir-2010",
        provider="gemini",
    )
    assert out["run"] is True
    assert out["reason"] == "ready"
    assert len(out["tickets"]) == 1
    assert out["tickets"][0]["id"] == "HIR-2010"
    assert out["tickets"][0]["title"] == "Fix sidebar layout"


def test_dispatch_explicit_ticket_id_rejects_non_autopilot():
    # HIR-1309: unlabeled Todo runs hands-off; `manual` is barred instead of missing `autopilot`.
    state = _base_state(
        tickets=[
            _ticket("HIR-2010", labels=["Bug"]),
            _ticket("HIR-2011", labels=["manual"]),
        ]
    )
    ok = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        ticket_id="HIR-2010",
        provider="gemini",
    )
    assert ok["run"] is True
    assert [t["id"] for t in ok["tickets"]] == ["HIR-2010"]

    barred = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        ticket_id="HIR-2011",
        provider="gemini",
    )
    assert barred["run"] is False
    assert barred["reason"] == "ticket_barred: manual"
    assert barred["tickets"] == []


def test_dispatch_explicit_ticket_id_rejects_open_pr_collision():
    state = _base_state(
        open_prs=[{"number": 910, "ticket": "HIR-1950", "files": ["app/api.py"]}],
        tickets=[_ticket("HIR-2010", files=["app/api.py"])],
    )
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        ticket_id="HIR-2010",
        provider="gemini",
    )
    assert out["run"] is False
    assert out["reason"].startswith("collides_with_open_pr:")
    assert out["tickets"] == []


def test_dispatch_explicit_ticket_id_rejects_existing_open_pr_for_same_ticket():
    state = _base_state(
        open_prs=[{"number": 911, "ticket": "HIR-2010", "files": ["app/api.py"]}],
        tickets=[_ticket("HIR-2010", files=["app/api.py"])],
    )
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        ticket_id="HIR-2010",
        provider="gemini",
    )
    assert out["run"] is False
    assert out["reason"] == "open_pr_exists"
    assert out["tickets"] == []


def test_dispatch_explicit_ticket_id_rejects_invalid_format():
    out = factory_dispatch.dispatch(
        _base_state(),
        config=_base_config(),
        ticket_id="not-a-ticket",
        provider="gemini",
    )
    assert out["run"] is False
    assert out["reason"].startswith("invalid_ticket_id:")


# --- Gemini model resolution ----------------------------------------------------------------


def test_dispatch_resolves_gemini_models_from_models_json():
    models_cfg = model_config.load_config()
    expected_worker = model_config.resolve_role("worker", provider="gemini", config=models_cfg)[
        "primary"
    ]["model"]
    expected_hunter = model_config.resolve_role("bug-hunter", provider="gemini", config=models_cfg)[
        "primary"
    ]["model"]
    expected_reviewer = model_config.resolve_role("reviewer", provider="gemini", config=models_cfg)[
        "primary"
    ]["model"]

    state = _base_state(tickets=[_ticket("HIR-2020")])
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        models_config=models_cfg,
        provider="gemini",
    )
    assert out["run"] is True
    assert out["provider"] == "gemini"
    entry = out["tickets"][0]
    assert entry["worker_model"] == expected_worker
    assert entry["hunter_model"] == expected_hunter
    assert entry["reviewer_model"] == expected_reviewer
    assert entry["provider"] == "gemini"


def test_dispatch_tier_override_fast_resolves_all_three_roles_to_fast_tier():
    models_cfg = model_config.load_config()
    expected_fast = models_cfg["providers"]["gemini"]["fast"][0]["model"]
    assert expected_fast == "gemini-3.8-flash"

    state = _base_state(tickets=[_ticket("HIR-2021")])
    out = factory_dispatch.dispatch(
        state,
        config=_base_config(),
        models_config=models_cfg,
        provider="gemini",
        tier_override="fast",
    )
    assert out["run"] is True
    assert out["models"] == {
        "provider": "gemini",
        "worker_model": expected_fast,
        "hunter_model": expected_fast,
        "reviewer_model": expected_fast,
    }
    entry = out["tickets"][0]
    assert entry["worker_model"] == expected_fast
    assert entry["hunter_model"] == expected_fast
    assert entry["reviewer_model"] == expected_fast


def test_cli_tier_override_fast_resolves_all_roles_and_rejects_unknown_tier(tmp_path, capsys):
    state_file = tmp_path / "state.json"
    gh_out = tmp_path / "github_output.txt"
    state_file.write_text(
        json.dumps(_base_state(tickets=[_ticket("HIR-2022", title="Emergency flash test")])),
        encoding="utf-8",
    )
    expected_fast = model_config.load_config()["providers"]["gemini"]["fast"][0]["model"]

    rc = factory_dispatch.main(
        [
            "--state-json",
            str(state_file),
            "--provider",
            "gemini",
            "--tier-override",
            "fast",
            "--github-output",
            str(gh_out),
            "--dry-run",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["run"] is True
    entry = payload["tickets"][0]
    assert entry["worker_model"] == expected_fast
    assert entry["hunter_model"] == expected_fast
    assert entry["reviewer_model"] == expected_fast

    rc_bad = factory_dispatch.main(
        [
            "--state-json",
            str(state_file),
            "--provider",
            "gemini",
            "--tier-override",
            "nonexistent-tier",
            "--dry-run",
        ]
    )
    assert rc_bad == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["run"] is False
    assert "nonexistent-tier" in bad_payload["error"]


# --- CLI & --github-output formatting -------------------------------------------------------


def test_cli_writes_github_output_and_json_stdout(tmp_path, capsys):
    state_file = tmp_path / "state.json"
    gh_out = tmp_path / "github_output.txt"
    state_file.write_text(
        json.dumps(_base_state(tickets=[_ticket("HIR-2030", title="CLI test")])),
        encoding="utf-8",
    )

    rc = factory_dispatch.main(
        [
            "--state-json",
            str(state_file),
            "--provider",
            "gemini",
            "--max-workers",
            "2",
            "--github-output",
            str(gh_out),
            "--dry-run",
        ]
    )
    assert rc == 0
    stdout_payload = json.loads(capsys.readouterr().out)
    assert stdout_payload["run"] is True
    assert stdout_payload["dry_run"] is True
    assert len(stdout_payload["tickets"]) == 1

    lines = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines())
    assert lines["run"] == "true"
    assert lines["reason"] == "ready"
    assert lines["count"] == "1"
    parsed_tickets = json.loads(lines["tickets"])
    assert len(parsed_tickets) == 1
    assert parsed_tickets[0]["id"] == "HIR-2030"
    assert parsed_tickets[0]["worker_model"]


def test_cli_paused_writes_run_false_to_github_output(tmp_path, capsys):
    state_file = tmp_path / "state.json"
    gh_out = tmp_path / "github_output.txt"
    state_file.write_text(
        json.dumps(
            _base_state(
                pause_issues=[{"title": "AGENTS PAUSED", "state": {"type": "unstarted"}}],
                tickets=[_ticket("HIR-2031")],
            )
        ),
        encoding="utf-8",
    )
    rc = factory_dispatch.main(
        [
            "--state-json",
            str(state_file),
            "--provider",
            "gemini",
            "--github-output",
            str(gh_out),
        ]
    )
    assert rc == 0
    stdout_payload = json.loads(capsys.readouterr().out)
    assert stdout_payload["run"] is False
    assert stdout_payload["reason"] == "paused"

    lines = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines())
    assert lines["run"] == "false"
    assert lines["reason"] == "paused"
    assert lines["count"] == "0"
    assert json.loads(lines["tickets"]) == []


# --- .github/workflows/agent-factory.yml structure & safety ---------------------------------


def test_agent_factory_workflow_yaml_and_required_fields():
    wf_path = ROOT / ".github" / "workflows" / "agent-factory.yml"
    assert wf_path.is_file()
    raw = wf_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)

    # PyYAML parses bare `on:` as boolean True in YAML 1.1
    triggers = data.get("on") or data.get(True)
    assert isinstance(triggers, dict)
    assert "schedule" not in triggers
    assert set(triggers["repository_dispatch"]["types"]) == {
        "sentry-alert",
        "site-watch-failure",
    }
    wd_inputs = triggers["workflow_dispatch"]["inputs"]
    assert "ticket_id" in wd_inputs
    assert wd_inputs["max_workers"]["default"] == "1"
    assert wd_inputs["dry_run"]["default"] is True

    assert data["concurrency"]["group"] == "agent-factory"
    assert data["concurrency"]["cancel-in-progress"] is False

    jobs = data["jobs"]
    plan = jobs["plan"]
    assert plan["timeout-minutes"] == 5
    assert plan["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
        "issues": "read",
        "checks": "read",
    }
    assert "run" in plan["outputs"]
    assert "tickets" in plan["outputs"]
    assert "scripts/factory_dispatch.py" in raw
    assert "--tier-override fast" in raw

    work = jobs["work"]
    assert work["needs"] == "plan"
    assert work["timeout-minutes"] <= 15
    assert work["strategy"]["fail-fast"] is False
    assert "fromJson(needs.plan.outputs.tickets)" in str(work["strategy"]["matrix"]["ticket"])
    assert "needs.plan.outputs.run == 'true'" in work["if"]
    assert "dry_run != true" in work["if"]

    # Verify headless Gemini CLI worker, bug-hunter, and reviewer steps and safety rails.
    assert work.get("env", {}).get("GEMINI_CLI_TRUST_WORKSPACE") == "true"
    assert "@google/gemini-cli" in raw
    assert "matrix.ticket.worker_model" in raw
    assert "matrix.ticket.hunter_model" in raw
    assert "matrix.ticket.reviewer_model" in raw
    assert "AGENT_SESSION" in raw
    assert "HR_AGENT" in raw
    assert "scripts/guardrail_lint.py" in raw
    assert "gh pr merge" not in raw


# --- Live-mode --ticket-id resilience -------------------------------------------------------


def test_live_mode_malformed_ticket_id_skips_single_query_and_writes_github_output(
    tmp_path, monkeypatch, capsys
):
    gh_out = tmp_path / "github_output.txt"
    queries_called: list[str] = []

    class FakeLinear:
        def __init__(self, key):
            self.key = key

        def open_issues(self, title):
            return []

    def fake_linear(key, query, **variables):
        queries_called.append(query)
        if query == factory_dispatch._ACTIVE_ISSUES_QUERY:
            return {"issues": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}
        raise AssertionError("Malformed ticket ID must not invoke _SINGLE_ISSUE_QUERY")

    monkeypatch.setenv("LINEAR_API_KEY", "test-key")
    monkeypatch.setattr(factory_dispatch, "Linear", FakeLinear)
    monkeypatch.setattr(factory_dispatch.lead_wake, "read_log", lambda key: [])
    monkeypatch.setattr(factory_dispatch.lead_state, "fetch_open_prs", lambda repo: [])
    monkeypatch.setattr(factory_dispatch.lead_wake, "_linear", fake_linear)

    rc = factory_dispatch.main(
        [
            "--ticket-id",
            "not-a-ticket",
            "--provider",
            "gemini",
            "--github-output",
            str(gh_out),
        ]
    )
    assert rc == 0
    assert factory_dispatch._SINGLE_ISSUE_QUERY not in queries_called
    payload = json.loads(capsys.readouterr().out)
    assert payload["run"] is False
    assert payload["reason"] == "invalid_ticket_id: NOT-A-TICKET"
    lines = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines())
    assert lines["run"] == "false"
    assert lines["reason"] == "invalid_ticket_id: NOT-A-TICKET"
    assert json.loads(lines["tickets"]) == []


def test_live_mode_nonexistent_ticket_id_handles_entity_not_found_cleanly(
    tmp_path, monkeypatch, capsys
):
    gh_out = tmp_path / "github_output.txt"

    class FakeLinear:
        def __init__(self, key):
            self.key = key

        def open_issues(self, title):
            return []

    def fake_linear(key, query, **variables):
        if query == factory_dispatch._ACTIVE_ISSUES_QUERY:
            return {"issues": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}
        if query == factory_dispatch._SINGLE_ISSUE_QUERY:
            raise RuntimeError("Linear: [{'message': 'Entity not found: Issue'}]")
        raise AssertionError(f"Unexpected query: {query}")

    monkeypatch.setenv("LINEAR_API_KEY", "test-key")
    monkeypatch.setattr(factory_dispatch, "Linear", FakeLinear)
    monkeypatch.setattr(factory_dispatch.lead_wake, "read_log", lambda key: [])
    monkeypatch.setattr(factory_dispatch.lead_state, "fetch_open_prs", lambda repo: [])
    monkeypatch.setattr(factory_dispatch.lead_wake, "_linear", fake_linear)

    rc = factory_dispatch.main(
        [
            "--ticket-id",
            "HIR-999999",
            "--provider",
            "gemini",
            "--github-output",
            str(gh_out),
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["run"] is False
    assert payload["reason"] == "ticket_not_found: HIR-999999"
    lines = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines())
    assert lines["run"] == "false"
    assert lines["reason"] == "ticket_not_found: HIR-999999"
    assert json.loads(lines["tickets"]) == []
