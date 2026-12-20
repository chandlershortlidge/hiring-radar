## 2026-12-04 — Copies of a stored job are retired in place, not deleted (HIR-591)

The repair that folds open copies of one job into the oldest (HIR-538) deleted each copy's
row. The repair workflow (HIR-574) refuses any script that leaves the database with fewer
jobs, and deleting stored jobs is on Chandler's list at any count, so that repair could
never run, and the same role stayed listed two or three times.

**Decision.** A copy is retired in place. The fold does everything it did before: the copy's
links, places and log move to the kept job, the copy's skill reading is dropped, and the
kept job's seen window widens. Then, instead of deleting the row, it records which job the
copy was folded into (`job.duplicate_of`). A retired copy is not open, not public, not in
the chart or profile matching, not re-read by the model, and never matched by a new
posting. Nothing is deleted, so the repair workflow runs it at any count.

**Supersedes** the third point of the 2026-12-01 decision on one employer under many names
(HIR-538): "open jobs stored before this are folded together ... running it on the live data
deletes the duplicate rows, so the senior agent decides it". Copies are now retired, not
deleted, and the run goes through the repair workflow like any other repair.

Decided by the senior agent; nothing here is on Chandler's list, because nothing is deleted.

**How to undo.** One job: `UPDATE job SET duplicate_of = NULL WHERE id = <id>` puts its row
back on the site; the links that moved to the kept job stay there (the run's output on the
ticket names every pair). The whole change: revert the HIR-591 commits; the column then
stays but nothing reads it.

**Corrected 2026-12-17 (HIR-899).** The one-job undo above does not bring the copy back whole:

Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
job, its skill reading was dropped, and it is still marked as read, so no later run fills it
in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies the
copy's links, places and skill reading back out of the backup the repair workflow took just
before applying (its time is in the workflow's comment on the ticket) and changes nothing
else. Do not restore that whole backup to undo a fold: it also holds the accounts, so every
sign-up, profile and saved job made since it was taken is lost for good, and accounts
deleted since come back.
