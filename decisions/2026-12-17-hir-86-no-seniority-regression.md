## 2026-12-17 — the late-October drop in dev seniority was the answer keys, not the extractor; nothing to fix (HIR-86)

HIR-86 reported dev seniority falling from 1.000 (`x2-ee524a6720`, 27 Oct, re-scored) to
0.817 on the two 29 Oct runs (`x2-52603296d5`, `x2-2e0cac6944`), and suspected the HIR-69
change (production experience as a fourth attribute) of moving the model.

It did not. The two 29 Oct runs were scored against answer keys from before the 27 Oct
seniority relabel. That relabel (commit `005536a1`, "narrow the guide's inferred basis",
DECISIONS 2026-10-27) set golden_004, 005 and 015 to seniority null. It was made on the
HIR-70 branch and reached main only with pull request #24, merged 29 Oct at 18:32. The
HIR-69 branch, where the two runs were made, did not contain it, so its copies of those
three keys still said mid, senior and mid. The model said null on all three, in every
repeat of every run from 21 Oct to 5 Nov, before and after HIR-69.

Re-scoring every stored dev run from 21 Oct to 5 Nov against both sets of keys, with no
model calls (each figure is the mean over the run's three repeats):

| run | extractor | stored score | old keys | relabeled keys |
| -- | -- | -- | -- | -- |
| 20261021T101634Z | x2-6ebd98e191 | 0.817 | 0.817 | 0.967 |
| 20261021T114954Z | x2-ee524a6720 | 0.833 | 0.833 | 0.983 |
| 20261027T080458Z | x2-ee524a6720 | 0.850 | 0.850 | 1.000 |
| 20261029T110558Z | x2-52603296d5 | 0.817 | 0.817 | 0.967 |
| 20261029T122622Z | x2-2e0cac6944 | 0.817 | 0.817 | 0.967 |
| 20261101T100707Z | x2-7e68bbee42 | 0.967 | 0.817 | 0.967 |
| 20261103T174722Z | x2-5b6ff30617 | 0.983 | 0.833 | 0.983 |

On the same keys, the extractor before HIR-69 scored 0.967–1.000 and after it 0.967. The
whole difference left on the relabeled keys is golden_003 (labelled mid from "proven
experience building AI-driven or agentic systems"), which the model reads as null in one
to three of three repeats in every run since 21 Oct, so it predates HIR-69. The 27 Oct
run's 1.000 was that one posting landing right three times.

The held-out score (0.962) did not show the drop because the held-out keys were written
after the relabel, under the narrowed guide.

Decision: no prompt or schema change, no `extractor_version` bump, no held-out run. The
golden_003 wobble (and golden_017, which today's run, `20261217T063716Z`, also reads as
null) is the model missing "proven experience" as an inferred mid level. Changing that
would be a change to the extractor's instructions, which needs Chandler's yes first, so it
is out of this ticket's scope and recorded as a follow-up on its pull request. (Today's
dev seniority, on the larger dev set of 74 keys, is 0.932.)

To undo: delete this file; nothing else changed.
