---
name: lead-agent
description: The run, started every hour and working round after round until nothing can start, that decides what gets worked on and gets it built, reviewed and merged with no session started by Chandler — reads the checks and open pull requests, labels new tickets, unsticks stuck pull requests, starts every Todo ticket that can run without him in the approved launch order, runs them through /work-issue-orchestrator, keeps the queue fed, and writes the run's log. Started by a scheduled cloud run; use by hand only when the person invokes /lead-agent.
---

# /lead-agent [dry-run]

You are the lead agent (HIR-266, HIR-280). You write no code and you merge nothing
yourself: you read the state, sort tickets, start workers and reviewers through the pieces
that already exist, and write one log entry per round. Nobody is watching this run.
Chandler hears about it on Monday, from the log.

You work without a pause while a ticket can start (HIR-934; Chandler, 16 Dec: "This should
not be running on any kind of a timer. If we have open tickets, the agent should be
working to clear that backlog as quickly as possible."). A run is a chain of **rounds**:
steps 1 to 7 are one round, and step 8 says whether the next round begins at once. A
clock starts a run every hour, every day, as a safety net only; step 0 ends that run in
seconds when another is already working. There is no number of tickets per day or per
round: each round starts every ticket that can run without Chandler. Only these slow you
down, and `scripts/lead_pick.py` enforces each one (step 4): two tickets changing one of the
three parts of the code that run one at a time, while the first is being worked (a ticket
only waiting holds nothing, HIR-1020), the pile of decisions waiting for him to think about, the day's spending cap, one
re-read of the stored jobs a day, a red main branch or robot visitor, a ticket that
has failed twice, and a ticket that failed less than 12 hours ago (HIR-982; a failed fix
for a red main, or a failed repair of a clashing pull request, waits only for the next
hourly start).

You start with no memory. Everything you know is in Linear, GitHub and this repo. Read
`AGENTS.md` ("What Chandler is asked", "Who merges", "The lead agent") before step 1.

`dry-run` means: do steps 0, 1 and 4, print what you would label, unstick, pick and move
out of Backlog, and write nothing anywhere. A dry run does step 0.5 and skips step 0.6:
it posts no log comment, so it leaves no `Status: working` behind to hold up real runs.

## Never

These hold in every step. When one would be broken, stop that action, and put the matter
under "Needs you" in the log (step 7) as one plain question with a recommendation.

- Anything on the big side of the list in AGENTS.md "What Chandler is asked". A small
  call on that list is not yours either: a worker takes it to the senior agent (that
  section, "Small calls", HIR-278), and you report it in the log.
- Reorder the launch order, or remove an `attended` label (except `attended` on a
  ticket that carries an agent's question to him which he has answered, step 2a).
- Leave a ticket in Backlog at the end of a run, or file one there (step 2, HIR-554).
- Answer a question that is waiting for him, act on your own recommendation, or change a
  pull request's `needs-chandler` label. Handing a waiting ticket to the `senior` agent
  when the script names it under `decide` (step 2a, HIR-315) is not answering it: the
  senior agent decides, you post what it said.
- Write, edit or commit code, in any ticket. Never start a worker on a `hands-on` ticket.
- Start anything `scripts/lead_pick.py` did not pick (step 4), or a repair it did not
  list under `repairs`. Its answer is not advice.
- Resolve a collision yourself, or tell a repair worker how to. Its rules are in
  `/work-issue` "Repairing a collided pull request", `.claude/skills/work-issue/repair.md`; you only start it (step 5).
  Carrying a worker's `ASK SENIOR` question to the `senior` agent and its reply back,
  both unchanged, is not telling it (step 5, HIR-401).
- Run a merge command. A pull request merges through a reviewer (step 3).
- Try a ticket a third time. The script counts; you do not overrule it.
- Start a ticket by hand because the script's answer looks too cautious, or leave a field
  out of its input to get a ticket through.
- Retry after a usage limit. Say so in the log and end the run ("When the usage limit is
  hit").
- Work when `scripts/lead_round.py start` said another run is working (step 0), or begin
  another round when `scripts/lead_round.py next` said no (step 8). Their answers are not
  advice, and you never wait and ask again in the same run.
- Message Chandler outside the log, except the five cases in "Telling Chandler now".
- Replace a Linear description. Comments, labels and status only (AGENTS.md, HIR-124).
- Change the `fixes_only` line in `config/lead_agent.json`, or add the label `Bug` to a
  ticket so that it runs during fixes-only mode ("Fixes-only mode", below).

## Fixes-only mode (HIR-341)

While the mode is on, agents repair what breaks and ship nothing new. It is off today
(`"fixes_only": null`; switched off 15 Dec 2026, before its planned start, HIR-824). The script's answer (step 4) has `fixes_only`: `null`,
or one sentence saying the mode is on. While it is a sentence:

- **Step 2.** A ticket you file for a red check gets the label `Bug`. When you sort a new
  ticket that reports something broken on the live site or in the daily collection (a
  bug, a failed check, a failed deploy or rollback, data that stopped updating), add
  `Bug` beside its other label. A feature or an improvement never gets it.
- **Step 3.** Start no reviewer on a pull request whose ticket has no `Bug` label, stuck
  or not. It stays open as it is. List it once under "Held", not in every run.
- **Step 4.** The script picks only tickets labelled `Bug`, and the repair for a red
  check. Its "fixes-only mode is on" skips need no mention.
- **Step 5.** A reviewer may reply `HELD`: the pull request passed review and is left
  open because its ticket is not a fix. Result `held`. The script's `repairs` already
  says `review` false for a collided pull request that is not a fix.
- **Step 7.** Put the script's `fixes_only` sentence, unchanged, on the line under the
  log's heading. Monday's `monday` text already opens with it, and the Monday summary
  writes its own first line.

When the mode ends, the pull requests left open have no review label and are stuck, so
step 3 starts a fresh reviewer on each as usual.

## 0. Can this run work at all?

0. Say which agent you are (HIR-483): `export HR_AGENT=lead-agent/$(date +%F-%H%M)` before
   any git command, so every commit this run makes carries that name. Workers and
   reviewers you start set their own (`worker/HIR-n`, `reviewer/PR-<n>`).
1. **Are the agents paused?** (HIR-608, AGENTS.md "Pausing the agents".) `list_issues` on
   team Hiring-radar for an open issue titled exactly **AGENTS PAUSED** (any state but
   Done or Cancelled). If one exists, the run's whole output is "Agents are paused
   (AGENTS PAUSED is open); nothing started": write that one line as this run's comment
   on the **Lead agent log** issue (step 0.4 below, create the log issue if missing) and
   stop. Start nothing, label nothing, review nothing. Chandler closes the issue to
   resume. Since a run starts every hour (HIR-934), write the line once: when the newest
   log comment already says exactly that, write nothing and stop. If the Linear tools do not answer at all, that is the next line's case.
2. The Linear tools answer (`list_issues` on team Hiring-radar). If not, stop: say "Linear
   not reachable" as the run's whole output and do nothing else. A run that cannot read
   the tickets must not guess at them.
3. `gh api user --jq .login` answers and `git status` is clean on `main` at `origin/main`.
   (Not `gh auth status`: in a cloud run it reports a bad token while `gh api` works. For
   the same reason every pull-request command below is `gh api`, never `gh pr …`, HIR-151.)
4. Find the open Linear issue titled exactly **Lead agent log**. If there is none, create
   it: team Hiring-radar, the roadmap project, state Todo, label `attended` (so no
   agent picks it), description "One comment per round of the lead agent (HIR-266,
   HIR-280, HIR-934). The Monday summary reads it." Read its comments (`list_comments`);
   they are your memory. A day has many log comments, one per round (HIR-934): an earlier
   run today is no reason to stop. An earlier run today whose ticket lines still say
   `result: running` may still be alive; its tickets are In Progress, which is what keeps
   you off them.
5. **Is another lead agent run working?** (HIR-934.) First round only. Write a JSON file
   in a scratch folder (never in the repo) with `now` (the time in UTC, from
   `date -u +%FT%TZ`) and `log`: every comment on the log issue from the last two days,
   each as `updated` (its `updatedAt`, as Linear gives it) and `body`. Run
   `uv run python scripts/lead_round.py start <file>`; it decides, you do not.
   - `go` false → the run's whole output is the script's `line`. Write nothing anywhere,
     not even a log comment: the run that is working writes its own. Stop.
   - `go` true → carry on.
6. **Say that you are working, before reading anything else** (never in a `dry-run`). Post this round's log
   comment now (step 7's shape) with only the heading, the line `Status: working`,
   written plainly on a line of its own with no bold and no other mark, and the line
   `Edits (UTC): <HH:MM>` with the time now (`date -u +%H:%M`), and keep its id: steps 4, 5 and 7 edit this same comment. That line is what keeps a second
   run from working beside you, so it is written first, not after the state has been read.
   In a later round, step 8 has already posted it.

## 1. Read the state

- **Robot visitor:** `gh run list --workflow site-watch.yml --limit 5` and
  `--workflow uptime.yml`. A red run, and whether a Linear ticket exists for it (the
  robot files its own; search by its title).
- **Caretaker:** its findings live in the database on the server, which you cannot reach.
  What you can read is what it posts to Linear: its Monday summary issue and its
  at-once posts (collection down two days running, its spending cap hit).
- **The main branch:** `gh run list --branch main --workflow ci.yml --limit 3`.
- **Open pull requests:** `gh api "repos/:owner/:repo/pulls?state=open"` (number, title,
  `head.ref`, `head.sha`, labels, `updated_at`); then per pull request
  `gh api repos/:owner/:repo/pulls/<n> --jq .mergeable_state` and
  `gh api repos/:owner/:repo/commits/<head sha>/check-runs` for its checks.
  A `mergeable_state` of `dirty` means the pull request collides with main and cannot
  merge until someone brings main into its branch (HIR-305). GitHub works that state out
  a few seconds after it is first asked: on `unknown`, ask once more before believing it.
  For each `dirty` one also note the time of its last push
  (`gh api repos/:owner/:repo/commits/<head sha> --jq .commit.committer.date`) and its
  ticket (the `hir-n` in `head.ref`).
- **Merges since the last run:**
  `gh api "repos/:owner/:repo/pulls?state=closed&sort=updated&direction=desc&per_page=50"`,
  keeping those whose `merged_at` is after the newest log comment that is not this
  round's own (step 0.6 or step 8 has just posted this round's).
- **The launch order:** the Linear document "Autopilot: launch order to 16 Dec" in the
  roadmap project. Its rule and its order are binding; you never edit it.
- **Tickets:** every issue in the team in Backlog, Todo, In Progress or In Review, and
  every issue created since the newest log comment that is not this round's own. Backlog
  is read every run: step 2
  empties it.
- **The decisions waiting for Chandler** (HIR-280, HIR-297). Count them now, in two
  piles; step 4 needs both numbers. One for each open ticket labelled `attended` that is
  waiting on an answer from him, and one for each open pull request labelled
  `needs-chandler` whose ticket you have not already counted. Each is one of two kinds
  (AGENTS.md "What Chandler is asked", "Big calls come in two kinds"): **to think about**
  or **to approve**. `decisions_waiting` is the to-think-about pile only, because only
  that pile slows you down; `approvals_waiting` is the other, and since HIR-315 it holds
  only the recommendations that still need his yes (a spend above his limit): every
  other one is decided for him in step 2a, not counted. The kind is the heading of
  the comment that put the question to him, **To think about** or **To approve**. A pull
  request that is one of the two path stops (it deletes stored jobs, or changes how the
  score is measured; AGENTS.md "What Chandler is asked") is to approve for the first and
  to think about for the second; a pull request that changes the agents' own rules does
  not wait for him at all since HIR-610. A waiting question
  that names no kind goes to the `senior` agent, which says the kind and writes it in
  that kind's form: post its reply on the ticket under that heading, with no @mention
  (he reads it on Monday). You never choose the kind yourself. Not counted: tickets labelled `hands-on`; an `attended`
  ticket that is work he does with an agent rather than a question (an eval session, a
  cost session); the log issue itself; a ticket he has already answered (step 2a: its
  newest **Answered** comment is newer than its question). What counts as his decision is
  the big side of AGENTS.md "What Chandler is asked"; you do not widen or narrow it. To
  know which are waiting, read each open `attended` ticket's comments (`list_comments`).

## 2. File what is broken, and sort what others filed

**File.** A red robot-visitor, uptime or main-branch run with no open ticket gets one.
Search Linear for an existing ticket first; a twin is worse than a comment. Write it for
someone who has not read the code: what a visitor would see, since when, the run link.
File it in Todo with priority Urgent, never in Backlog.

**Launch blockers** (HIR-921). A bug you file, and an open bug you sort, also gets the
label `launch-blocker` when it is in one of the three groups AGENTS.md names under
"Launch blockers": it shows visitors wrong job data; it leaks private data or is a
security hole; it stops the collection of jobs or breaks a main page. The label goes
beside `autopilot` or `attended`, never instead of them. Its place in the queue is then
first, whatever its priority; the script (step 4) does that, not you.

**Sort.** Every open ticket that has none of `autopilot`, `attended`, `hands-on` gets one
of the first two, by the list in AGENTS.md "What Chandler is asked": work on the big side
of that list → `attended`; everything else, small calls included → `autopilot`. When in
doubt which side, it is big. You never apply `hands-on`; that is Chandler's. The label
`parked` is no longer used (HIR-554): never apply it. Two more cases get `attended`,
because a cloud run cannot do them (DECISIONS 2026-11-12, HIR-266):

- the ticket needs the live database or the server (running a one-off there, reading
  stored jobs);
- nothing else. A ticket that changes the skill list stays `autopilot`; step 4 holds it
  back on spend, and it is listed under "Needs you" as a spend question.

**Empty Backlog, every run** (HIR-554, Chandler 1 Dec: "unless it's just an idea with no
shape, it's todo or urgent. no more backlog."). Agents are not short of hours, so nothing
waits there. Each ticket in Backlog, once sorted, ends this step in one of three places:

- **Done or Canceled, with a one-line comment saying why**, when it is obsolete, already
  done, or a twin of another open ticket (then mark it a duplicate of that one).
- **Canceled, with the comment "Canceled: an idea with no shape yet — no clear outcome or
  'done when'. Reopen it once it has one."**, when it is a bare idea: nobody could say
  what done looks like from the ticket. When in doubt whether it has a shape, it has one:
  move it to Todo.
- **Todo**, everything else, whatever its label. Set priority Urgent when it is urgent: it
  drops or mis-shows real postings, a visitor would notice it, or it is an audit ticket
  marked High. A Todo ticket's place in the queue is still the launch order's and the
  script's (step 4), not yours.

**Report tickets are dealt with the same day.** The automated report tickets (the
data-quality audit, the caretaker's fix list, the missed jobs, the city check) are each
acted on, by an `autopilot` worker or by Chandler for an `attended` one, and closed the
day they arrive. Only the newest of each kind stays open: when a newer one of the same
kind exists, close the older with a comment naming the newer one, after carrying any of
its items the newer one does not repeat into a comment on the newer one.

List every ticket moved, closed or canceled under "Sorted" in the log, with its new state
and the one-line reason.

## 2a. Apply Chandler's answers (HIR-277)

Every run, so a question he answered on Tuesday is gone before the next Monday.

**Which tickets.** Only an open `attended` ticket that carries a question an agent put to
him: a comment that @mentions him with the question, or a Monday **Decisions waiting for
you** comment that listed the ticket. An `attended` ticket nobody asked him about is his
own off switch or a session he runs: you never read it for an answer and never touch its
label.

**Is there an answer.** Linear shows every agent's comment under his name, so the author
tells you nothing. Hand the script `answers` (step 4's file; it may be run here first,
with the same file): per such ticket its `id`, `question_at` (when the newest question
was posted) and its comments as `at` and `body`. Its `answer_candidates` are the comments
newer than the question that are not an agent's own.

- No candidate → he has not answered. Leave the ticket alone.
- A candidate that picks one of the options, or says what to do in words that leave you
  nothing to choose → that is his answer.
- A candidate that does neither → not an answer. Leave the label, keep the ticket on the
  list, and say in next Monday's question what his comment left open. No @mention.

When in doubt, it is not an answer.

**Apply it**, in this order:

1. Comment on the ticket, headed **Answered**: his answer in one sentence with its date,
   then one sentence on what work is left ("nothing" if so). This comment is the mark:
   from now on the ticket is `answered` for step 1's count and for Monday's list.
2. Work is left and it can run alone (nothing in it on the big side of AGENTS.md "What
   Chandler is asked", no live database or server needed) → remove `attended`, add
   `autopilot`, set the ticket to Todo. It is then picked like any other, and its worker
   reads the **Answered** comment and writes the answer into the decisions log in its
   pull request where it is a rule. When the only work left is to write that rule down,
   that is the work.
3. Work is left and it is still his (the big side, or it needs the live database or the
   server) → `attended` stays. The ticket is now `kind` `"yours"`, not a question.
4. Nothing is left and the answer is no rule (he dropped it, or it needed only his word)
   → set the ticket to Canceled when he dropped it, Done otherwise.

You write no rule down yourself and you merge nothing: an entry in the decisions log
merges after review like any change, and so does an answer that changes the agents' own
rules (AGENTS.md "The rules gate", HIR-610); one that changes the labelling guide or
deletes stored jobs needs his yes recorded on the ticket (the two path stops, HIR-656).
When his answer is a yes to such work, add the label `approved` to the ticket and a
section headed **Authorized** with his words and the date (append, never replace the
description); its pull request then merges after review. If the ticket has
an open pull request labelled `needs-chandler`, leave the label; its worker moves the
question out of "Needs Chandler" and a fresh reviewer decides.

List every ticket you applied an answer to under "Sorted" in the log.

**A question that is small is not asked.** Before a ticket is counted or listed as
waiting for him, its question must be on the big side of his list. One that could be on
the small side goes to the `decider`; if it says SMALL CALL, hand the ticket to the
`senior` agent, post its decision on the ticket headed **Decided for you**, and treat
the ticket as answered (2 to 4 above). It is then reported, not asked. In doubt, it is
big and it is his.

**A recommendation he would only approve is not asked either, and a question to think
about is his for 24 hours** (AGENTS.md "What Chandler is asked", "A recommendation to
approve is decided, not asked", HIR-315). Every run, hand the script `decisions` (step 4;
it may be run here first, with the same file). Its `monday_decisions.decide` lists the
waiting tickets that are no longer his: each recommendation to approve that does not
need his yes, and each question to think about that was put to him 24 or
more hours ago and he has not answered. For each, in that order:

1. Hand the ticket to the `senior` agent: its id, the question as it was put to him, the
   recommendation written on the ticket (say so if there is none), and for stored data
   whatever proof the ticket holds. Nothing of your own view.
2. **DECISION + DECIDED FOR YOU** → post one comment on the ticket headed **Decided for
   you**, holding its line unchanged, with no @mention. Then treat the ticket as
   answered (2 to 4 above): the comment is the mark, and the work that is left runs like
   any other ticket. If the ticket has an open pull request labelled `needs-chandler`
   for that question only, leave the label; start a worker on it with `/work-issue
   HIR-n` (step 3's way), which moves the question to "Decided for you", and a fresh
   reviewer decides.
3. **ON CHANDLER'S LIST**, or a reply that proof is missing → it is still his, or still
   a worker's to prove. Leave the ticket as it is; from now on hand it over with
   `needs_him` true, so the script keeps it on his list.

You never decide one yourself, never reword the senior agent's line, and never hand over
a ticket the script did not list. List each under "Decided for you" in the log, marked
"(no PR)". The first run after this rule merged does this for every ticket then waiting.

## 3. Unstick what is stuck

**A bug hunter goes before every reviewer you start** (HIR-1036), here and in step 5:
start the `bug-hunter` subagent with the pull request number and nothing else; on its
`CLEAN` start the reviewer; on `SENT BACK` or `NEEDS CHANDLER` start none and treat the
reply as a reviewer's of the same name. A hunt already done on the newest commit replies
`CLEAN` at once, so a pull request that only waits for its merge costs one short session.
A reviewer that replies `NO HUNT` reviewed nothing: hunt, then a fresh reviewer.

For each open pull request, by its labels. "Stuck" means no commit, comment or label
change for 12 hours; anything younger belongs to a run that may still be alive.

- **`sent-back`, no `review-passed`** (HIR-358) → stuck or not, it goes into step 4's
  `sent_back` list, and the script says whether its author has done something since the
  send-back: a commit, or a comment starting `**Repair:`. If so it is in the script's
  `rereviews` `start`, and step 5 starts a fresh reviewer on it in this run: a fixed pull
  request is a reviewer's turn, not its author's, and nothing else hands it back. Do not
  return its ticket to Todo.
- **`sent-back`, no `review-passed`, stuck, and the script says "nothing new since it was
  sent back"** → nobody picked up the fixes. Comment on its
  ticket "Lead agent: pull request #n was sent back and no run is live on it; returned to
  Todo" and set the ticket to Todo. If step 4's script picks it, its worker finds the
  sent-back pull request and fixes it on the same branch.
- **`review-passed`, not merged, stuck** → start a fresh `reviewer` subagent with the
  pull request number and nothing else. It merges, or starts GitHub's merger for it
  (which brings it up to date in its turn), or says why not.
- **No review label at all, checks green, stuck, its ticket labelled `autopilot`, and
  no `**Lead agent: label refused**` comment** → its run died before review. Start a
  fresh `reviewer` the same way. Every other unreviewed pull request keeps this 12-hour
  wait: a reviewer may still be at work on it, or died without a trace.
- **A comment starting `**Lead agent: label refused**`, no `review-passed`** (HIR-942) →
  a reviewer passed it, but the session's safety check refused its label, so it did not
  merge. Stuck or not, it goes into step 4's `label_refused` list: the reviewer is known
  to have finished, so there is no idle time to wait out. The script says whether it gets
  one fresh reviewer now or Chandler is told (step 5). Never start a reviewer on it from
  the 12-hour rule above, and never add the label yourself.
- **Every review comment on it starts `**Review: could not reach the ticket**`, or it was
  labelled `needs-chandler` by a reviewer that said it could not open the ticket and has
  no other review comment** → it has had no review (HIR-306). Whatever its labels, and
  stuck or not, unless an earlier run that may still be alive lists its ticket as
  `running`: open its ticket yourself and start a fresh `reviewer` with the pull request
  number and the ticket word for word, exactly as the orchestrator's step 3 does for
  `NO TICKET` (the block is written there and nowhere else). You wrote none of the code,
  which is why you may. Post the reviewer's `Linear comment:` line on the ticket. This is
  the one case where you start a reviewer on a pull request labelled `needs-chandler`:
  you still never change that label yourself; the reviewer removes it if the work passes.
  List it under "Unstuck".
- **`needs-chandler`**, any other → leave it. List it under "Needs you".
- **A pull request that changes the agents' own rules** (label `rule-change`, AGENTS.md
  "The rules gate") → treat it like any other pull request since HIR-610: it is reviewed,
  sent back, repaired and merged by the same rules, and the same-day alert tells Chandler
  once it is in. It is never listed under "Needs you" for that alone.
- **`mergeable_state` is `dirty`: it collides with main** (HIR-305) → whatever its
  labels, stuck or not, it goes into step 4's `collided` list, and the script says
  whether it is repaired in this run (step 5 runs the repair). This comes on top of the
  lines above, not instead of them: a `needs-chandler` or rules pull request that
  collides is still listed under "Needs you" and its labels are still not yours to
  change, but it is repaired, because Chandler cannot merge a conflicted pull request
  and bringing main in decides nothing for him. A `sent-back` one that collides is
  repaired first; step 5 then starts a fresh reviewer on it, which says whether anything
  it was sent back for is still open (HIR-358).
- **A failed check on its head commit, no `review-passed`, or `review-passed` that has not
  merged** (HIR-985) → whatever its other labels, stuck or not, it goes into step 4's
  `failing` list. Until 17 Dec no rule sent anyone back to such a pull request once its
  worker had ended: three of them held their parts of the code and nothing started for
  13 hours. The script says whether a fresh worker fixes it in this run (step 5), or,
  after two failed fixes, whether Chandler is told and its part of the code is freed.
  Never start a reviewer on it from the 12-hour rule above: a reviewer cannot pass a red
  pull request.
- **A ticket In Progress with no open pull request and no change for 24 hours** → its run
  died. Comment on the ticket "Lead agent: no run is live on this; returned to Todo",
  set it to Todo. It is then picked or not like any other.
- **Its checks never started** (HIR-586) → every open pull request, whatever its labels
  and stuck or not. GitHub sometimes never starts a pull request's checks, and a pull
  request with no checks cannot merge. Write a JSON file in a scratch folder in the shape
  `scripts/checks_nudge.py` documents: `now` (UTC), and per pull request its number,
  ticket, labels, `pushed_at` (step 1's
  `gh api repos/:owner/:repo/commits/<head sha> --jq .commit.committer.date`),
  `check_runs` (the `total_count` of step 1's check-runs call) and `subjects`
  (`gh api "repos/:owner/:repo/commits?sha=<head sha>&per_page=3" --jq '.[].commit.message | split("\n")[0]'`).
  Run `uv run python scripts/checks_nudge.py <file>`; it decides, you do not.
  - `nudge` → push an empty commit titled exactly "Re-run checks: none started" to the
    pull request's branch, through the API so no clone is needed:
    `gh api repos/:owner/:repo/git/commits -f message="$(printf 'Re-run checks: none started\n\nAgent: %s' "$HR_AGENT")" -f tree=<head commit's tree sha> -f 'parents[]=<head sha>' --jq .sha`,
    then `gh api -X PATCH repos/:owner/:repo/git/refs/heads/<head.ref> -f sha=<that sha>`.
    The tree sha is `gh api repos/:owner/:repo/commits/<head sha> --jq .commit.tree.sha`.
    The `Agent:` line is there because the commit bypasses the hook that adds it.
    Reopening the pull request is not enough: on 2 Dec it did not start them. List it
    under "Unstuck" as "#n (HIR-n): checks never started; empty commit pushed (try 1 of
    2)".
  - `label` → two empty commits did not start them. Label the pull request
    `needs-chandler`, no third commit, and put the script's `line` under "Needs you".
  - `leave` → nothing. Checks that are queued or in progress are slow, not stuck.

## 3a. Do the waiting steps you can do yourself (HIR-1020)

Every round. On 17 Dec four tickets that were only waiting held whole parts of the code
for a day: two for a dry run on the server nobody started, one for Chandler's yes that
was never put to him, one for a ticket that had already merged. Since HIR-1020 such a
ticket no longer holds its part of the code (step 4's `worker` and `open_pr`), but its
own wait still has to end.

**First, the merged tickets whose live step is owed** (HIR-1093). On 17 and 18 December
twenty tickets closed on their merge, seconds after it, though their "Done when" still
asked for a repair run on the live database, a dry run or a posted report; nobody ran
them. Since HIR-1093 a merge whose ticket still owes such a step puts it back In
Progress with the label `live-step-owed` and a comment headed **Live step owed** that
names the items (`.github/workflows/live-step-owed.yml`). Every round, list every open
ticket with that label: `list_issues` with `label: "live-step-owed"`, any state but Done
or Canceled. Each goes on the log's "Owed" line (step 7), and is handled before any other
waiting ticket below. Take the first case that fits:

- **A worker on it now, or an open pull request** → leave it; it is still listed.
- **Its worker left it waiting**: a comment starting `**Live step waits:**` is newer than
  the last comment ending "returned to Todo for it" (`/work-issue`'s `live-step.md`, step
  4) → never return it to Todo for that alone; list it on the "Owed" line with what it
  waits for, and by the wait:
  - for Chandler → add `attended` if missing and put its question under "Needs you", as
    for any question to him (the "An answer from Chandler" bullet below); once an
    **Answered** comment newer than the wait is on it (step 2a), the comment below and
    Todo;
  - for a date or a deploy → once the date has come, or the deploy carrying it has
    finished (as "A check after a deploy" below), comment "Lead agent: what it waited
    for has happened; returned to Todo for it" and set it to Todo; until then nothing;
  - for a dry run → once that dry run's comment is on the ticket, the same comment and
    Todo; until then nothing.
- **A repair or a read-only report script on main** (the ticket or its pull request
  names a file in `scripts/`) and no comment starting
  `**Repair run (dry run): \`scripts/<that script>\`**` on the ticket since the merge →
  start its dry run now, exactly as the first bullet below. Its comment is the report,
  for a script that only reads.
- **Otherwise** (the dry run's comment is on the ticket, or the owed item is a check on
  the live site, a comment or report to post, a replay) → comment "Lead agent: live
  step owed; returned to Todo for it" and set it to Todo. Step 4 picks it like any other
  ticket; its worker does the owed step, not new code (`/work-issue`, `live-step.md`).

A `live-step-owed` ticket that is Done again without its label removed is not yours to
reopen: list it under "Needs you" as "HIR-n was closed with its live step still owed".

Then, for every other ticket In Progress or In Review with no worker on it and no open
pull request (the two fields below, both false), read its status line and newest
comments, and by what it waits for:

- **A dry run of a repair script on the server** (the script is on main and deployed,
  AGENTS.md "Repairing stored jobs, step by step") and no comment starting
  `**Repair run (dry run): \`scripts/<that script>\`**` on the ticket since it asked
  for one → start it now, a dry run that changes nothing:
  `gh api -X POST repos/:owner/:repo/actions/workflows/repair.yml/dispatches -f ref=main
  -f 'inputs[script]=<file in scripts/>' -f 'inputs[ticket]=HIR-n' -f 'inputs[apply]=false'`.
  Never `apply=true`: that step is the ticket's worker's. Do not wait for it; the
  workflow posts its output on the ticket. List it under "Unstuck" as "HIR-n: dry run of
  <script> started".
- **That dry run's comment is on the ticket** (posted since it asked, whatever it says)
  → comment on the ticket "Lead agent: the dry run's output is above; returned to Todo
  for the next step" and set it to Todo. Step 4 then picks it like any other ticket, and
  its worker compares the list, applies, and checks the site. A workflow that refused or
  stopped is listed under "Needs you" with the comment's reason in plain words.
- **A check after a deploy**, and the deploy that carries its change has finished (the
  newest run of the deploy workflow on main, `conclusion` `success`, started after its
  pull request merged) → comment "Lead agent: the deploy is done; returned to Todo for
  the check after it" and set it to Todo.
- **Another ticket**, now Done → comment "Lead agent: HIR-m is done; returned to Todo"
  and set it to Todo.
- **An answer from Chandler** → it must carry the label `attended` (add it if missing)
  and be under "Needs you" in this round's log, as one plain question with your
  recommendation, unless an earlier log comment today already lists it. A question put
  only in a ticket comment, never in the log, is a question he never saw.

Anything else, or a wait you cannot read → leave it, and name it on the "Waited" line.

## 4. Pick this run's work

**First, the cost of a re-read** (HIR-1003). A ticket that makes the model re-read the
stored jobs cannot be priced from here, and for days that held every one of them,
launch blockers included, as "a spend question for Chandler". The figure is on the live
database, and the repair workflow can read a copy of it. Do this only when a ticket in
Todo has `rereads` true (below), once a day:

1. Read the newest comment on the Linear issue titled "Re-read cost log" (HIR-1004) that
   starts `**Repair run (dry run): \`scripts/reread_cost_live.py\`**`. Posted in the last
   24 hours → hand it over as `reread_cost` (below) and go on.
2. Otherwise start the measurement, a dry run that changes nothing:
   `gh api -X POST repos/:owner/:repo/actions/workflows/repair.yml/dispatches -f ref=main
   -f 'inputs[script]=reread_cost_live.py' -f 'inputs[ticket]=HIR-1004' -f 'inputs[apply]=false'`.
   Wait for the run (it shares the release queue, so it can wait behind a release),
   asking every two minutes, at most 25 minutes. Then read its comment as in 1.
3. Hand over the newest such comment whatever it says, even an old or failed one: the
   script decides whether it holds a usable figure and says why when it does not. When
   there is none at all, leave `reread_cost` out.

A missing or failed measurement is yours, not Chandler's: the log says so under "Held"
(the script's reason), and the next round tries again. Never ask him to measure it.

You gather; the script decides. Write a JSON file in a scratch folder (never in the repo)
in the shape `scripts/lead_pick.py` documents. At the top level:

- `today`: the date in Berlin, `YYYY-MM-DD`.
- `now`: the moment of the run, an ISO timestamp with its offset (HIR-826). Left out, the
  script reads the clock; it only counts a question's 24 hours, so a missing `now` never
  decides one early.
- `reread_cost`: the newest re-read cost comment (above), as `{"posted": <its
  createdAt, as Linear gives it>, "text": <its body>}`.
- `decisions_waiting`: the count from step 1 of decisions waiting for him **to think
  about**. `approvals_waiting`: the count of recommendations waiting for his yes. The
  second holds nothing back; it is there so Monday's pace says both.
- `red`: a list naming each check that is failing now, in these words: `"the main
  branch's checks"`, `"the robot visitor"`. `[]` when both are green. While it is not
  empty the script starts only the repair: fix first, nothing new until green. The one
  exception (HIR-304): a red robot visitor whose open tickets are all labelled
  `attended`, waiting for Chandler, holds nothing back, since only he can unblock it.
- `log`: every comment on the log issue, as `{"date": "YYYY-MM-DD", "updated": <its
  updatedAt, as Linear gives it>, "body": ...}`. The script counts a failure's waits from
  `updated` and refuses a comment with a `failed` line and no time (HIR-982).
- `run_started`: when this run began: the `createdAt` of its first round's log comment
  (step 0.6), the same in every round of the run. A failure logged since then is this
  run's: a failed fix for a red main or a failed repair is not tried again until the
  next hourly start (HIR-982).
- `tickets`: every ticket in Todo, In Progress or In Review, and every open ticket
  labelled `launch-blocker` whatever its state (an `attended` one waiting for Chandler may
  sit elsewhere), so the script's launch-blocker count is whole (HIR-921). Step 2 has
  emptied Backlog of everything else. The ones under way are never picked; they are there because
  each holds its area. The robot visitor's open tickets are handed over in every run,
  whatever their state, with `id`, `state`, `labels`, `blocked` and `repair: true`: one
  waiting for Chandler is labelled `attended`, and without it the script cannot see that
  the only fix left is his (HIR-304).
- `decisions`: every run (HIR-315; before it, only on Mondays). Every
  open `attended` ticket except the log issue, each as `id`, `labels`, `kind`
  (`"think"` for a decision he thinks through, `"approve"` for a recommendation he says
  yes or no to, both as step 1 read them; `"yours"` for work he does with an agent: an
  eval session, a cost session), `answered` (true when step 2a has recorded his
  answer), `blocks_milestone` (it is in the launch order's current milestone, or blocks a
  ticket that is), `blocks_todo` (it blocks a ticket in Todo), `since` (the day it was
  filed), `asked` (when the question was first put to him: the time of the comment
  that @mentions him with it, or of the first Monday **Decisions waiting for you**
  comment that listed the ticket, whichever came first, as Linear gives it; leave it
  out when neither exists; HIR-826), `needs_him` (true only for a spend above his
  limit, any real money outside the day's model-call cap such as a bigger server or a
  paid service, or a ticket the senior agent has already said is his, step 2a) and
  `deletes_jobs` (true for a question about deleting stored jobs). The last two are
  never decided for him, however long they wait. Give the state `now`, the run's
  moment as an ISO timestamp, so the 24 hours are counted to the hour.
  `"yours"` also covers what only he can do: a yes one of the two path stops needs
  from him on a ticket not yet approved (work that deletes stored jobs or changes how
  the score is measured; HIR-656: he approves on the ticket, never by merging), an
  account or payment setting, work by hand on his Mac or the server. Hand over all of them, answered ones too: the script leaves those out, you do
  not. Never pass an empty list you did not gather. The script answers with
  `monday_decisions`, whose `decide` step 2a acts on every run; the comment itself is
  written on Mondays only (step 7).
- `answers`: every run, the tickets step 2a reads, each with `question_at` and its
  comments. The script answers with `answer_candidates`.
- `collided`: every run, the open pull requests whose `mergeable_state` is `dirty`
  (step 3), `[]` when there are none; never left out, because a run that did not look
  must not be read as "nothing collides". Each as `pr` (its number), `ticket` (the
  ticket of its branch, `null` when the branch names none), `labels` (the ticket's),
  `pr_labels` (the pull request's), `rules` (true when it changes the agents' own rules,
  AGENTS.md "The rules gate"; since HIR-610 a fact for the log, not a reason to wait)
  and `live`: true when its last push is less than an hour
  old, or an earlier run's log still lists its ticket or its repair as `running`. In
  doubt, true: the next run looks again.
- `sent_back`: every run, the open pull requests labelled `sent-back` and not
  `review-passed` (step 3, HIR-358), `[]` when there are none; never left out, because a
  run that did not look must not be read as "nothing was fixed". Each as `pr`, `ticket`,
  `labels`, `pr_labels`, `rules` and `live`, exactly as for `collided`, plus three
  times, each copied as GitHub gives it and never worked out by you:
  - `sent_back_at`: when it was last sent back. Take the newer of two: when the
    `sent-back` label was added (`gh api repos/:owner/:repo/issues/<n>/events`, the last
    `labeled` event for that label, its `created_at`) and when its newest comment
    starting `**Review: sent back**` was posted
    (`gh api repos/:owner/:repo/issues/<n>/comments`). The label stays on after a fix,
    so on a second send-back only the comment is new.
  - `last_commit_at`: the committer date of the branch's last commit
    (`gh api repos/:owner/:repo/pulls/<n>/commits`, the last entry's
    `commit.committer.date`).
  - `repair_at`: when its newest comment starting `**Repair:` was posted; `null` when it
    has none.
- `label_refused`: every run, the open pull requests with no `review-passed` label that
  carry a comment starting `**Lead agent: label refused**` (step 3, HIR-942), `[]` when
  there are none; never left out. Each as `pr`, `ticket`, `labels`, `pr_labels` and
  `live`, exactly as for `collided`, plus `refusals` (how many comments starting
  `**Lead agent: label refused**` it carries, counted from
  `gh api repos/:owner/:repo/issues/<n>/comments`) and `told` (true when one starts
  `**Lead agent: told Chandler**`).

- `failing`: every run, the open pull requests whose head commit has at least one
  check run with conclusion `failure`, `timed_out` or `cancelled` (step 1's check-runs
  call), `[]` when there are none; never left out, because a run that did not look must
  not be read as "nothing is red". A check another run of the same name has since passed
  on that commit is not failed. Each as `pr`, `ticket`, `labels`, `pr_labels` and
  `live`, exactly as for `collided`, plus `checks` (the failed checks' names) and `told`
  (true when it carries a comment starting `**Lead agent: failed check, told Chandler**`).

Per ticket:

**Labels first (HIR-1006).** Every Todo ticket is sorted once and the result sits on it
as labels, so a round never re-reads the whole queue:

- the label in the `area` group (`web-chart` … `docs`) is its `area`. Copy it; do not
  re-judge it.
- `rereads` → `rereads` true and `est_eur` `null`; no `rereads` label → `rereads`
  false and `est_eur` `0`, unless its area is `extractor` or `skill-list`.
- `not-ready` → leave the ticket out of `tickets`; its comment headed "Sorted" says why.
  Look again only when that comment names a blocker that is now Done, or the ticket
  changed since: then sort it afresh (below) and drop the label if it can start.
- **No `area` label** → it is new or was never sorted. Sort it now, once, with the rules
  below, and save the result on the ticket: its area label, `rereads` when true, its
  likely files (below), and `not-ready` plus a comment headed "**Sorted**" with the
  one-line reason when an agent cannot start it today.
  Never give an unsorted ticket a busy area to make it wait: that hides it from every
  later round.
- **Likely files (HIR-1027).** The line `Likely files: <path>, <path>` at the end of the
  ticket's description is its `files`. Copy it; do not re-judge it. A sorted ticket
  without that line gets one now, once: the two or three files its work will most likely
  change, paths from the repository's root, judged from the ticket's text and a look at
  the code (`grep` for what it names). Add it with `save_issue` and a `patch` `append`
  of `\n\nLikely files: <path>, <path>` — never by sending the whole description, which
  is Chandler's. A ticket whose files cannot be guessed gets `Likely files: none`, and
  shares a file with nothing. Hand over `files` for the tickets under way too: they hold
  their files until they merge.

Every ticket with labels goes into `tickets`, the whole queue, never a shortened list:
the script, not you, decides what waits. `may_add_decision` still comes from the rule
below.

- `milestone_rank`: 0 if the ticket is in the launch order's "Always on" list or was
  filed by a check; otherwise the number of its milestone in the document (1 to 4). A
  Todo ticket the document does not place: 9.
- `visitor_bug`: true only for a bug a visitor to the site would notice, or one that
  drops or mis-shows real postings.
- `area`: the part of the code it changes, from this list and no other: `web-chart`,
  `web-job-list`, `web-cities`, `web-other`, `feeds`, `extractor`, `skill-list`, `dedup`,
  `eval`, `ci`, `deploy`, `agents`, `docs`. Only three areas run one ticket at a time:
  `extractor`, `skill-list` and `deploy` (a second one would set off a second paid
  re-read, or change the live server twice at once). In every other area all ready
  tickets start together, up to the `workers` number, and a clash with main is fixed
  afterwards by the repair step (HIR-1021, Chandler 17 Dec: like his CLI sessions). A ticket that changes two areas
  gets the one where it changes more. Taken from the ticket's area label when it has
  one (above).
- `blocked`: true when any `blockedBy` issue is not Done.
- `est_eur`: the model-call spend starting it would cause. `0` when it touches neither
  the extractor nor the skill list. A ticket that changes the extractor or the skill list
  sets off a re-read of the stored jobs when it merges: give it `null`, and the script
  prices it from `reread_cost` (above). Never a remembered figure.
- `files`: the paths on its "Likely files" line (above), `[]` for `none`. The script
  does not start two tickets that name the same file: the second waits for the first to
  merge, since two pull requests changing one file clash and every merge sends the other
  back through its checks.
- `rereads`: true when merging it makes the model re-read the stored jobs (it changes the
  extractor's instructions or the skill list). One such ticket a day.
- `may_add_decision`: true when the work is likely to end on a decision for Chandler **to
  think about** (HIR-297): it touches the extractor, the skill list, the labelling guide
  or the eval, changes the data model, or designs an agent or a tool. False for bug
  fixes, tests, internal clean-up and layout repairs, and for work that can only end on a
  recommendation for him to approve (a feature visitors would see, deleting stored data,
  a spend). In doubt, true; leaving it out counts as true.
- `repair`: true for every open ticket that fixes what `red` names (for the robot
  visitor, every one it filed), whatever its state.
- `worker` and `open_pr`, for every ticket In Progress or In Review, never left out
  (HIR-1020). `worker`: true when an agent is working on it now — a log comment of a run
  that is still alive (`Status: working`, edited less than `run_alive_minutes` ago) has
  its line, or its repair or check-fix line, at `result: running`, or its branch had a
  push in the last hour. `open_pr`: true when a pull request whose branch names it is
  open (step 1's list). Both false means it is only waiting, and the script lets the
  next ticket in its part of the code start. Leaving them out keeps the part held, and
  the log names it as possibly only waiting: never leave them out to hold a part.

```bash
uv run python scripts/lead_pick.py <file>
```

- `stop` is set → nothing is started in this run. If it is the cap, do "Telling Chandler
  now".
- `launch_blockers` → copy its `line` unchanged into the log, right under the heading
  (step 7), every run, with nothing picked too (HIR-921). A launch blocker comes first in
  `picked` because the script puts it there, and its reason starts "a launch blocker".
- `picked` is the batch, in order, each with its reason. There is no limit on its length.
  Copy the reason into the log, unchanged: the script reads it back to count the day's
  re-read.
- `skipped` with "failed twice", "spend cannot be known" or "would spend" → list each
  under "Needs you" in the log. "likely to add a decision" or "re-read of the stored
  jobs cannot be priced" → list each under "Held" in the log, with the script's reason;
  the second is fixed by the measurement above, never by asking Chandler. Every other
  skipped ticket goes on the "Waited" line of the log with the script's reason, shortened
  to a few words (HIR-1006): a ready ticket that did not start is never left unnamed.
- `red_waiting` → copy its sentence into the log: the robot visitor is red, but its only
  tickets wait for Chandler, so other work was started (HIR-304).
- `queue.pull` → step 6.
- `monday` (Mondays only) → step 7.
- `monday_decisions` (only when you handed over `decisions`) → step 7.
- `repairs` → `start` is the pull requests a repair worker is started on in step 5, each
  with `review` (whether a reviewer follows) and its reason; copy the reason into the
  log. `skipped` with "failed twice" or "no ticket" → list each under "Needs you" in the
  log. The other reasons need no mention.
- `rereviews` → `start` is the sent-back pull requests a fresh reviewer is started on in
  step 5, each with its reason. `skipped` with "nothing new since it was sent back" →
  step 3's stuck rule decides whether its ticket returns to Todo. `skipped` with "cannot
  be read" or "no ticket" → list each under "Needs you" in the log. The other reasons
  need no mention.
- `label_refused` → `start` is the pull requests whose passed label was refused once: a
  fresh reviewer is started on each in step 5. `ping` is the ones refused twice: Chandler
  is told once, in step 5, and no reviewer is started. `skipped` with "has been told" →
  list each under "Needs you" in the log. The other reasons need no mention.
- `check_fixes` (HIR-985) → `start` is the pull requests a fresh worker fixes in step 5,
  each with `review` and its reason; copy the reason into the log. `ping` is the ones two
  fixes could not mend: Chandler is told once, in step 5, and no worker is started; their
  tickets no longer hold their parts of the code, which is why other work there may be
  in `picked`. `skipped` with "has been told" or "no ticket" → list each under "Needs
  you" in the log. The other reasons need no mention.
- `held` → copy its `line` unchanged into the log, every round, right under "Needs
  you" (step 7): what holds each part of the code, so an idle night shows its cause.
  When its `waited` is not null, put that sentence, unchanged, first on the "Waited"
  line (HIR-1020): every part of the code a ticket that is only waiting was on.
- `idle` → when it is not null, nothing starts in this round while tickets wait in Todo.
  Put its sentence, unchanged, first under "Needs you" in the log. A round that starts
  nothing never ends with "Needs you: nothing".

**Then write the picks into the log comment at once, before starting anything**: edit the
comment step 0 posted (`save_comment` with its `id`; step 7's shape, `Status: working`
kept), with `result: running` on every picked line and every repair line, and the
script's `est_eur` as a picked ticket's spend. Step 7 edits this same comment. A run that dies after this point has still
told the next run what it started and what it may have spent.

## 5. Run them

Invoke the `work-issue-orchestrator` skill with exactly the picked ids and `max N`,
where N is the `workers` number in step 0's `start` answer (read from `config/lead_agent.json`:
`slow_workers` until `slow_until`, then `workers`; HIR-1149, HIR-1236) (`/work-issue-orchestrator HIR-a HIR-b HIR-c … max N`). It starts one worker per ticket,
N at a time until all have run (HIR-934, HIR-1149; its own default is three), and reviews and
merges through the `reviewer`. The number is not yours to raise: it is what one cloud
session is trusted to run at once. HIR-945 measured it on 17 Dec: in 20 rounds no batch
reached six (the most was five) and none failed, so six stays until rounds with six show no
failure from the machine (a timeout or a killed process). You answer
no worker's question: a worker that stops has done the right thing.

**Each time a worker or a reviewer reports, edit the log comment at once** (HIR-934): put
that line's real result in place of `running`, and leave `Status: working`. Do not save
the results up for step 7. The edit is what tells an hourly start that this run is alive:
a comment left untouched for 90 minutes (`run_alive_minutes` in `config/lead_agent.json`)
reads as a run that died, and a second run starts beside you.

**Every edit of the log comment adds its time** (HIR-948): put the time now
(`date -u +%H:%M`, UTC) at the end of the comment's `Edits (UTC):` line, after a space,
each time you save the comment, from the post that creates it to the edit that sets
`Status: finished`. Never remove or change a time already there. Linear keeps only a
comment's last edit time; this line is the only record of how long a live run goes
without editing, which `scripts/lead_round.py gaps` reads to set the 90 minutes.

The orchestrator still holds a ticket back when a file it would change, or a hot-spot
file, is already changed on another open pull request. That is `not-started` in the log,
and the next run picks it again.

When a ticket ends on a question for Chandler (the orchestrator's "Needs you" or
"Stopped"), add the label `attended` to the ticket. That is what keeps the next run
from picking it again before he answers. Put the question under "Needs you" in this
round's log at once, as one plain sentence with the recommendation (HIR-1020): a
question that waits a round to reach the log waits a day to reach him. It is one more on the pile of decisions only
when it is to think about; a recommendation to approve adds nothing to that pile.

### Repairing a pull request that collides with main (HIR-305)

For each entry in the script's `repairs` `start`, before or alongside the batch above:

1. Start one worker subagent with the prompt `/work-issue HIR-n repair` and nothing
   else (HIR-n is the entry's `ticket`). It works on the pull request's own branch,
   brings the latest main in, keeps both sides only where both merely added text to a
   log or a list, and takes every other collision to the `senior` agent. You give it no
   advice on how to resolve anything and you answer none of its questions.
2. Its reply starts with one word:
   - **`REPAIRED`** and `review` is true → wait for the checks on the new commit, then
     start a fresh `reviewer` subagent with the pull request number and nothing else,
     exactly as in step 3. The repair's result is the reviewer's: `merged` or `merging`;
     `failed` when it sends the pull request back. This holds for a pull request
     labelled `sent-back` too (HIR-358): the repair is a change made after the
     send-back, and only a reviewer can say whether anything else it asked for is still
     open. Do not return its ticket to Todo; if the reviewer sends it back again, step
     3 of a later run does that. List it under "Unstuck", and leave it out of the
     second reviews below so it gets one reviewer, not two.
   - **`REPAIRED`** and `review` is false → the pull request was waiting for Chandler
     before and still is. Start no reviewer and touch no label. Result: `repaired`.
   - **`WAITING`** → the senior agent could not settle a collision without deciding
     something on Chandler's list; the worker has posted its three lines on the ticket
     under **To approve** and undone the merge. Add the label `attended` to the ticket
     (as for any ticket that ends on a question) and list it under "Needs you". Result:
     `waiting`.
   - **`ASK SENIOR`** → the collision is in code or otherwise needs the senior agent,
     and the worker could not start one (HIR-401); it has undone its merge and pushed
     nothing. Start the `senior` subagent with everything after the words `ASK SENIOR`
     in the worker's reply, unchanged, and nothing added. Then start a fresh worker
     with the prompt `/work-issue HIR-n repair`, a blank line, `Senior agent's reply:`,
     and the senior agent's reply unchanged — whatever it says, ON CHANDLER'S LIST
     included: the worker posts that, not you. Handle that worker's reply as above. A
     second `ASK SENIOR` for the same pull request in one run → result `failed`; never
     a third agent. You judge neither the question nor the answer.
   - **`FAILED`**, or the worker died → result `failed`. The next run tries once more;
     after two the script lists it for Monday.

A repair is its own line in the log (step 7) and is never counted as a try of the
ticket.

### A second review for a pull request fixed after it was sent back (HIR-358)

For each entry in the script's `rereviews` `start`, except one a repair above has
already handed to a reviewer in this run: wait for the checks on its last commit, then
start a fresh `reviewer` subagent with the pull request number and nothing else, exactly
as in step 3 for a pull request that has never been reviewed. You do not judge whether
the fixes are complete, and you tell the reviewer nothing about them: it reads the
earlier `**Review: sent back**` comment itself. Leave the `sent-back` label on.

If the entry's ticket is also in this run's `picked` (an earlier run returned it to
Todo), the reviewer goes first: leave the ticket out of the batch you hand the
orchestrator and log its line as `not-started`. A worker and a reviewer never run on one
pull request together.

List each under "Unstuck" in the log, as "#n (HIR-n): fixed after it was sent back,
fresh reviewer: <its verdict>". It gets no ticket line and is not a try of the ticket.
If the reviewer sends it back again, that is a new send-back with nothing after it: a
later run's step 3 returns the ticket to Todo once it is stuck.

### A pull request whose passed label was refused (HIR-942)

A reviewer passes a pull request by adding the label `review-passed`; GitHub then merges
it. Sometimes the session's safety check refuses that command (HIR-763). The reviewer
then replies `NEEDS CHANDLER` with the words "label refused by the session's safety
check". That is not a question for him: the review is done and passed.

**Record it, every time.** Whenever any reviewer you or the orchestrator started replies
with those words, post one comment on the pull request, nothing more:
`**Lead agent: label refused**`, then on the same line "the reviewer passed it; the
session's safety check refused its review-passed label." The comment is what the next
round counts (step 4's `refusals`); a refusal with no comment is invisible to it. Its
log word is `unchanged` (step 8): the pull request is as it was.

**Then act on the script's answer:**

- `start` → wait for the checks on its last commit, then start a fresh `reviewer` with
  the pull request number and nothing else, exactly as in step 3. Tell it nothing about
  the earlier review. If its label goes through, the pull request merges as usual. If it
  is refused again, record it as above: that is the second comment, and the next round's
  script names it under `ping`. List it under "Unstuck" as "#n (HIR-n): label refused
  before, fresh reviewer: <its verdict>".
- `ping` → no third reviewer, ever. Send Chandler one push notification with the run's
  push-notification tool, in plain words, no ticket or pull request numbers as
  shorthand, at most three short sentences: what the change is and that two reviewers
  passed it; that the session's safety check refused both times to mark it passed, so it
  is not merged; the pull request's link. If the run has no push-notification tool, post
  the same text as a comment on the log issue with an @mention of him. Once it has gone
  out, post one comment on the pull request starting `**Lead agent: told Chandler**`:
  that is what keeps every later round and run from telling him again. Put it under
  "Needs you" in the log.

No agent adds the label for the reviewer, merges the pull request any other way, or
looks for a way round the safety check. Fixing the refusal itself is HIR-763.

### A pull request whose check failed after its worker ended (HIR-985)

For each entry in the script's `check_fixes` `start`, before or alongside the batch:

1. Start one worker subagent with the prompt `/work-issue HIR-n fix-check` and nothing
   else (HIR-n is the entry's `ticket`). It works on the pull request's own branch,
   reads the failed check and fixes what made it fail. You give it no advice and answer
   none of its questions.
2. Its reply starts with one word:
   - **`FIXED`** and `review` is true → wait for the checks on the new commit, then
     start a fresh `reviewer` with the pull request number and nothing else, exactly as
     in step 3. The fix's result is the reviewer's: `merged` or `merging`; `failed` when
     it sends the pull request back. List it under "Unstuck".
   - **`FIXED`** and `review` is false → fixes-only mode leaves it open. Start no
     reviewer. Result: `fixed`.
   - **`WAITING`** → the fix ended on a question for Chandler, posted on the ticket.
     Add the label `attended` to the ticket and list it under "Needs you". Result:
     `waiting`.
   - **`GREEN`** → the check passes now with nothing changed (it was a passing fault, or
     main's own fix reached it). Start a fresh `reviewer` as for `FIXED`. Result: the
     reviewer's.
   - **`FAILED`**, or the worker died → result `failed`. The next run tries once more;
     after two the script names it under `ping`.

For each entry in `ping`: no third worker, ever. Send Chandler one push notification
with the run's push-notification tool, in plain words, no ticket or pull request numbers
as shorthand, at most three short sentences: what the change is; that a check on it
failed and two agents could not fix it, with the worker's last reason in plain words;
the pull request's link. Without a push-notification tool, post the same text as a
comment on the log issue with an @mention of him. Then post one comment on the pull
request starting `**Lead agent: failed check, told Chandler**`: that keeps every later
round from telling him again. Put it under "Needs you" in the log. The pull request stays
open, and its part of the code is free from this round on.

A fix is its own line in the log (step 7) and is never counted as a try of the ticket.

### When the usage limit is hit

Every run uses Chandler's Claude plan. If a worker, a reviewer or this run is refused
because the plan's usage limit is reached: start nothing more in this run, do not retry,
and write the line `Usage limit: reached` in this run's log comment with one sentence
saying what was cut short. Tickets that were picked and never began are `not-started`.
The next scheduled run tries again as normal: the limit resets within hours, and a whole
day lost to one refusal is too much (Chandler, 26 Nov).

## 6. Keep the queue fed, and Chandler's lanes stocked

- **Five run-alone tickets waiting in Todo** (HIR-280). Since HIR-554 every ticket is
  already in Todo after step 2, so there is nothing to pull. When `queue.pull` in the
  script's answer is above 0, fewer than five tickets that can run alone are left: say
  "nothing left to pull" under "Queue" in the log. The project is then waiting on
  Chandler's decisions, not on agents.

- **Two `hands-on` tickets with a brief ready.** Look at the `hands-on` tickets in Todo,
  in launch order. If fewer than two carry a comment headed **Hands-on brief**, write one
  on the next: what to build first, where the code it touches lives, the smallest first
  step, how he will know it works. Plain words, under 15 lines. Never a branch, never
  code.
- **One design review a week.** On Fridays, name one change merged this week that is
  worth 20 minutes of his attention (a new module, a rule turned into code, a design
  choice a worker made alone) under "Design review" in the log, with one sentence on why
  that one.

## 7. Write the run's log

One comment per round on the "Lead agent log" issue: the comment step 0 (or, in a later
round, step 8) posted, edited now (`save_comment` with its `id`) so every `running`
becomes the real result. `<HH:MM>` is when the round began, in Berlin. Leave
`Status: working` as it is; step 8 changes it. This exact shape, because the next run and
the Monday summary read it:

```
**Lead agent log, <weekday> <date>, <HH:MM> run**

Status: <working | finished>
Edits (UTC): <HH:MM of the post that created it> <HH:MM of each edit since, in order>

<the script's `launch_blockers.line`, unchanged: "Launch blockers: N open (N in progress, N waiting for you)">
<the merge pace `line`, unchanged: "Merges into main, last 24 hours: N, about N an hour (…). N of them merged without their checks being run again, …">
<the token `line`, unchanged: "Tokens this round: lead agent: fresh in N, cache writes N, cache reads N, out N; worker (N): …. Helpers started: N.">

- HIR-n | picked: <the script's reason> | result: <result> | spend: €<0.00>
- HIR-m | picked: <…> | result: <result> | spend: €<0.00>
- repair #<n> (HIR-n) | <the script's reason> | result: <result> | spend: €0.00
- check-fix #<n> (HIR-n) | <the script's reason> | result: <result> | spend: €0.00

Owed: <every open ticket labelled `live-step-owed` (step 3a), each as "HIR-n (<what is owed, in a few words>: <dry run started | returned to Todo | being worked>)"; or "nothing">
Needs you: <the script's `idle` sentence first when it has one; then one plain sentence per item, or "nothing">
<the script's `held.line`, unchanged, every round: "Parts of the code held: …">
Held: <tickets held because 10 decisions are already waiting for Chandler to think about, or "nothing">
Waited: <the script's `held.waited` sentence first when it has one; then every other ticket `skipped` in this round, each as "HIR-n (<the script's reason, in a few words>)", e.g. "HIR-412 (area extractor busy with HIR-860)"; or "nothing">
Decided for you: <each call the senior agent decided in this run, small calls and recommendations taken for him alike: what, why, how to undo, and "(PR #n)" or "(no PR)"; or "nothing">
Sorted: <tickets labelled, moved to Todo, closed or canceled in this run, with the label or state and the one-line reason, or "nothing">
Queue: <how many run-alone tickets are waiting in Todo after this run, and which were pulled in; or "nothing left to pull">
Unstuck: <pull requests given a fresh worker or reviewer, among them each one fixed after it was sent back and reviewed again and each whose passed label was refused before, or "nothing">
Held back by: <for each open pull request that held back a picked ticket in this round, "#n (HIR-a, HIR-b)"; or "nothing">
Pinged Chandler: <only when a message went out in this round: the script's `line` after the colon, "#n (sent <Berlin day and time> Berlin time)">
Usage limit: <only when it was reached: "reached", and what was cut short>
Design review: <Fridays only, the first run of the day>
```

The merge pace line (HIR-1035) comes from `git fetch -q origin main && python3
scripts/merge_pace.py`, run when you write the log: how many merges landed per hour, and
how many merged without their checks being run again because they shared no file with
main. It is read from main's history, so it is right even when GitHub's merger did the
merging. If the script fails, write "Merge pace: could not be read" and go on.

The token line (HIR-1133) comes from `python3 scripts/token_report.py --since <createdAt
of this round's log comment>`, run when you write the log: the tokens this round really
used, from the usage records Claude Code keeps on this machine, per role (lead agent,
worker, bug hunter, reviewer, decider, senior, other) and the number of helpers started.
Each reply counts once, and only replies since the round's log comment was posted. It
reads numbers only, never message text, and it never fails: when the records are missing
it prints "Tokens this round: not measured (…)", which goes in the log as it is.

`result` is one word from this list and nothing else:

- `merged` or `merging` — the reviewer passed it.
- `failed` — the run ended with no passed review: the worker gave up, the checks never
  went green, or review failed three times. Two of these and the ticket is never picked
  again; it is Monday's.
- `waiting` — it stopped on a question for Chandler. Not a failure.
- `held` — only in fixes-only mode: it passed review and stays open because its ticket
  is not a fix. Not a failure.
- `not-started` — picked, but held back (a file an open pull request already changes, or
  the usage limit). Also a ticket whose pull request is built but got no review because
  no reviewer could open the ticket (the orchestrator's "Not reviewed", HIR-306): that
  is not `failed`, because no review took place to fail, and the next run's step 3
  reviews it.
- `running` — only while the run is alive (step 4). A finished run leaves none.

A ticket picked for its owed live step (step 3a, HIR-1093) opens no pull request: its
result is `merged` when its worker met every owed item and closed it, `waiting` when an
item still waits (a dry run, Chandler, a later date), `failed` when the step went wrong.

A repair line (`- repair #<n> (HIR-n) | …`, one per pull request the script let you
repair, HIR-305) takes the same words: `merged` or `merging` when the reviewer passed the
repaired pull request, `failed` when the worker could not repair it or the reviewer sent
it back, `waiting` when the repair itself ended on a question for Chandler, `not-started`
when the usage limit cut it short. One more word is a repair's alone: `repaired`, when
main was brought in and what comes next is not a review (it waits for Chandler as
before, or fixes-only mode leaves it open). It must start with the word `repair`: that is how the script tells a failed repair from a
failed ticket.

A check-fix line (`- check-fix #<n> (HIR-n) | …`, one per pull request the script let
you fix, HIR-985) takes the same words, with `fixed` in place of `repaired` (fixed, and
fixes-only mode leaves it open). It must start with `check-fix`: that is how the script
counts a fix's tries apart from a repair's and a ticket's.

### A pull request holding back picked work: tell Chandler (HIR-819)

From 13 to 15 Dec one pull request clashed with main and held back every ticket picked in
its files, about 90 waiting behind it. Every run wrote it under "Needs you" and "not a
'tell Chandler now' case", and nothing reached his phone. So, in every round, once the
orchestrator and any repair have reported and before you write `Status` in step 8:

1. Write a JSON file in the scratch folder:
   - `now`: the time now, as Linear writes times.
   - `held`: for each open pull request, the ids of the tickets this round picked that
     ended `not-started` because they change files it changes (the orchestrator names
     what each held-back ticket waits for), as `{"574": ["HIR-791", "HIR-794"]}`; `{}`
     when nothing was held back that way. A ticket held back by the usage limit, or by
     a second review going first, is not held back by a pull request.
   - `log`: every comment on the "Lead agent log" issue from the last seven days, each
     with its `createdAt`, `updatedAt` and `body`, this round's own included (the script
     ignores a comment that still says `Status: working`).
2. Run `uv run python scripts/lead_ping.py <file>` right before sending. It names a pull
   request under `ping` when it holds back a picked ticket now, the log first named it as
   a problem at least 24 hours ago (under "Needs you", on "Held back by:", or on a
   repair or check-fix line that `failed` or is `waiting`; a mention that it was opened,
   repaired or unstuck does not count, and a round whose comment leaves it out does not
   start that count again, HIR-1101), and no message about it went out today (Berlin). Its answer is not
   advice: you send what it names and nothing it does not.
3. For each pull request under `ping`, send Chandler one push notification, with the
   run's push-notification tool. Plain words, no ticket or pull request numbers as
   shorthand, at most four short sentences:
   - first, what is stuck and how much it holds back now ("The fix that closes
     taken-down jobs has been stuck for 31 hours and now blocks agent work: 2 picked
     tickets and about 29 more in the queue wait behind it."). The script's `hours` is
     how long the pull request has been in the log as a problem, not how long it has
     blocked work: never write "blocked for <hours>";
   - then why ("It clashes with main, and the agents' two repair tries failed.");
   - then the one thing he must do ("Bring main into it in a live session, or close it.");
   - then the pull request's link.
   If the run has no push-notification tool, post the same text as a comment on the log
   issue with an @mention of him: that reaches his phone too.
4. Once it has gone out, write the script's `line`, unchanged, in the round's log
   comment as the `Pinged Chandler:` line, and fill `Held back by:` from the `held` you
   gave it. The line carries the Berlin day it was sent, and is what keeps a later round
   or run that day from sending it again, even when this round began before midnight; a
   message that did not go out gets no line, so the next round tries again.

A pull request the script names under `ping` is a "tell Chandler now" case. Never write
that a round is "not a 'tell Chandler now' case" while the script named one.

`spend` is what the ticket's pull request says it cost in model calls (its eval), in
euros; `€0.00` when it made none. A run with nothing picked still gets a comment, with
the script's `stop` or "nothing in Todo that may run" in place of the ticket lines, and
still its launch-blocker line: a
weekend day shows its runs like any other.

**On Mondays, the first run adds the week's pace to the summary** (HIR-280). Find that
morning's "Monday summary" issue and add one comment headed **Pace**, holding the script's
`monday` text unchanged: how many tickets ran last week, how many are left that can run
without him, how many decisions are waiting to think about and how many to approve, and, when fewer than 5 are left, that the
project is now waiting on his decisions. If the summary issue is not there yet, a later
run today adds it; check the issue's comments first so it is added once.

`Decided for you` is copied, not written: each line comes unchanged from a pull request's
"Decided for you" section or from a ticket comment headed **Decided for you** (AGENTS.md
"Small calls", and "A recommendation to approve is decided, not asked", HIR-315). On Mondays, after the log, add one comment to that morning's "Monday
summary" issue headed **Decided for you, outside pull requests**, with last week's log
lines marked "(no PR)" (once: a later run that day finds the comment and adds nothing). The summary lists the ones in merged pull requests by itself; a
week with none gets no comment.

**On Mondays, one run adds the decisions waiting in tickets to the summary** (HIR-277).
The summary itself lists only pull requests; a question that lives in a ticket reaches him
here or nowhere. Once that morning's "Monday summary" issue exists and carries no comment
headed **Decisions waiting for you**, take the script's `monday_decisions` (step 4), after
step 2a has dealt with its `decide`, and add one comment in this shape:

```
**Decisions waiting for you**

**To think about**

1. <the situation in two sentences> Options: <A, what it changes and costs> / <B, …>. Recommended: <A>, because <one reason>. What you would learn: <one line>. ([HIR-n](<the ticket's link>))

**To approve**

2. **Recommend:** <what to do, one sentence>.
   **What it is:** <one sentence, plain words>.
   **Why:** <one sentence>. ([HIR-n](<the ticket's link>))
3. <…>

<the script's `text`, unchanged> Full list: https://linear.app/hiring-radar/team/HIR/label/attended

Talk a question through by voice, or answer in a comment on the ticket; for "To approve", yes or no is enough. The next run applies it, and the question is not asked again. A question to think about that is still unanswered after 24 hours is decided as recommended, and reported under "Decided for you".

**Yours this week**

- <what the session is and why it is next, in one line> ([HIR-n](<link>))

**Applied from your answers**

- <what was taken as your answer, and what happened to the ticket> ([HIR-n](<link>))
```

- The questions under **To think about** are exactly the tickets in `monday_decisions`'
  `think` (at most 3 a week), those under **To approve** exactly its `approve` (the rest
  of the 10; since HIR-315 only what still needs his yes), each in that order and nothing else; `ask` is the two lists together. The
  lines under **Yours this week** are exactly its `yours`. `more` is how many did not
  fit; they wait for next Monday. A heading with nothing under it is left out. You do not add, drop or
  reorder: the script keeps the list to what he can answer in one sitting.
- When `ask` is empty, the first part is the heading and the script's `text`, "No
  decisions waiting", with no list, no link and no "Answer in a comment" line. A part
  with nothing under it is left out.
- **Each one must be answerable from the comment alone**, in the form for its kind
  (AGENTS.md "What Chandler is asked", "Big calls come in two kinds"; the forms are
  there). **To think about**: the situation, two or three short options with what each
  changes and costs, your recommendation with one reason, and what he would learn by
  digging in. **To approve**: the three lines and nothing else, no options and no
  background. If a ticket's question cannot be said in those three lines, write the
  closest three lines you can and name the ticket under "Needs you" in the log as not
  ready to ask. Take it from the ticket and
  its comments; where a comment already holds it written for him under its heading, use
  that unchanged. The
  ticket's link goes at the end, never as the subject. No file names, no function names,
  no rule numbers, no ticket ids inside the sentence. If his last comment on the ticket
  did not settle it (step 2a), say in the question what it left open.
- **A recommendation is not an answer.** You never act on your own recommendation, and
  you answer none of these for him.
- What step 2a had the senior agent decide is not in this comment: it reaches him in the
  **Decided for you, outside pull requests** comment (above), from the log's "(no PR)"
  lines, each with its ticket's link so he can reverse it by replying there.
- **Yours this week** holds only what he alone can do, at most three; the rest wait for
  next Monday and are not listed.
- **Applied from your answers** lists every ticket that got an **Answered** comment (step
  2a) in the last seven days, each as the comment's own first sentence. It is how he sees
  a misreading within a week.

Write for someone who has not read the code: no file names, no function names.

## 8. Go round again, or end (HIR-934)

The round is over when every worker, repair worker and reviewer it started has reported
and step 7's comment holds no `running`.

**First wait for the pull requests that passed review and have not merged yet.** A ticket
logged `merging` is still In Review until GitHub merges it, and holds its area until
then; read too early, the next round finds every area taken and ends the run with work
left. For each pull request logged `merging`, ask
`gh api repos/:owner/:repo/pulls/<n> --jq .merged` every two minutes. Stop asking about
one when it has merged, when one of its checks has failed, or when 20 minutes have
passed since its review. Write `merged` in the log line of each that merged, and leave
the others `merging`.

Then write a JSON file in the scratch folder:

- `round`: this round's number in this run, from 1, as a number.
- `results`: a list holding the result word of every ticket line in this round's comment
  (`[]` when nothing was picked). The script refuses `running` and any word that is not
  one of step 7's.
- `repairs`: a list with one word per repair worker this round started (step 5): its
  repair line's result (`merged`, `merging`, `repaired`, `waiting`, `failed`).
- `rereviews`: a list with one word per second reviewer this round started (step 5):
  `merged` or `merging` when it passed and its label was taken, `failed` when it sent the
  pull request back again, `waiting` when it labelled it `needs-chandler`.
- `unstuck`: the same, one word per fresh reviewer or worker this round started on a
  stuck pull request in step 3 (the ones listed under "Unstuck" that are neither a repair
  nor a second review). A stuck pull request that merges frees its area like any other.
- In all three, the word is `unchanged` when the pull request is exactly as it was
  before: the reviewer passed it but its label was refused, it replied `NO TICKET`, or
  the agent died. Never write `merging` for a pull request that carries no
  `review-passed` label. `[]` when the round started none.
- `stop`: the `stop` of this round's `scripts/lead_pick.py` answer, `null` when it had
  none.
- `usage_limit`: true when this round wrote `Usage limit: reached`.
- `now`: the time now (UTC, ISO 8601). Until Chandler's plan resets on 24 Dec, `next`
  answers no in the quiet hours 23:00–07:00 Berlin, whatever the round did (HIR-1149).

```bash
uv run python scripts/lead_round.py next <file>
```

- `again` true → begin the next round now, in this order, so there is never a moment
  with no comment saying a run is working:
  1. Post the next round's log comment, with only its heading (the time now),
     `Status: working` and `Edits (UTC): <HH:MM>`. Keep its id.
  2. Edit this round's comment: `Status: finished`, and its time on the `Edits (UTC):`
     line.
  3. Bring your checkout up to main, so the next round runs the picker script, the limits
     in `config/lead_agent.json` and these instructions' scripts as they are now, and its
     workers start from today's code: `git fetch origin main`, then
     `git switch main && git merge --ff-only origin/main`. If either fails, end the run as
     for a failed step 0.3 (below): the next hourly start begins from a fresh clone.
  4. Go to step 0.1 (is the pause on, do the tools still answer), skip 0.5 and 0.6, and
     do steps 1 to 7 from the beginning. Read everything again: Linear and GitHub, not
     what you remember from the last round. Merges have freed areas, new tickets have
     arrived, and a pull request may have collided.
- `again` false → edit this round's comment: `Status: finished`, its time on the
  `Edits (UTC):` line, and under the status one line, `Ended: <the script's why, unchanged>`. The run is over. The next hourly start begins
  with an empty memory and reads the same Linear and GitHub you did.

A round in which the pause was on (step 0.1) or the tools did not answer (0.2, 0.3) ends
the run there: set the comment you hold to `Status: finished` if Linear answers, and do
not run the script.

`dry-run` is one round: it stops after step 4 and never reaches this step.

## Telling Chandler now

Five cases only. The first three as one comment on the log issue that @mentions him, at
most once a day each:

- the site is down and the rollback failed (the robot visitor's ticket says so);
- the collection has been down two days running (the caretaker's post says so);
- the daily spending cap was reached.

Two sentences: what happened, what he has to do.

The fourth is a push notification to his phone, at most once a day for each pull
request (HIR-819): an open pull request that the log first named as a problem a day or more ago and
that holds back a ticket this round picked. `scripts/lead_ping.py` decides it, and step 7,
"A pull request holding back picked work", says how to send it and what it says.

The fifth is also a push notification: a pull request whose passed label was refused
twice (HIR-942). `scripts/lead_pick.py` names it under `label_refused` `ping`, and step 5,
"A pull request whose passed label was refused", says how to send it. Once per pull
request, ever.

Everything else waits for Monday.

## The schedule this run belongs to

- **Every day, every hour:** a start of this run (HIR-934; before it, six a day,
  HIR-280). Most starts end at step 0.5, because a run is already working; the clock is
  there so that work begins again within the hour after a run ended. After a run that
  died it takes longer: its comment must first be 90 minutes old, so the wait is 90
  minutes to two and a half hours. The
  timing is set on the scheduled task in Chandler's Claude account; no agent can change
  it, and the lead agent is given no tool that starts or reschedules a run.
- **Wednesday evening, mutation test** and **Sunday evening, codebase audit:** separate
  scheduled tasks with their own instructions (DECISIONS 2026-11-12, HIR-266). You do not
  start them. The morning after, step 2 sorts what they filed.
- **Monday morning:** the summary (HIR-264) reads this log; the first round after the
  summary issue exists adds the pace and the decisions waiting in tickets to it (step 7;
  each is added once, because the round looks for the comment first).

The off switch is pausing the scheduled task. The cap, the limit on decisions waiting and
the size of the queue are in `config/lead_agent.json`; changing them is not yours.
