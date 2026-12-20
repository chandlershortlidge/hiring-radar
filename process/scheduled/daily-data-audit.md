# Scheduled Job: Daily Data-Quality Audit

- **Role / Tier:** `scheduled-audit` (`config/models.json`)
- **Attribution:** `audit/<YYYY-MM-DD>`

## 0. Pause check (mandatory)

Run `python3 scripts/lead_state.py --pause-only` (or check Linear for an open issue titled
`AGENTS PAUSED`). If paused (exit code `2`), stop immediately and do nothing.

## 1. Scope

Inspect recent postings and live dashboard data for wrong visitor-facing job data:
misplaced cities, non-EU remote leaks, wrong salaries/currencies, duplicate listings,
non-AI/recruiter noise, or broken/stripped posting text.

## 2. Output

- File findings in `Todo` (never `Backlog`) with `Bug`, `autopilot`, and `launch-blocker`
  whenever visitors see wrong job data. Include concrete job IDs and what the posting
  actually says so the fix can add a `testbench/cases/` case (`HIR-1007`).
- Close any superseded older daily audit report ticket once its remaining items are
  carried forward.
