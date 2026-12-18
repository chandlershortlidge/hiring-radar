# Reviewer eval

Would the reviewer agent have stopped the bugs that actually shipped? This replays it,
blind, on merged pull requests whose bugs we know, and on clean ones as controls
(HIR-834). Run it before merging any change to `.claude/agents/reviewer.md`, and put the
table in the pull request.

## Run it

```bash
W=/tmp/review-eval                                      # checkouts, one per case; outside the repo
uv run python scripts/review_eval/run.py prepare --work $W
uv run python scripts/review_eval/run.py review <run_id> --work $W    # one model session per case
uv run python scripts/review_eval/run.py grade  <run_id>
uv run python scripts/review_eval/run.py table  <run_id>
uv run python scripts/review_eval/run.py cost   <run_id>
```

- `--cases 385,460` runs only those pull requests; try a change on two or three before
  paying for all twenty.
- `--reviewer git:origin/main` replays the instructions on main instead of this checkout,
  so the same command measures before and after a change.
- Needs the full git history (`git fetch --unshallow origin main`), `gh` and the `claude`
  command. A finished review or grade is never redone; delete its file to redo it.
- `prepare` can be run again at any time: it resets each checkout to its commit and
  removes anything an earlier session changed or left there. A checkout an interrupted
  run left half made, or one whose case now names other commits, is rebuilt; a case that
  fails is named and the others are still prepared.
- A run id belongs to one setup. `review` refuses a run id whose `run.json` names another
  agent, copy of the instructions, model or grader: take a new run id instead.
- A grader reply that cannot be read fails that case only; run `grade` again for it.
- Commit `results/<run_id>/` with the change it measured: it is the next change's
  baseline.

## What one case is

`cases.json` holds 20 cases: 14 merged pull requests that shipped 18 known bugs, and 6
that two careful readers later found clean. Each names the pull request's head commit
(the code the live reviewer saw), main at merge time, and for each bug an answer key in
two or three sentences. The seven December bugs, in six pull requests, are marked: they
merged under nearly today's reviewer, so they are the target.

Seven bugs carry `taught_by`: the bug hunter's instructions were written after them and
describe their cause in the words quoted (a package only in the dev group, Mac versus
Linux paths, a second query needing the same setup, inherited text colour, an unread job
looking like one that asks for nothing, two answers that must agree, work added to every
request). A catch of those shows the instructions remember them, not that they find new
bugs, so the table has a line for the other eleven on their own. A test fails if a
quoted phrase leaves the instructions, so the mark cannot go stale silently.

A review runs in a fresh headless Claude Code session in a checkout of the head commit
that is a repository of its own: it holds the head, main at the time and their history,
nothing later, so neither the fix nor this folder's answer keys are in it. The session
may not read this repository's folder either. It runs on the reviewer's own model, with the reviewer's instructions and a preamble that makes
it a dry run (no GitHub, no Linear, no labels, no merge). It is not told a bug exists.
A second session, with no tools, grades the review against the answer key: caught,
partial or missed, and whether the verdict would have stopped the merge. On a control it
says whether the review sent the pull request back for a defect that is not real.

## How the cases were built

The first run (15 Dec 2026) traced 18 bug tickets to 15 pull requests and chose 6
controls, but its working files were lost with its session; only its per-bug grades
survived, in a comment on HIR-834 (`baseline_2026-12-15.json`). The cases were rebuilt
on 17 Dec from those 18 tickets and the merge history:

| Bug | Pull request | How it was traced |
| -- | -- | -- |
| HIR-154 | #55 | named in HIR-834 |
| HIR-233, 236, 238 | #131 | the tickets name HIR-160, merged as #131 |
| HIR-293 | #167 | the ticket's notes name HIR-275, #167 |
| HIR-393 | #244 | named in the ticket |
| HIR-484, 485 | #275 | named in HIR-834 (484); #275 added the tool whose group count disagrees with the job answer (485) |
| HIR-615 | #310 | named in HIR-834 |
| HIR-642 | #336 | the reading and its answer cap were added there (HIR-545) |
| HIR-659 | #341 | the fix's own note: the list inherited the home photo's text colour, added there (HIR-552) |
| HIR-625, 628 | #385 | named in HIR-834 (December) |
| HIR-643 | #404 | named in HIR-834 (December) |
| HIR-786 | #460 | the word-match function was added there for the list only (December) |
| HIR-717 | #483 | named in HIR-834 (December) |
| HIR-783 | #535 | named in HIR-834 (December) |
| HIR-814 | #600 | named in HIR-834 (December); reverted the same day |

That is 14 pull requests, not 15: one of the first run's tracings differs from this one
and cannot be recovered. The controls are new: #630, #613, #609, #672, #670 and #633, from
the pull requests the second-look reads of 15 and 16 Dec found clean; three of them carry
a doubt a first reader raised and a second rejected, which is the false alarm a reviewer
is most likely to make.

## Known limits

- The ticket is not handed over: the replayed reviewer has no Linear, so it judges the
  pull request against its title and body. The first run read the tickets as they are
  today, later comments included; this one cannot leak a later comment, but cannot catch
  a mismatch with a ticket line the body does not repeat.
- The process checks (labels, CI, commit trailers, merging) are skipped in a dry run, so
  this measures the defect finding only.
- One run of each case. A model session varies, so a difference of one bug between two
  runs is noise; the December seven, the bugs the instructions don't describe and the
  false alarms are what to watch.
- The instructions learned from some of these bugs (`taught_by`, above). Only the other
  eleven measure finding a bug nobody wrote down; on 17 Dec the new step caught 2 of them
  and the instructions before it 4.
- Blind to the repository, not sealed off: the session's Read tool is denied the
  repository's folder, but its search tools (Grep, Glob) are not known to honour that
  rule, and a shell command naming the repository's path by hand still could read it.
  No review on record did.
