## 2026-12-15 — A job stored with only a board's summary gets its full text from another publisher, on a strict match (HIR-667)

About 290 open jobs hold two paragraphs a job board wrote itself (mostly JobLeads) instead of
the posting, and are read into 0 to 2 skills. Chandler approved replacing that text and
reading the jobs again (6 Dec, and again 15 Dec).

**Source.** The Google-for-Jobs feed we already pay for, one search per job. In a sample of 20,
only about 5 employer pages would open for a script, so no page is fetched. The company boards
we already poll were left out as a second source: a job on one of them is already stored in
full, and the matcher compares with stored jobs first.

**A wrong text is far worse than a blank job.** A result counts only with the same employer,
place, rank and role, no level number the summary does not state, no other pay, not an older ad,
and at least 75% of the summary's telling words in the text. Two different jobs that both fit
means neither. The thresholds were set on 183 real thin jobs compared with their employers'
full boards (about 10,000 postings): 27 matches, each checked by title, team and shared details
and right; with the right posting taken away, no job matched a wrong one (0 of 141). They were
tuned on these same jobs and on employers' own postings, never on a real answer of the feed, so
the first dry run is the real test: read its matches before applying.

**A job that turns out to be another stored job is only reported.** Nothing is copied, merged
or deleted.

**Requests share the polls' cap of 5,000 a month.** The 31 daily searches use about 943 a
month; 961 are set aside for them. A repair over all thin jobs is about 280 once. The daily
step may send 40 a day, so at most 1,240 a month. It is off until the first dry run shows how
often a full text is found.

**Undo.** One job: `scripts/fill_full_texts.py --undo <id> --apply`. All: the statements at the
top of migration 049.
