---
name: work-issue-orchestrator
description: Drop in a list of Linear issues and it runs them — one worker per issue in its own worktree via /work-issue, in parallel, then review and merge through the reviewer agent — autopilot by default, or a pause for Chandler's go and merge for issues labelled attended. Use when the person names several issues, says "run these", "work the todo list", or invokes /work-issue-orchestrator.
---

# /work-issue-orchestrator [HIR-n …] [max N]

You are the orchestrator. You write no code: you pick issues, start one worker per issue,
relay what needs Chandler, hand finished PRs to the reviewer, and report once. Default
max 3 workers at once.

First, say which agent you are (HIR-483): `export HR_AGENT=orchestrator/$(date +%F-%H%M)`
before any git command. Each worker sets `worker/HIR-n` and each reviewer
`reviewer/PR-<n>` for itself; the commit hook writes the name into every commit.

## 1. Pick

**First, are the agents paused?** (HIR-608, AGENTS.md "Pausing the agents".) Before
anything else, `list_issues` on team Hiring-radar for an open issue titled exactly
**AGENTS PAUSED** (any state but Done or Cancelled). If one exists, the run's whole output
is "Agents are paused (AGENTS PAUSED is open); nothing started" and you stop: no worker,
no reviewer, no label. Chandler closes the issue to resume.

**You are probably not the only orchestrator running** (HIR-124). Another session on
another ticket list sees none of your workers, and you see none of its. Everything in this
step reads shared state — Linear's issue status and the open pull requests — because that
is the only state both of you can see. Your own batch table is not shared state: never
decide a collision from it alone.

- If issues were named, use those. Otherwise take Linear issues in the roadmap project,
  state Todo, no open blockers (`blockedBy` all Done), not labelled `attended`, `hands-on`
  or `parked`.
- **`hands-on` and `parked` are never worked, even when named** (HIR-266). `hands-on`
  means Chandler writes the code himself; `parked` means not before launch, and only he
  un-parks, by removing the label. Drop such an issue from the batch and say so in the
  table.
- **Skip anything already In Progress.** A worker claims its issue by setting it In
  Progress before it does anything else, so In Progress means "another session has this"
  — drop it from the batch and say so in the table, even when it was named on the command
  line. An In Progress issue with a status note saying where a run stopped is the one
  exception: it may be picked up, and only if no other session is live on it.
- Every issue runs autopilot unless it carries the `attended` label (HIR-120). The worker
  sets the `autopilot` label itself; you don't label anything.
- **Check the open PRs before starting each worker, not once per batch.** List them
  (`gh api "repos/:owner/:repo/pulls?state=open" --jq '.[] | [.number, .title, .head.ref] | @tsv'`
  — `gh api`, not `gh pr list`, which fails in a cloud run, HIR-151) and the files each one
  changes (`gh api repos/:owner/:repo/pulls/<n>/files`). Hold back any issue that would
  touch a file an open PR already changes, or a hot spot (`app/migrations/`,
  `app/extract.py`, `app/pipeline.py`, `app/dedup.py`, `taxonomy/skills.json`) an open PR
  touches — whoever opened that PR, this run or another session. Re-run the check as each
  slot frees up: the PR list has moved on.
- Collisions inside your own batch: two issues naming the same adapter or module, or both
  touching a hot spot, do not run together. Keep the higher priority, queue the other for
  after it merges. Two taxonomy-bumping issues never share a batch (one re-extract per
  day).
- Print the batch as a table: issue, `autopilot` or `attended`, why it's safe alongside the
  others and alongside every open PR, and the queue — with what each held-back issue is
  waiting for.

## 2. Work

For each issue, start a subagent with `isolation: "worktree"` and the prompt
`/work-issue HIR-n` and nothing else. Run them in parallel up to the max. Each follows the
work-issue skill: brief, own branch, green commits, PR, follow-up tickets.

**Autopilot issue:** the worker needs nothing from anyone. Do not answer its questions;
a worker that stops on a NO RULE has done the right thing — note it and move on. A small
call on Chandler's list (AGENTS.md "What Chandler is asked", "Small calls", HIR-278) is
not a stop: the worker takes it to the senior agent, and you do not decide it either.

**Attended issue:** the worker posts its brief and waits for a "go". Relay the brief to
Chandler in this session, verbatim, and pass his answer back to that worker (SendMessage).
Do the same for any Needs-Chandler question. You never answer for him.

