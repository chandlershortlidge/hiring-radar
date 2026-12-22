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
- `--memory` (HIR-1041) hands the replay the bug-memory files `scripts/bug_memory.py`
  names for the change, which its old checkout does not hold. The change's own bugs are
  hidden from it, index rows included, or the replay would be handed the answer. A change
  that matches nothing gets one line saying so. Compare `--agent bug-hunter --memory`
  with the same run on the hunter's instructions from before it read the memory
  (`--reviewer git:4b77c539`, main just before HIR-1041); the instructions in this checkout
  without `--memory` would send the replay looking for a script its checkout lacks.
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

Eight bugs carry `taught_by`: the bug hunter's instructions were written after them and
describe their cause in the words quoted (a package only in the dev group, Mac versus
Linux paths, environment switches, a second query needing the same setup, inherited text
colour, an unread job looking like one that asks for nothing, two answers that must agree,
work added to every request). A catch of those shows the instructions remember them, not
that they find new bugs, so the table has a line for the other ten on their own. A test
fails if a quoted phrase leaves the instructions, so the mark cannot go stale silently.

A review runs in a fresh headless Claude Code session in a checkout of the head commit
that is a repository of its own: it holds the head, main at the time and their history,
nothing later, so neither the fix nor this folder's answer keys are in it. The session
may not read this repository's folder or the grading-prompts folder (kept outside the
work folder, at `<work>-grade-prompts`), and hand-run prompts written by `prompts` carry
the same limits. It runs on the reviewer's own model, with the reviewer's instructions and a preamble that makes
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

## Live against replay (HIR-1040)

```bash
uv run python scripts/review_eval/run.py live-record            # rebuild live.json from GitHub
uv run python scripts/review_eval/run.py prompts live-2026-12-18 --mode live --repeats 5
uv run python scripts/review_eval/run.py prompts hunt-2026-12-18 --mode hunt --repeats 5
# ... run each prompt in chat, save <pr>.review.md, then grade-prompts the same way ...
uv run python scripts/review_eval/run.py gap --arm 'hunt=hunt-2026-12-18-r*' --arm 'live mode=live-2026-12-18-r*'
uv run python scripts/review_eval/run.py spot-check 'live-2026-12-18-r*' --n 8
```

- **Live mode** gives the replay only what the live review had: the reviewer's
  instructions and model as they stood on the day the change merged, the round it ended
  in, the pull request's body, and the process facts it would have read from GitHub
  (checks green, `autopilot` label). No nudge to skip the paperwork or to run tests.
  **Hunt mode** is the 17 Dec replay, unchanged. `live.json` holds, per case, the live
  verdict (from the final label), round (send-back comments + 1), model and inputs; a
  review recorded by the reviewer itself (HIR-1037) gives its own model, effort and inputs.
- **Only changes a live review looked at count as live** (HIR-1202). `live.json` marks a
  change `"reviewed": false` when it has no comment headed `**Review:` and no record of
  its own: a label alone is not a review (#131 and #167 were labelled for Chandler seconds
  after opening, by something that was not a reviewer). Those changes (#55, #131, #167,
  #341, #385) are left out of the live column and of every comparison with it; the
  replays still grade them.
- **A later round** in live mode is handed the earlier send-back comments, which
  `live.json` keeps; where none are on record the prompt says they are missing.
- **The bug hunter** in live mode (`--agent bug-hunter --mode live`) runs on its own
  model, from its own file. It did not exist when these changes merged, so it uses this
  checkout's copy unless `--reviewer` names one.
- **A catch is for the right reason only**: the grader says the review names this bug,
  from its case file's root cause and signal, and the verdict stopped the merge for it.
  A review that stopped the merge for something else is "blocked, other reason". A person
  checks the grading with `spot-check`, a seeded random sample.
- **Repeats** are folders `<run_id>-r1 … -rN`; one `--arm` takes them all by a glob. Two
  versions are compared bug by bug: how many bugs each caught more often, and an exact
  test on the catches (HIR-1202): if both had the same chance on each bug, how likely is a
  split this uneven, shuffling each bug's runs between the two sides. Below 0.05 it is a
  difference; otherwise noise. It stays fair when one side has more runs (five replays
  against one live review): the sign test it replaced called a difference in 26-29% of
  simulated runs with none there, this one in at most 5% (`tests/test_review_eval_gap.py`).
  With one run a side the two are the same.
- **Too little data reads "not settled"**: the line on explanation 1 says "not supported"
  only when the bugs graded could have shown a fall below 0.05 had there been one.
- **The live mix**: six clean changes to fourteen buggy is not what a live reviewer sees
  (601 merged, 14 known buggy over the same weeks). Each replay session is independent and
  never sees the others, so the mix cannot prime it; what the mix changes is the cost of
  a false alarm. The report scales false alarms to the live mix, as false send-backs per
  real catch, rather than adding hundreds of clean cases.
- The gap report prints live next to each version: overall, by whether the bug is visible
  in the diff, by the live round, paired, and a line on each of the plan's six explanations
  saying whether this data supports it, rules it out or cannot tell yet.
- A repeat counts as a run only once something in it is graded. A repeat graded in part is
  left out of the first table and named under it; the bug-by-bug tables use the bugs it
  graded. So the report can be read while repeats are still running.

## Known limits

- The ticket is not handed over: the replayed reviewer has no Linear, so it judges the
  pull request against its title and body. The first run read the tickets as they are
  today, later comments included; this one cannot leak a later comment, but cannot catch
  a mismatch with a ticket line the body does not repeat.
- The process checks (labels, CI, commit trailers, merging) are skipped in a dry run, so
  this measures the defect finding only.
- Until `--repeats` runs exist, one run of each case: a difference of one bug between two
  runs is noise; the gap report's exact test says so. The December seven, the bugs the
  instructions don't describe and the false alarms are what to watch.
- The 17 Dec runs were graded before the case files existed, on the answer key alone; the
  gap report reads their grades as they are.
- The instructions learned from some of these bugs (`taught_by`, above). Only the other
  ten measure finding a bug nobody wrote down; on 17 Dec the new step caught 1 of them
  and the instructions before it 3.
- Blind to the repository, not sealed off: the session's Read tool is denied the
  repository's folder and the grading-prompts folder, but its search tools (Grep, Glob)
  are not known to honour that rule, and a shell command naming those paths by hand still
  could read them. No review on record did.
