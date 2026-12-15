## 2026-12-12 — A job closes 2 days after its board stops listing it, or the day its link is found dead (HIR-739)

**The rule.** A job is closed, and so out of the job list, the counts, the charts and the
match ranking, when either check fails:

1. **Gone from its board.** A job a complete feed or a company's own job board lists is
   open while that source listed it in the last 2 days (`FEED_OPEN_DAYS`, was 3). The polls
   run daily (company boards twice a day), so one missed poll still does not close a live
   job; two missed days in a row do.
2. **Link is dead.** Once a day (`python -m app posting-check`, the 09:00 Berlin timer,
   after the 07:00 poll) the server opens the posting link of every open job first seen
   more than 7 days ago: the link the job list's "Apply" button goes to. A "not found" or
   "gone" answer (404, 410), or a page whose text says the posting is over (StepStone: "This
   job posting is no longer available"; `ENDED_WORDING` in app/posting_check.py, per job
   site), closes the job. The verdict is kept in `posting_check`, one row per job.

A closed job that any source lists again after the check reopens (the sighting is newer
than the dead link), and the next day's check looks at it again.

**What stays.** A job known only from a search source (JSearch, the Arbeitsagentur) or a
hand add still counts as open for 30 days after its last sighting
(decisions/2026-12-01-hir-533-search-and-manual-jobs-open-30-days.md). The ticket asked
for 2 days for every job and said to choose a longer limit if 2 days closes live jobs: for
these sources it would, because they stop re-finding a live posting at a fixed age, so
absence there proves nothing. The daily link check is what closes them when they are dead
(job 912, xHeron on StepStone, was one of these).

**The link check is polite.** One visit per job per day (a job checked in the last 20
hours is skipped), a normal browser's identity, a pause between visits, and a site that
refuses three visits in a row (401, 403, 429) is left alone for the rest of the run. A
refusal, an error or a timeout never closes a job.

**Best match ranks every open job again.** The rule that Best match and match_profile
leave out jobs not seen listed for a week
(decisions/2026-12-02-hir-569-best-fit-leaves-out-jobs-unseen-for-a-week.md) is removed,
as Chandler asked on this ticket: with dead postings closed, the job list's count and the
age sections now count the same jobs. The 30-day "first seen" limit of Best fit stays.

**What the daily data-quality audit measures (HIR-490).** Its targets become:
- no open job that a complete feed or a company board knows was last seen by it more than
  2 days ago (target 0);
- no open search-only or hand-added job last seen more than 30 days ago (target 0, as
  before).
The 7-day "stale" share is still recorded for the trend, without a target.

**How to undo.** Set `FEED_OPEN_DAYS` in app/queries.py back to 3; stop the link check with
`systemctl disable --now hiring-radar-posting-check.timer`, and reopen every job it closed
by emptying `dead_at` in `posting_check` (no job row is touched). The 7-day Best match rule
comes back by reverting its removal.
