## 2026-12-17 — a score check that stops a change runs once more, and stops it only if both runs agree (HIR-1034)

On 17 Dec three dev Goldens had their degree read differently from run to run although the
request to the model was identical. The attribute stop line is "more than 2 Goldens
worse", about the size of that noise, so one run could stop a change that never touched
the degree reading.

From now on, when the "Eval run" workflow's first run trips a stop line, it runs the dev
eval once more on the same code, by itself, and the change is stopped only where both runs
agree. Both runs are compared with main's newest run (HIR-987), never with each other.

- **An attribute score** (judged on Goldens that went right → wrong) stops the change only
  if more than 2 of the *same* Goldens are worse in both runs. Three worse in the first run
  and three different ones in the second is not a stop.
- **A skill score** (the 0.02 drop rule, and the top-ten "skill lost" check) stops the
  change only if it is past its line in both runs. For the top ten that means a skill was
  lost in both runs, not necessarily the same skill: the ticket says "past the line in
  both runs", and the stricter reading lets less through.
- An attribute score whose flips could not be counted in one of the runs falls back to the
  0.02 rule, like a skill score: past the line in both runs.
- A score that is past its line only in the second run is not a stop: it was not past it
  both times.

Both run directories are committed. The table in the pull request names both runs, shows
each run's table, and says per stop whether the second run confirmed it.

No stop line moves. The second run runs only when the first one stopped, and costs about
€0.40. The risk Chandler accepted: a real but small drop that shows in only one of two runs
gets through. This is the stopgap until the statistics work in HIR-992.

Approved by Chandler on HIR-987, 17 Dec 2026 ("Approved."), recorded on HIR-1034.

To undo: revert the pull request; a single run decides again.
