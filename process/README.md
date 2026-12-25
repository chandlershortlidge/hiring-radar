# Hiring Radar — Model-Agnostic Agent Process

This directory is the harness- and provider-neutral specification of how agents work in
this repository. Any coding agent (Claude Code, Gemini/Antigravity, Codex, or a custom
CLI runner) follows the same loop, reads the same rules, and delegates all deterministic
decisions to the Python control plane under `scripts/`.

## How the loop works (1-page overview)

```
Linear (Todo / Launch blockers) + GitHub (open PRs / CI)
            │
            ▼
  1. Control plane (Python, zero LLM tokens)
     scripts/lead_state.py        → checks AGENTS PAUSED, lock, Linear + GitHub + open-PR files
     scripts/lead_pick.py         → enforces hard limits (caps, areas, actual open-PR file collisions)
     scripts/lead_round.py        → decides start / continue / quiet hours
            │
            ▼
  2. Execution (parallel isolated worktrees, tier: standard)
     worker (process/roles/worker.md)
       ├─ rule question?          → decider (tier: strong; runs scripts/decision_index.py search)
       ├─ hard tech / small call? → senior  (tier: strong; read-only)
       ├─ extractor/taxonomy?     → dev eval gate (scripts/run_eval.py + scripts/eval_table.py)
       └─ open PR + run scripts/paperwork_check.py locally
            │
            ▼
  3. Three-stage verification (fresh context per stage; automatic via auto-review.yml)
     a. CI + Paperwork + Rules gate (.github/workflows/ci.yml, rules-gate.yml from `main`)
     b. auto-review.yml (0-token check via scripts/auto_review_check.py) →
        bug-hunter (tier: strong) → adversarial defect hunt + bug-memory matching
     c. reviewer   (tier: strong) → checks ticket "Done when", eval gate, Chandler's list
                                    → PASS (`review-passed` + dispatches merge-reviewed.yml),
                                      SENT BACK (max 2; 2nd fix on `strong`),
                                      or NEEDS CHANDLER (hard stops / unapproved stops / failures)
            │
            ▼
  4. Merge, deploy, watch & safety net (GitHub Actions from `main`)
     merge-reviewed.yml           → re-checks AGENTS PAUSED, hard stops & intake approvals, merges
     deploy.yml + site-watch.yml  → deploys, runs live Caddy health check + robot visitor,
                                    auto-rolls back to `site-good` & alerts Chandler on deploy/* break
     scripts/merge_log.py         → tags `merge/pr-N`, posts Merge log + same-day Risky merges alert
     undo-merge.yml               → 1-command revert (auto-merges if byte-identical clean revert)
```

## Key invariants (for every harness)

1. **Pause switch:** Before starting or dispatching any work, check `python3 scripts/lead_state.py --pause-only`. If `AGENTS PAUSED` is open in Linear, stop immediately.
2. **Model tiers, not vendor IDs:** Roles request a tier (`fast`, `standard`, `strong`) resolved through `config/models.json` (`python3 scripts/model_config.py --role <role> --provider <provider>`).
3. **Commit attribution:** Set `HR_AGENT=<role>/<run>` (or write `<role>/<run>` to gitignored `AGENT` with `AGENT_SESSION=1` in the environment). `.githooks/commit-msg` writes the `Agent:` trailer for any harness.
4. **Search decisions, don't dump them:** Never read all 130+ files in `decisions/` + `DECISIONS.md` (~195k tokens). Query `python3 scripts/decision_index.py search "<keywords>"` and open only the matched files.
5. **One collision source of truth:** `scripts/lead_state.py` collects the actual changed files of every open PR and hands them to `scripts/lead_pick.py` (`open_pr_files`), so picked tickets do not collide with open PRs.
6. **Hard governance stays in code on `main`:** `rules-gate.yml`, `paperwork_check.py`, `merge-reviewed.yml`, and `lead_pick.py` enforce limits regardless of which model or harness ran.

## Layout

- `AGENTS.md` — Shared operating manual + full project rules and Chandler's decision list.
- `config/models.json` — Role → tier → provider model ladders.
- `config/lead_agent.json` — Daily spend cap, worker concurrency, quiet hours, fixes-only mode.
- `process/roles/` — Concise, model-agnostic role briefs (`worker`, `bug-hunter`, `reviewer`, `decider`, `senior`).
- `process/scheduled/` — Repo-versioned instructions for all scheduled jobs, each obeying `AGENTS PAUSED`.
- `.claude/` — Claude Code adapter files (kept in sync with `process/` and `AGENTS.md`).
