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

**Six workers at a time, not three.** The lead agent handed its batch to the orchestrator
with no number, so the orchestrator's default of three applied: a batch of nine ran as
three groups of three. It now passes `max 6`. Six is not measured: it doubles the old
number on a machine seen with 2 processor cores, where a worker mostly waits for the
model and the tests are the heavy part. HIR-945 measures the rounds and moves the number
up or down. Undo: remove `max 6` from step 5 of the lead agent's instructions.

**A ticket that failed today is tried again tomorrow.** With runs four hours apart a
failed ticket's second try came hours later. With rounds it would come minutes later,
against the same red check or overloaded machine, and two failures park a ticket until
Monday. The picker now leaves it for the next day. A repair of a pull request is counted
apart, as before. The repair for a red check is the exception and is tried again the
same day: while main is red nothing else may start, so putting it off would stop all
agent work until tomorrow.

**A round that changed nothing ends the run.** A reviewer whose label was refused, or
that could not open its ticket, leaves a pull request exactly as it was, and the picker
lists it again at once; counted as progress, one such pull request would keep a run
going for six rounds. The lead agent hands the script what came of each repair and
review, and `unchanged` moves nothing. A repair that failed moves nothing either: its
second try is the next hourly start's.

**A round waits for its passed pull requests to merge**, up to 20 minutes each, before
the next round reads the state, and brings its checkout up to main. A passed pull
request holds its area until GitHub has merged it; read too early, the next round would
find every area taken and end the run with work left.

**How long work can stand still.** After a run ends cleanly, up to an hour, until the
next hourly start. After a run dies, 90 minutes to two and a half hours: its comment must
first be 90 minutes old, then the next hourly start takes over. The 90 minutes is longer
than the longest batch seen (50 minutes), because a run that is merely slow must not be
taken for dead.

What was considered and not taken:

- *The run starts its own successor.* It would close the gap of up to an hour after a
  run ends. It needs the tool that starts and reschedules scheduled tasks, and the
  schedule is Chandler's off switch: an agent that can start itself can undo a pause.
- *Refilling one place the moment its worker finishes*, instead of waiting for the whole
  batch. Faster, but it means rewriting how the orchestrator runs a batch; a round waits
  for its slowest ticket instead. HIR-943, which first reads from the log how long rounds
  wait.
- *A lock that never expires without a clean end.* A run that dies would hold all work
  until someone noticed. Two runs at once are wasteful but safe, since a ticket's Linear
  state is the claim; a run waiting forever is not. So the lock expires, and a comment
  whose time cannot be read does not count.
- *Smaller areas, so more tickets run at once.* The 13 areas cap a round at 13 tickets.
  Splitting them trades speed for collisions between pull requests; not decided here.

Changed in the picker (`scripts/lead_pick.py`): only the failed-today rule above. Not
changed: every other rule on which tickets may start, what waits for Chandler, the
spending cap, review and merging. Releases already queue one at a time, with one
waiting that carries every merge since (`redeploy-if-cancelled.yml`), so merging without
a pause does not mean releasing without one.

Undo: revert this pull request and set the scheduled task back to six starts a day. With
the hourly clock alone and this change reverted, runs would overlap.
