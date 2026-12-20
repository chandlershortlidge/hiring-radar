# Scheduled Jobs (Repo-Versioned, Unified Pause Switch)

Every external scheduled job (cron, Claude Routines, GitHub Actions, or any other
scheduler) should run a **1-line pointer** to its prompt file in this folder rather than
holding prompt logic outside git. That gives every scheduled job:

- version history, PR review, and `rules-gate` visibility;
- model-agnostic role tiers (`config/models.json`, role `scheduled-audit`);
- **one unified pause switch:** every job runs `python3 scripts/lead_state.py --pause-only`
  as Step 0 (or checks Linear for open `AGENTS PAUSED`). If exit code is `2`, the job
  stops immediately with zero LLM work — no manual pausing of 6 separate tasks (`HIR-1249`).

## Jobs

| Job | Schedule | Prompt file | Obeys `AGENTS PAUSED`? |
|---|---|---|---|
| Lead agent | Hourly + wake trigger | `process/README.md` + `scripts/lead_state.py --can-start` | Yes |
| Nightly second look | Nightly | [`nightly-second-look.md`](nightly-second-look.md) | Yes |
| Daily data-quality audit | Daily | [`daily-data-audit.md`](daily-data-audit.md) | Yes |
| Inbox scan | Daily | [`inbox-scan.md`](inbox-scan.md) | Yes |
| Weekly codebase audit | Sunday evening | [`weekly-codebase-audit.md`](weekly-codebase-audit.md) | Yes |
| Weekly mutation test | Wednesday evening | [`weekly-mutation-test.md`](weekly-mutation-test.md) | Yes |
| Weekly city collection check | Weekly | [`weekly-city-check.md`](weekly-city-check.md) | Yes |
