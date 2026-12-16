## 2026-12-16 — The lead agent works in rounds until nothing can start; the clock is only a safety net (HIR-934)

The lead agent was started by a clock six times a day. Each run started one batch and
ended, and until the next clock time nothing new started, whatever was waiting. Because
one ticket runs per area of the code at a time, a ticket behind another in its area
waited four hours for a turn that was free after one. On 15 and 16 Dec six runs started
2, 7, 7, 6, 2 and 9 tickets while more than 250 sat in Todo, about 200 of them free of
any label that keeps agents off.

Chandler, 16 Dec: "This should not be running on any kind of a timer. If we have open
tickets, the agent should be working to clear that backlog as quickly as possible. [...]
as soon as those are finished, it's checking again to see if there's more tickets to do,
and if there are, it starts them immediately."

**A run is now a chain of rounds.** When a round's batch has finished, the run reads
Linear and GitHub again and starts the next batch at once. It ends when a round moved
nothing, at the spending cap or the usage limit, or after six rounds, because a session's
working memory fills up. **A clock starts a run every hour**, and that start ends in
seconds when another run's log comment says `Status: working` and was edited in the last
90 minutes. Both rules are code with tests (`scripts/lead_round.py`), like the picking
rules.

What was considered and not taken:

- *The run starts its own successor.* It would close the gap of up to an hour after a
  run ends. It needs the tool that starts and reschedules scheduled tasks, and the
  schedule is Chandler's off switch: an agent that can start itself can undo a pause.
- *Refilling one place the moment its worker finishes*, instead of waiting for the whole
  batch. Faster, but it means rewriting how the orchestrator runs a batch; a round waits
  for its slowest ticket instead. Worth its own ticket once the rounds have run for a few
  days and the log shows how long a round waits.
- *A lock that never expires without a clean end.* A run that dies would hold all work
  until someone noticed. Two runs at once are wasteful but safe, since a ticket's Linear
  state is the claim; a run waiting forever is not. So the lock expires, and a comment
  whose time cannot be read does not count.
- *Smaller areas, so more tickets run at once.* The 13 areas cap a round at 13 tickets.
  Splitting them trades speed for collisions between pull requests; not decided here.

Not changed: which tickets may start (`scripts/lead_pick.py`), what waits for Chandler,
the spending cap, review and merging. Releases already queue one at a time, with one
waiting that carries every merge since (`redeploy-if-cancelled.yml`), so merging without
a pause does not mean releasing without one.

Undo: revert this pull request and set the scheduled task back to six starts a day. With
the hourly clock alone and this change reverted, runs would overlap.
