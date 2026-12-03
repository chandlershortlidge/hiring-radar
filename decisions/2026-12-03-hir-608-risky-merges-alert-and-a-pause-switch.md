## 2026-12-03 — A risky merge is reported the same day; an open "AGENTS PAUSED" ticket stops every unattended agent (HIR-608)

**Decided:** every merge into main gets a ninth fact next to the eight the merge log already
records: `spend`, whether it touched what the model is spent on (`app/extract.py`,
`app/pipeline.py`, `taxonomy/skills.json`, `config/feeds.json`, and any prompt or
threshold file under `evals/`). When a merge touched the agents' rules, a migration or
spend, the merge log also comments on one Linear ticket **Risky merges** — assigned to
Chandler, urgent, created once — with the facts, a plain sentence per flag and the undo
command. It is a notice: nothing waits for him. And one switch pauses all unattended
agents: an open Linear issue titled exactly **AGENTS PAUSED**. The lead agent and the
orchestrator check for it first and stop; the merger merges nothing while it is open, and
also when it cannot ask Linear. Closing the issue resumes everything. Scheduled scans, the
site watch, the uptime check and the daily audits are not paused.

**Why:** step 3 of HIR-579 (pull requests merge on their own after review; Chandler is
never asked). Once no one is asked before a merge, he needs two things instead: to hear
the same day about the merges that can hurt (his own rules, the data, the model bill) with
the way back in the same message, and one switch that stops everything from his phone
when something looks wrong. A GitHub repository variable was the first idea for the
switch; sessions cannot read those through their GitHub connection (tested 3 Dec), so the
switch is a ticket, which every agent already reads. "Linear unreachable" pauses the
merger rather than letting it through: a merge nobody can stop is the one thing this
decision exists to prevent, and the next event retries.

**How to undo:** close the `AGENTS PAUSED` issue to resume; to drop the alert, remove the
`alert` call in `scripts/merge_log.py`; to drop the switch, remove `_pause_state` from
`scripts/merge_reviewed.py` and the first step from the two skills.
