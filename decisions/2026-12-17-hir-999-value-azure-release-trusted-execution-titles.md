## 2026-12-17 — AI value consultants, Azure, release and trusted-execution engineers leave the AI families (HIR-999)

The data-quality audit of 2026-12-17 named six more jobs as filed in the wrong track. Same
rule and limits as before: the title decides, and every open job that moves was read on its
posting. "Leaves" means the software engineer track, which is collected but not shown.

**Titles that leave.** "AI Value Engineer" (4401, 3963): the work is business cases and
economic models. A title that opens with "Azure Engineer" (4389): the job asks for years of
running Azure accounts. "Engineer, AI-Powered Release" with nothing after it (4396): release
and developer tooling. "AI Systems Engineer" followed by "Trusted Execution" or "Secure
Execution" (4398, and 2584, which the ticket did not name): keys, identities and attestation.
2584 is the same EY role under another title.

**Title that changes track.** A title that opens with "ML Engineer" and names data science
only after a dash, comma or colon is an ML engineer (4402): data science is the team. One that
also says "Data Scientist" stays a data scientist.

**Kept.** "Azure AI Engineer", every other "AI Systems Engineer", "AI-Powered Release Notes"
and other product names. Celonis's value engineers (892, 893, 957, 3930) were outside the
ticket and keep their track; 892 and 893 build AI solutions for customers, 957 is closer to
consulting.

**The closest call** is 4389: it also builds the Azure search index that AI agents read from.
The ticket decides it by the experience the posting asks for.

Stored jobs move through the repair workflow with `scripts/refamily_jobs.py` (dry run first).
Undo: revert the pull request, then run the repair again, which moves every job back.
