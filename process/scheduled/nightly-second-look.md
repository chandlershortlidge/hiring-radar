# Scheduled Job: Nightly Second Look

- **Role / Tier:** `scheduled-audit` (`config/models.json`)
- **Attribution:** `second-look/<YYYY-MM-DD>`

## 0. Pause check (mandatory)

Run `python3 scripts/lead_state.py --pause-only` (or check Linear for an open issue titled
`AGENTS PAUSED`). If paused (exit code `2`), stop immediately and do nothing.

## 1. Scope

Review the last 24 hours of merged pull requests (`git log --since="24 hours ago" --merges`
and `Merge log` in Linear) for regressions, missed edge cases, or live-step omissions
(`live-step-owed`).

## 2. Output

- For each concrete bug found, search Linear first to avoid duplicates, then file a ticket
  in `Todo` labelled `Bug` + `autopilot` (plus `launch-blocker` if it meets any of the
  three launch-blocker criteria in `AGENTS.md`: wrong visitor job data, privacy/security,
  or broken collection/main page).
- Write nothing to `main` directly and never open a PR from this job.
