## 2026-12-18 — "AI Infrastructure" and "AIOps" stay on the skill list (HIR-53)

Both entries were kept during the v2 review of the skill list as judgment calls, with a
ticket to delete them later if few jobs mapped to either. "AI Infrastructure" is a real
phrase in postings but broad. "AIOps" is a real term, but it usually means IT operations
run with machine learning, which is not the same thing as LLMOps.

**Decision.** Both stay, unchanged. Two reasons:

1. **The skill list no longer allows a deletion.** Since the rule that a skill's id is
   never removed (HIR-209, in `taxonomy/README.md` and guarded by
   `tests/test_taxonomy.py`), taking an entry off would leave every stored job that
   mentions it pointing at a skill the list no longer knows. Those jobs would lose that
   skill from the chart with no error anywhere. The ticket predates that rule; the rule
   wins.
2. **The counts pass the bar test anyway** ("would you want to see it as a bar on the
   chart?"). On 14 Nov, "AI Infrastructure" was named in 28 stored postings and "AIOps"
   in 5. Neither is noise. "AI Infrastructure" is also the broader skill that "Slurm"
   points to, so removing it would have taken that link away too.

Nothing changes on the dashboard, and no stored job is re-read.

Decided by the worker alone: which entries the skill list holds is an agent's call
(HIR-296 took this ticket off Chandler's pile), and the deletion it asked about is ruled
out by a standing rule.

**If a skill should ever leave the chart**, it cannot be deleted. It needs a way to retire
an entry while its id stays, as duplicate jobs are retired rather than deleted (HIR-591).
No such way exists today; it would be its own ticket.

**How to undo.** Nothing was changed, so there is nothing to revert. To revisit, open a
ticket with fresh counts.
