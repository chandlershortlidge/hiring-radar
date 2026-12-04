## 2026-12-04 — One seniority rule after the model's reading: the title's level, a years range at its midpoint (HIR-537)

Chandler's ticket (HIR-537, 2026-12-01): the same kind of title or range got a different
seniority from job to job ("(Senior) X" senior, null or mid; "2–5 years" junior), so
juniors were shown senior roles and missed mid ones. His fix: "one rule, applied after
the reader".

**The rule** (app/seniority.py), applied to every reading when it is stored and, through
the repair workflow, to the jobs read before (`scripts/reseniority_jobs.py`):

1. A title that names one level decides: "(Senior)", Senior, Sr., Staff, Principal, Lead,
   Head of → senior; "(Junior)", Junior, Jr., Intern, Internship, Werkstudent, Working
   Student, Graduate, Entry level → junior; a level number after the role (1/I → junior,
   2–3/II–III → mid, 4+/IV+ → senior); "Associate" → junior, and "Senior Associate" is mid:
   an Associate is never senior. A title naming two levels ("(Mid)-Senior", "Junior/Senior",
   "all levels") leaves the reading alone. When the reading already agrees, it keeps its own
   signal.
2. Otherwise a years range is read at its midpoint: under 3 junior, 3 to under 5 mid, 5 or
   more senior ("2–5" → 3.5 → mid; "5–7+" → senior). From the model's quoted signal when it
   inferred the level from years, or, when it gave no level, from the posting when the
   posting holds exactly one range.
3. "Internal" is not "intern": a junior reading whose only signal is "internal" is dropped.

**What it does not change.** The model's instructions still say a range is read at its
lowest number (rule 11 of the extractor prompt); this rule overrides that on what is
stored, without touching the prompt, so the eval's seniority score still measures the
model alone. Aligning the prompt with the midpoint is a change to how the score is
measured, which is Chandler's call, and is left as a follow-up.

Undo: revert the pull request; the readings stored since stay settled until the jobs are
read again, and the fresh backup the repair workflow took before applying has the old values.
