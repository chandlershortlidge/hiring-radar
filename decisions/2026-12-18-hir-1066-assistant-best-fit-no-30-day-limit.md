## 2026-12-18 — The assistant's best-fit list ranks every open job, as the site's Best match does (HIR-1066)

**What:** the assistant tool `match_profile` no longer leaves out open jobs first seen more
than 30 days ago. It ranks the same jobs as the site's Best match: every open job the
filters keep (the site orders at most the 200 newest of them; the tool has no cap).

**Why:** the site dropped its 30-day limit on 3 Dec (HIR-604; the city page spec, §8a:
"with a daily poll the feed is the window"), but the tool kept it while its description
said "as on the dashboard". For Berlin AI engineers on 17 Dec that left out 39 of 111 open
jobs, two of which would have been in the tool's top ten. The ticket recommended making
the two agree rather than only rewording the description. A job that is no longer
advertised is closed by the dead-posting rules (HIR-739), so an old open job is a live one.

**Replaces:** the last sentence of the 12 Dec entry
(decisions/2026-12-12-hir-739-dead-postings-close.md), "The 30-day 'first seen' limit of
Best fit stays", which was written after the site had already dropped the limit; and, for
the tool, the 30-day rule of 20 Nov (decisions/2026-11-20-hir-391-newest-default-best-fit-30-days.md),
which the site had already left behind.

**Undo:** revert the pull request; the tool then ranks only the last 30 days again.
