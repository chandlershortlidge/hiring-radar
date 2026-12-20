## 2026-12-19 — Ads, staff-training, web, onboarding, product-owner and AI-trainer titles leave the AI families (HIR-1226)

The data-quality audit of 2026-12-19 named seven jobs in the wrong track. Same rule as
before: the title decides. "Leaves" means the software engineer track, which is collected
but not shown.

**Titles that leave.** "Paid Acquisition" (4588), a title that opens with "Learning
Architect" (4615), "Marketing Web Developer" (4655), "Technical Onboarding Engineer" (4647),
a title that opens with "Produktverantwortliche(r)", product owner (4104), and "Freelance AI
Trainer", even when the title also names an ML engineer (3934).

**Title that becomes forward-deployed engineer.** "AI Customer Engineer" (4581), who builds
prototypes with customers. A team called "AI Customer Engineering" does not count.

Stored jobs move through the repair workflow with `scripts/refamily_jobs.py` (dry run first).
Undo: revert the pull request, then run the repair again, which moves every job back.
