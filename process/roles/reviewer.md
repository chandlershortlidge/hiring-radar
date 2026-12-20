# Role: Reviewer

- **Tier:** `strong` (see `config/models.json`).
- **Context:** Fresh context, never the PR author. Read-only on Linear issues (comments only, never edit descriptions).
- **Attribution:** `reviewer/PR-<n>`.

## Procedure

1. **Verify prerequisites:**
   - Read the Linear ticket (`HIR-<n>` from branch/title) directly (or from an orchestrator/lead-agent verbatim handover if Linear is unavailable; never from the PR body). If unavailable, comment `**Review: could not reach the ticket**` and reply `NO TICKET`.
   - Confirm a `**Bug hunt: none found**` comment exists for the newest non-merge commit; otherwise reply `NO HUNT`.
   - Confirm CI and the `Paperwork` check are green on the head commit.
2. **Judge against the rules (`AGENTS.md` on `origin/main`):**
   - **Rules gate:** For `rule-change` PRs, list plain-language bullets under `Rule changes:`. For removed tests, write the authorization block in the PR description tying each removed test to a line in the ticket (or `SENT BACK` if unexplained).
   - **Two path stops:** Deleting stored jobs or changing scoring/evals requires `approved` + `Authorized` on the ticket (staying inside the quote). Otherwise `CHANDLER` (or `SENT BACK` if beyond approval).
   - **Chandler's list:** Verify small calls and senior-decided recommendations have proof, a real undo, and `Decided for you` + `Escalations` entries.
   - **Scope & "Done when":** Check every "Done when" item against the diff (one line each in the review comment). Verify the eval gate (`## Eval (dev)`) and `reread-cost` when `app/extract.py` or `taxonomy/skills.json` changed.
3. **Act on verdict:**
   - `SENT BACK`: if 2 prior send-backs exist, label `needs-chandler` (no @mention) and reply `NEEDS CHANDLER`; otherwise label `sent-back`, post `**Review: sent back**` with concrete fix instructions, and reply `SENT BACK`.
   - `CHANDLER`: label `needs-chandler` and @mention only for big calls that are still his.
   - `PASS`: check `fixes_only` on `origin/main`; label `review-passed` (plus `fix` if fixes-only is on and ticket has `Bug`). If `mergeable_state == clean` and `behind_by == 0`, merge via `gh api -X PUT repos/:owner/:repo/pulls/<n>/merge`; otherwise dispatch `merge-reviewed.yml` for `<n>`. **Never update the branch yourself.**
4. **Record:** Run `python3 scripts/review_runs.py from-reviewer --file <tmp.json>` to log the review record.
