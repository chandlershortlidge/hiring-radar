## 2026-12-18 — the reviewer replay counts a catch only for the right reason, and applies the live mix as a weight (HIR-1040)

- A replayed review catches a bug only when the grader says it names that bug (its case
  file's root cause or the same wrong behaviour) and its verdict stopped the merge for it.
  A stop for any other reason is reported apart, as "blocked, other reason". Why: on 17 Dec
  a block was counted as a catch, and most blocks were for something else; 13 of 14
  stopped changes became 5 or 6 of 18 bugs caught for the right reason.
- The live mix of clean to buggy changes (about 42 to 1 over 3 Nov–16 Dec) is applied by
  scaling the false-alarm rate, not by adding clean cases. Why: each replay session sees
  one change and nothing of the others, so the set's mix cannot prime it; the mix only
  changes what a false alarm costs. Adding ~580 clean replays would cost far more and
  measure the same thing.
- Two versions are compared bug by bug with an exact sign test on the bugs where they
  differ; a split with p of 0.05 or more is reported as noise.
- A live review's inputs come from its own record when the reviewer wrote one (HIR-1037);
  older ones are rebuilt: instructions and model at the merge-day main, round from the
  send-back comments, verdict from the final label. All 18 bugs were found after merge, so
  no live review is counted as catching one.

Undo: revert the pull request; the 17 Dec table (`run.py table`) is unchanged.
