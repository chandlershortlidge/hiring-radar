## 2026-12-16 — A short summary that asks for nothing shows the skills its work names (HIR-920)

Chandler, 16 Dec, asked "should we read skills from the summary's description of the work
when it lists no requirements?", with the option "about 120 blank jobs would show skills,
marked nice-to-have, so match scores don't change": "Yes".

**Rule.** Some job boards give a paragraph or two instead of the posting. When such a text is
short, asks the candidate for nothing (decided in code, from the wording, in English, German
and Dutch) and its ordinary reading finds no skill, the model is asked one more question:
which skills does the work name? Those are stored as nice-to-have, never as required,
whatever the model answers, and only when the quoted words contain the skill's name.

**Why a second question and not a changed first one.** The first request stays the same for
every posting, so no other posting can read differently. It also leaves alone the summaries
that already show skills: about 90 open ones have skills from the work marked required
today. Turning those into nice-to-have would change their match scores, which is not what
was approved.

**What is re-read.** Only open short summaries with no skill stored. Every other job keeps
its reading, and its record still names the version that made it.

**Known conflict.** golden_129 is such a summary and its answer key says "no skills", from
before this rule. It is left as it is here; its skills now count as extras in the eval.

**Undo.** Revert the pull request. That changes the version stamp back, and the next run
re-reads the jobs whose stamp differs.
