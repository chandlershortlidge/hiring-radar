## A ticket whose live step is owed (HIR-1093)

You are here because the issue carries the label `live-step-owed`: its code is already
merged, and a comment headed **Live step owed** names what its "Done when" still asks of
the live site or a ticket (a repair run, a dry run, a check on the live site, a report
posted on a ticket). The merge used to close such tickets with that step never done (20
tickets on 17 and 18 December). That step is the whole job. Write no new code and open
no pull request; if the step turns out to need a code change (the script refuses, or its
dry run shows it would do the wrong thing), file that as its own ticket (step 5b), say so
on this one, and stop.

You still claim the ticket (step 1a) and post the brief (step 1b), whose "Doing" names
the owed items. You need no worktree unless the step runs something from the repo on
this machine.

1. Read the **Live step owed** comment, the "Done when" list, and every comment since the
   merge. An item already met by a comment there (a dry run's list, a posted report) is
   met: tick it.
2. Do each item still owed, by its kind:
   - **A repair of stored jobs**: AGENTS.md "Repairing stored jobs, step by step",
     whole: the dry run through the repair workflow, its list read against the ticket's
     job ids, then the apply, then the named jobs checked on the live site. The rules
     on who may apply (AGENTS.md "What Chandler is asked") hold as for any repair.
   - **A dry run or a read-only report**: the repair workflow with `apply=false`, with
     `inputs[ticket]` set to the ticket the item names (it may be another ticket, as
     "posted on HIR-468"). Its comment is the report.
   - **A check on the live site**: open the named page or read the job with the public
     job tools, and post what you saw, with the job ids, as a comment.
   - **A comment or report the ticket asks you to write**: write it, in plain words,
     on the ticket it names.
3. As each item is met, tick its box in "Done when" (`save_issue` with `patch`, a
   `replace` of that one line; never the whole description).
4. When every item is met: remove the label (`removeLabels: ["live-step-owed"]`) and set
   the ticket to Done, with one comment naming where each item's proof is. If an item
   cannot be met yet (the workflow refused, or it waits for Chandler, a date, a deploy
   or a dry run you started), leave the label and the state, post one comment starting
   `**Live step waits:**` that says in one plain sentence what it waits for (for
   Chandler: the question, and add the label `attended`), and stop. The lead agent then
   only lists it, and returns it to Todo once that has happened; without that comment it
   would send a new worker every round.

Reply as in step 6, with the ticket's link instead of a pull request's.
