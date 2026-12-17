## 2026-12-17 — The daily link check leaves alone a job its board listed today, and the Apply link is the likeliest live one (HIR-843)

**The change.** Two amendments to rule 2 of
decisions/2026-12-12-hir-739-dead-postings-close.md ("Link is dead"):

1. **A job a complete feed or a company's own board listed in the last 24 hours is not
   visited** (`LISTED_WITHIN_HOURS` in app/posting_check.py). That source lists every live
   posting, so it has just said the job is live, and it already closes the job 2 days after
   it stops listing it (rule 1). Before, the check opened the job's oldest link, often an
   expired StepStone or LinkedIn copy, and closed a job the employer's board had listed two
   hours earlier; the next poll reopened it and the next morning closed it again.
2. **The link the check opens, and the one the Apply button goes to, is the likeliest live
   one** (`apply_url` in app/queries.py): a complete feed's or company board's link first,
   then the most recently seen link, then the earliest sighting. Before, it was always the
   earliest sighting. The job list, the opened job, the clipboard export and the assistant
   tools all use this one link.

**What stays.** The check's purpose: closing dead jobs we know only from search sources
(JSearch, the Arbeitsagentur) or a hand add, which otherwise stay open 30 days. A board job
its board has not listed for over a day is still checked, at the board's own link. How long
jobs stay open, and what counts as a dead page, are unchanged.

**How to undo.** Set `LISTED_WITHIN_HOURS = 0` in app/posting_check.py to visit board jobs
again; make `apply_url` return the earliest sighting's link to restore the old Apply link.
