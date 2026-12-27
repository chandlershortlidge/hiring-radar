## 2026-12-27 — document `scripts/check.sh` in `AGENTS.md` (HIR-1320)

- **Decision:** Add a single additive line under `### Running and testing` in `AGENTS.md` documenting `./scripts/check.sh` as the local pre-PR check command (runs `ruff format --check .`, `ruff check .`, `guardrail_lint.py`, `npm --prefix web test`, and a 4-file fast pytest subset by default).
- **Why:** Split out of `HIR-1293` (PR #1200) so the runtime check script could merge without editing `AGENTS.md`. Approved by Decider + independent Judge (`HIR-1320`).
- **Scope:** Additive documentation only; zero runtime, test, or rule changes.
