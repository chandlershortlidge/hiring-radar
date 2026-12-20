# Scheduled Job: Weekly Mutation Test

- **Role / Tier:** `scheduled-audit` (`config/models.json`)
- **Attribution:** `mutation-test/<YYYY-MM-DD>`

## 0. Pause check (mandatory)

Run `python3 scripts/lead_state.py --pause-only` (or check Linear for an open issue titled
`AGENTS PAUSED`). If paused (exit code `2`), stop immediately and do nothing.

## 1. Procedure

Follow `.claude/skills/mutation-test/SKILL.md` on load-bearing pure logic (scoring,
evaluators, parsers, dedup, geo, privacy/data-release boundaries). File real test gaps as
one bounded `Todo` ticket labelled `autopilot`.
