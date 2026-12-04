## 2026-12-03 — No ticket stays in Backlog (HIR-554)

**Decided by Chandler, 1 Dec 2026:** "we should have NO issues in backlog because we aren't
constrained by human effort. If we need to run agents 4x a day, we do it." And, approving the
rule: "yes, unless it's just an idea with no shape, it's todo or urgent. no more backlog."

**The rule.**

- Every agent that files a ticket files it in Todo, with priority Urgent when it is urgent,
  labelled `autopilot` or `attended` by AGENTS.md "What Chandler is asked".
- Every lead agent run empties Backlog. A bare idea with no clear outcome or "done when" is
  canceled with a one-line reason; anyone reopens it once it has a shape. An obsolete,
  finished or duplicate ticket is closed with a one-line reason. Everything else moves to
  Todo.
- The automated report tickets (data-quality audit, caretaker fix list, missed jobs, city
  check) are acted on and closed the day they arrive; only the newest of each kind stays
  open.
- The `parked` label is no longer used. `scripts/lead_pick.py` still refuses a ticket that
  carries it, as a harmless guard.

**Why.** Before this, the lead agent pulled from Backlog only to keep five tickets waiting in
Todo, so tickets filed by the caretaker, the audits and other agents piled up unworked.
Agents are not short of hours; a ticket that waits is a ticket nobody decided about.

**What is not changed.** Which Todo ticket runs first is still the launch order's and
`scripts/lead_pick.py`'s. Tickets filed by the server's own code (the caretaker, the robot
visitor) still land in Linear's default state for new tickets; the next lead agent run moves
them.

**How to undo.** Revert the pull request for HIR-554; the lead agent then goes back to
pulling from Backlog only to keep five tickets in Todo.
