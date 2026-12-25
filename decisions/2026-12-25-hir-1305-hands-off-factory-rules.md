## 2026-12-25 — Approved plans run hands-off: automatic reviewer loop, intake-gated `deploy/*`, and deploy rollback alerts (HIR-1305)

**Ruling (Chandler, 25 Dec 2026):** Update the factory rules so approved plans run completely hands-off from start to finish:

1. **Autonomous reviewer loop:** Any CI-green PR missing `review-passed` is picked up automatically by fresh-context `bug-hunter` + `reviewer` and auto-merged hands-off without requiring a chat session. Implemented by `.github/workflows/auto-review.yml` + `scripts/auto_review_check.py` (0-token eligibility gatekeeper running from `main`, obeying `AGENTS PAUSED`, fork guard, per-SHA idempotency, and explicit `merge-reviewed.yml` dispatch once `review-passed` is applied).
2. **Gate moved to intake for `deploy/*`:** `deploy/*` moves out of `INFRA_BILLING_PATHS` (`hard_stops`, which never respected ticket approval) into intake-gated `DEPLOY_PATHS` inside `path_stops` in `scripts/merge_reviewed.py`. Tickets explicitly approved by Chandler at intake (`approved` label + `Authorized` section) auto-merge after CI + `review-passed`; unapproved `deploy/*` PRs still pause with `needs-chandler`.
3. **Mandatory `needs-chandler` stays strictly for:**
   - Governance, guardrails, linters, evals (`SCORE_PATHS`), `merge_reviewed.py`, and the auto-reviewer itself (`GOVERNANCE_PATHS`, including `.github/workflows/auto-review.yml` and `scripts/auto_review_check.py`).
   - Billing/spend caps, GitHub protections, and deploy/factory workflows (`INFRA_BILLING_PATHS`), plus unapproved destructive SQL drops (`destructive_sql`).
   - Actual failures (eval regressions, failed checks, or broken deploys).
4. **Runtime safety for `deploy/*` auto-merges:** Every deploy runs a live health check through Caddy (`/api/stats` = 200, `/mcp` non-401/non-5xx, plus `/admin` = 401 and instant Caddyfile restore when Caddyfile changed) in `deploy/remote-deploy.sh`, followed by `site-watch.yml`'s full robot visitor (including live MCP checks) with automatic rollback to `site-good`. When a commit touching `deploy/*` breaks post-deploy checks and rolls back, `site-watch.yml` passes `--deploy-config-changed` to `scripts/site_watch_ticket.py`, which files an Urgent Linear ticket assigned directly to Chandler.

**Undo:** Revert the PR for HIR-1305: restores `deploy/*` to `INFRA_BILLING_PATHS` in `scripts/merge_reviewed.py`, removes `.github/workflows/auto-review.yml` and `scripts/auto_review_check.py`, and restores the previous `remote-deploy.sh` and `site-watch.yml` behavior.
