## 2026-12-16 — Contributor gigs, test automation, IT compute and programme managers leave the AI families (HIR-938)

The data-quality audit of 2026-12-16 named nine more jobs as filed in the wrong track.
Same rule and limits as before: the title decides, except for gig platforms, and every open
job that moves was read on its posting. "Leaves" means the software engineer track, which is
collected but not shown.

**Gig platforms.** Begun leaves by employer, like Alignerr (HIR-744): both stored postings
(4305, 2838) recruit paid contributors, and no careers board of its own was found. Prolific
leaves only when the title says "AI Training" or "AI Trainer" (4308). It hires its own staff
too (an AI Research Engineer was open on its careers board that day); we do not collect that
board, so such a job would reach us through a job board with no link to tell it from a gig.
Hiding a real job is worse than showing a gig.

**Titles that leave.** "Test Automation Engineer", unless "AI" stands directly before it
(4344, conventional test automation); "Linux Compute Engineer" (4296, an IT engineer); a title
that opens with "(Technical) Program Manager" (4357, and 495, which the ticket did not name),
even when its team is forward-deployed or applied AI engineering.

**Titles that change track.** "Data Scientist, Forward Deployed Engineering" is a data
scientist (4355): the words after the comma name the team. "Forward Deployed Data Scientist"
names the role and stays forward-deployed (HIR-649). "ML & Optimization Engineer" is an ML
engineer (4319).

**Kept, read on the posting text.** 2957 ("AI Test Automation Engineer"): the ticket listed it,
but HIR-688 had read and kept it, and its posting builds AI agents that check tickets and
turn test cases into tests. 1669 ("AI Test Engineer") builds AI test generation and agent
workflows. 1996 ("AI Native Engineer – Quality & Testing") builds production multi-agent
systems. Managers of forward-deployed engineers, and 2042 ("Senior Engagement Manager,
Forward Deployed Engineering"), were outside the ticket and keep their track.

**Not changed:** which postings are collected. A programme-manager title with the
forward-deployed words is still stored from every city, although the software engineer
track's own titles are kept only for Berlin and New York.

Stored jobs move through the repair workflow with `scripts/refamily_jobs.py` (dry run first).
Undo: revert the pull request, then run the repair again, which moves every job back.
