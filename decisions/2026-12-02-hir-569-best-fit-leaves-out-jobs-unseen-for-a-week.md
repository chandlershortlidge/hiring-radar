## 2026-12-02 — Best fit and match_profile leave out jobs unseen for over 7 days; the 30-day close stays (HIR-569)

**The rule.** The dashboard's "Best fit" and the match_profile tool rank only jobs we saw
listed in the last 7 days (`SEEN_DAYS`, in app/fit.py and web/src/profile.js), on top of
the existing rule that they rank only jobs first seen in the last 30 days. A job unseen for
longer is still open: it stays in the job list, the counts, the charts and search_jobs.
Nothing is closed or deleted.

**The 30-day close is the intended rule.** A job known only from a search source or a hand
add stays open 30 days after its last sighting
(decisions/2026-12-01-hir-533-search-and-manual-jobs-open-30-days.md). That stands: closing
at 7 days would close live search-only jobs a week after they were posted, because the
search sources stop re-finding a posting at a fixed age. So "open" and "worth offering as a
fit" are now two different questions, answered by two different numbers.

**What the daily data-quality audit measures (HIR-490).** Its "Stale" figure (share of
open Berlin / Remote (EU) jobs last seen more than 7 days ago, from search_jobs) is no
longer expected to fall under 5%: under the 30-day close a live search-only job can sit in
it for up to three weeks. Its target changes to match what this rule guarantees:
- match_profile returns no job last seen more than 7 days ago (target 0), and
- search_jobs(window="open") returns no search-only or hand-added job last seen more than
  30 days ago (target 0).
The old 7-day open share is still recorded on the scoreboard for the trend, without a
target.

**How to undo.** Set `SEEN_DAYS` very high (or drop the `seen_lately` / `seenLately` call
in match_profile and the dashboard's `bestFitList`). Nothing is re-read or deleted.
