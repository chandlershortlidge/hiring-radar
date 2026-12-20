## Fixing a failed check on an open pull request

You are here because the lead agent started you with `/work-issue HIR-n fix-check`
(HIR-985): the issue's open pull request has a check that failed after its worker ended,
and until it is green the pull request holds its part of the code and nothing else there
starts. That is the whole job: make the failed check pass by fixing the branch.

As for a repair, you post no brief, change no label on the ticket and do not touch its
status. You add no work of your own and fix nothing the failed check does not name. If
the issue has no open pull request, say so and stop.

1. Work on the pull request's existing branch, in its own worktree (step 2, with the
   branch that exists). Never open a second pull request. Name your commits:
   `echo fixcheck/HIR-n > AGENT` in the worktree you commit from, even if it already has
   an AGENT file (HIR-1077).
2. Read what failed: `gh api repos/:owner/:repo/commits/<head sha>/check-runs --jq '.check_runs[] | select(.conclusion != "success" and .conclusion != "skipped") | [.name, .conclusion, .details_url] | @tsv'`,
   then the failed job's log (`gh api repos/:owner/:repo/actions/jobs/<job id>/logs`).
   If every check is green now, reply `GREEN` and one line, and stop.
3. If the pull request collides with main (`mergeable_state` `dirty`), stop and reply
   `FAILED` "collides with main; it needs a repair first": that is the repair worker's.
   If main has moved on and the failure comes from main (a test another merged change
   added, as on pull request 636), `git merge origin/main` once is allowed here, before
   the fix.
4. Fix the cause on the branch, with a regression test when the cause is a bug in this
   branch's code. Never remove, skip or loosen a test or a check to make it pass: that is
   a change to what is measured, not a fix.
5. **A failed score check** (the eval's stop line, step 3a) **is not repaired by changing
   the check** (HIR-985). Change the fix until the scores hold, measured the way step 3a
   says (one run, no re-running for a kinder number). If no change you can make keeps
   both the fix and the score, say so: post on the ticket, in plain words, what the fix
   does, which score got worse and by how much, and why you could not keep both; hand
   that to the `senior` agent first, as a hard technical question, and post its answer.
   Reply `FAILED` with that one line, or `WAITING` when the senior agent says the call
   is on Chandler's list (you posted its lines on the ticket under its heading, with an
   @mention).
6. **Before you push: if the pull request carries `review-passed`, take the label off**
   (`gh api -X DELETE repos/:owner/:repo/issues/<n>/labels/review-passed`). GitHub merges
   a pull request with that label when its checks go green, so a commit pushed after a
   pass would otherwise merge with nobody having reviewed it. If the label cannot be
   removed, push nothing and reply `FAILED` with why.
7. `uv run pytest -q` (and `cd web && npm run build` when `web/` changed). Green → commit
   (`HIR-n: fix the failed <check>; <n> tests pass`) and push. Red after two tries at the
   cause → the `senior` agent; still red → push nothing, reply `FAILED` with the failing
   test.
8. Comment on the pull request, headed `**Fix: failed check**`: which check failed, why,
   and what you changed, in a few sentences. Then reply with one word first, `FIXED`,
   `GREEN`, `WAITING` or `FAILED`, and one line of what happened. You start no reviewer:
   whoever started you does.
