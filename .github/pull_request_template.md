<!-- If this PR changes the agents' own rules — anything under .claude/, AGENTS.md, this
template, .github/workflows/, scripts/rules_gate.py, scripts/merge_reviewed.py,
scripts/eval_gate.py, scripts/eval_table.py — nothing
special is needed from you (HIR-610): the "Rules gate" check labels it `rule-change`, it
merges after review like any other PR, Chandler is told the same day on the Risky merges
ticket, and one command undoes it. Do not write a "Did you authorize these?" block.

Two kinds of PR need Chandler's yes on the ticket, given before the work (AGENTS.md
"What Chandler is asked", "the two path stops" and "Chandler approves ahead, never at
merge", HIR-656): one that deletes stored jobs, and one that changes how the score is
measured (the labelling guide, the extractor's instructions, the eval's rules and stop
lines, the Goldens). Open such a PR only when the ticket carries the label `approved` and
an Authorized section; then say in the first line of this description which stop it is
and that the ticket is approved. It merges after review; he never merges. Without the
approval, do not open the PR: ask on the ticket first, with the recommendation to approve
(AGENTS.md "Big calls come in two kinds"), one sentence each, plain words, no ticket ids:

**Recommend:** <what to do>.
**What it is:** <one sentence>.
**Why:** <one sentence>.

Any other PR says nothing about this.

If this PR removes a test or adds a skip/xfail, the reviewer writes the "Did you authorize
these?" block here; you do not write it. It does not wait for Chandler (HIR-630): when the
ticket explains why each test goes, it merges after review and he is told the same day;
when it does not, it is sent back to you. -->

## Decisions taken

<!-- Only judgment calls (AGENTS.md "Deciding alone vs. stopping"). One sentence each:
what, why, how to undo. Plain words — a reader who hasn't seen the code should be able
to say "fine" or "no". Mechanical choices don't belong here. "None" is a valid answer. -->

## Decided for you

<!-- Small calls on Chandler's list that the senior agent decided so he was not asked
(AGENTS.md "What Chandler is asked", "Small calls"), and recommendations he would only
have approved, which it took for him (same section, "A recommendation to approve is
decided, not asked"). One line each, copied unchanged from
the senior agent's reply: what was decided, why, how to undo it. No file or function
names: the Monday summary prints these lines as they are. "None" if there were none. -->

## Needs Chandler

<!-- Only items on the big side of Chandler's list (AGENTS.md "What Chandler is asked")
that are still his and block the merge, each as the senior agent wrote it under its heading: **To approve**
(three lines: Recommend / What it is / Why) or **To think about** (the full question, with
options and what he would learn). Also posted on the
Linear issue with an @mention. Anything else goes to the decider, not here. "None" if
nothing blocks. -->

## Escalations

<!-- Every question handed to the decider or the senior agent (AGENTS.md "Escalate to a
stronger agent before a person"), one line each: who asked, what, what was answered.
"None" if there were none. -->

## Follow-ups

<!-- Things worth knowing that do NOT need an answer. Never phrase these as questions.
Two lists, in this order; "None" is fine for either. -->

**Changes what you'd see** — anything that alters the chart, the job list, a count, or
which jobs get in or out. One line each, with the ticket it was filed as.

**Internal** — refactors, test gaps, docs, tooling. One line each, with the ticket.

## Eval (dev)

<!-- Required when the diff touches app/extract.py or taxonomy/skills.json, and only then
(AGENTS.md "The eval gate"). Delete this whole section otherwise.

Paste the output of `uv run python scripts/eval_table.py <run_id>` verbatim, and commit
the evals/results/<run_id>/ directory in this PR — that run is the baseline the next
extractor change is measured against.

Or, if `scripts/eval_table.py --version-check` said MATCH: paste its two version lines and
say the run was skipped because the committed baseline already scored this extractor.

Either stop line is a refusal, not a question (HIR-610) - a per-Golden attribute score
(seniority, German, degree, production) that lost more than 2 Goldens, or a skill score
down more than 0.02 (the two ranking scores' drop is shown but never stops it, HIR-184), or
a skill from the answer keys' top ten that the model's top ten holds in at least 2 fewer
readings than the baseline (a fall of one reading is not a stop, HIR-135). Run the
eval once, at the end; don't re-run it because another such PR merged first. Say so here
and don't merge: the reviewer sends the PR back with the table, and the fix is yours (a
change that keeps the score, or a ticket if you think the stop line itself is wrong). The
"Goldens worse / better" column is what decides the attribute rows; their delta is context,
so don't read a 0.05 move there as a regression - it is one posting (HIR-164). -->

## Testing

<!-- What you ran and what it said. Commands and their result, not "tests pass". -->

## Risk

<!-- What could break, and what is outside the blast radius. "None" needs a reason. -->

## How to revert

<!-- The steps back out: a plain revert, or the migration / config / data that has to be
undone with it. -->
