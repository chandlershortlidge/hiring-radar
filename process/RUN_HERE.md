# Running Hiring Radar in Antigravity

Crisp runbook for operating Hiring Radar's autonomous engineering loop directly in **Antigravity** (default provider: `gemini` in `config/models.json`, up to `8` parallel workers in `config/lead_agent.json`).

For the full harness-neutral architecture and governance invariants, see [`process/README.md`](README.md). For UI routes, components, and user flows, see [`process/FEATURE_MAP.md`](FEATURE_MAP.md).

---

## 1. Choose Your Run Mode

| Mode | When to use | How to invoke |
| --- | --- | --- |
| **Interactive batch** | Daytime triage, targeted fixes, or 1–3 tickets with live feedback | Ask Antigravity directly to run a lead round or implement specific `HIR-*` tickets |
| **`/goal` (overnight)** | Unattended multi-round runs that should drain Todo until limits or empty queue | Start the prompt with `/goal` and state the stopping condition (e.g. empty queue, spend cap, or `AGENTS PAUSED`) |
| **`/teamwork` (parallel waves)** | Large batches (up to `workers: 8`) needing independent worktrees + fresh bug-hunter/reviewer subagents | Start with `/teamwork` so the orchestrator fans out isolated worktrees and keeps context clean |

---

## 2. Standard Lead-Round Loop

1. **Check the pause switch, lock, and open-PR state (zero LLM tokens):**
   ```bash
   python3 scripts/lead_state.py --can-start          # or --pause-only for a quick pause check
   python3 scripts/lead_state.py --pr-state --repo chandlershortlidge/hiring-radar > /tmp/pr_state.json
   ```
   Exit code `2` means `AGENTS PAUSED` is open in Linear, quiet hours are active, or another lead run holds the lock — stop immediately.

2. **Pick non-colliding tickets:**
   Assemble the Linear + PR state JSON (`today`, `decisions_waiting`, `red`, `log`, `tickets`, `open_pr_files` from `/tmp/pr_state.json`) into `/tmp/pick_state.json`, then run:
   ```bash
   python3 scripts/lead_pick.py /tmp/pick_state.json
   ```
   `lead_pick.py` enforces daily spend cap, area locks, `open_pr_files` collision checks, and `fixes_only` mode from `config/lead_agent.json`.

3. **Dispatch workers in isolated git worktrees:**
   - Create one worktree per ticket from `origin/main` on `chandlershortlidge/hir-<id>-<slug>`.
   - Write `HIR-<id>` to `TICKET` (gitignored) and commit with:
     ```bash
     AGENT_SESSION=1 HR_AGENT=worker/hir-<id> git commit -m "HIR-<id>: <summary>"
     ```
   - For UI work, check [`process/FEATURE_MAP.md`](FEATURE_MAP.md) first so routes, drawers, and user flows stay consistent.

4. **Verify locally before opening a PR:**
   ```bash
   python3 scripts/guardrail_lint.py
   uv run pytest -q <targeted tests>
   uv run ruff check <touched .py files>
   uv run ruff format --check <touched .py files>
   ```
   For extractor/taxonomy changes (`app/extract.py`, `taxonomy/skills.json`), run the dev eval gate (`scripts/run_eval.py` + `scripts/eval_table.py`).

5. **Open PR & run paperwork check:**
   - Open via `gh api -X POST repos/chandlershortlidge/hiring-radar/pulls` with all template sections from `.github/pull_request_template.md`.
   - Validate before requesting review:
     ```bash
     python3 scripts/paperwork_check.py --repo chandlershortlidge/hiring-radar --pr <PR_NUM>
     ```

6. **Fresh-context review & auto-merge (hands-off, HIR-1305):**
   - Whenever `CI` or `Rules gate` finishes green on a PR missing `review-passed`, `.github/workflows/auto-review.yml` (gated by `scripts/auto_review_check.py` at 0 LLM tokens) automatically runs fresh headless `bug-hunter` + `reviewer` passes on that exact head SHA, applies `review-passed` (or `sent-back` / `needs-chandler`), and dispatches `.github/workflows/merge-reviewed.yml`.
   - In interactive/teamwork sessions, you may also run fresh-context `bug-hunter` and `reviewer` subagents directly; `auto-review.yml` skips any PR already labelled `review-passed` or reviewed at the same head SHA.
   - Tickets touching `deploy/*` that carry Chandler's intake approval (`approved` label + `Authorized` section) auto-merge without a manual PR click and are protected by `deploy/remote-deploy.sh`'s live Caddy health check + `site-watch.yml` auto-rollback and direct Chandler alert on failure.

---

## 3. Handling `live-step-owed`

Some tickets require a **live post-merge step** (e.g., verifying a live UI flow against production, running a one-off backfill, or checking a deployed endpoint) and carry or receive the `live-step-owed` label:

- **Before closing:** Do **not** mark the ticket `Done` while `live-step-owed` is still present.
- **After deploy (`deploy.yml` + `site-watch.yml` green):**
  1. Execute the ticket's live verification step (or delegate UI checks to the browser subagent against the live URL).
  2. Post concise evidence (command output, HTTP status, or observed UI state) on the Linear ticket.
  3. Remove the `live-step-owed` label and move the ticket to `Done`.
- **If the live step requires human-only access** (credentials, payments, server SSH): leave `live-step-owed` on the ticket, note the exact blocker in Linear, and let it surface under **Yours this week** rather than retrying blindly.
