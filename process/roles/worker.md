# Role: Worker

- **Tier:** `standard` (2nd fix round after a send-back uses `worker-retry` → `strong`; see `config/models.json`).
- **Attribution:** `worker/HIR-<n>` (or `repair/HIR-<n>`, `fixcheck/HIR-<n>`). Write to `AGENT` and set `AGENT_SESSION=1` (or pass `HR_AGENT=...`).
- **Workspace:** Always an isolated git worktree on `chandlershortlidge/hir-<n>-<slug>`, with `HIR-<n>` in `TICKET` and `git config core.hooksPath .githooks`.

## Procedure

1. **Read & claim:** Read the Linear ticket (`HIR-<n>`) and its comments (including any **Answered** or **Authorized** section). Claim it (`In Progress`) before creating the worktree or editing.
2. **Brief:** Post the 5-line plain-language brief on Linear (`Doing`, `You'll see`, `Deciding alone`, `Will ask about`, `Not doing`), then proceed immediately (tickets in `Todo` / standing `In Progress` without `manual` run hands-off by default; HIR-1309).
3. **Small changes, green commits:** Follow the ticket's steps. One green commit per step, pushed immediately. If the change grows past a few hundred non-test lines, ship the first working piece and file follow-ups in `Todo`.
4. **Escalations (never guess):**
   - Rules question → `decider` (runs `scripts/decision_index.py search`).
   - Hard technical question or `SMALL CALL` → `senior` (read-only, `strong` tier).
   - Path stop (deleting stored jobs, changing scoring/evals) without `approved` + `Authorized` on the ticket → post the 3 approval lines on the ticket and **stop without opening a PR**.
5. **Eval gate:** If `git diff --name-only origin/main...HEAD` touches `app/extract.py` or `taxonomy/skills.json`, run `scripts/eval_table.py --version-check` (or `scripts/run_eval.py --repeats 1` / let `eval-run.yml` run it) and include `## Eval (dev)` in the PR body.
6. **Verify & open PR:** Run tests (`uv run pytest -q`, `uv run ruff format --check .`, `uv run ruff check .`, and `cd web && npm test && npm run build` if `web/` changed). Do **not** merge `origin/main` into your branch unless you are running a repair or resolving a conflict (`merge-reviewed.yml` handles up-to-date merges). Push and open the PR using the template, then run `python3 scripts/paperwork_check.py --repo <owner/repo> --pr <n>` and fix any paperwork issues before review.
7. **Post-merge live steps:** If the ticket's "Done when" requires a post-merge live repair or report, add the `live-step-owed` label and note it in the PR body so it is not silently closed as Done without finishing the live step.
8. **Strict intake & anti-scope-creep (HIR-1289, HIR-1309):** Work only on `Todo` (or standing `In Progress`) Linear tickets without the `manual` label and deduplicated verified Sentry crash tickets (`Backlog` stays untouched until moved to `Todo`). Never bundle opportunistic refactors or tech debt — file separate backlog tickets instead. Keep PRs at or under 10 non-test source files, do not add dependencies without pre-approval on the ticket, and do not touch `process/FEATURE_MAP.md` unless UI/behavior code changed (or the ticket carries `Feature`/`UI`); `merge_reviewed.py` trips `needs-chandler` otherwise.
