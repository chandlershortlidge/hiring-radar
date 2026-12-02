## 2026-12-02 — A failed or missed nightly backup reaches Chandler through the morning check's "needs you now" note (HIR-114)

Decided by the senior agent on 14 Nov as a small call (no cost, switched off by removing
the Linear key), recorded on HIR-114 under **Decided for you**. Built in this change.

**The one mechanism is the age of the last good backup.** `deploy/backup.sh` writes the
UTC time to `/var/lib/hiring-radar/last-backup-ok` as its last step, only after the upload
to the bucket succeeded. The caretaker's morning run (10:00 Berlin; the backup runs at
03:30) reads that file. Missing, unreadable, or older than 26 hours is a `backup_stale`
finding, and `backup_stale` is in the caretaker's urgent set: it is posted the same
morning as "Caretaker: needs you now", and again each morning while it lasts.

A failed backup (integrity check, full disk, upload refused) and a backup that never ran
(timer stopped, server off at 03:30) look the same from here: no new stamp. That is why
one check covers both, as the ticket asks. A healthy morning sees a stamp about 6.5 hours
old; one missed night makes it about 30.5.

**Not chosen:**
- A systemd `OnFailure=` unit: it fires on a failed run but never on a run that did not
  happen, so it would need a second mechanism for that.
- Backup age on the dashboard: it changes what visitors see, which stays Chandler's call.
- An outside dead-man's-switch service: a new third-party account is a credential
  decision for Chandler.

**Known limit:** a server that is entirely down posts nothing; the robot visitor check
covers that. A morning check that runs before the first backup after this is deployed
sees no stamp and posts once; the next backup clears it.

**Undo:** take `backup_stale` out of `URGENT` in `app/caretaker.py` (the finding is then
only in the Monday summary), or unset `LINEAR_API_KEY` on the server (nothing is posted).
