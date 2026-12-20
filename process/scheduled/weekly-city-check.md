# Scheduled Job: Weekly City Collection Check

- **Role / Tier:** `scheduled-audit` (`config/models.json`)
- **Attribution:** `city-check/<YYYY-MM-DD>`

## 0. Pause check (mandatory)

Run `python3 scripts/lead_state.py --pause-only` (or check Linear for an open issue titled
`AGENTS PAUSED`). If paused (exit code `2`), stop immediately and do nothing.

## 1. Scope

Check collection health, board coverage, and hit-rate trends for all live and incubating
cities in `app/scope.py`. File any feed coverage gaps or broken boards as bounded `Todo`
tickets labelled `autopilot` (and `launch-blocker` if collection stopped for a live city).
Close superseded city-check report tickets once remaining items are carried forward.
