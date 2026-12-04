## 2026-12-02 — Agents repair stored jobs at any count, through one checked workflow (HIR-574)

Chandler, 2026-12-02: "make sure all errors are fixed as soon as they are found. No waiting
for a second agent."

Until now a repair of jobs already stored ran only from the Mac, because no agent session
can log in to the server or the backups. Fixes to how new jobs are read shipped the same
day; the repairs of old jobs waited, sometimes for weeks (the UK-jobs cleanup closed
without running; the web-page-code cleanup waited from 22 Nov).

**Decision.** A GitHub workflow, "Repair stored jobs", runs one script from `scripts/`
against the live database using the deploy's existing server login. Through it, repairing
or replacing stored jobs is a small call at any count (AGENTS.md "What Chandler is asked",
item 4), so the daily audit and the lead agent run repairs without asking. Deleting stored
jobs stays big at any count.

**What makes it safe without a person.** Each run, before the live database is touched:
last night's backup must exist (the server's own "backup finished" marker under 26 hours
old, and a backup from that date in the bucket, asked with a date glob, per the 2026-11-03
rule on listings); the script is tried on a copy of the live database, and refused if the
copy has fewer jobs afterwards; and a fresh backup is taken just before the real run. The
text check for `DELETE FROM job` on the runner is the cheap first filter; the count on the
copy is the one that cannot be talked around, because it also catches a deletion that
happens inside code the script calls.

**Considered and not done.** An allow-list of approved repair scripts: it would put every
new repair back behind a merge by Chandler, which is the wait this removes. The scripts
still reach main through review like any code, and the dry run on the ticket shows what
will change before anyone applies it.

**How to undo.** Revert the item-4 wording in AGENTS.md to "up to 5", and the workflow is
again something only a person starts for larger repairs. An applied repair is undone from
the fresh backup it took, whose time is in its ticket comment.
