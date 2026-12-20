# Scheduled Job: Inbox Scan

- **Role / Tier:** `scheduled-audit` (`config/models.json`)
- **Attribution:** `inbox-scan/<YYYY-MM-DD>`

## 0. Pause check (mandatory)

Run `python3 scripts/lead_state.py --pause-only` (or check Linear for an open issue titled
`AGENTS PAUSED`). If paused (exit code `2`), stop immediately and do nothing.

## 1. Procedure

Follow `.claude/skills/inbox-scan/SKILL.md` (and `AGENTS.md` "No backlog" / "Launch
blockers"). File actionable items directly into `Todo` with appropriate labels
(`autopilot` vs `attended`, `launch-blocker` when applicable).
