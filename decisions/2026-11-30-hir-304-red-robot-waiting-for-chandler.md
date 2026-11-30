## 2026-11-30 — A red robot visitor whose only tickets wait for Chandler no longer holds other work back (HIR-304)

Since HIR-260, a break the robot visitor finds a third time in 30 days, after two fixes,
is not given to an agent: its ticket is labelled `attended` and waits for Chandler. If that
break was found on the morning check, the robot visitor stays red every morning until he
acts, and the lead agent's rule "while a check is red, start only the repair" froze all
other work for those days.

Decided (senior agent, 19 Nov, on Chandler's recommendation to approve of 15 Nov; HIR-315
lets the senior agent take it): the lead agent treats a red robot visitor as handled when
at least one robot-visitor ticket is open and every one of them is labelled `attended`.
Other work then continues, and the run's log says why. A red main branch still holds
everything; so does a red robot visitor with no ticket at all, or with any ticket an agent
could still work. When a repeated break goes to Chandler (two fixes in 30 days) is
unchanged.

Why: a break only he can unblock gains nothing from a freeze, and a freeze can cost a week
of work. The rule lives in `scripts/lead_pick.py`, because the lead agent's hard limits
are code; the lead agent now hands over the robot visitor's open tickets in every run
whatever their state, since an `attended` one sits in Backlog.

Undo: in `pick()` in `scripts/lead_pick.py`, use `red` again instead of `holding` in the
red check, and drop the clause from AGENTS.md "The lead agent", item 5.
