## 2026-12-01 — A search-only or hand-added job counts as open for 30 days, not 60 (HIR-533)

**The rule.** A job we know only from a search source (JSearch, the Arbeitsagentur) or
from a hand add counts as open for 30 days after we last saw it. This replaces the 60 days
in DECISIONS.md "2026-10-18 — Open rule: complete feeds vs search sources". The rest of
that entry stands: a job a complete feed or company board lists is open while that feed
saw it in the last 3 days, and a search source re-finding a job must not keep a delisted
board posting open.

**Why.** Search sources are queried with a published-since limit (JSearch: the last week;
Arbeitsagentur: the last 30 days), so a live posting stops being re-seen at a fixed age,
and a hand-added posting is seen once. Absence there still proves nothing, but 60 days
kept weeks-dead postings on the dashboard and in match_profile: on 1 Dec, 47% of open
Berlin and Remote (EU) jobs had not been seen for over a week. Chandler judged on 20 Nov
(decisions/2026-11-20-hir-391-newest-default-best-fit-30-days.md) that a posting older
than 30 days is probably filled. 7 days, as the ticket asked, would close live search-only
jobs a week after they were posted.

**What moves.** The dashboard's open count, every chart's denominator, "What's rising"
(both compared periods), match_profile and the caretaker's daily city counts, together.
Nothing is stored or deleted: "open" is computed from the last sighting at read time.

**How to undo.** Set `MANUAL_OPEN_DAYS` in app/queries.py back to 60. Nothing is
re-read and nothing is deleted.

Decided for Chandler by the senior agent under HIR-315 (a recommendation he would only
approve); he can reverse it.