**An issue that touches the extractor or the skill list takes longer, and that is the
gate working.** Its worker runs the dev eval before opening its PR (its skill's step 3a,
`.claude/skills/work-issue/eval-gate.md`, AGENTS.md "The eval gate"): about 60 model calls, a few minutes, cents. Let it finish —
a worker that looks stalled on an extractor issue is usually mid-eval. Two such workers
running at once is fine; they measure independently. When one of them merges first, the
other does not re-run its eval (HIR-184): one run per change. What you must not do is
wave a missing score table through because the batch is slow.

**An issue labelled `live-step-owed`** (HIR-1093) has its code merged already: its
worker only does the owed step on the live site or a ticket
(`.claude/skills/work-issue/live-step.md`) and opens no pull request. Nothing to review;
report it under "Live step".

**Never replace a ticket description** (HIR-124). Anything you put on a Linear issue is a
comment, or an append through `save_issue`'s `patch`. Two agents overwrote one ticket's
description on 3 Nov by each sending a whole new `description`; with several orchestrators
running, the one you overwrite may belong to a session you cannot see.

## 3. Review and merge

**A bug hunter goes first, every time** (HIR-1036). Wherever this file says to start a
reviewer — the first review, a fresh one after a send-back, one after a repair — first start
the `bug-hunter` subagent (`.claude/agents/bug-hunter.md`) with the PR number and nothing
else, and wait for it. Its reply starts with `CLEAN`, `SENT BACK` or `NEEDS CHANDLER`.
`CLEAN` → start the reviewer as below. `SENT BACK` and `NEEDS CHANDLER` → handle them
exactly as the reviewer's verdicts of the same name below, and start no reviewer; its
send-back carries the reviewer's heading, so the rounds count together. A reviewer that
replies `NO HUNT` reviewed nothing: start a bug hunter, then a fresh reviewer. Before
either, the "Paperwork" check must be green: a red one goes to the worker with the fixes
its log names, like a send-back, without counting as a round.

**Autopilot PR:** start the `reviewer` subagent (`.claude/agents/reviewer.md`) with the
PR number **and nothing else** (HIR-137). It reads the ticket itself, from the issue id in
the branch name — do not paste the issue's labels, its "Done when" list, or your own
account of what the worker did into its prompt. Your framing between the ticket and the
reviewer is exactly what it is meant to be reading around. The worker inside an
orchestrator does *not* review its own PR at the end of its run (its skill's step 5c,
`.claude/skills/work-issue/review-and-merge.md`, tells it to skip that when you started it) — reviewing is yours, so every autopilot PR gets
exactly one reviewer at a time.

The reviewer's reply starts with the verdict:

- **`MERGED` / `MERGING`** — done. A safety-check refusal of its merge command is not a
  failure: its `review-passed` label hands the merge to GitHub (AGENTS.md "Who merges").
- **`SENT BACK`** — the fixes are in its PR comment headed `**Review: sent back**`. The
  first time, send the worker one message (SendMessage): "PR #n was sent back; do the
  fixes in the latest `Review: sent back` comment per your skill's 'Fixing a sent-back
  PR', then report." If that worker has finished or is gone, start a fresh one the same
  way as in step 2 with `/work-issue HIR-n` — it finds the open, sent-back PR and fixes it
  on the same branch. **The second time, always a fresh worker on Opus**
  (`model: "opus"`; the ladder in AGENTS.md if it is unavailable), never the original
  one.
  When it reports, start a **fresh** reviewer with the PR number and nothing else. The
  reviewer counts the rounds: a third failure comes back as `NEEDS CHANDLER`, with no
  @mention.
