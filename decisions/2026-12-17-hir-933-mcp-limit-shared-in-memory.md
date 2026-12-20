## 2026-12-17 — The AI-assistant request limit is counted once for both server processes, in shared memory (HIR-933)

The request limit in front of the AI-assistant connection (HIR-444: per connection, new
connections per address, and a ceiling per address) was counted in each server process's
memory. The live site runs two processes (HIR-801), so a visitor whose requests landed on
both got about twice the allowance: 120 new connections a minute from one address instead
of 60.

**Where the count lives.** One small SQLite file that both processes open, on the
machine's RAM disk (`/dev/shm`), one file per job database. Not a table in the job
database, for three reasons:

- The privacy policy says a visitor's IP address "is used only briefly in memory to limit
  too many requests from the same address and is then discarded". A RAM disk keeps that
  true; a table on disk would make it false.
- A request never waits on the polls' writes to the job database.
- No migration and nothing in the nightly backup: the counts are worth nothing after an
  hour, and losing them (a reboot) only gives everyone a full allowance.

**What is stored.** No address and no connection id in plain form: a one-way hash of each,
with a token count and a time. Rows idle for over an hour are deleted.

**If the file cannot be used**, each process falls back to counting in its own memory, as
before, and says so once in the log: the limit loosens to the old doubled one, it never
switches off and never refuses a request because of the file.

**Not changed.** The limits themselves, the answer a refused client gets, and the sign-in
email limit (HIR-866).

**To undo.** Revert the pull request. The file in `/dev/shm` can be left; a reboot clears it.
