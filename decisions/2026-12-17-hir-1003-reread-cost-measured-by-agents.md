## 2026-12-17 — Agents measure the cost of a re-read themselves; it was never Chandler's to measure (HIR-1003)

A change to how postings are read, or to the skill list, makes the model read the stored
jobs again when it merges. The lead agent's rules said that cost "can only be measured on
the live database, which you cannot reach", so the picker held every such ticket as "a
spend question for Chandler", and the log told him for days that eight launch blockers
waited because "their cost can only be measured on your Mac". He asked what he needed to
do. The answer was nothing: the figure is on the server, not on his Mac (his copy of the
database is stale), and the repair workflow already reads a copy of the live database
and posts a script's output on a ticket (used read-only for HIR-456 on 16 Dec).

**Once a day the lead agent runs `scripts/reread_cost_live.py` through the repair workflow
as a dry run**, which posts the figure on the "Re-read cost log" issue. The picker prices a
ticket that re-reads the stored jobs, and has no spend of its own, at that figure. The
full re-read is the most any single change can cost, since a change re-reads only the jobs
it can read differently. The money rules then apply unchanged: within the day's cap it may
start; above €10 it is Chandler's. Without a figure posted in the last 26 hours, or with
one that is a guess rather than measured from paid readings, the ticket is held, and the
reason names the missing measurement, never Chandler.

Considered and not taken:

- *A new read-only mode in the repair workflow.* The workflow sends no script without an
  `--apply` switch (its dry-run rule). The script takes the switch and does the same
  read-only thing with or without it, said in its docstring. A new mode would change a
  rules file for no gain.
- *Pricing each ticket at its own targeted re-read.* Not knowable before the change is
  built; the full re-read is a safe upper bound. The pull request still states its real
  figure.

Not changed: the one re-read a day, the day's cap, what waits for Chandler.

Undo: revert the pull request; the picker then holds these tickets again as before.
