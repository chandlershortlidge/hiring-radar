## 2026-12-01 — the eval runs once per extractor change, and the two ranking scores no longer stop a merge (HIR-184)

**The question.** The extractor's version stamp is one hash of its prompt, its tool
schema, its model and the skill list, and the eval gate wanted a run of exactly that
stamp. So a branch that changed only the prompt had to re-run the dev eval each time
another pull request changed the skill list and merged first: three runs for one prompt
change on 5 Nov (HIR-178), and six practice runs committed on 11 Nov alone. The same day,
Chandler cleared a stop on the top-ten-skills score (0.833 → 0.767) by merging, because
across four runs on 20 postings that score ranged 0.700–0.833, wider than the 0.02 line.
That clearance was never written down.

**What was decided** (Chandler, 16 Nov, in the project chat and confirmed in voice):

1. **The eval runs once, at the end, on a branch brought up to date.** The author runs it
   as the last step before opening the pull request. If the main line has changed the
   extractor or the skill list since the branch was cut, the author brings the main line
   in once, right before the run, so the run measures this change on top of today's
   extractor. After that the run is never repeated because someone else's extractor or
   skill-list change merged in the meantime: the reviewer accepts it and the CI check
   already does (it asks only that the pull request adds a dev result).
2. **The two ranking scores — `top10_overlap` (top-ten agreement) and `rank_spearman`
   (rank correlation) — stay in the table but no longer stop a merge.** Their drop is
   shown, unflagged. The 5 Nov clearance is the precedent: one slot of ten in the top ten
   is 0.033 of the score by itself, and the score's own run-to-run spread was 0.13 —
   six times the 0.02 line. Every other skill score keeps the 0.02 line; the per-Golden
   attribute scores keep the flipped-Goldens rule (HIR-164).
3. **The table says when the skill list differs between the two runs it compares.** A
   cheap stand-in for real attribution: a reader then knows part of the delta may have
   arrived with a skill-list change rather than with this branch.

**Why.** A re-run caused by someone else's merge measures someone else's change a second
time and teaches nothing about the branch; it also adds another draw from a noisy score,
which is how the 5 Nov false stop was made. The ranking scores compare the order of skills
by frequency over the whole dev set, one number per run, so a single skill swapping places
moves them more than the stop line; a hard stop on them pinged Chandler on noise.

**What it costs.** No re-run means no attribution: when another extractor change merges
while this pull request waits, the next pull request's baseline is missing one of the two
changes, and its delta mixes them. The table's skill-list line flags the commonest case.
The real fix is separate version stamps for the prompt and the skill list, scored
separately (option 2 in the ticket); Chandler parked it for after launch because a
collision costs cents and scores have been stable. Filed as a follow-up.

**How to undo.** Take the two metric names out of `RANK_METRICS` in
`scripts/eval_table.py` to put them back on the 0.02 line, and restore "re-run when the
version moved" in AGENTS.md "The eval gate".
