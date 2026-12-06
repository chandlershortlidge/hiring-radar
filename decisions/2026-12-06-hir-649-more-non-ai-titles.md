## 2026-12-06 — More non-AI titles leave the AI families; "Forward Deployed" alone is FDE (HIR-649)

The daily data-quality audit of 2026-12-05 (HIR-646) found about 30 non-AI roles still in
the AI families after HIR-536, and two AI roles in the wrong AI family. Chandler's ticket
HIR-649 asks for the title rule of HIR-536 (decisions/2026-12-04-hir-536-customer-facing-
and-non-ai-titles.md) to cover them, and for stored jobs to move through the repair
workflow. Same rule, same limits: the title alone decides, and a non-AI title still stays
in its AI family when it names an AI/ML role outright ("Hardware ML Engineer").

**New non-AI words → the software engineer track:** hardware development / design
engineer; power systems, electronics, supply, delivery, conversion, PSU; thermal
management; high-speed communication / interconnect / SerDes, signal integrity; design
verification; accelerator, silicon or hardware validation; CAD; mechanical engineer; IT
systems / admin / infrastructure / support (the word "IT" only in capitals); SEO; Jura,
legal engineer(ing); DevSecOps; cloud, software or platform quality engineer; AI-trainer
gigs that name the expert they want ("Mac Expert").

**Marketing roles that name an AI role as their audience** ("Developer Growth Lead — AI
Engineer Acquisition") leave even though the title says "AI Engineer": growth lead and
developer growth are not engineering.

**"Forward Deployed" with no engineer word is Forward Deployed Engineer**, so "Forward
Deployed Data Scientist" (job 140, "you'll embed with customers") moves there from data
scientist. **"Reasearch"**, a misspelling, counts as research (job 852).

**Left alone on purpose.** "Quality engineer" alone: most stored titles with it are AI
evaluation roles ("AI Quality Engineer", "ML Model Quality Engineer"), so only the cloud,
software and platform kinds move. Two jobs the ticket lists cannot move by title: 3052 is
titled "Senior AI Engineer" (its text is game AI in Unreal Engine; the job is closed), and
3184 "Acceleration Engineer (ASIC) for AI Workflows" reads, in its text, as building LLM
agents for chip engineers, which is AI engineering. Moving either would need a per-job
override, which the check that every stored family matches today's title rule would flag.

**Narrowed after the first repair dry run (same day).** The dry run would have moved two
AI jobs, checked on the posting text: 998 "Founding engineer, AI on CAD geometry"
(geometric deep learning) and 2672 "Senior AI Legal Engineer" (builds the legal AI
product). CAD now counts only as the job itself ("CAD Automation Engineer", "CAD
Designer"). "Legal engineer" no longer counts, only "legal engineering" and "Jura". So
1911 "AI Legal Engineer", a lawyer role, also stays in AI engineer: its title is the same
as 2672's, and the title rule cannot tell them apart.

Undo: revert the pull request and run `scripts/refamily_jobs.py` again through the repair
workflow; it moves every job back.
