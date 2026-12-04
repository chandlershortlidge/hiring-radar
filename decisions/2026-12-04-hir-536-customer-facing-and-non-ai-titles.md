## 2026-12-04 — Customer-facing AI roles are Forward Deployed Engineer; non-AI roles with an AI word leave the AI families (HIR-536)

Chandler's ticket (HIR-536, 2026-12-01) and the daily data-quality audits of 2–4 Dec: the
job family was read from the title alone and put any title with an AI word into an AI
family, so DevOps, Android, data-engineering and AI-trainer gig postings were counted as
AI jobs, while customer-facing AI roles ("AI Solutions Engineer", "Applied AI Engineer")
missed the Forward Deployed Engineer track.

**Customer-facing AI roles → Forward Deployed Engineer.** Tried after the FDE words and
before the AI rows: solutions engineer or architect (up to a few words between, so "AI
Solutions & Customer Success Engineer" counts), applied AI/ML engineer or architect, field
(AI / applications) engineer, deployed AI engineer, customer AI engineer, and any engineer
title that says client- or customer-facing. This replaces the boundary of 25 Nov (HIR-408)
that kept "AI Solutions Engineer" where the AI rows put it.

**Roles that are not AI/ML work → the software engineer track.** DevOps, SRE, site
reliability; Android, iOS, mobile; frontend; data engineer, analytics engineer; PCB, STA,
static timing, chip design, physical design; support engineer, customer success; network
operations; cyber security, security research engineer; AI trainer, AI training, AI code
ranking, "get paid to". Unless the title also names an AI/ML role outright ("ML
Engineer", "Machine Learning Scientist", "AI Engineer", "Data Scientist", "Research
Engineer"): "Senior Machine Learning Scientist / Data Engineer" stays ML.

Why the software engineer track and not a new "other" family: it is the one non-AI family
the database already allows, it is collected but not shown and not read by the model, and
a new family would need a database change. These postings are stored hidden and read
later, like the rest of the track. The track's Berlin-and-New-York limit is not applied to
them: it holds only for titles the track's own pattern takes, so a title the built-in AI/ML
rule lets in is still collected in every place (`outside_track_places`), and nothing is
newly dropped from collection. Stored jobs are never removed: they only change family.

**Stored jobs** move through the repair workflow with `scripts/refamily_jobs.py` (dry run
first). The rules have no SQL copy in the migrations, unlike HIR-408's; the tests check the
migrations only on the titles these rules do not touch.

**Known limits.** Title only: a posting whose title hides the role ("AI Engineer –
Workstations", customer-facing in its text only) is not moved. "Security" alone is not a
non-AI word ("AI Security Engineer" stays). Undo: revert the pull request and run the
script again, which moves every job back.
