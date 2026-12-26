## 2026-12-26 — Linear state is the factory gate; retire `autopilot`/`attended`/`hands-on`/`parked` and keep `manual` as the sole opt-out label (HIR-1309)

**Ruling (Chandler, 2026-12-26, in chat):** Get rid of the overlapping Linear workflow labels (`autopilot`, `attended`, `hands-on`, `parked`) so decisions are worked through up front and then built, tested, reviewed, and merged automatically, coming back to Chandler only when there are problems or follow-ups:

1. **Linear workflow state is the factory gate:**
   - **`Backlog`** (or `Triage`) = still being discussed or not decided yet. Agents never start it.
   - **`Todo`** (and standing `In Progress` tickets such as `HIR-328`) = decided and ready for the factory. Agents build, test, review, and auto-merge hands-off by default, with **no workflow label required**.
2. **Single optional opt-out label — `manual`:**
   - Used for human-only tasks (for example, an `In Progress` ticket Chandler is handling himself, or human-only operational alerts such as rollback failures, repeated site-watch regressions, and GitHub protections drift). Agents never pick, repair, or auto-merge a ticket carrying `manual`.
   - Replaces `attended`, `hands-on`, and `parked`.
3. **Keep `approved` (+ `## Authorized` section) as the sole Linear authorization label:**
   - Unchanged from HIR-656 and HIR-1305: `scripts/merge_reviewed.py` and `scripts/paperwork_check.py` continue to check `approved` + `## Authorized` before letting a PR auto-merge into intake-gated risky paths (`deploy/*`, deleting stored jobs, or eval/scoring changes).
4. **Keep GitHub PR state labels purely as internal workflow plumbing:**
   - `review-passed`, `sent-back`, `needs-chandler`, `undo`, and `fix` stay unchanged. `needs-chandler` remains the single interrupt queue for real problems (exhausted send-backs, eval regressions, governance/billing path stops, scope-creep tripwires).
5. **Applied immediately to `HIR-328`:**
   - Removed `attended` from `HIR-328` so PR #1175 and future inbox-scan board-addition PRs auto-merge once CI and `auto-review.yml` pass.

**Undo:** Revert the PR for HIR-1309 (restores `autopilot`/`attended`/`hands-on`/`parked` checks in `scripts/paperwork_check.py`, `scripts/lead_pick.py`, `scripts/lead_wake.py`, `scripts/factory_dispatch.py`, `scripts/site_watch_ticket.py`, `scripts/protections_check.py`, `scripts/merge_log.py`, `AGENTS.md`, and `process/roles/worker.md`) and re-apply `attended` on `HIR-328` if desired.
