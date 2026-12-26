## 2026-12-26 — Disable automatic `workflow_run` trigger on `auto-review.yml` (HIR-1305)

**Decided by:** Chandler Shortlidge (2026-12-26).

**What changed:**
- Removed the automatic `workflow_run` trigger from `.github/workflows/auto-review.yml` (keeping `workflow_dispatch` for explicit manual runs only).
- Cancelled the live `auto-review.yml` run (`51961894882`) and manually disabled the workflow in GitHub Actions (`disabled_manually`) immediately before opening the PR.
- Routine bug-hunt and code-review passes run in Antigravity on the subscription (€0 API spend) rather than calling headless `@google/gemini-cli` with `GEMINI_API_KEY`.

**Why:**
- Chandler received a €5 Google Cloud recharge on 2026-12-26.
- Investigation showed `auto-review.yml` (not `agent-factory.yml`, which has not run since 2026-12-22, and not Antigravity) was invoking paid `GEMINI_API_KEY` credits on the `strong` tier (`gemini-4-argon`, `xhigh` effort from `config/models.json`):
  - Run `51957789183` (automatic `workflow_run` on PR #1175 / `HIR-328`) ran `gemini-4-argon` for the full 20-minute timeout (`13:59Z → 14:19Z`) before being cancelled.
  - Run `51961894882` (manual `workflow_dispatch` on PR #1175 / `HIR-328`, started `14:34Z`) was still burning `gemini-4-argon` credits when cancelled.
- Keeping `workflow_run` disabled stops surprise Google Cloud charges while keeping the workflow available on demand if ever re-enabled.
