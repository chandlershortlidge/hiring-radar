## 2026-12-18 — Languages are names only; the German filter is the visitor's switch (HIR-1143)

Chandler, in chat, 18 Dec 2026, 12:00–12:02 Berlin:

> "keep it simple. Just read the language itself and let the user enter the level if they
> want. It's not actually important to know they are learning B2 from B1 or whatever"
> "always show them more jobs in the beginning. If they put German on their resume then it's
> up to them to filter for jobs. Not us. Not right now. … It's either German or No German etc"

- **What the reader keeps.** From a CV or the typed box, only language names ("German",
  "English"). A level written beside a name is ignored. "No German" or "keine
  Deutschkenntnisse" still adds nothing.
- **Levels are the visitor's.** If the profile shows a level, the visitor fills it in. No
  reader ever guesses one.
- **The German filter is a plain switch:** show all jobs, or hide jobs that require German.
  It starts on "show all". Only the visitor changes it; a profile, a CV or a level never does.
- **Why.** Every new wording ("A2", "not at B2", "preparing for B1", "not very fluent") needed
  another rule, and three review rounds kept finding more (HIR-1063). Showing more jobs costs
  the visitor a glance; hiding a job they could do costs them the job.
- **Replaces** the level rules of HIR-790 and HIR-960 (a beginner level counted as not
  speaking German). HIR-1063 is cancelled and its pull request closed.

Undo: revert HIR-1143's pull request; the level rules return with it.
