## 5c. Review and merge, before the run ends (autopilot only, HIR-124)

**Skip this whole step if a `/work-issue-orchestrator` started you** — the orchestrator
reviews and merges your PR itself, and two reviewers on one PR is worse than none. Skip
it for an `attended` issue too: those always wait for Chandler.

Otherwise, an autopilot run finishes the job rather than leaving a PR for something else
to notice. There is no timer and no scheduled cloud reviewer; if you don't do this, nobody
does.

1. Wait for CI on the PR's head commit: poll
   `gh api repos/:owner/:repo/commits/<head sha>/check-runs --jq '.check_runs[] | [.name, .status, .conclusion] | @tsv'`
   until every check is `completed`.
2. First the paperwork: the "Paperwork" check among them must be green. A red one names
   each fix in its log (`gh api repos/:owner/:repo/actions/jobs/<job id>/logs`); make
   them, push or edit the body, and wait again. Then the **`bug-hunter`** subagent
   (`.claude/agents/bug-hunter.md`, HIR-1036) with the PR number and nothing else. Its
   reply starts `CLEAN`, `SENT BACK` or `NEEDS CHANDLER`; the last two are handled as the
   reviewer's verdicts of the same name below, and no reviewer starts. On `CLEAN`, start
   the **`reviewer`** subagent (`.claude/agents/reviewer.md`) with the PR number and
   nothing else. Every fresh reviewer below is preceded by a fresh bug hunter the same
   way, and a reviewer's `NO HUNT` means one was skipped: hunt, then review. It has fresh context and has not seen your work — that is the point, and
   it is why this does not count as merging your own PR. It fetches the ticket itself from
   the issue id in the branch name and checks the PR against the ticket's "Done when" list
   (HIR-137), so it needs nothing from you: do not summarise your work to it, do not paste
   the issue's labels or its "Done when" list, do not tell it what you concluded, and do
   not argue with its verdict.
3. Its reply starts with the verdict:
   - **`MERGED` / `MERGING`** — done. It labels the PR `review-passed`, merges it when the
     checks are already green, and otherwise leaves it to GitHub's merger, which brings
     the branch up to date in its turn and merges it when the checks pass (HIR-157,
     HIR-262, HIR-1100). "Merging" is a
     normal end state to report. If it says "merge refused by the session's safety check;
     setup step missing", the PR still merges through GitHub; pass that sentence on
     verbatim in your reply, once.
   - **`SENT BACK`** — the fixes are in its PR comment headed `**Review: sent back**`. The
     first time, do them now ("Fixing a sent-back PR" in SKILL.md), wait for CI, and start a
     **fresh** reviewer — never the same one, and never with your account of the fixes.
     The second time, the fix is not yours: start a fresh subagent on Opus
     (`model: "opus"`, the ladder in AGENTS.md if it is unavailable) with the prompt
     `/work-issue HIR-n` and nothing else; it finds the sent-back PR and fixes it on the
     same branch. Then the fresh reviewer. The reviewer counts
     the rounds; after the second send-back a third failure comes back as `NEEDS
     CHANDLER` with no @mention.
   - **`NEEDS CHANDLER`** — leave the label alone and say so in your final reply. If it
     says "label refused by the session's safety check" (HIR-942), the review passed and
     only its label was blocked: post one comment on the PR starting
     `**Lead agent: label refused**` (the lead agent skill's step 5 has the line) and
     start no second reviewer; the lead agent's next round does that.
   - **`HELD`** — fixes-only mode is on (HIR-341, AGENTS.md "The lead agent") and this
     ticket is not a bug. The PR passed review and stays open with no label until
     Chandler turns the mode off; the lead agent then starts a fresh reviewer. Add no
     label, start no second reviewer, and say so in your final reply.
   - **`NO TICKET`** — the reviewer's session had no way to open the ticket, so no review
     took place (HIR-306). Start **one** fresh reviewer, with the PR number and nothing
     else. You never hand it the ticket's text, labels or "Done when" list yourself: you
     are the author. If the second says `NO TICKET` too, stop: add no label, and say in
     your final reply that the PR is unreviewed because no reviewer could open the
     ticket. The lead agent's next run opens the ticket itself and reviews it.

If you cannot get this far — CI never goes green after your fixes, the reviewer can't be
started, the run is stopping for a NO RULE (a `NO TICKET` is none of these: it is left
unlabelled, above) — **label the PR `needs-chandler` yourself and
say in your final reply that the PR is unmerged and why**. @mention Chandler only for a NO
RULE; the rest reach him in the Monday summary. A PR left with no label and no reviewer is
the one outcome this step exists to prevent.