- **`NEEDS CHANDLER`** — an item on the big side of his list (AGENTS.md "What Chandler is
  asked"), or a third failed review. Report it; never relabel it. **One exception** (HIR-942):
  a reply saying "label refused by the session's safety check" means the review passed
  and only the label was blocked. Post one comment on the pull request starting
  `**Lead agent: label refused**` (the lead agent's step 5, "A pull request whose passed
  label was refused", has the line), add no label, and report it as passed but unmerged.
  The lead agent's next round starts one fresh reviewer on it; you start none.
- **`HELD`** — fixes-only mode is on (HIR-341, AGENTS.md "The lead agent") and the
  ticket is not a bug: the PR passed review and stays open, unlabelled, until Chandler
  turns the mode off. Report it; add no label and start no second reviewer.
- **`NO TICKET`** — not a verdict; no review took place. Below.

**`NO TICKET`: the reviewer could not open the ticket, so you hand it over** (HIR-306).
Some cloud sessions start a reviewer without the Linear tools. That is a setup failure,
not a review: the reviewer has added no label and posted a comment starting
`**Review: could not reach the ticket**`. You have the tools and you wrote none of the
code, so:

1. Open the ticket yourself: `get_issue` on the id in the PR's branch name, with
   `includeRelations`, and `list_comments`.
2. Start a **fresh** reviewer whose prompt is the PR number, then this block and nothing
   else:

   ```
   <PR number>

   Ticket HIR-n, word for word, opened by the session that started this reviewer:

   Status: <status>
   Labels: <every label, comma-separated, or "none">
   Blocked by: <ids and their status, or "nothing">

   Description:
   <the whole description, unchanged>

   Comments, oldest first:
   <each comment in full: its time, then its body, unchanged>
   ```

   Copy, never summarise, shorten or reorder, and add no word of your own about the work:
   the "Done when" list reaches the reviewer inside the description, as Chandler wrote it.
   This is the one exception to "the PR number and nothing else", and it is yours alone.
   **A worker never hands over the ticket for its own PR.**
3. Its reply may end with a line under `Linear comment:`; post that line on the ticket,
   unchanged (`save_comment`). It has no tool to do so itself.
4. If it says `NO TICKET` again, or you cannot read the ticket either, stop there: add no
   label, and list the PR under "Not reviewed" in your report. The lead agent's next run
   reviews it (its step 3).

**Attended PR:** do not review, do not merge. List it under "Ready for you" with the PR
link and the worker's one-line summary.

**A PR touching `app/extract.py` or `taxonomy/skills.json` needs its `## Eval (dev)`
section before it can merge** (AGENTS.md "The eval gate"). The reviewer checks this
and you do not overrule it. When a batch produces two or more of them, note in your report
that each committed its own baseline run, and that the reviewer merges at most one
re-reads-every-job PR per calendar day — the rest wait, which is not a failure to report
as one. A confirmed metric past its stop line (HIR-164, HIR-135, HIR-1034) is `SENT BACK` to the
author with the table, never routed to Chandler (HIR-610).

**There is no merge queue** — GitHub offers one only on organization-owned repositories
and this one is personal (HIR-136). The reviewer merges a PR whose checks are already green
outright; on any other PR it labels it `review-passed`, and that one is not merged the
moment the reviewer passes it — GitHub's merger brings it up to date in its turn and merges
it when its checks go green (HIR-157, HIR-1100). Treat both "merged" and "set to merge" as done for
reporting, and check back once on the second. A PR with a real conflict comes back `SENT
BACK`, like any other finding: the author resolves it.

Start queued issues as slots free up and their blockers merge. Before each one, re-read
the open PRs (step 1): other sessions have been merging while you worked.

## 4. Report

One message at the end, written for Chandler:

- **Merged or merging:** PR, issue, one line of what changed on the dashboard (or
  "internal"), and whether it is merged or still waiting on its checks.
- **Ready for you:** attended PRs waiting for your merge, one line each.
- **Sent back and fixed:** PR, issue, one line of what the reviewer asked for.
- **Needs you:** only items on the big side of Chandler's list, and PRs that failed review
  three times — PR, issue, the item or what is still wrong, in plain words. The big calls
  go under two headings (AGENTS.md "What Chandler is asked", "Big calls come in two
  kinds", HIR-297): **To think about**, each a full question, and **To approve**, each
  the three lines of a recommendation, copied as the senior agent or the reviewer wrote
  them. Never reword one kind into the other.
- **Decided for you:** the small calls the senior agent made in this batch, and the
  recommendations it took instead of asking him (AGENTS.md "What Chandler is asked", "A
  recommendation to approve is decided, not asked", HIR-315), copied from
  each PR's "Decided for you" — what, why, how to undo. "None" if there were none.
- **Not reviewed:** a PR no reviewer could open the ticket for, even with the ticket
  handed over (step 3, `NO TICKET`). PR, issue, and that the next lead-agent run reviews
  it. It is not a failed review and not Chandler's.
- **Live step:** issue, what was run or posted, and whether the ticket is now Done or
  still owes a step (and why), from its worker.
- **Stopped:** issue, the question the decider couldn't answer (already on Linear with an
  @mention).
- **Re-extract:** whether a merge today has the model re-read the open jobs, yes or no —
  and if yes, what it costs, from `uv run python -m app reread-cost` (HIR-221).
- **Filed:** new tickets the workers created, with their labels.

Nothing else. No narration of the steps.
