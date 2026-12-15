## 2026-12-15 — the top-ten check stops a merge only when a skill drops out of the model's top ten in two or more readings (HIR-135)

**The question.** The top-ten score (`top10_overlap`) asks how many of the ten skills the
answer keys name most often the model also puts in its own top ten. One slot is 0.033 of
the score, larger than the 0.02 stop line, so a single tie at tenth place stopped the
merge. HIR-184 (DECISIONS 2026-12-01) took the score off the gate entirely. That left a
real loss in the top ten with no stop at all.

**What was decided** (Chandler, 12 Nov, on the ticket; approved for building 15 Dec, in
chat, as part of the blanket yes on agent recommendations):

1. **The top-ten check is judged by skills lost, the way the attribute scores are judged
   by Goldens lost.** For each skill in the answer keys' top ten, count the readings
   (repeats) in which the model's top ten contains it, in the baseline and in this run.
   A skill whose count fell by **two or more** is lost, and a lost skill stops the merge.
   One reading's slip, usually a tie at tenth place, is shown in the table and does not
   stop it. The rule itself lives in `app/top_skills.py` (HIR-288); the table script
   calls it and does not restate it.
2. **Both runs are compared on the same number of readings.** When one run was read
   more times than the other, only the first readings both have are counted. With fewer
   than two readings on either side, no skill can fall by two, so the check cannot stop
   the merge, and the table says so.
3. **The overlap number stays in the table, unflagged.** It is still one number per run
   and still not judged on its own drop.
4. **Rank correlation (`rank_spearman`) stays reported and never a stop**, as HIR-184
   decided. The 0.02 line for every other skill score and the flipped-Goldens rule for
   the attribute scores are unchanged.

**Why.** A drop of one reading is the run-to-run noise HIR-184 described (the score
ranged 0.700–0.833 across four runs of the same extractor). A skill missing from two of
three readings is a pattern, not a tie. The case that prompted the rule, HIR-251: `apis`
was in the baseline's top ten in one reading of three and in none of the new run's, a
fall of one, which does not stop the merge.

**How to undo.** Put `top10_overlap` back to report-only by removing the skills-lost
check from `regressions` in `scripts/eval_table.py`, and restore the HIR-184 wording in
AGENTS.md "The eval gate", the reviewer rules and the PR template.
