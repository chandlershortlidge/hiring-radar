## 2026-12-10 — AI-training gig platforms leave the AI families by employer; systems administrators are IT; "Machine Learning Infrastructure" is ML platform (HIR-744)

The data-quality audit of 2026-12-10 found AI-training gig platforms' postings still in
the AI families: they pay people by the hour to write and grade AI training data, but post
the gigs with ordinary engineer titles ("Backend Engineer For AI Systems", "ML Scientist -
Adversarial Robustness", "Principal Python Engineer — ML Infrastructure"). Until now the
family was read from the title alone (HIR-536, HIR-719), and HIR-719 kept the Mercor
contract 3217 in the AI families for that reason, as a known limit.

**The employer now decides for gig platforms, and only for them.** A posting from
DataAnnotation, Alignerr, Outlier or Mercor (name compared without case or separators,
with an optional "Tech", "AI", "Corp", "Inc", "LLC" or ".com") goes to the software
engineer track, which is collected but not shown, whatever its title. Every other employer
keeps the title-only rule unchanged, so the limit HIR-719 recorded (a real employer whose
title hides a non-AI role) still stands.

**Mercor's own staff jobs stay.** Mercor also hires engineers and researchers for itself
(in-person in San Francisco and New York, salaried with equity), posted on its own careers
board. A Mercor job with any link on that board (jobs.ashbyhq.com/mercor) keeps its
title's family; Mercor postings anywhere else are its contract gigs ("Type: Contract",
"$60–$90/hour"). Of 16 stored Mercor jobs, the two gigs (3217, 1040) move and the 14
careers-board jobs stay.

**Two title words.** "Systems Administrator" (or "System Administrator") is IT work and
leaves the AI families even when the title names the AI team it looks after (3760, "AI
Engineering Ecosystem & Systems Administrator"). "Machine Learning Infrastructure" written
out is ML platform, as "ML infra" already was (3750, 1109, 1042); a research title keeps
research (528).

Why employer and not posting text: the employer is one stored field, the same on every
copy of a posting, and these four companies are gig marketplaces by trade. Reading the
text would reopen the title-only judgement for every employer.

**Not changed:** whether a posting is collected. The collector's place screen still reads
the title alone, so nothing is newly dropped. Turing ("via Turing") posts both contract
gigs and staff jobs and is not on the list; Scale AI (staff) is not either.

Stored jobs move through the repair workflow with `scripts/refamily_jobs.py` (dry run
first). Undo: remove the names from `_GIG_PLATFORMS` (and the words from
`_NOT_AI_EVEN_IF_NAMED` and `_ML_PLATFORM_EXTRA`) in app/ingest.py, then run the repair
again, which moves every job back.
