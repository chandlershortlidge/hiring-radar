## 2026-12-17 — The sign-in limit per visitor address is counted in the database, as a hash kept for an hour (HIR-866)

The limit of 20 sign-in emails an hour from one visitor address was counted in each server
process's memory. The live site runs two processes, so one address could get about 40. The
count now lives in the database, where both processes see it.

**What is stored.** Not the visitor address: a one-way hash of it (SHA-256 with a fixed
prefix), with the time of the request. Rows over an hour old are deleted by the next
sign-in request, since the limit only reads the last hour. The old rule was "addresses are
never stored"; it becomes "only a hash, for about an hour". The server's own log files
already keep the plain address for 14 days (privacy policy, "Server log files"), so this
adds nothing a reader of the database could not already learn there. A plain hash of an
IPv4 address can be reversed by trying all of them; that is accepted for the same reason.

**Not changed.** The limit itself (20 an hour per address, 5 per email address), the
answer a refused visitor gets, and the AI-assistant request limit (HIR-933).

**To undo.** Revert the pull request; the table can stay or be dropped (the migration's
header says how).
