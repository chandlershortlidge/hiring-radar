## 2026-12-20 — Lower the recruiter same-title reworded repost limit from 0.3 to 0.1 (HIR-1235)

In HIR-965 we added `RECRUITER_SAME_TITLE = 0.3` in `app/dedup.py` so a recruiter's job taken
down and reposted with reworded sentences under the exact same title would still merge on the
recruiter's own board (`employer.is_recruiter_board`), without letting different clients' jobs
under one title collide. The 0.3 bar was set on 16 Dec 2026 assuming Clera's pairs reading up
to 0.22 were different jobs.

On 19 Dec 2026 a person read the real texts of the four same-title pairs kept apart below 0.3
on Clera's board (HIR-1179, repair run 50474655912). All four turned out to be the same role
reposted with its sentences reworded — same client, same duties, same pay:

- "Founding Engineer", San Francisco (0.261)
- "Founding AI Engineer", San Francisco (0.217)
- "Piping and Instrumentation Diagram (P&ID) Specialist", remote (0.175)
- "Platform Engineer (Kubernetes)", San Francisco (0.139)

Meanwhile, Clera's genuinely different jobs under one title (such as the four "Forward Deployed
Engineer" postings and the other "Founding AI Engineer" roles) read 0.01 to 0.04 alike.

**Decision.** Move `RECRUITER_SAME_TITLE` in `app/dedup.py` from `0.3` to `0.1`. That sits
between the two measured groups (0.01–0.04 for different jobs, 0.14–0.26 for reworded reposts)
with margin on both sides. The general text threshold (`THRESHOLD = 0.7`) for ordinary employers
and the `"via <recruiter>"` / unnamed-employer rules stay unchanged.

**How to undo.** Change `RECRUITER_SAME_TITLE` back to `0.3` in `app/dedup.py`; postings already
merged stay merged.
