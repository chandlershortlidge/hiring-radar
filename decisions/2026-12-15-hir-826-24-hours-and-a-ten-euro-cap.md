## 2026-12-15 — unanswered questions are decided after 24 hours, and the daily cap is €10 (HIR-826)

Chandler, 15 Dec 2026, in chat, asked "Do you approve all of this? … 24-hour rule: a
question you haven't answered gets the agent's recommendation after 24 hours instead of
7 days. Daily spend cap: raised from €2 to €10." He answered "yes". Context: he is
taking time off and wants the Todo queue worked without him.

- A question to think about that has been put to him (the comment that @mentions him
  with it, or a Monday list, whichever came first) and has had no answer for 24 hours is
  decided by the senior agent on its written recommendation. It was seven days from the
  first Monday list (HIR-315). Counting from the @mention is what makes 24 hours mean
  anything: Monday lists come once a week.
- Recommendations to approve are still decided at once (HIR-315); that is already
  inside the 24 hours.
- Never decided for him, however long they wait: real money outside the daily cap (a
  bigger server, a paid service) or above his limit, deleting stored jobs, and tickets
  labelled `hands-on`.
- The lead agent's daily model-call cap is €10, up from €2.

Undo: revert the pull request for HIR-826; `THINK_HOURS` in `scripts/lead_pick.py` and
`daily_cap_eur` in `config/lead_agent.json` are the two numbers.
