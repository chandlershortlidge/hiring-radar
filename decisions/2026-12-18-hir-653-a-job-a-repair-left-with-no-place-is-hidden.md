## 2026-12-18 — A job a cleanup left with no place at all is hidden from the whole site; a hand-added job with no place still shows (HIR-653)

A cleanup that takes a wrong place off a job (for example a US-only remote role that had
been filed under Remote (EU), HIR-534 / HIR-647) can leave the job with no place. Until now
such a job vanished from every city and from Remote (EU), but still counted when no place
was chosen, as if it were open everywhere. Jobs 1181 and 1826 were like that.

**The rule.** A job the public may see has at least one place, or never had a place taken
off by a cleanup (no row in the table of places a cleanup removed). So:

- a job whose last place a cleanup removed is out of every public read: the all-places
  counts, the chart, the job list, its own page and the MCP tools;
- a job added by hand with no place, and nothing removed, shows as before (the HIR-395
  choice is kept);
- a job that still has a place keeps showing there, whatever else was removed.

**Why.** Leaving them in kept jobs in no market we track in the headline numbers. Hiding
every job with no place would also hide hand-added jobs, reversing HIR-395 without anyone
deciding it. The cleanup's own record is what tells the two apart. Nothing is deleted.

Decided by the senior agent as a small call (posted on the ticket as "Decided for you").

**To undo:** revert this merge (one command). The jobs come back in the all-places view
as before; no stored data changes either way.
