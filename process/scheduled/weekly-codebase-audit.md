# Scheduled Job: Weekly Codebase Audit

- **Role / Tier:** `scheduled-audit` (`config/models.json`)
- **Attribution:** `codebase-audit/<YYYY-MM-DD>`

## 0. Pause check (mandatory)

Run `python3 scripts/lead_state.py --pause-only` (or check Linear for an open issue titled
`AGENTS PAUSED`). If paused (exit code `2`), stop immediately and do nothing.

## 1. Scope

Audit recent changes across `app/`, `web/src/`, `scripts/`, and `.github/workflows/` for
architecture drift (one-way imports, pure logic vs. I/O separation, missing docstrings),
stale dead code, security/privacy boundary leaks, or rule contradictions.

## 2. Output

File concrete, bounded follow-up tickets in `Todo` labelled `autopilot` (or `attended`
only if on the big side of `AGENTS.md` "What Chandler is asked"). Never file vague ideas.
